"""Asas settings in one place: where the data lives, the server's address,
how often the background jobs run, how much the pages show, and the review
thresholds. Values only: importing this module reads a few environment
variables but creates and changes nothing.

The modules that use a value import it from here and keep the name they have
always used (database.SYNC_INTERVAL_SECONDS, feedback.MAX_FILES, ...), so a
value is changed here and nowhere else.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent

# ---- Folders ----------------------------------------------------------------
# Every database has two copies (database.py): the durable one next to the app
# (the network share) and the working one on this machine's own disk.
# PR_DATA_DIR / PR_LOCAL_DATA_DIR / PR_UPLOAD_DIR put them somewhere else (the
# tests use temporary folders); unset, these folders are used.
DURABLE_DATA_DIR = Path(os.environ.get("PR_DATA_DIR") or APP_DIR / "data")
LOCAL_DATA_DIR = Path(os.environ.get("PR_LOCAL_DATA_DIR")
                      or Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "ProactiveReporting" / "data")
# Admin uploads between their preview and confirm steps (tempstore.py), and
# the feedback attachments under feedback/ (feedback.py).
UPLOAD_DIR = Path(os.environ.get("PR_UPLOAD_DIR") or APP_DIR / "uploads")

# ---- The server (run.py) --------------------------------------------------------
HOST = "0.0.0.0"  # every network interface: other machines open http://<this machine>:8000
PORT = 8000

# ---- Background jobs --------------------------------------------------------
SYNC_INTERVAL_SECONDS = 60      # the changed databases are copied to the share this often
AUTO_REFRESH_TICK_SECONDS = 30  # database import: how often auto-refresh reads its settings
DB_TIMEOUT_SECONDS = 15         # database import: connection timeout

# ---- The server's log (main.setup_logging) ------------------------------------
# The app's own messages (the copy to the share, the background jobs, start and
# stop) go to the console and to LOG_DIR/asas.log: a new file every
# LOG_FILE_BYTES, the last LOG_FILES_KEPT kept. PR_LOG_DIR moves it (the tests
# use a temporary folder); the folder is not in git (.gitignore).
LOG_DIR = Path(os.environ.get("PR_LOG_DIR") or APP_DIR / "logs")
LOG_FILE_BYTES = 1024 * 1024
LOG_FILES_KEPT = 5

# ---- How much the Admin pages show (each .xlsx download has every match) --------
LOG_DAYS_SHOWN = 30         # one month: the Action logs table without a From time; every entry is kept
LOGS_SHOWN = 2000           # the Action logs table's rows at most
IMPORT_HISTORY_SHOWN = 500  # the Database import history table's rows at most

# ---- The Feedback page ----------------------------------------------------------
FEEDBACK_TEXT_MAX = 2000                   # characters per answer
FEEDBACK_MAX_FILES = 5                     # attachments per submission
FEEDBACK_MAX_FILE_BYTES = 8 * 1024 * 1024  # 8 MB per file
FEEDBACK_MAX_PER_HOUR = 5                  # submissions per user

# ---- Review thresholds (listed on Admin -> Data -> a survey -> Rules) -------------
# FDI Asset equation comparison: a figure whose growth rate since the previous
# selected quarter is -30% or less, or +30% or more, is flagged (app.growth_flag).
GROWTH_FLAG_PCT = 30
AVG_COMPENSATION_MIN = 1000  # QES: monthly, per employee; anything lower is flagged

# ---- Access -------------------------------------------------------------------
# False: only an admin opens every Frame ID; everyone else opens only the
# Frame IDs assigned to them in the current quarter (auth.visible_records).
# True would let every signed-in user open every Frame ID, as an admin does
# (a CONTROLLER stays limited to their team either way).
ALL_USERS_SEE_ALL_RECORDS = False
