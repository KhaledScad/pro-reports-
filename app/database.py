"""
SQLite storage layer.

Each survey type (QES, FDI) gets its own physical .db file so the
data for each project is completely separate, as requested. A shared
main.db holds user accounts and the action log.

The app itself lives on a network share so its code follows a user across
VDI sessions / workstations, but SQLite does not reliably support writes
over SMB (file locking over a network share can intermittently fail —
this surfaced in practice as "attempt to write a readonly database").
To stay both reliable and durable across VDI resets, every database has
two copies:

  - a LOCAL working copy, on this machine's own disk, that every read and
    write actually goes through — fast, and free of network-share locking
    issues.
  - a DURABLE copy next to the app itself (wherever it's installed — the
    network share, in the VDI case) that the local copy is hydrated from
    on startup and synced back to periodically and on shutdown.

A non-persistent VDI session wipes the local copy on reset, but the next
startup re-hydrates it from the durable copy, so at most the last sync
interval's worth of activity is ever at risk.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timedelta, timezone

from .domain import surveys

APP_DIR = Path(__file__).resolve().parent.parent
# PR_DATA_DIR / PR_LOCAL_DATA_DIR put the two copies somewhere else (the tests
# use temporary folders); unset, the usual folders below are used.
DURABLE_DATA_DIR = Path(os.environ.get("PR_DATA_DIR") or APP_DIR / "data")
DURABLE_DATA_DIR.mkdir(exist_ok=True)

LOCAL_DATA_DIR = Path(os.environ.get("PR_LOCAL_DATA_DIR")
                      or Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "ProactiveReporting" / "data")
LOCAL_DATA_DIR.mkdir(parents=True, exist_ok=True)

# The surveys with pages of their own (QES, FDI), from the survey registry:
# the enabled ones only, so a survey not switched on yet (LFS) gets no
# database file, upload or import slot or page.
SURVEY_TYPES = surveys.codes(role=surveys.SURVEY)

# Minimal annual reference data (Frame ID + {YYYY}_ISIC4 columns only) used
# purely to cross-check ISIC classification stability on the QES/FDI
# comparison pages against the establishment's AES / FIS annual filings.
# These are deliberately NOT full survey types: no calculation engine, no
# /survey or /compare pages of their own, no dashboard "access" cards.
ANNUAL_ISIC_SOURCES = surveys.codes(role=surveys.REFERENCE)

# history.db: what each database import changed (Admin -> Database import
# history) — apart from main.db, which changes every minute and is copied
# whole to the share each time, so the history's size never slows that.
HISTORY_DB = "history"

# feedback.db: what users send from the Feedback page (Admin -> Feedback);
# the attachments themselves are files under uploads/feedback/ (feedback.py).
FEEDBACK_DB = "feedback"

ALL_DB_NAMES = ["main"] + SURVEY_TYPES + ANNUAL_ISIC_SOURCES + [HISTORY_DB, FEEDBACK_DB]

# Surveys renamed after their data was first stored: new name -> the old
# name their database files still have. FDI was called FISQ until October 2026.
RENAMED_DBS = surveys.renamed()

SYNC_INTERVAL_SECONDS = 60


def _local_path(name: str) -> Path:
    return LOCAL_DATA_DIR / f"{name.lower()}.db"


def _durable_path(name: str) -> Path:
    return DURABLE_DATA_DIR / f"{name.lower()}.db"


def _db_path(name: str) -> Path:
    return _local_path(name)


def _sqlite_copy(src_path: Path, dst_path: Path) -> None:
    """Transaction-safe copy via SQLite's own backup API — safe even while
    the source is open elsewhere. Used for both hydrate and sync."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(src_path))
    dst = sqlite3.connect(str(dst_path))
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()


def _file_stamp(path: Path) -> tuple:
    """Changes whenever the database file does: its mtime, size and SQLite's
    own file change counter (header bytes 24-27, bumped on every commit)."""
    st = path.stat()
    with open(path, "rb") as f:
        counter = f.read(28)[24:28]
    return st.st_mtime_ns, st.st_size, counter


def _migrate_renamed_dbs() -> None:
    """On the first startup after a rename, copy the survey's data to its new
    file name. Like hydrating, this machine's working copy wins; otherwise
    the durable copy is used. The old files are left in place, untouched."""
    for new, old in RENAMED_DBS.items():
        local_new = _local_path(new)
        if local_new.exists():
            continue
        if _local_path(old).exists():
            _sqlite_copy(_local_path(old), local_new)
        elif not _durable_path(new).exists() and _durable_path(old).exists():
            _sqlite_copy(_durable_path(old), local_new)


def _hydrate_from_durable() -> None:
    """On startup, pull down any database that exists durably but not yet
    locally — a fresh/reset VDI session, or the first run on this machine."""
    for name in ALL_DB_NAMES:
        local, durable = _local_path(name), _durable_path(name)
        if not local.exists() and durable.exists():
            _sqlite_copy(durable, local)


_synced_stamps: dict[str, tuple] = {}
_sync_errors: dict[str, str] = {}  # the last copy error of each database, so it is printed once


def sync_now() -> None:
    """Push the local working copies out to the durable location — only the
    ones that changed since the last push: a full copy of qes.db alone takes
    most of a second over the network share. Called periodically, after
    important writes, and on app shutdown.

    A database whose durable copy can't be written at the moment (the share
    refuses it: "attempt to write a readonly database", a lock) is skipped
    and copied on a later sync; the others are still copied. It never
    raises: the change is already in the local copy, so the request that
    made it has succeeded — before, such a failure made it report an error
    (e.g. "The notice could not be saved") although the change was saved."""
    for name in ALL_DB_NAMES:
        local, durable = _local_path(name), _durable_path(name)
        try:
            if not local.exists():
                continue
            stamp = _file_stamp(local)
            if _synced_stamps.get(name) == stamp:
                continue
            _sqlite_copy(local, durable)
            _synced_stamps[name] = stamp
            if _sync_errors.pop(name, None):
                print(f"[sync] {name}.db copied to {DURABLE_DATA_DIR} again.", flush=True)
        except (sqlite3.Error, OSError) as exc:
            if _sync_errors.get(name) != str(exc):
                print(f"[sync] {name}.db could not be copied to {DURABLE_DATA_DIR} yet ({exc}); "
                      f"it is kept on this machine and copied on a later sync.", flush=True)
            _sync_errors[name] = str(exc)


def _start_background_sync() -> None:
    def loop():
        while True:
            threading.Event().wait(SYNC_INTERVAL_SECONDS)
            try:
                sync_now()
            except Exception:
                pass  # best-effort; the next tick (or shutdown) will retry

    threading.Thread(target=loop, daemon=True, name="db-durable-sync").start()


def get_or_create_session_secret() -> str:
    """The Starlette session-cookie signing key. Uses SESSION_SECRET_KEY if
    set; otherwise a random key is generated once and persisted to the
    durable data directory (gitignored, never committed) so sessions
    survive app restarts without a hardcoded secret in source."""
    env_secret = os.environ.get("SESSION_SECRET_KEY")
    if env_secret:
        return env_secret
    secret_path = DURABLE_DATA_DIR / "session_secret.txt"
    if secret_path.exists():
        return secret_path.read_text(encoding="utf-8").strip()
    secret = secrets.token_urlsafe(32)
    secret_path.write_text(secret, encoding="utf-8")
    return secret


@contextmanager
def get_conn(name: str):
    conn = sqlite3.connect(_db_path(name))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def create_records_table(name: str) -> None:
    """The records table of a survey's database file (see init_db), with
    its index on the unit key, if it is not there yet."""
    with get_conn(name) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                frame_id TEXT NOT NULL,
                source_file TEXT,
                uploaded_at TEXT,
                data TEXT NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_frame_id ON records(frame_id)")


