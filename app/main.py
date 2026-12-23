"""The app factory. create_app() builds the FastAPI app (its middleware and
static files) and its lifespan: what runs when the server starts and stops.

  start  the log is set up (setup_logging); the databases are made ready
         (database.init_db: copied from the share when this machine has no
         copy yet, tables created, the regular copy to the share started);
         then the warm-up runs in the background and the database import's
         auto-refresh starts.
  stop   the last changes are copied to the share (database.sync_now).

Nothing of this happens on import: it runs only when a server starts the
app, so importing app.app (a test, a script) touches no database. app.py
adds the pages to the app create_app() returns, as `app`, so `app.app:app`
stays the address run.py and the live server start.
"""
from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import config
from . import database as db
from . import db_import

STATIC_DIR = Path(__file__).resolve().parent / "static"
LOG_FILE = "asas.log"

log = logging.getLogger(__name__)


def setup_logging() -> None:
    """The app's messages (the "app" logger and the modules under it) go to
    the console and to config.LOG_DIR/asas.log, a new file every
    LOG_FILE_BYTES, the last LOG_FILES_KEPT kept. Run when the server
    starts; a second call changes nothing. When the log folder cannot be
    made, the messages go to the console only and the server still starts."""
    app_log = logging.getLogger("app")
    if any(getattr(h, "asas", False) for h in app_log.handlers):
        return
    form = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    console = logging.StreamHandler(sys.stdout)  # stdout, where the messages printed before went
    handlers: list[logging.Handler] = [console]
    problem = None
    try:
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(config.LOG_DIR / LOG_FILE, maxBytes=config.LOG_FILE_BYTES,
                                            backupCount=config.LOG_FILES_KEPT, encoding="utf-8", delay=True))
    except OSError as exc:
        problem = exc
    for handler in handlers:
        handler.setFormatter(form)
        handler.asas = True
        app_log.addHandler(handler)
    app_log.setLevel(logging.INFO)
    app_log.propagate = False
    if problem:
        log.warning("No log file in %s (%s): the messages go to the console only.", config.LOG_DIR, problem)


def in_background(job: Callable[[], None], name: str) -> None:
    """Run `job` in a thread of its own; if it fails, the log says why."""
    def run():
        try:
            job()
        except Exception:  # noqa: BLE001 — a failed warm-up only means the first pages do that work
            log.exception("%s failed.", name)
    threading.Thread(target=run, daemon=True, name=name).start()


async def no_store_pages(request: Request, call_next):
    # Pages are per-user; without this the browser can show a previous
    # user's cached page (Back button / restored tabs) after switching accounts.
    response = await call_next(request)
    if not request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    elif "v" in request.query_params:
        # ?v=static_version changes on every deploy, so the browser can keep
        # the file instead of re-checking it (a slow network-share read) on every page.
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


def create_app(warm_up: Callable[[], None] | None = None) -> FastAPI:
    """The app, without its pages. `warm_up` runs in a background thread once
    the server has started (app.py's: compile the templates, load each
    survey's records), so no user's first click waits on it."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        setup_logging()
        db.init_db()
        if warm_up is not None:
            in_background(warm_up, "warm-up")
        db_import.start_auto_refresh()
        log.info("Asas started.")
        yield
        log.info("Asas stopping: copying the last changes to the share.")
        db.sync_now()

    app = FastAPI(title="Asas", lifespan=lifespan)
    app.add_middleware(SessionMiddleware, secret_key=db.get_or_create_session_secret())
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.middleware("http")(no_store_pages)
    return app
