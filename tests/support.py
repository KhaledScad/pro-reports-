"""Shared test helpers: a fresh dummy dataset in the temporary folders,
dummy Excel workbooks, signed-in clients, a page's visible text and golden
files — the results recorded from the code before the refactor, which every
later phase must reproduce exactly.

Everything here is made up or comes from app/dummy_data.py; nothing reads
real data. Re-record the golden files only on purpose:
    set PR_UPDATE_GOLDEN=1 and run the tests once.
"""
from __future__ import annotations

import html as html_lib
import io
import json
import os
import re
import shutil
import unittest
import urllib.parse
from pathlib import Path

import tests  # the isolation must run before any app import
from app import app as app_module
from app import auth, excel_utils, tempstore
from app import database as db
from app.dummy_data import dummy_rows, lfs_dummy_records
from openpyxl import Workbook
from tests.asgi_client import Client, Response

ROOT = tests.ROOT
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"
SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"
UPDATE_GOLDEN = os.environ.get("PR_UPDATE_GOLDEN") == "1"

# Made-up accounts. Every Frame ID of the dummy data names auditor1 (and sup1)
# as its usernames, and alternates "Fatima Auditor" / "Mohammed Auditor" as
# the auditor's full name.
USERS = [
    {"username": "admin", "authorization": "ADMIN", "name": "Admin Person", "job": "Administrator"},
    {"username": "sup", "authorization": "SUPERVISOR", "name": "Sara Supervisor", "job": "Project Supervisor"},
    {"username": "auditor1", "authorization": "USER", "name": "Auditor One", "job": "Auditor"},
    {"username": "fatima", "authorization": "USER", "name": "Fatima Auditor", "job": "Auditor"},
    {"username": "mohammed", "authorization": "USER", "name": "Mohammed Auditor", "job": "Auditor"},
    {"username": "nobody", "authorization": "USER", "name": "No Records", "job": "Enumerator"},
    {"username": "ctrl", "authorization": "CONTROLLER", "name": "Team Controller", "job": "Controller"},
    {"username": "gone", "authorization": "USER", "name": "Suspended Person", "job": "Auditor", "suspended": True},
]
TEAMS = {"ctrl": ["fatima"]}
ACTIVE_USERS = [u["username"] for u in USERS if not u.get("suspended")]


def password_of(username: str) -> str:
    return f"pw-{username}"


# ------------------------------------------------------------------ data ---

def _temporary(path) -> Path:
    path = Path(path).resolve()
    if not path.is_relative_to(ROOT):
        raise RuntimeError(f"Refusing to touch {path}: not inside the temporary test folder.")
    return path


def clear_caches() -> None:
    """Forget every in-memory cache of records, lists and lookups."""
    for module in (db, auth, app_module):
        for name, value in vars(module).items():
            if name.endswith("_cache") and isinstance(value, (dict, list)):
                value.clear()
    db._row_frame_ids.clear()


def reset_data(users: bool = True, surveys: bool = True) -> None:
    """Empty the temporary folders and start again: new empty databases, then
    the made-up accounts and the 20 dummy QES and FDI records."""
    for folder in (db.LOCAL_DATA_DIR, db.DURABLE_DATA_DIR, tempstore.UPLOAD_DIR):
        folder = _temporary(folder)
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
    clear_caches()
    db.init_db()
    if users:
        add_users()
    if surveys:
        for survey in db.SURVEY_TYPES:
            records, _ = excel_utils.rows_for_survey(dummy_workbook(survey))
            db.replace_records(survey, records, f"{survey}_dummy.xlsx")
    clear_caches()


def add_users() -> None:
    db.replace_users([{"location": "Test City", **u, "password": password_of(u["username"]),
                       "suspended": u.get("suspended", False)} for u in USERS])
    for controller, members in TEAMS.items():
        db.set_team(controller, members)


def user(username: str) -> dict:
    """The account as the app keeps it in the session (auth.current_user)."""
    account = db.get_user(username)
    return {k: account[k] for k in ("username", "authorization", "name", "job", "location")}


def clear_logs() -> None:
    with db.get_conn("main") as conn:
        conn.execute("DELETE FROM logs")


def load_lfs() -> None:
    """The dummy LFS households (app/dummy_data.py) in a temporary lfs.db.
    LFS is not switched on, so nothing else makes that file: without this,
    the LFS pages have no data, as on the live server."""
    _temporary(db._db_path("LFS"))
    db.create_records_table("LFS")
    db.replace_records("LFS", lfs_dummy_records(), "LFS_dummy_households.xlsx")
    clear_caches()


def logs() -> list[dict]:
    """Every activity-log entry, oldest first."""
    with db.get_conn("main") as conn:
        return [dict(r) for r in conn.execute("SELECT action, details, username FROM logs ORDER BY id")]


# ------------------------------------------------------------- workbooks ---