def init_db() -> None:
    _migrate_renamed_dbs()
    _hydrate_from_durable()
    # main.db: users + logs
    with get_conn("main") as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password TEXT NOT NULL,
                authorization TEXT NOT NULL,
                name TEXT,
                job TEXT,
                location TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                time TEXT NOT NULL,
                username TEXT,
                role TEXT,
                action TEXT,
                details TEXT
            )
        """)
        # Migration: add ip_address to any logs table created before this
        # column existed (SQLite has no "ADD COLUMN IF NOT EXISTS").
        existing_cols = {row["name"] for row in conn.execute("PRAGMA table_info(logs)").fetchall()}
        if "ip_address" not in existing_cols:
            conn.execute("ALTER TABLE logs ADD COLUMN ip_address TEXT")
        # Migration: a suspended account cannot sign in until it is reactivated.
        user_cols = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "suspended" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN suspended INTEGER NOT NULL DEFAULT 0")
        # Admin settings (the database connection and its queries — see db_import.py).
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        # Admin -> Disclaimers (disclaimers.py): roles is a comma-separated list
        # (ADMIN,SUPERVISOR,...), placement all / home / surveys / qes / fdi.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS disclaimers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message TEXT NOT NULL,
                roles TEXT NOT NULL,
                placement TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT,
                updated_by TEXT
            )
        """)
        # The admin's auditor list per survey (Admin -> Auditor assignments):
        # while a survey has one, it decides which Frame IDs a USER opens.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS assignments (
                survey TEXT NOT NULL,
                frame_id TEXT NOT NULL,
                username TEXT NOT NULL,
                name TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_assignments_survey ON assignments(survey)")
        # The admin's old -> new Frame ID list per survey (Admin -> Frame ID map):
        # records filed under an old Frame ID show under the new one (_apply_frame_map).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS frame_map (
                survey TEXT NOT NULL,
                old_id TEXT NOT NULL,
                new_id TEXT NOT NULL,
                name TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_frame_map_survey ON frame_map(survey)")
        # Admin -> Data visibility (visibility.py): who must not see which project data.
        # scope_target and target_ids are JSON lists (a records rule: {"by", "values"}).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS visibility_rules (
                rule_id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL,
                scope_type TEXT NOT NULL,
                scope_target TEXT NOT NULL DEFAULT '[]',
                target_type TEXT NOT NULL,
                target_ids TEXT NOT NULL DEFAULT '[]',
                hide_method TEXT NOT NULL,
                include_admins INTEGER NOT NULL DEFAULT 0,
                is_active INTEGER NOT NULL DEFAULT 1,
                start_date TEXT,
                end_date TEXT,
                reason TEXT,
                created_by TEXT,
                created_at TEXT,
                updated_at TEXT,
                updated_by TEXT
            )
        """)
        # Every change to a rule, with the rule before and after (JSON).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS visibility_rules_audit (
                audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_id INTEGER,
                action TEXT NOT NULL,
                admin_username TEXT,
                admin_name TEXT,
                time TEXT NOT NULL,
                old_value TEXT,
                new_value TEXT
            )
        """)
        # Each CONTROLLER's employees (see auth.team_tokens). Kept apart from
        # users so an Account-sheet upload, which replaces users, keeps them.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS controller_members (
                controller TEXT NOT NULL COLLATE NOCASE,
                member TEXT NOT NULL COLLATE NOCASE,
                PRIMARY KEY (controller, member)
            )
        """)
        # Bootstrap admin so the app is reachable before any Account sheet
        # has been uploaded. No credential is hardcoded in source: set
        # BOOTSTRAP_ADMIN_USERNAME / BOOTSTRAP_ADMIN_PASSWORD to choose your
        # own, or leave unset and a random password is generated once and
        # written to data/bootstrap_admin_credentials.txt (gitignored, never
        # committed) plus printed to the console on first startup.
        row = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
        if row["c"] == 0:
            username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "admin")
            password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD") or secrets.token_urlsafe(12)
            conn.execute(
                "INSERT INTO users (username, password, authorization, name, job, location) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (username, password, "ADMIN", "Setup Admin", "Administrator", "Abu Dhabi"),
            )
            if "BOOTSTRAP_ADMIN_PASSWORD" not in os.environ:
                notice = (
                    f"First run: created bootstrap admin account.\n"
                    f"  username: {username}\n  password: {password}\n"
                    f"Log in once and upload a real Account sheet, or set BOOTSTRAP_ADMIN_USERNAME / "
                    f"BOOTSTRAP_ADMIN_PASSWORD to choose your own next time.\n"
                )
                print(notice)
                try:
                    (DURABLE_DATA_DIR / "bootstrap_admin_credentials.txt").write_text(notice, encoding="utf-8")
                except OSError:
                    pass

    # One records table per survey type (and per annual-ISIC source), each
    # in its own database file. Its frame_id column holds the unit key, which
    # the survey registry's ID field names (surveys.id_field): the Frame ID of
    # an economic survey's establishment, the Sample ID of a social survey's
    # unit. The column keeps its name, so the stored data stays as it is.
    for survey_type in SURVEY_TYPES + ANNUAL_ISIC_SOURCES:
        create_records_table(survey_type)

    # One row per Frame ID per database import that changed it (db_import.history_entries).
    with get_conn(HISTORY_DB) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS import_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                time TEXT NOT NULL,
                survey TEXT NOT NULL,
                frame_id TEXT NOT NULL,
                change_type TEXT NOT NULL,
                quarter TEXT,
                fields TEXT,
                username TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_history_frame_id ON import_history(frame_id)")

    # One row per Feedback-page submission, one feedback_files row per attachment.
    with get_conn(FEEDBACK_DB) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ref TEXT,
                created_at TEXT NOT NULL,
                user_id TEXT,
                user_name TEXT,
                role TEXT,
                area TEXT,
                improve_text TEXT,
                ux_text TEXT,
                suggestion_text TEXT
            )
        """)
        feedback_cols = {row["name"] for row in conn.execute("PRAGMA table_info(feedback)").fetchall()}
        for col in ("ref", "user_id", "suggestion_text"):  # Migration: a table made before these columns existed
            if col not in feedback_cols:
                conn.execute(f"ALTER TABLE feedback ADD COLUMN {col} TEXT")
        # Reference numbers for rows saved without one, oldest first (ids
        # follow the order rows were saved in, so that is creation order).
        for row in conn.execute("SELECT id FROM feedback WHERE ref IS NULL OR ref = '' ORDER BY created_at, id").fetchall():
            conn.execute("UPDATE feedback SET ref = ? WHERE id = ?", (feedback_ref(row["id"]), row["id"]))
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_feedback_ref ON feedback(ref)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_user ON feedback(user_id, created_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS feedback_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                feedback_id INTEGER NOT NULL REFERENCES feedback(id),
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL UNIQUE,
                content_type TEXT NOT NULL,
                size INTEGER NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_files ON feedback_files(feedback_id)")

    sync_now()  # make sure a freshly created/bootstrapped DB is durable right away
    _start_background_sync()


# ---------------------------------------------------------------- users ---

def list_users() -> list[dict]:
    with get_conn("main") as conn:
        rows = conn.execute("SELECT * FROM users").fetchall()
        return [dict(r) for r in rows]


def get_user(username: str) -> dict | None:
    with get_conn("main") as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
        return dict(row) if row else None


def replace_users(users: list[dict]) -> None:
    """Replace every account with `users` (an Account-sheet upload). A user's
    `suspended` is None when the sheet has no Status column; they then keep
    the suspension (or not) their account already had."""
    with get_conn("main") as conn:
        was_suspended = {r["username"].lower() for r in conn.execute("SELECT username FROM users WHERE suspended").fetchall()}
        rows = [{**u, "suspended": int(u["username"].lower() in was_suspended if u.get("suspended") is None else bool(u["suspended"]))}
                for u in users]
        if not any(r["authorization"] == "ADMIN" and not r["suspended"] for r in rows):
            raise ValueError("Include at least one active (not suspended) ADMIN account in the Account sheet.")
        conn.execute("DELETE FROM users")
        conn.executemany(
            "INSERT INTO users (username, password, authorization, name, job, location, suspended) "
            "VALUES (:username, :password, :authorization, :name, :job, :location, :suspended)",
            rows,
        )
    sync_now()


def _check_other_active_admin(conn, account: dict) -> None:
    """Raise ValueError when `account` is the only active ADMIN — suspending,
    removing or demoting it would leave nobody able to open the Admin page."""
    if str(account["authorization"]).upper() != "ADMIN":
        return
    others = conn.execute(
        "SELECT COUNT(*) AS c FROM users WHERE authorization = 'ADMIN' AND NOT suspended "
        "AND username != ? COLLATE NOCASE",
        (account["username"],),
    ).fetchone()
    if others["c"] == 0:
        raise ValueError("Keep at least one active ADMIN account.")


def set_user_suspended(username: str, suspended: bool) -> dict:
    """Suspend (or reactivate) an account; returns it as it was before. A
    suspended user cannot sign in, and is signed out on their next click."""
    with get_conn("main") as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
        if not row:
            raise ValueError("User not found.")
        account = dict(row)
        if suspended:
            _check_other_active_admin(conn, account)
        conn.execute("UPDATE users SET suspended = ? WHERE username = ?", (int(suspended), account["username"]))
    sync_now()
    return account


def delete_user(username: str) -> dict:
    """Remove an account, and take it out of every controller team (its own
    team, if a CONTROLLER, and any it was placed in); returns it as it was."""
    with get_conn("main") as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
        if not row:
            raise ValueError("User not found.")
        account = dict(row)
        if not account["suspended"]:
            _check_other_active_admin(conn, account)
        conn.execute("DELETE FROM users WHERE username = ?", (account["username"],))
        conn.execute("DELETE FROM controller_members WHERE controller = ? OR member = ?",
                     (account["username"], account["username"]))
    sync_now()
    return account


def save_user(user: dict, original_username: str = "") -> str:
    """Insert one account, or update the account identified by original_username.

    An empty password on update keeps the current password. Returns
    USER_CREATED or USER_UPDATED. Raises ValueError when the write would
    remove the last admin or collide with another username.
    """
    username = user["username"].strip()
    password = (user.get("password") or "").strip()
    original = (original_username or "").strip()
    with get_conn("main") as conn:
        current = None
        if original:
            row = conn.execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (original,)
            ).fetchone()
            if not row:
                raise ValueError("User not found.")
            current = dict(row)
        clash = conn.execute(
            "SELECT username FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
        if clash and (not current or clash["username"].lower() != current["username"].lower()):
            raise ValueError("That username is already in use.")
        if current and not current["suspended"] and user["authorization"] != "ADMIN":
            _check_other_active_admin(conn, current)
        fields = (
            username, user["authorization"], user["name"], user["job"], user["location"],
        )
        if current:
            if password:
                conn.execute(
                    "UPDATE users SET username = ?, password = ?, authorization = ?, name = ?, job = ?, location = ? "
                    "WHERE username = ? COLLATE NOCASE",
                    (username, password, *fields[1:], current["username"]),
                )
            else:
                conn.execute(
                    "UPDATE users SET username = ?, authorization = ?, name = ?, job = ?, location = ? "
                    "WHERE username = ? COLLATE NOCASE",
                    (*fields, current["username"]),
                )
            if username.lower() != current["username"].lower():  # renamed: carry their team memberships over
                conn.execute("UPDATE OR REPLACE controller_members SET controller = ? WHERE controller = ?", (username, current["username"]))
                conn.execute("UPDATE OR REPLACE controller_members SET member = ? WHERE member = ?", (username, current["username"]))
            action = "USER_UPDATED"
        else:
            if not password:
                raise ValueError("Password is required for a new user.")
            conn.execute(
                "INSERT INTO users (username, password, authorization, name, job, location) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (username, password, *fields[1:]),
            )
            action = "USER_CREATED"
    sync_now()
    return action


def all_teams() -> dict[str, list[str]]:
    """{controller username (lower-case): [employee usernames]} for every CONTROLLER."""
    teams: dict[str, list[str]] = {}
    with get_conn("main") as conn:
        for r in conn.execute("SELECT controller, member FROM controller_members ORDER BY member").fetchall():
            teams.setdefault(r["controller"].lower(), []).append(r["member"])
    return teams


def get_team(controller: str) -> list[str]:
    return all_teams().get(controller.lower(), [])


def set_team(controller: str, members: list[str]) -> list[str]:
    """Replace `controller`'s employees; returns them as saved (deduplicated,
    without the controller itself)."""
    seen: dict[str, str] = {}
    for m in members:
        m = m.strip()
        if m and m.lower() != controller.lower():
            seen.setdefault(m.lower(), m)
    with get_conn("main") as conn:
        conn.execute("DELETE FROM controller_members WHERE controller = ?", (controller,))
        conn.executemany("INSERT INTO controller_members (controller, member) VALUES (?, ?)",
                         [(controller, m) for m in seen.values()])
    sync_now()
    return sorted(seen.values(), key=str.lower)


# ------------------------------------------------------ auditor assignments ---
# The admin's list of which auditor has which Frame IDs in the current
# project, one per survey. While a survey has one, it — not the data's
# assignment columns — decides which Frame IDs a USER opens (auth.visible_records).

_assignments_cache: dict[str, list[dict]] = {}


def assignments(survey_type: str) -> list[dict] | None:
    """`survey_type`'s auditor list as {frame_id, username, name} rows, or
    None when it has none. Cached until the next upload or removal."""
    if survey_type not in _assignments_cache:
        with get_conn("main") as conn:
            rows = conn.execute("SELECT frame_id, username, name FROM assignments WHERE survey = ?", (survey_type,)).fetchall()
        _assignments_cache[survey_type] = [dict(r) for r in rows]
    rows = _assignments_cache[survey_type]
    return rows if rows else None


def replace_assignments(survey_type: str, entries: list[dict], source: dict) -> int:
    """Replace `survey_type`'s auditor list with `entries` ({username, name,
    frame_ids}); `source` (file, sheet, by) is kept for the Admin page.
    Returns the number of Frame ID assignments saved."""
    rows = {(fid, e["username"].strip(), (e.get("name") or "").strip())
            for e in entries for fid in e["frame_ids"] if fid.strip()}
    with get_conn("main") as conn:
        conn.execute("DELETE FROM assignments WHERE survey = ?", (survey_type,))
        conn.executemany("INSERT INTO assignments (survey, frame_id, username, name) VALUES (?, ?, ?, ?)",
                         [(survey_type, *r) for r in sorted(rows)])
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (
            f"assignments_{survey_type}",
            json.dumps({**source, "time": datetime.utcnow().isoformat(timespec="seconds") + "Z"})))
    _assignments_cache.pop(survey_type, None)
    sync_now()
    return len(rows)


