"""Test isolation. Python imports this package before any test module, so
it runs before any app code:

  - every folder the app writes to (both database copies, uploads, the log) points at
    a new temporary folder, removed when the run ends;
  - the copy to the share, the start-up hydration and the database server
    connection are switched off — tests never touch real data or Oracle;
  - "today" is fixed at 2026-12-01, so quarter lists do not change with the date;
  - the run stops at once if any app folder is still a real one.
"""
import atexit
import datetime as _dt
import os
import shutil
import sys
import tempfile
import warnings
from pathlib import Path

# datetime.utcnow() is replaced in Phase 3; until then its warning only hides the results.
warnings.filterwarnings("ignore", message=r"datetime\.datetime\.utcnow\(\) is deprecated", category=DeprecationWarning)

if "app" in sys.modules or any(name.startswith("app.") for name in sys.modules):
    print("Refusing to run: app code was imported before the test isolation.", file=sys.stderr)
    os._exit(2)

_SYSTEM_TEMP = Path(tempfile.gettempdir()).resolve()
_GIVEN_ROOT = os.environ.get("PR_TEST_ROOT")  # set by tests/smoke/run_smoke.py for its server
if _GIVEN_ROOT:
    ROOT = Path(_GIVEN_ROOT).resolve()
    if not (ROOT.is_dir() and ROOT.name.startswith("pr-tests-") and ROOT.is_relative_to(_SYSTEM_TEMP)):
        print(f"Refusing to run: {ROOT} is not a temporary test folder.", file=sys.stderr)
        os._exit(2)
else:
    ROOT = Path(tempfile.mkdtemp(prefix="pr-tests-")).resolve()

    def _remove_root() -> None:
        if ROOT.name.startswith("pr-tests-") and ROOT.is_relative_to(_SYSTEM_TEMP):
            shutil.rmtree(ROOT, ignore_errors=True)

    atexit.register(_remove_root)

for _sub in ("durable", "local", "uploads"):
    (ROOT / _sub).mkdir(exist_ok=True)
os.environ["PR_DATA_DIR"] = str(ROOT / "durable")
os.environ["PR_LOCAL_DATA_DIR"] = str(ROOT / "local")
os.environ["PR_UPLOAD_DIR"] = str(ROOT / "uploads")
os.environ["PR_LOG_DIR"] = str(ROOT / "logs")
os.environ["SESSION_SECRET_KEY"] = "test-only-session-key"
os.environ["BOOTSTRAP_ADMIN_USERNAME"] = "bootstrap"
os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = "bootstrap-pass"

from app import config as _config  # noqa: E402  (must come after the folders are set)
from app import database as _db  # noqa: E402
from app import db_import as _db_import  # noqa: E402
from app import feedback as _feedback  # noqa: E402
from app import tempstore as _tempstore  # noqa: E402


def _switched_off(*_args, **_kwargs) -> None:
    return None


def _no_connection(*_args, **_kwargs):
    raise AssertionError("Tests must never connect to a database server.")


# No copy to or from the share, no migration of old files, no auto-refresh thread.
for _name in ("sync_now", "_start_background_sync", "_hydrate_from_durable", "_migrate_renamed_dbs"):
    setattr(_db, _name, _switched_off)
_db_import.start_auto_refresh = _switched_off
_db_import.connect = _no_connection

FIXED_TODAY = _dt.date(2026, 12, 1)
_latest_quarter = _db_import.latest_quarter
_db_import.latest_quarter = lambda today=None, kind=None: _latest_quarter(today or FIXED_TODAY, kind)

for _path in (_db.DURABLE_DATA_DIR, _db.LOCAL_DATA_DIR, _tempstore.UPLOAD_DIR, _feedback.ATTACHMENT_DIR, _config.LOG_DIR):
    if not Path(_path).resolve().is_relative_to(ROOT):
        print(f"Refusing to run: {_path} is not inside the temporary test folder {ROOT}.", file=sys.stderr)
        os._exit(2)
