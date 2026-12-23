"""The app factory (Phase 3): main.create_app() builds the app, and the work
of a server start and stop runs in its lifespan, in the order it always ran.
Importing app.app starts nothing and touches no database. The log goes to
the console and to a rotating file (main.setup_logging)."""
import asyncio
import io
import logging
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests import support  # noqa: F401  (the test isolation comes first)
from app import app as app_module
from app import database as db
from app import config, db_import, main


def start_and_stop(app) -> list[str]:
    """Start `app` and stop it again the way uvicorn does (the ASGI lifespan
    messages); the replies it sent."""
    async def run():
        asked = [{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}]
        replies = []

        async def receive():
            return asked.pop(0)

        async def send(message):
            replies.append(message["type"])

        await app({"type": "lifespan", "asgi": {"version": "3.0"}, "state": {}}, receive, send)
        return replies
    return asyncio.run(run())


class Lifespan(unittest.TestCase):
    def run_app(self, make_app):
        """What runs, in order, when the app made by make_app(warm_up) starts and stops."""
        calls, warmed = [], threading.Event()

        def warm_up():
            calls.append("warm-up")
            warmed.set()

        with mock.patch.object(main, "setup_logging", lambda: calls.append("logging")), \
                mock.patch.object(db, "init_db", lambda: calls.append("init_db")), \
                mock.patch.object(db_import, "start_auto_refresh", lambda: calls.append("auto-refresh")), \
                mock.patch.object(db, "sync_now", lambda: calls.append("sync")):
            replies = start_and_stop(make_app(warm_up))
            self.assertTrue(warmed.wait(10), "the warm-up never ran")
        self.assertEqual(replies, ["lifespan.startup.complete", "lifespan.shutdown.complete"])
        return calls

    def test_start_and_stop(self):
        calls = self.run_app(lambda warm_up: main.create_app(warm_up=warm_up))
        # The warm-up runs in its own thread, beside the rest.
        self.assertEqual([c for c in calls if c != "warm-up"], ["logging", "init_db", "auto-refresh", "sync"])

    def test_the_app_itself(self):
        def make(warm_up):
            patch = mock.patch.object(app_module, "warm_up", warm_up)
            patch.start()
            self.addCleanup(patch.stop)
            return app_module.app
        calls = self.run_app(make)
        self.assertEqual([c for c in calls if c != "warm-up"], ["logging", "init_db", "auto-refresh", "sync"])


PROJECT = Path(app_module.__file__).resolve().parent.parent

# Run in a new Python process: refuse unless every app folder is inside the
# given temporary folder, then import the app and list the running threads.
IMPORT_ONLY = """
import sys, threading
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from app import config
root = Path(sys.argv[2]).resolve()
for folder in (config.DURABLE_DATA_DIR, config.LOCAL_DATA_DIR, config.UPLOAD_DIR, getattr(config, "LOG_DIR", root)):
    if not Path(folder).resolve().is_relative_to(root):
        sys.exit(3)
import app.app
print(sorted(t.name for t in threading.enumerate()))
"""


class ImportStartsNothing(unittest.TestCase):
    def test_in_a_new_process(self):
        """Importing app.app, without the test stubs, in its own empty
        folders: no thread starts and no database file is made or copied."""
        with tempfile.TemporaryDirectory(dir=support.ROOT) as folder:
            env = {**os.environ, "SESSION_SECRET_KEY": "test-only-session-key",
                   "PR_DATA_DIR": str(Path(folder) / "durable"), "PR_LOCAL_DATA_DIR": str(Path(folder) / "local"),
                   "PR_UPLOAD_DIR": str(Path(folder) / "uploads"), "PR_LOG_DIR": str(Path(folder) / "logs")}
            done = subprocess.run([sys.executable, "-c", IMPORT_ONLY, str(PROJECT), folder], env=env, cwd=folder,
                                  capture_output=True, text=True, timeout=900)
            self.assertEqual(done.returncode, 0, done.stderr[-3000:])
            self.assertEqual(done.stdout.strip().splitlines()[-1], "['MainThread']")
            self.assertEqual([p.name for p in Path(folder).rglob("*.db")], [])


class Wiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def test_importing_the_app_starts_nothing(self):
        source = Path(app_module.__file__).read_text(encoding="utf-8")
        self.assertNotIn("init_db", source)
        self.assertNotIn("threading", source)

    def test_no_handler_outside_the_lifespan(self):
        # With a lifespan, FastAPI would never run an @app.on_event handler.
        self.assertEqual((app_module.app.router.on_startup, app_module.app.router.on_shutdown), ([], []))

    def test_middleware_and_static_files_as_before(self):
        app = app_module.app
        self.assertEqual(app.title, "Asas")
        self.assertEqual([m.cls.__name__ for m in app.user_middleware], ["BaseHTTPMiddleware", "SessionMiddleware"])
        # FastAPI's own pages first, then the static files, then Asas's pages.
        self.assertEqual([r.path for r in app.routes[:6]],
                         ["/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc", "/static", "/lang/{lang}"])

    def test_one_entry_point(self):
        run_py = (Path(app_module.__file__).resolve().parent.parent / "run.py").read_text(encoding="utf-8")
        self.assertIn('uvicorn.run("app.app:app", host=config.HOST, port=config.PORT, reload=False)', run_py)
        self.assertNotIn("__main__", Path(app_module.__file__).read_text(encoding="utf-8"))

    def test_pages_answer_with_no_store(self):
        r = support.client().get("/login")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.header("cache-control"), "no-store")


class Logging(unittest.TestCase):
    def setUp(self):
        app_log = logging.getLogger("app")
        before = (list(app_log.handlers), app_log.level, app_log.propagate)

        def restore():
            for handler in app_log.handlers:
                if handler not in before[0]:
                    handler.close()
            app_log.handlers[:] = before[0]
            app_log.setLevel(before[1])
            app_log.propagate = before[2]
        self.restore = restore
        self.addCleanup(restore)

    def test_console_and_rotating_file(self):
        with tempfile.TemporaryDirectory(dir=support.ROOT) as folder:
            with mock.patch.object(config, "LOG_DIR", Path(folder) / "logs"), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as console:
                main.setup_logging()
                main.setup_logging()  # a second call adds nothing
                logging.getLogger("app.database").warning("qes.db could not be copied (test)")
                handlers = logging.getLogger("app").handlers
                kinds = sorted(type(h).__name__ for h in handlers if getattr(h, "asas", False))
                self.restore()  # closes the file before the folder goes
            self.assertEqual(kinds, ["RotatingFileHandler", "StreamHandler"])
            self.assertIn("WARNING app.database: qes.db could not be copied (test)", console.getvalue())
            text = (Path(folder) / "logs" / main.LOG_FILE).read_text(encoding="utf-8")
            self.assertIn("WARNING app.database: qes.db could not be copied (test)", text)

    def test_no_log_folder_the_server_still_starts(self):
        with tempfile.TemporaryDirectory(dir=support.ROOT) as folder:
            blocker = Path(folder) / "a-file"
            blocker.write_text("not a folder", encoding="utf-8")
            with mock.patch.object(config, "LOG_DIR", blocker / "logs"), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as console:
                main.setup_logging()
                kinds = [type(h).__name__ for h in logging.getLogger("app").handlers if getattr(h, "asas", False)]
                self.restore()
            self.assertEqual(kinds, ["StreamHandler"])
            self.assertIn("the messages go to the console only", console.getvalue())

    def test_print_is_gone(self):
        # The first-run admin notice is the one print left: its password must stay out of the log file.
        for module in (db, db_import, main):
            source = Path(module.__file__).read_text(encoding="utf-8")
            with self.subTest(module.__name__):
                self.assertEqual(source.count("print("), 1 if module is db else 0)


if __name__ == "__main__":
    unittest.main()