def clear_assignments(survey_type: str) -> None:
    """Remove `survey_type`'s auditor list: the data's assignment columns decide again."""
    with get_conn("main") as conn:
        conn.execute("DELETE FROM assignments WHERE survey = ?", (survey_type,))
        conn.execute("DELETE FROM settings WHERE key = ?", (f"assignments_{survey_type}",))
    _assignments_cache.pop(survey_type, None)
    sync_now()


# --------------------------------------------------------- Frame ID map ---
# The admin's old -> new Frame ID list, one per survey. A file or database
# view that still files establishments under their old Frame IDs (as QES 28-10
# does) then shows them under the new ones everywhere — Home,
# search, the auditor list, licence grouping — and the old ones stay
# searchable (_apply_frame_map).

_frame_map_cache: dict[str, list[dict]] = {}


def frame_map_rows(survey_type: str) -> list[dict]:
    """`survey_type`'s Frame ID map as {old_id, new_id, name} rows (empty
    without one). Cached until the next upload or removal."""
    if survey_type not in _frame_map_cache:
        with get_conn("main") as conn:
            rows = conn.execute("SELECT old_id, new_id, name FROM frame_map WHERE survey = ?", (survey_type,)).fetchall()
        _frame_map_cache[survey_type] = [dict(r) for r in rows]
    return _frame_map_cache[survey_type]


def frame_map(survey_type: str) -> dict[str, str]:
    """Old Frame ID (lower-case) -> new Frame ID, from `survey_type`'s map."""
    return {r["old_id"].strip().lower(): r["new_id"].strip() for r in frame_map_rows(survey_type)}