def workbook_bytes(title: str, headers: list, rows: list[list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(headers)
    for row in rows:
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def dummy_workbook(survey: str, count: int = 20) -> bytes:
    """The dummy QES / FDI upload file (as make_sample_data.py writes it)."""
    headers, rows = dummy_rows(survey, count)
    return workbook_bytes(survey, headers, rows)


# --------------------------------------------------------------- clients ---

def client(username: str | None = None, lang: str = "en") -> Client:
    """A browser-like client, signed in as `username` (made-up password)."""
    c = Client(app_module.app)
    if username:
        r = c.post("/login", {"username": username, "password": password_of(username)})
        if r.status_code != 303:
            raise AssertionError(f"Signing in as {username} failed ({r.status_code}).")
    if lang != "en":
        c.get(f"/lang/{lang}")
    return c


def upload(c: Client, kind: str, filename: str, content: bytes, quarter: str = "",
           sheet: str = "__ALL__") -> tuple[Response, Response | None]:
    """The two-step Admin upload: preview (stash the file, pick a sheet),
    then confirm. (preview response, confirm response or None)."""
    fields = {"quarter": quarter} if quarter else {}
    preview = c.post(f"/admin/upload/{kind}/preview", fields, files={
        "file": (filename, content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    m = re.search(r'name="token" value="([a-f0-9]+)"', preview.text)
    if not m:
        return preview, None
    form = {"token": m.group(1), "sheet": sheet, **fields}
    return preview, c.post(f"/admin/upload/{kind}/confirm", form)


# ------------------------------------------------------------ page text ---

_VOLATILE = [
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?Z?"), "<TIME>"),   # 2026-12-01 15:31:01, ISO
    (re.compile(r"\d{2}:\d{2}:\d{2} \d{1,2} [A-Z][a-z]{2} \d{4}"), "<TIME>"),   # 12:56:45 27 Oct 2026
    (re.compile(r"\b[0-9a-f]{32}\b"), "<ID>"),                                 # random stored file names
]
_HIDDEN = re.compile(r"(?is)<(script|style|template)\b.*?</\1\s*>|<!--.*?-->")
_TAG = re.compile(r"(?s)<[^>]*>")


def without_times(text: str) -> str:
    """Clock times and random file names (they change on every run) as
    <TIME> and <ID>."""
    for pattern, placeholder in _VOLATILE:
        text = pattern.sub(placeholder, text)
    return text


def visible_text(html: str) -> list[str]:
    """What a person reads on the page, one line per text block: no tags,
    scripts or styles, entities decoded, spaces collapsed, times as <TIME>."""
    text = html_lib.unescape(_TAG.sub("\n", _HIDDEN.sub("\n", html)))
    return [without_times(line) for line in (" ".join(raw.split()) for raw in text.splitlines()) if line]


def inline_scripts(html: str) -> list[str]:
    """The page's own <script> blocks (not the src= ones), spaces collapsed —
    the comparison pages pass their chart figures in them."""
    return [" ".join(body.split()) for attrs, body in re.findall(r"(?is)<script\b([^>]*)>(.*?)</script\s*>", html)
            if "src=" not in attrs and body.strip()]


def page(c: Client, path: str, params=None) -> dict:
    """{status, location (decoded), text} of a GET — what the golden files keep."""
    return answer(c.get(path, params=params))


def answer(r: Response) -> dict:
    out: dict = {"status": r.status_code}
    if r.location:
        out["location"] = without_times(urllib.parse.unquote_plus(r.location))
    content_type = r.header("content-type")
    if content_type.startswith("text/html"):
        out["text"] = visible_text(r.text)
    elif content_type.startswith("application/json"):
        out["json"] = r.json()
    return out


# ----------------------------------------------------------------- golden ---

def plain(value, times: bool = False):
    """`value` as JSON data: sets sorted, floats rounded (no float noise),
    clock times as <TIME> unless `times` (a test of times keeps them)."""
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, str):
        return value if times else without_times(value)
    if isinstance(value, dict):
        return {str(k): plain(v, times) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted((plain(v, times) for v in value), key=str)
    if isinstance(value, (list, tuple)):
        return [plain(v, times) for v in value]
    return str(value)


class GoldenTestCase(unittest.TestCase):
    maxDiff = None

    def assertGolden(self, name: str, value, times: bool = False) -> None:
        """`value` must equal tests/golden/<name>.json, recorded from the code
        before the refactor."""
        path = GOLDEN_DIR / f"{name}.json"
        actual = plain(value, times)
        if UPDATE_GOLDEN:
            GOLDEN_DIR.mkdir(exist_ok=True)
            path.write_text(json.dumps(actual, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            return
        if not path.exists():
            self.fail(f"No golden file {path.name}: record it once with PR_UPDATE_GOLDEN=1.")
        expected = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(expected, actual, f"Result differs from tests/golden/{path.name}.")