def new_frame_id(survey_type: str, frame_id: str) -> str:
    """The new Frame ID for an old one typed in a search — from the admin's
    map, else from the data's own rows (row_new_frame_id) — else `frame_id`."""
    key = frame_id.strip().lower()
    return frame_map(survey_type).get(key) or _row_frame_ids.get(survey_type, {}).get(key) or frame_id


# Old -> new Frame IDs the data's own rows give (row_new_frame_id), per survey,
# from the last time its records were read (_apply_frame_map).
_row_frame_ids: dict[str, dict[str, str]] = {}


def row_new_frame_id(frame_id: str, data: dict) -> str:
    """The new Frame ID a record's own row gives beside its Frame ID, if any:
    a second Frame ID column naming another one. QES 28-10 holds the old
    Frame ID in FRAME_ID and the new one in Q2_2026_FRAME_ID; FDI's
    Right_FRAMEID only repeats FRAMEID, so it gives none."""
    from .calc_common import clean, normalize_header

    for k, v in data.items():
        nk = normalize_header(k)
        if nk.endswith("frameid") and nk != "frameid" and (v := clean(v)) and v != frame_id.strip():
            return v[:-2] if v.endswith(".0") and v[:-2].isdigit() else v
    return ""


def replace_frame_map(survey_type: str, pairs: list[dict], source: dict) -> int:
    """Replace `survey_type`'s Frame ID map with `pairs` ({old, new, name});
    `source` (file, sheet, by, conflicts) is kept for the Admin page. Returns
    the number of pairs saved."""
    with get_conn("main") as conn:
        conn.execute("DELETE FROM frame_map WHERE survey = ?", (survey_type,))
        conn.executemany("INSERT INTO frame_map (survey, old_id, new_id, name) VALUES (?, ?, ?, ?)",
                         [(survey_type, p["old"], p["new"], p.get("name") or "") for p in pairs])
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (
            f"frame_map_{survey_type}",
            json.dumps({**source, "time": datetime.utcnow().isoformat(timespec="seconds") + "Z"})))
    _frame_map_cache.pop(survey_type, None)
    _records_cache.pop(survey_type, None)  # the records show under the new Frame IDs from now on
    sync_now()
    return len(pairs)


def clear_frame_map(survey_type: str) -> None:
    """Remove `survey_type`'s Frame ID map: records show under the Frame IDs they are filed under."""
    with get_conn("main") as conn:
        conn.execute("DELETE FROM frame_map WHERE survey = ?", (survey_type,))
        conn.execute("DELETE FROM settings WHERE key = ?", (f"frame_map_{survey_type}",))
    _frame_map_cache.pop(survey_type, None)
    _records_cache.pop(survey_type, None)
    sync_now()


def stored_frame_ids(survey_type: str, database: bool | None = None) -> set[str]:
    """The Frame IDs `survey_type`'s records are filed under, before the
    Frame ID map — of one part with `database` (see _part)."""
    where, params = _part(database)
    with get_conn(survey_type) as conn:
        rows = conn.execute(f"SELECT DISTINCT frame_id FROM records WHERE {where}", params).fetchall()
    return {r["frame_id"].strip() for r in rows}


# ----------------------------------------------------------------- logs ---

# Log times are stored in UTC (the 7-day cutoff below compares them as text)
# and shown in UAE time, which is UTC+4 all year — the UAE has no daylight saving.
UAE_TZ = timezone(timedelta(hours=4))


def uae_time(utc_iso: str) -> str:
    """A stored log time ('2026-10-21T11:31:01Z') in UAE time ('2026-10-21 15:31:01')."""
    try:
        t = datetime.fromisoformat(str(utc_iso).replace("Z", "+00:00"))
    except ValueError:
        return utc_iso or ""
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(UAE_TZ).strftime("%Y-%m-%d %H:%M:%S")


def uae_clock(utc_iso: str) -> str:
    """A stored time in UAE time, clock first ('12:56:45 27 Oct 2026') — the
    Database import history's format."""
    try:
        t = datetime.fromisoformat(str(utc_iso).replace("Z", "+00:00"))
    except ValueError:
        return utc_iso or ""
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(UAE_TZ).strftime("%H:%M:%S %d %b %Y")


def add_log(username: str, role: str, action: str, details: str = "", ip_address: str = "") -> None:
    with get_conn("main") as conn:
        conn.execute(
            "INSERT INTO logs (time, username, role, action, details, ip_address) VALUES (?, ?, ?, ?, ?, ?)",
            (datetime.utcnow().isoformat(timespec="seconds") + "Z", username, role, action, details, ip_address),
        )


def add_repeated_log(username: str, role: str, action: str, details: str, same: tuple[str, ...] = ()) -> None:
    """add_log for a check that repeats — an automatic database import that
    found no changes. When the newest entry of `action` (or of `same`) is
    that same check, it is replaced by one at the current time that counts
    the checks since the first ("… — checked 12 times since 09:00:00 16 Nov
    2026"), so the log keeps one line per run of unchanged imports."""
    actions = (action, *same)
    with get_conn("main") as conn:
        last = conn.execute(f"SELECT * FROM logs WHERE action IN ({', '.join('?' for _ in actions)}) "
                            "ORDER BY id DESC LIMIT 1", actions).fetchone()
        count, since = 1, ""
        if last and last["action"] == action and last["username"] == username and (last["details"] or "").startswith(details):
            m = re.search(r" — checked (\d+) times since (.+)$", last["details"])
            count, since = (int(m.group(1)) + 1, m.group(2)) if m else (2, uae_clock(last["time"]))
            conn.execute("DELETE FROM logs WHERE id = ?", (last["id"],))
        conn.execute(
            "INSERT INTO logs (time, username, role, action, details, ip_address) VALUES (?, ?, ?, ?, ?, ?)",
            (datetime.utcnow().isoformat(timespec="seconds") + "Z", username, role, action,
             details + (f" — checked {count} times since {since}" if count > 1 else ""), ""),
        )


# The database imports in the log (db_import.import_dataset): the Admin page's
# System logs, by result. An import that changed no value is "unchanged" too.
_IMPORTED = "action LIKE '%\\_DB\\_IMPORTED' ESCAPE '\\'"
_IMPORT_FAILED = "action LIKE '%\\_DB\\_IMPORT\\_FAILED' ESCAPE '\\'"
_NO_CHANGES = "(details LIKE '%: no changes since the last import%' OR details LIKE '%(0 updated, 0 new, 0 removed)%')"
IMPORT_LOG = f"({_IMPORTED} OR {_IMPORT_FAILED})"
IMPORT_RESULTS = {"changes": f"({_IMPORTED} AND NOT {_NO_CHANGES})",
                  "unchanged": f"({_IMPORTED} AND {_NO_CHANGES})",
                  "failed": _IMPORT_FAILED}


def search_logs(role: str = "", user: str = "", also: tuple | list = (), start: str = "", end: str = "",
                limit: int | None = None, system: bool | None = None, survey: str = "",
                result: str = "", keep=None) -> tuple[list[dict], int]:
    """(entries, how many match) of the activity log, newest first — for the
    Admin page's Action logs: of one role (authorization), of usernames that
    contain `user` or are listed in `also`, and from `start` up to, not
    including, `end`; at most `limit` entries. `system` True keeps only the
    database imports (each with its `result`, an IMPORT_RESULTS key), of one
    `survey` and one `result` if given; False leaves them out. `keep`, if
    given, is a test every entry must pass as well, made in Python (the
    department and survey an entry is about, worked out as it is read:
    app.filtered_logs); the count is then of the entries it keeps. Times are
    stored as UTC ISO strings, so they compare as text."""
    where, params = [], []
    if system is not None:
        where.append(IMPORT_LOG if system else f"NOT {IMPORT_LOG}")
    if survey:
        where.append("action LIKE ? ESCAPE '\\'")
        params.append(survey.replace("_", "\\_") + "\\_DB\\_IMPORT%")
    if result in IMPORT_RESULTS:
        where.append(IMPORT_RESULTS[result])
    if role:
        where.append("role = ?")
        params.append(role)
    if user:
        pattern = "%" + user.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(username LIKE ? ESCAPE '\\' OR lower(username) IN (SELECT lower(value) FROM json_each(?)))")
        params += [pattern, json.dumps(list(also))]
    if start:
        where.append("time >= ?")
        params.append(start)
    if end:
        where.append("time < ?")
        params.append(end)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    columns = ("*, CASE WHEN {failed} THEN 'failed' WHEN {unchanged} THEN 'unchanged' ELSE 'changes' END AS result"
               .format(**IMPORT_RESULTS) if system else "*")
    with get_conn("main") as conn:
        if keep is not None:
            kept = [r for r in map(dict, conn.execute(f"SELECT {columns} FROM logs{clause} ORDER BY id DESC", params))
                    if keep(r)]
            return kept[:limit] if limit else kept, len(kept)
        total = conn.execute(f"SELECT COUNT(*) AS c FROM logs{clause}", params).fetchone()["c"]
        rows = conn.execute(f"SELECT {columns} FROM logs{clause} ORDER BY id DESC" + (" LIMIT ?" if limit else ""),
                            params + ([limit] if limit else [])).fetchall()
    return [dict(r) for r in rows], total


def log_roles() -> list[str]:
    """The roles (authorizations) of the activity log's user entries (not the
    database imports), for its filter."""
    with get_conn("main") as conn:
        rows = conn.execute(f"SELECT DISTINCT role FROM logs WHERE COALESCE(role, '') != '' AND NOT {IMPORT_LOG} "
                            "ORDER BY role").fetchall()
    return [r["role"] for r in rows]


def all_logs() -> list[dict]:
    """Every log entry ever recorded, oldest first — for the admin export."""
    with get_conn("main") as conn:
        rows = conn.execute("SELECT * FROM logs ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]


# ------------------------------------------------------- import history ---

def add_import_history(survey: str, entries: list[dict], username: str) -> None:
    """Record what one database import of `survey` changed: one row per Frame
    ID in `entries` (db_import.history_entries), all at the same time."""
    if not entries:
        return
    now = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    with get_conn(HISTORY_DB) as conn:
        conn.executemany(
            "INSERT INTO import_history (time, survey, frame_id, change_type, quarter, fields, username) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(now, survey, e["frame_id"], e["change"], e.get("quarter") or "",
              json.dumps(e["fields"], default=str), username) for e in entries],
        )


def import_history(survey: str = "", frame_id: str = "", limit: int | None = None,
                   only: set[str] | None = None) -> tuple[list[dict], int]:
    """(entries, how many match) of the database import history, newest
    first — of one survey, of Frame IDs containing `frame_id`, and of the
    Frame IDs in `only`, if given; at most `limit` entries. Each entry's
    fields are [[column, old, new], ...]."""
    where, params = [], []
    if survey:
        where.append("survey = ?")
        params.append(survey)
    if frame_id.strip():
        where.append("frame_id LIKE ?")
        params.append(f"%{frame_id.strip()}%")
    if only is not None:
        where.append("frame_id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(sorted(only)))
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    with get_conn(HISTORY_DB) as conn:
        total = conn.execute(f"SELECT COUNT(*) AS c FROM import_history{clause}", params).fetchone()["c"]
        rows = conn.execute(f"SELECT * FROM import_history{clause} ORDER BY id DESC"
                            + (" LIMIT ?" if limit else ""), params + ([limit] if limit else [])).fetchall()
    return [{**dict(r), "fields": json.loads(r["fields"] or "[]")} for r in rows], total


# ------------------------------------------------------------- settings ---

def get_settings() -> dict[str, str]:
    with get_conn("main") as conn:
        return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings").fetchall()}


def save_settings(values: dict[str, str]) -> None:
    with get_conn("main") as conn:
        conn.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", list(values.items()))
    sync_now()


# ---------------------------------------------------------- disclaimers ---

def list_disclaimers() -> list[dict]:
    """Every disclaimer, oldest first (the order they show in), with roles as a list."""
    with get_conn("main") as conn:
        rows = conn.execute("SELECT * FROM disclaimers ORDER BY id").fetchall()
    return [{**dict(r), "roles": [x for x in (r["roles"] or "").split(",") if x], "active": bool(r["active"])} for r in rows]


def save_disclaimer(entry: dict, username: str, disclaimer_id: int | None = None) -> int | None:
    """Add a disclaimer (no id), or change one; its id — None when there is no such disclaimer."""
    now = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    values = (entry["message"], ",".join(entry["roles"]), entry["placement"], 1 if entry["active"] else 0, now, username)
    with get_conn("main") as conn:
        if disclaimer_id is None:
            cur = conn.execute("INSERT INTO disclaimers (message, roles, placement, active, updated_at, updated_by) "
                               "VALUES (?, ?, ?, ?, ?, ?)", values)
            disclaimer_id = cur.lastrowid
        elif not conn.execute("UPDATE disclaimers SET message = ?, roles = ?, placement = ?, active = ?, updated_at = ?, "
                              "updated_by = ? WHERE id = ?", values + (disclaimer_id,)).rowcount:
            return None
    sync_now()
    return disclaimer_id


def delete_disclaimer(disclaimer_id: int) -> bool:
    with get_conn("main") as conn:
        removed = conn.execute("DELETE FROM disclaimers WHERE id = ?", (disclaimer_id,)).rowcount
    sync_now()
    return bool(removed)


# ------------------------------------------------------- data visibility ---
# Admin -> Data visibility (visibility.py). Each change is written together
# with its audit entry, in one transaction.

_RULE_COLUMNS = ("project_id", "scope_type", "scope_target", "target_type", "target_ids", "hide_method",
                 "include_admins", "is_active", "start_date", "end_date", "reason")
_rules_cache: list = []  # [the rules] while unchanged; emptied by every write


def _rule_from_row(row) -> dict:
    rule = dict(row)
    rule["scope_target"] = json.loads(rule["scope_target"] or "[]")
    rule["target_ids"] = json.loads(rule["target_ids"] or "[]")
    rule["include_admins"], rule["is_active"] = bool(rule["include_admins"]), bool(rule["is_active"])
    return rule


def list_visibility_rules() -> list[dict]:
    """Every visibility rule, oldest first. Kept in memory until one changes:
    the pages read them on every request."""
    if not _rules_cache:
        with get_conn("main") as conn:
            rows = conn.execute("SELECT * FROM visibility_rules ORDER BY rule_id").fetchall()
        _rules_cache[:] = [[_rule_from_row(r) for r in rows]]
    return [dict(r) for r in _rules_cache[0]]


def get_visibility_rule(rule_id: int) -> dict | None:
    return next((r for r in list_visibility_rules() if r["rule_id"] == rule_id), None)


def _audit(conn, rule_id: int | None, action: str, admin: dict, old: dict | None, new: dict | None) -> None:
    conn.execute(
        "INSERT INTO visibility_rules_audit (rule_id, action, admin_username, admin_name, time, old_value, new_value) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (rule_id, action, admin.get("username"), admin.get("name") or admin.get("username"),
         datetime.utcnow().isoformat(timespec="seconds") + "Z",
         json.dumps(old, ensure_ascii=False) if old else None, json.dumps(new, ensure_ascii=False) if new else None))


def save_visibility_rule(rule: dict, admin: dict, rule_id: int | None = None, action: str = "") -> int | None:
    """Add a rule (no id) or change one; its id, None when there is no such
    rule. `action` names the change in the audit log (create, edit, activate,
    deactivate, duplicate)."""
    now = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    values = {k: rule[k] for k in _RULE_COLUMNS}
    values.update(scope_target=json.dumps(values["scope_target"], ensure_ascii=False),
                  target_ids=json.dumps(values["target_ids"], ensure_ascii=False),
                  include_admins=int(bool(values["include_admins"])), is_active=int(bool(values["is_active"])))
    old = get_visibility_rule(rule_id) if rule_id is not None else None
    if rule_id is not None and old is None:
        return None
    with get_conn("main") as conn:
        if rule_id is None:
            cur = conn.execute(
                f"INSERT INTO visibility_rules ({', '.join(_RULE_COLUMNS)}, created_by, created_at, updated_at, updated_by) "
                f"VALUES ({', '.join('?' for _ in _RULE_COLUMNS)}, ?, ?, ?, ?)",
                (*values.values(), admin["username"], now, now, admin["username"]))
            rule_id = cur.lastrowid
        else:
            conn.execute(f"UPDATE visibility_rules SET {', '.join(f'{k} = ?' for k in _RULE_COLUMNS)}, "
                         "updated_at = ?, updated_by = ? WHERE rule_id = ?",
                         (*values.values(), now, admin["username"], rule_id))
        new = _rule_from_row(conn.execute("SELECT * FROM visibility_rules WHERE rule_id = ?", (rule_id,)).fetchone())
        _audit(conn, rule_id, action or ("create" if old is None else "edit"), admin, old, new)
    _rules_cache.clear()
    sync_now()
    return rule_id


def delete_visibility_rule(rule_id: int, admin: dict) -> bool:
    old = get_visibility_rule(rule_id)
    if old is None:
        return False
    with get_conn("main") as conn:
        conn.execute("DELETE FROM visibility_rules WHERE rule_id = ?", (rule_id,))
        _audit(conn, rule_id, "delete", admin, old, None)
    _rules_cache.clear()
    sync_now()
    return True


def visibility_audit(limit: int = 200) -> list[dict]:
    """The newest audit entries first, old and new values as dicts."""
    with get_conn("main") as conn:
        rows = conn.execute("SELECT * FROM visibility_rules_audit ORDER BY audit_id DESC LIMIT ?", (limit,)).fetchall()
    return [{**dict(r), "old_value": json.loads(r["old_value"]) if r["old_value"] else None,
             "new_value": json.loads(r["new_value"]) if r["new_value"] else None} for r in rows]


# ------------------------------------------------------------- feedback ---

def feedback_ref(row_id: int) -> str:
    """A feedback row's reference number: FB- and its id, six digits (FB-000123)."""
    return f"FB-{row_id:06d}"


def add_feedback(entry: dict, files: list[dict]) -> str:
    """Save one Feedback-page submission and its attachments' records; its
    reference number. The number comes from the row's own AUTOINCREMENT id,
    in the same transaction, so two submissions can never share one."""
    now = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    with get_conn(FEEDBACK_DB) as conn:
        cur = conn.execute(
            "INSERT INTO feedback (created_at, user_id, user_name, role, area, improve_text, ux_text, suggestion_text) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (now, entry["user_id"], entry["user_name"], entry["role"], entry.get("area"),
             entry.get("improve_text"), entry.get("ux_text"), entry.get("suggestion_text")),
        )
        ref = feedback_ref(cur.lastrowid)
        conn.execute("UPDATE feedback SET ref = ? WHERE id = ?", (ref, cur.lastrowid))
        conn.executemany(
            "INSERT INTO feedback_files (feedback_id, original_name, stored_name, content_type, size) VALUES (?, ?, ?, ?, ?)",
            [(cur.lastrowid, f["original_name"], f["stored_name"], f["content_type"], f["size"]) for f in files],
        )
    sync_now()
    return ref


def feedback_count_since(user_id: str, since_utc: datetime) -> int:
    """How many feedback notes `user_id` sent since then (the hourly limit)."""
    since = since_utc.isoformat(timespec="seconds") + "Z"
    with get_conn(FEEDBACK_DB) as conn:
        return conn.execute("SELECT COUNT(*) AS c FROM feedback WHERE user_id = ? COLLATE NOCASE AND created_at >= ?",
                            (user_id, since)).fetchone()["c"]


def feedback_page(area: str = "", search: str = "", page: int = 1, per_page: int = 10) -> tuple[list[dict], int, int]:
    """(one page of feedback rows, newest first — each with its attachment
    count —, how many match, how many there are in all). `area` QES / FDI /
    BOTH / OTHER; `search` matches the reference number, name, user ID or answers."""
    where, params = [], []
    if area:
        where.append("area = ?")
        params.append(area)
    if search.strip():
        term = "%" + re.sub(r"([\\%_])", r"\\\1", search.strip()) + "%"
        cols = ("ref", "user_name", "user_id", "improve_text", "ux_text", "suggestion_text")
        where.append("(" + " OR ".join(f"{col} LIKE ? ESCAPE '\\'" for col in cols) + ")")
        params += [term] * len(cols)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    with get_conn(FEEDBACK_DB) as conn:
        total = conn.execute("SELECT COUNT(*) AS c FROM feedback").fetchone()["c"]
        matched = conn.execute(f"SELECT COUNT(*) AS c FROM feedback{clause}", params).fetchone()["c"]
        rows = conn.execute(
            f"SELECT f.*, (SELECT COUNT(*) FROM feedback_files ff WHERE ff.feedback_id = f.id) AS file_count "
            f"FROM feedback f{clause} ORDER BY f.created_at DESC, f.id DESC LIMIT ? OFFSET ?",
            params + [per_page, (max(page, 1) - 1) * per_page]).fetchall()
    return [dict(r) for r in rows], matched, total


def feedback_entry(ref: str) -> dict | None:
    """One feedback note by reference number, with its attachments' records."""
    with get_conn(FEEDBACK_DB) as conn:
        row = conn.execute("SELECT * FROM feedback WHERE ref = ? COLLATE NOCASE", (ref.strip(),)).fetchone()
        if not row:
            return None
        files = conn.execute("SELECT * FROM feedback_files WHERE feedback_id = ? ORDER BY id", (row["id"],)).fetchall()
    return {**dict(row), "files": [dict(f) for f in files]}


def feedback_file(stored_name: str) -> dict | None:
    """An attachment's record plus who sent it (user_id) and its note's ref."""
    with get_conn(FEEDBACK_DB) as conn:
        row = conn.execute("SELECT ff.*, f.user_id, f.ref FROM feedback_files ff JOIN feedback f ON f.id = ff.feedback_id "
                           "WHERE ff.stored_name = ?", (stored_name,)).fetchone()
    return dict(row) if row else None


# -------------------------------------------------------------- records ---

# A survey's records can come in two parts: an Excel upload's, and those of
# Admin → Database connection (db_import), whose source_file starts with this.
DATABASE_SOURCE = "Database: "


def _part(database: bool | None) -> tuple[str, tuple]:
    """A WHERE condition for one part of a survey's records: the database
    import's (True), the Excel upload's (False) or both (None)."""
    if database is None:
        return "1", ()
    return (f"{'' if database else 'NOT '}substr(COALESCE(source_file, ''), 1, ?) = ?",
            (len(DATABASE_SOURCE), DATABASE_SOURCE))


def from_database(record: dict) -> bool:
    return (record.get("source_file") or "").startswith(DATABASE_SOURCE)


# An Excel upload of one quarter on its own (Admin → upload, a quarter picked):
# its records' source_file names the quarter, e.g. "Quarter Q2_2026: qes q2.xlsx".
# It replaces only that quarter's earlier upload, and for that quarter it comes
# before the whole-file upload (_quarter_uploads_first).
QUARTER_SOURCE = "Quarter "
_QUARTER_SOURCE_RE = re.compile(rf"^{QUARTER_SOURCE}(Q[1-4]_\d{{4}}): ")


def quarter_of_upload(record: dict) -> str | None:
    """The quarter a record's one-quarter upload holds, None for any other record."""
    m = _QUARTER_SOURCE_RE.match(record.get("source_file") or "")
    return m.group(1) if m else None


def replace_quarter_records(survey_type: str, quarter: str, rows: list[dict], filename: str) -> int:
    """Store a one-quarter upload of `quarter` in place of that quarter's
    previous one; the whole-file upload, the other quarters' uploads and the
    database import stay."""
    uploaded_at = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    prefix = f"{QUARTER_SOURCE}{quarter}: "
    with get_conn(survey_type) as conn:
        conn.execute("DELETE FROM records WHERE substr(COALESCE(source_file, ''), 1, ?) = ?", (len(prefix), prefix))
        conn.executemany(
            "INSERT INTO records (frame_id, source_file, uploaded_at, data) VALUES (?, ?, ?, ?)",
            [(r["frame_id"], prefix + filename, uploaded_at, json.dumps(r["data"], ensure_ascii=False)) for r in rows],
        )
    sync_now()
    return len(rows)


def remove_quarter_records(survey_type: str, quarter: str) -> int:
    """Remove `quarter`'s one-quarter upload; returns how many records went."""
    prefix = f"{QUARTER_SOURCE}{quarter}: "
    with get_conn(survey_type) as conn:
        removed = conn.execute("DELETE FROM records WHERE substr(COALESCE(source_file, ''), 1, ?) = ?",
                               (len(prefix), prefix)).rowcount
    sync_now()
    return removed


def quarter_uploads(survey_type: str) -> list[dict]:
    """`survey_type`'s one-quarter uploads, newest quarter first: {quarter,
    file, uploaded_at, count}."""
    with get_conn(survey_type) as conn:
        rows = conn.execute("SELECT source_file, MAX(uploaded_at) AS uploaded_at, COUNT(*) AS n FROM records "
                            "WHERE substr(COALESCE(source_file, ''), 1, ?) = ? GROUP BY source_file",
                            (len(QUARTER_SOURCE), QUARTER_SOURCE)).fetchall()
    out = [{"quarter": q, "file": r["source_file"][len(QUARTER_SOURCE) + len(q) + 2:], "uploaded_at": r["uploaded_at"],
            "count": r["n"]} for r in rows if (q := quarter_of_upload(dict(r)))]
    return sorted(out, key=lambda u: (u["quarter"][3:], u["quarter"][1]), reverse=True)


def replace_records(survey_type: str, rows: list[dict], source_file: str, keep_database: bool = False) -> int:
    """Each upload fully replaces the previous dataset for that survey type,
    mirroring the original tool's `surveyRecords[type] = rowsOut` behavior —
    except that a database import (source_file starting with DATABASE_SOURCE)
    replaces only the database part, and an Excel upload with `keep_database`
    only the Excel part, so the two can hold different quarters."""
    uploaded_at = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    database = source_file.startswith(DATABASE_SOURCE)
    where, params = _part(database) if database or keep_database else _part(None)
    with get_conn(survey_type) as conn:
        conn.execute(f"DELETE FROM records WHERE {where}", params)
        conn.executemany(
            "INSERT INTO records (frame_id, source_file, uploaded_at, data) VALUES (?, ?, ?, ?)",
            [(r["frame_id"], source_file, uploaded_at, json.dumps(r["data"], ensure_ascii=False)) for r in rows],
        )
    sync_now()
    return len(rows)


_records_cache: dict[str, tuple[tuple, list[dict]]] = {}


def all_records(survey_type: str) -> list[dict]:
    """Every record of `survey_type`, parsed and quarter-placed. Kept in
    memory until its database file changes (an upload), so a page load does
    not re-read and re-parse every record. The records are shared between
    requests: callers must not modify them. The database import's records
    come after the Excel upload's: where both give a Frame ID the same column
    (the quarter the database holds), the database's value counts, as pages
    merge a Frame ID's records in order (app.merged_row). For the quarter(s)
    the database holds, the Excel upload's figures are dropped altogether
    (_database_quarters_only). Records filed under an old Frame ID come under
    the new one (_apply_frame_map). All of this is for establishment data,
    which keeps each quarter in Q#_YYYY_ column names: a social survey's
    person rows (LFS) give the quarter as a value, and are read as stored —
    the database import's rows too (surveys.quarters_in_column_names)."""
    stamp = _file_stamp(_db_path(survey_type))
    cached = _records_cache.get(survey_type)
    if cached and cached[0] == stamp:
        return cached[1]
    with get_conn(survey_type) as conn:
        rows = conn.execute("SELECT * FROM records").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["data"] = json.loads(d["data"])
        out.append(d)
    out.sort(key=lambda r: (from_database(r), quarter_of_upload(r) is not None))
    # Quarters placed by column name: establishment data only, never a social survey's person rows.
    by_column = survey_type in SURVEY_TYPES and surveys.quarters_in_column_names(survey_type)
    if by_column:
        _normalize_stored_columns(survey_type, out)
        _quarter_uploads_first(out)
        if surveys.uses_frame_map(survey_type):  # establishments only: never a social survey
            _apply_frame_map(survey_type, out)
    if surveys.aligns_column_names(survey_type):  # likewise
        _align_database_names(out)
    if by_column:
        _database_quarters_only(out)
    _records_cache[survey_type] = (stamp, out)
    return out


def records_if_any(survey_type: str) -> list[dict]:
    """all_records of a survey whose database file may not exist: LFS, which
    has none until it is switched on (no upload or import creates lfs.db
    before then). [] when there is no file or no records table — and no
    empty file is created, as opening it with get_conn would."""
    if not _db_path(survey_type).exists():
        return []
    try:
        return all_records(survey_type)
    except sqlite3.OperationalError:  # a file without the records table
        return []


def _database_quarters_only(records: list[dict]) -> None:
    """Excel for the earlier quarters, the database for the current one. The
    current quarter is the newest quarter in the data. A database import
    counts only for it: a database row's columns for any earlier quarter are
    dropped (the Excel upload holds those: QES Q4 2025 – Q2 2026), and a
    database record left with no quarter at all is dropped.
    When the database holds the current quarter, it comes from the database
    alone: the Excel upload's figures for it are dropped, so a Frame ID the
    database does not return shows no figures for it instead of the Excel
    file's. Two kinds of the Excel quarter's columns stay, as they are not
    figures: the assignment columns (auditor / enumerator / supervisor
    usernames and names) — the database queries do not return usernames, and
    access to a Frame ID follows them — and the licence number, which groups
    Frame IDs (app.licence_group). `records` are sorted, Excel part first."""
    from .auth import GENERIC_ASSIGN_COLS, ROLE_ASSIGN_COLS, _matching_keys  # deferred: auth imports this module
    from .calc_common import key_period, get_periods
    from .calculations_qes import LICENSE_NUMBER

    if not any(from_database(r) for r in records):
        return  # no database import: the Excel upload holds every quarter
    periods = get_periods(dict.fromkeys(k for r in records for k in r["data"]))
    current = periods[-1] if periods else None
    for r in records:
        if from_database(r):
            r["data"] = {k: v for k, v in r["data"].items() if key_period(k) in (current, None)}
    records[:] = [r for r in records if not from_database(r) or any(key_period(k) for k in r["data"])]
    if not any(from_database(r) for r in records):
        return  # the database holds no current-quarter figures: the Excel upload holds every quarter
    assignment = tuple(ROLE_ASSIGN_COLS + GENERIC_ASSIGN_COLS + LICENSE_NUMBER)
    for r in records:
        if from_database(r):
            continue
        keep = set(_matching_keys(tuple(r["data"]), assignment))
        r["data"] = {k: v for k, v in r["data"].items() if key_period(k) != current or k in keep}


def _quarter_uploads_first(records: list[dict]) -> None:
    """A quarter uploaded on its own replaces that quarter of the whole-file
    upload: the whole file's columns for it are dropped, so its figures,
    names and assignments come from the quarter's own file only, and a Frame
    ID that file leaves out has nothing for that quarter. Two kinds of column
    stay, as they only tie Frame IDs together: a Frame ID column (QES 28-10's
    new Frame IDs are in Q2_2026_FRAME_ID; row_new_frame_id) and the licence
    number, which groups an establishment's Frame IDs (app.licence_group)."""
    from .calc_common import key_period, normalize_header
    from .calculations_qes import LICENSE_NUMBER

    quarters = {q for r in records if (q := quarter_of_upload(r))}
    if not quarters:
        return
    ties = ("frameid", *(normalize_header(c) for c in LICENSE_NUMBER))
    for r in records:
        if not from_database(r) and not quarter_of_upload(r):
            r["data"] = {k: v for k, v in r["data"].items()
                         if key_period(k) not in quarters or normalize_header(k).endswith(ties)}


def _apply_frame_map(survey_type: str, records: list[dict]) -> None:
    """Records filed under an old Frame ID take the new one — from the
    admin's Frame ID map, else from a row that gives both (row_new_frame_id)
    — the record's own Frame ID column too, so every page shows the new one;
    the old one is kept as r["old_frame_id"] for search and the Record card.
    A pair one row gives counts for every record of that old Frame ID, so a
    one-quarter upload under old Frame IDs joins the whole file's records
    under the new ones. Records of one establishment under its old and new
    Frame IDs (a database view's and the file's, or two uploads') then merge
    as one Frame ID's. Where the same part (one upload, or the database
    import) already has a record under the new Frame ID (the file holds
    both), the old one keeps its Frame ID, with r["new_frame_id"] so
    app.same_establishment groups the two: each quarter then comes from the
    one that reported more, instead of one overwriting the other."""
    from .calc_common import normalize_header

    mapping = frame_map(survey_type)
    from_rows = _row_frame_ids[survey_type] = {}
    ids: dict[tuple, set[str]] = {}  # each part's Frame IDs
    for r in records:
        fid = r["frame_id"].strip()
        ids.setdefault((from_database(r), quarter_of_upload(r)), set()).add(fid)
        if fid.lower() not in mapping and (new := row_new_frame_id(fid, r["data"])):
            from_rows.setdefault(fid.lower(), new)
    renamed: dict[tuple, bool] = {}
    for r in records:
        fid = r["frame_id"].strip()
        new = mapping.get(fid.lower()) or from_rows.get(fid.lower())
        if not new or new == fid:
            continue
        part = (from_database(r), quarter_of_upload(r))
        key = (*part, fid)
        if key not in renamed:  # every row of one old Frame ID goes the same way
            renamed[key] = new not in ids[part]
            ids[part].add(new)
        if not renamed[key]:
            r["new_frame_id"] = new
            continue
        r["old_frame_id"], r["frame_id"] = fid, new
        for k in r["data"]:
            if normalize_header(k) in ("frameid", "frame"):
                r["data"][k] = new


def _align_database_names(records: list[dict]) -> None:
    """Give the database part's columns the Excel part's spelling where the
    two name one column differently (Oracle's COMMENT_REVENUE, the file's
    Comment_Revenue; "Total_of _Non-Current_Assets"), so the database's value
    replaces the Excel file's when a Frame ID's records are merged instead of
    standing beside it. `records` are sorted, Excel part first."""
    from .calc_common import normalize_header

    spelling: dict[str, str] = {}
    for keys in {tuple(r["data"]) for r in records if not from_database(r)}:
        for k in keys:
            spelling.setdefault(normalize_header(k), k)
    renames: dict[tuple, dict[str, str]] = {}
    for r in records:
        if not spelling or not from_database(r):
            continue
        keys = tuple(r["data"])
        if keys not in renames:
            renames[keys] = {k: s for k in keys if (s := spelling.get(normalize_header(k), k)) != k}
        if renames[keys]:
            r["data"] = {renames[keys].get(k, k): v for k, v in r["data"].items()}


_quarter_layout_cache: dict[tuple, object] = {}


def _normalize_stored_columns(survey_type: str, records: list[dict]) -> None:
    """Data stored by an app version that predates upload-time quarter
    placement (excel_utils.normalize_quarter_columns) still carries the merged
    file's raw names — Right_Q2_2026_Total_Revenue, Right_Licence_Number, and
    a Q2_2026_ block that may really hold Q4 2025. Place them on read the way
    an upload now does; data placed at upload comes through unchanged. A
    Frame ID stored as a decimal (1206003918.0) gets its plain text too, so
    it meets the database import's 1206003918."""
    from .calc_common import normalize_header
    from .excel_utils import QuarterLayout, _frame_id_text  # deferred: keeps openpyxl off the DB import path

    by_sheet: dict[tuple, list[dict]] = {}
    for r in records:
        key = (survey_type, r.get("uploaded_at"), r["data"].get("__sheet"), tuple(r["data"].keys()))
        by_sheet.setdefault(key, []).append(r)
    for key, group in by_sheet.items():
        if key not in _quarter_layout_cache:
            _quarter_layout_cache[key] = QuarterLayout([r["data"] for r in group])
        layout = _quarter_layout_cache[key]
        frame_columns = [k for k in key[3] if normalize_header(k) in ("frameid", "frame")]
        for r in group:
            r["frame_id"] = _frame_id_text(r["frame_id"])
            r["data"] = layout.apply(r["data"])
            for k in frame_columns:
                r["data"][k] = _frame_id_text(r["data"][k])


_period_cache: dict[str, tuple[list, str | None]] = {}


def current_period(survey_type: str) -> str | None:
    """The newest quarter (Q#_YYYY) in `survey_type`'s data, or None if it
    has no quarter columns. Cached until the data changes."""
    from .calc_common import get_periods

    records = all_records(survey_type)
    cached = _period_cache.get(survey_type)
    if cached and cached[0] is records:
        return cached[1]
    periods = get_periods(dict.fromkeys(k for r in records for k in r["data"]))
    _period_cache[survey_type] = (records, periods[-1] if periods else None)
    return _period_cache[survey_type][1]


def records_by_frame(survey_type: str, frame_id: str) -> list[dict]:
    target = frame_id.strip().lower()
    out = []
    for r in all_records(survey_type):
        if r["frame_id"].strip().lower() == target:
            out.append(r)
    if not out:
        for r in all_records(survey_type):
            if target in r["frame_id"].strip().lower():
                out.append(r)
    return out


def distinct_frame_ids(survey_type: str, limit: int = 200) -> list[str]:
    with get_conn(survey_type) as conn:
        rows = conn.execute(
            "SELECT DISTINCT frame_id FROM records ORDER BY frame_id LIMIT ?", (limit,)
        ).fetchall()
    return [r["frame_id"] for r in rows]


def stored_records(survey_type: str, database: bool | None = None) -> list[dict]:
    """{frame_id, data} of `survey_type`'s rows exactly as stored — before
    quarter placement — of one part with `database` (see _part)."""
    where, params = _part(database)
    with get_conn(survey_type) as conn:
        rows = conn.execute(f"SELECT frame_id, data FROM records WHERE {where}", params).fetchall()
    return [{"frame_id": r["frame_id"], "data": json.loads(r["data"])} for r in rows]


def record_count(survey_type: str, database: bool | None = None) -> int:
    """Rows of `survey_type`; with `database`, of one part (see _part)."""
    where, params = _part(database)
    with get_conn(survey_type) as conn:
        return conn.execute(f"SELECT COUNT(*) AS c FROM records WHERE {where}", params).fetchone()["c"]


def last_load(survey_type: str, database: bool | None = None) -> tuple[str, str]:
    """(source_file, uploaded_at) of the data now loaded — of one part with
    `database` (see _part) — or ("", "") if none."""
    where, params = _part(database)
    with get_conn(survey_type) as conn:
        row = conn.execute(f"SELECT source_file, uploaded_at FROM records WHERE {where} LIMIT 1", params).fetchone()
    return (row["source_file"] or "", row["uploaded_at"] or "") if row else ("", "")


def latest_load_time(survey_type: str, database: bool) -> str:
    """When the newest records of one part of `survey_type` came in (UTC ISO):
    of its database import, or of its Excel upload (the whole file or one
    quarter on its own); "" if that part is empty."""
    where, params = _part(database)
    with get_conn(survey_type) as conn:
        row = conn.execute(f"SELECT MAX(uploaded_at) AS t FROM records WHERE {where}", params).fetchone()
    return (row["t"] or "") if row else ""


def annual_isic_by_frame(source: str, frame_id: str) -> dict:
    """Merged {YYYY}_ISIC4 wide-column data for one Frame ID from an annual
    ISIC source (AES/FIS) — empty dict if nothing was uploaded for it."""
    target = frame_id.strip().lower()
    matches = [r for r in all_records(source) if r["frame_id"].strip().lower() == target]
    if not matches:
        matches = [r for r in all_records(source) if target in r["frame_id"].strip().lower()]
    merged: dict = {}
    for r in matches:
        merged.update(r["data"])
    return merged
