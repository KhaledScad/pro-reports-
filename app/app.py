from __future__ import annotations

import json
import re
import threading
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request, Form, UploadFile, File, Query
from fastapi.responses import RedirectResponse, HTMLResponse, StreamingResponse, JSONResponse, FileResponse, PlainTextResponse
from starlette.datastructures import UploadFile as FormFile
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import database as db
from . import admin_tabs
from . import auth
from . import excel_utils
from . import tempstore
from . import i18n
from . import variable_reference
from . import db_import
from . import disclaimers
from . import feedback
from . import visibility
from .domain import log_scope, surveys
from .restricted import RESTRICTED, is_restricted
from .logs_export import build_logs_workbook, build_users_workbook, build_assignments_workbook, build_import_history_workbook
from .calc_common import (fmt, pct, period_label, get_periods, key_period, record_meta, assignment_meta, text_val,
                          quarter_text, to_num, clean, latest_text, annual_isic_series, normalize_header)
from .calculations_qes import calc_qes, qes_detail_groups, FIGURES as QES_FIGURES, LICENSE_NUMBER, ACTIVITY_EN, ACTIVITY_AR
from .calculations_fdi import (calc_fdi, calc_fdi_period_movement, fdi_component_groups, FIGURES as FDI_FIGURES,
                               GROWTH_FLAG_PCT)
from . import rules_catalogue
from . import lfs_service
from .domain.lfs import rules as lfs_rules

BASE_DIR = Path(__file__).resolve().parent
db.init_db()

app = FastAPI(title="Asas")
app.add_middleware(SessionMiddleware, secret_key=db.get_or_create_session_secret())
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.middleware("http")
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


@app.on_event("shutdown")
def _flush_local_db_to_durable_storage():
    db.sync_now()

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
# Templates change only on a deploy, which restarts the server. Without this
# Jinja re-checks every template file on every page — tens of ms per file
# when the app runs from a network share.
templates.env.auto_reload = False
templates.env.filters["fmt"] = fmt
templates.env.filters["pct"] = pct
templates.env.filters["period_label"] = period_label
templates.env.filters["uae_time"] = db.uae_time
templates.env.filters["uae_clock"] = db.uae_clock
templates.env.filters["department_label"] = surveys.department_label  # a survey code -> its department's name: code|department_label(lang)
templates.env.globals["tr"] = i18n.t  # a text in a given language, whatever the page's: tr('key', 'ar')
# Cache-bust /static assets whenever any of them changes (i.e. every deploy) so
# browsers can't keep serving a stale style.css/charts.js after an update.
templates.env.globals["static_version"] = str(int(max(p.stat().st_mtime for p in (BASE_DIR / "static").iterdir() if p.is_file())))


def trend_cls(prev_val, curr_val) -> str:
    """green if this quarter is up vs the previous one, red if down; no
    colour beside a hidden (Restricted) value."""
    if prev_val is None or is_restricted(prev_val) or is_restricted(curr_val):
        return ""
    if curr_val > prev_val:
        return "trend-up"
    if curr_val < prev_val:
        return "trend-down"
    return "trend-same"


templates.env.globals["trend_cls"] = trend_cls

# FDI Asset equation comparison: a figure whose growth rate since the
# previous selected quarter is -30% or less, or +30% or more, is flagged
# (GROWTH_FLAG_PCT, calculations_fdi.py).


def growth_flag(prev_val, curr_val):
    """The growth rate (%) since the previous quarter when it is flagged, else
    None. No rate without a previous quarter or when its figure is 0, nor
    beside a hidden (Restricted) value."""
    if not prev_val or is_restricted(prev_val) or is_restricted(curr_val):
        return None
    rate = ((curr_val or 0) - prev_val) / abs(prev_val) * 100
    return rate if abs(round(rate, 9)) >= GROWTH_FLAG_PCT else None


templates.env.globals["growth_flag"] = growth_flag
# Admin -> Data visibility: {% if v is restricted %}, and {{ v|dash }} — the value, ●●●● when hidden, else "-".
templates.env.tests["restricted"] = is_restricted
templates.env.filters["dash"] = lambda v: v if is_restricted(v) or v else "-"
LAST_N_PERIODS = 4  # current quarter + previous 3

# From the survey registry: each survey's English name; the surveys with formulas.
SURVEY_LABELS = {s.code: s.label_en for s in surveys.surveys(role=surveys.SURVEY)}
CALCULATED_TYPES = {s.code for s in surveys.surveys() if s.calculations}
# Old survey name -> new one (FISQ is now FDI), so old links still work.
RENAMED_TYPES = {old: new for new, old in db.RENAMED_DBS.items()}
USER_ROLES = ("ADMIN", "SUPERVISOR", "CONTROLLER", "USER")  # CONTROLLER: sees only their team's Frame IDs
REPORTED_FIGURES = {"QES": QES_FIGURES, "FDI": FDI_FIGURES}

# Variables selectable in the compare-page trend charts: (data key, i18n label key).
CHART_VARIABLES = {
    "QES": [
        ("total_revenue", "revenue"), ("total_expenses", "expenditure"),
        ("gross_output", "gross_output"), ("intermediate_consumption", "intermediate_consumption"),
        ("added_value", "added_value"), ("profit", "profit"),
        ("employees", "employees"),
        ("employee_salary", "compensation"), ("average_salary", "average_salary"),
        ("begin_inventory", "inventory_start"), ("end_inventory", "inventory_end"),
        ("profit_pct", "profit_pct"), ("av_pct", "av_pct"), ("ic_pct", "ic_pct"),
    ],
    # FDI: only the figures as reported in the database, none calculated.
    "FDI": [
        ("current_assets", "current_assets"), ("non_current_assets", "non_current_assets"),
        ("current_liabilities", "current_liabilities"), ("non_current_liabilities", "non_current_liabilities"),
        ("equity_in_form", "total_equity"),
    ],
}
CHART_DEFAULT_VARIABLES = {
    "QES": ["added_value", "total_revenue"],
    "FDI": ["equity_in_form", "current_assets"],
}

# ±30% quarter-over-quarter movement flag (FDI only), per the source
# form's own validation rule: (calc dict key, label EN, label AR).
FDI_FLAG_METRICS = [
    ("current_assets", "Current assets", "الأصول المتداولة"),
    ("non_current_assets", "Non-current assets", "الأصول غير المتداولة"),
    ("current_liabilities", "Current liabilities", "المطلوبات المتداولة"),
    ("non_current_liabilities", "Non-current liabilities", "المطلوبات غير المتداولة"),
    ("equity_in_form", "Equity", "حقوق الملكية"),
]


# --------------------------------------------------------------- helpers ---

def get_lang(request: Request) -> str:
    return request.session.get("lang", "en")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def wants_json(request: Request) -> bool:
    """A request from a page's own script (fetch with X-Requested-With, or
    asking for JSON only), which gets a JSON answer instead of a redirect."""
    return (request.headers.get("x-requested-with", "").lower() == "fetch"
            or request.headers.get("accept", "").lower().startswith("application/json"))


def render(request: Request, template: str, **ctx):
    lang = get_lang(request)
    ctx["user"] = auth.current_user(request)
    ctx["is_admin"] = auth.is_admin(ctx["user"])
    settings = db.get_settings()
    # Admin -> Disclaimers: the ones for this user's role and this page, at the top of it.
    ctx["disclaimers"] = [{**d, "lines": disclaimers.lines(d["message"])}
                          for d in disclaimers.visible(db.list_disclaimers(), ctx["user"], request.url.path)]
    # Admin -> Feedback can close the Feedback page (and its tab) for everyone but admins.
    ctx["feedback_open"] = feedback.is_open(settings)
    # The department tabs: each with a survey this user has IDs in and a page
    # that opens for them (Admin -> Data visibility); admins see every one.
    ctx["nav_departments"] = nav_departments(request, ctx["user"]) if ctx["user"] else []
    ctx["vis_preview"] = visibility_preview(request, ctx["user"])
    ctx["survey_labels"] = SURVEY_LABELS
    ctx["lang"] = lang
    ctx["t"] = lambda key: i18n.t(key, lang)
    return templates.TemplateResponse(request, template, ctx)


@app.get("/lang/{lang}")
def set_lang(request: Request, lang: str, next: str = "/dashboard"):
    request.session["lang"] = "ar" if lang == "ar" else "en"
    return RedirectResponse(next, status_code=303)


def require_login(request: Request) -> dict:
    user = auth.current_user(request)
    if not user:
        return None
    return user


# ------------------------------------------------------- data visibility ---

def visibility_preview(request: Request, user: dict | None) -> dict | None:
    """The admin's "Preview as" (Admin -> Data visibility), while one is on:
    {type: role / user, value, project, draft (an unsaved rule), rule_id}."""
    preview = request.session.get("vis_preview")
    return preview if preview and auth.is_admin(user) else None


def viewer_of(request: Request, user: dict) -> tuple[dict, dict]:
    """(whose access decides which records show, whose visibility rules
    apply): the signed-in user's own — or, while an admin previews, the
    previewed user's. A previewed role keeps the admin's own records."""
    preview = visibility_preview(request, user)
    if not preview:
        return user, user
    if preview["type"] == "user":
        account = db.get_user(preview["value"])
        if account:
            person = {k: account[k] for k in ("username", "authorization", "name", "job", "location")}
            return person, person
        return user, user
    return user, {"username": "", "authorization": preview["value"]}


def visibility_rules(request: Request, user: dict | None) -> list[dict]:
    """The rules in force — with an unsaved rule being previewed in place of
    the rule it edits (or added, for a new one)."""
    rules = db.list_visibility_rules()
    preview = visibility_preview(request, user)
    draft = preview and preview.get("draft") and db.get_settings().get(f"vis_preview_draft_{user['username'].lower()}")
    if draft:
        rules = [r for r in rules if r["rule_id"] != preview.get("rule_id")]
        rules.append({**json.loads(draft), "rule_id": preview.get("rule_id")})
    return rules


def project_view(request: Request, user: dict | None, project: str) -> visibility.View:
    """What this page view may show of `project`."""
    if not user:
        return visibility.View(project, {})
    _, identity = viewer_of(request, user)
    return visibility.view_for(identity, project, visibility_rules(request, user))


def visibility_context(view: visibility.View, hidden: dict[str, str]) -> dict:
    """What a project page's template needs to leave hidden data out:
    shown('field', …) is False when a field is removed; each page part's
    method (sections); which of the project's pages open (page_links); and
    whether to show the "Some data is restricted" note."""
    return {"shown": lambda *fields: visibility.is_shown(hidden, *fields),
            "sections": {s: view.page(s) for s in visibility.SECTIONS},
            "page_links": {p: view.opens(p) for p in ("calculations", "comparison")},
            "restricted_note": view.restricted}


def merged_row(records: list[dict]) -> dict:
    """A Frame ID's records as one row, in order (Excel upload, quarters
    uploaded on their own, database import — database.all_records), a later
    source's values counting. Two rows of one upload (a file listing the
    Frame ID twice) are not mixed: each quarter comes whole from the row that
    fills more of it, so an emptier second row never blanks out the first."""
    merged: dict = {}
    by_source: dict[str, list[dict]] = {}
    for r in records:
        by_source.setdefault(r.get("source_file") or "", []).append(r["data"])
    for rows in by_source.values():
        one = dict(rows[0])
        for p in {key_period(k) for data in rows[1:] for k in data} - {None}:
            best = max(rows, key=lambda data: sum(1 for k, v in data.items() if key_period(k) == p and clean(v)))
            one = {k: v for k, v in one.items() if key_period(k) != p} | {k: v for k, v in best.items() if key_period(k) == p}
        merged.update(one)
    return merged


def frame_choices(visible: list[dict]) -> list[dict]:
    """Every Frame ID in `visible` (the records this user is assigned to),
    with its establishment name, licence number and the old Frame IDs its
    records were filed under (database._apply_frame_map), for the Frame ID /
    License Number search dropdowns — and, for licence_group, every name and
    licence number it has had and whether only the database import has it."""
    by_frame: dict[str, list[dict]] = {}
    for r in visible:
        by_frame.setdefault(r["frame_id"], []).append(r)
    out = []
    for fid in sorted(by_frame):
        row = merged_row(by_frame[fid])
        out.append({
            "frame_id": fid,
            "old": sorted({r["old_frame_id"] for r in by_frame[fid] if r.get("old_frame_id")}),
            "maps_to": next((r["new_frame_id"] for r in by_frame[fid] if r.get("new_frame_id")), ""),
            "name": latest_text(row, ["ESTABLISHMENT_NAME"]),
            "license": newest_licence(row),
            # every record's, not only the merged row's: a later upload's empty cell never unlinks a Frame ID
            "licenses": set().union(*(frame_licences(r["data"]) for r in by_frame[fid])),
            "names": set().union(*(frame_names(r["data"]) for r in by_frame[fid])),
            "database": all(db.from_database(r) for r in by_frame[fid]),
        })
    return out


def is_licence(value: str) -> bool:
    """Values without a digit or shorter than 5 characters ("0", "-") are not
    licence numbers."""
    return len(value) >= 5 and any(ch.isdigit() for ch in value)


def frame_licences(row: dict) -> set[str]:
    """Every licence number a Frame ID has had, in any quarter (lower-case) —
    an establishment's quarters can carry different ones, e.g. an IN- licence
    in Q2 and a CN- one in Q1, and another Frame ID (a database view's) may use
    either. Only real licence numbers (is_licence) link Frame IDs."""
    found = {text_val(row, p, LICENSE_NUMBER).strip().lower() for p in [*get_periods(row), None]}
    return {v for v in found if is_licence(v)}


def newest_licence(row: dict) -> str:
    """The current licence number: the newest quarter's that is a real one,
    then the row's plain column."""
    for p in reversed(get_periods(row)):
        value = quarter_text(row, p, LICENSE_NUMBER)
        if is_licence(value):
            return value
    return latest_text(row, LICENSE_NUMBER)


def frame_names(row: dict) -> set[str]:
    """Every establishment name a Frame ID has had, in any quarter, as
    compared (normalize_header: case, spaces, punctuation, أ/ا, ة/ه, ى/ي)."""
    return {n for p in [*get_periods(row), None] if (n := normalize_header(text_val(row, p, ["ESTABLISHMENT_NAME"])))}


def same_establishment(a: dict, b: dict) -> bool:
    """Whether two frame_choices entries are one establishment: the admin's
    Frame ID map gives one's old Frame ID the other's new one (kept apart
    when the file has both, database._apply_frame_map), they share a licence
    number, or — when one of them has none (the QES view leaves LIC_NO empty
    for some establishments) and only one of them is the database import's —
    they have had the very same name."""
    if a["frame_id"] == b.get("maps_to") or b["frame_id"] == a.get("maps_to"):
        return True
    if a["licenses"] & b["licenses"]:
        return True
    return (not (a["licenses"] and b["licenses"]) and a["database"] != b["database"]
            and bool(a["names"] & b["names"]))


def license_choices(frame_options: list[dict]) -> list[dict]:
    """Distinct licence numbers among `frame_options`, each with the Frame
    IDs it belongs to, for the License Number search dropdown."""
    by_license: dict[str, list[dict]] = {}
    for f in frame_options:
        if f["license"]:
            by_license.setdefault(f["license"], []).append(f)
    return [{"license": lic, "frames": frames} for lic, frames in sorted(by_license.items())]


templates.env.globals["license_choices"] = license_choices


@app.on_event("startup")
def _warm_up_in_background():
    """Do the one-off work of the first page views right after a restart —
    compile every template (read over the network share) and load each
    survey's records and column lookups — so no user's first click waits on it."""
    def warm():
        for name in templates.env.list_templates():
            templates.get_template(name)
        for survey_type in db.SURVEY_TYPES:
            frame_choices(db.all_records(survey_type))

    threading.Thread(target=warm, daemon=True, name="warm-up").start()


@app.on_event("startup")
def _start_database_auto_refresh():
    db_import.start_auto_refresh()


def resolve_frame(choices: list[dict], frame_id: str, license: str) -> str:
    """The Frame ID to open: the Frame ID dropdown wins; otherwise the first
    one with the licence number picked — its page covers every Frame ID that
    shares the licence anyway (licence_group)."""
    frame_id, license = frame_id.strip(), license.strip()
    if frame_id or not license:
        return frame_id
    hit = (next((c for c in choices if c["license"].strip().lower() == license.lower()), None)
           or next((c for c in choices if license.lower() in c.get("licenses", ())), None))
    return hit["frame_id"] if hit else license  # unknown: fall through to the normal not-found / access-denied path


def search_choices(survey_type: str, frame_options: list[dict]) -> list[dict]:
    """What the Frame ID / License Number search lists offer: the current
    distribution (auth.current_frames) and the Frame IDs the database import
    holds, which are the new ones. frame_options keeps every Frame ID the
    user may open, for licence grouping and remembered searches."""
    current = auth.current_frames(survey_type) | auth.database_frames(survey_type)
    return [f for f in frame_options if f["frame_id"].strip() in current]


def search_frame(request: Request, survey_type: str, frame_options: list[dict], frame_id: str, license: str) -> str:
    """The Frame ID a survey page opens. A search (the Frame ID / License
    Number boxes) wins, and a search with both boxes empty forgets the
    remembered one. Opened without a search — from the menu, Home, or back
    from another tab — it reopens the last Frame ID the user searched, in
    this survey or the other one (QES and FDI share Frame IDs), when this
    survey has it and the user may open it here; else this survey's own
    last one (see remember_frame). An old Frame ID opens its new one (the
    admin's Frame ID map)."""
    if "frame_id" in request.query_params or "license" in request.query_params:
        if not frame_id.strip() and not license.strip():
            request.session.pop("last_frame_id", None)
            request.session["last_frames"] = {k: v for k, v in (request.session.get("last_frames") or {}).items() if k != survey_type}
        return resolve_frame(frame_options, db.new_frame_id(survey_type, frame_id) if frame_id.strip() else frame_id, license)
    openable = {f["frame_id"].strip().lower(): f["frame_id"] for f in frame_options}
    for remembered in (request.session.get("last_frame_id"), (request.session.get("last_frames") or {}).get(survey_type)):
        remembered = remembered and db.new_frame_id(survey_type, remembered)
        if remembered and remembered.strip().lower() in openable:
            return openable[remembered.strip().lower()]
    return ""


def remember_frame(request: Request, survey_type: str, frame_id: str) -> None:
    """Keep the Frame ID just opened for search_frame: as this survey's own
    last one and — when the user asked for it (a search or a link carrying
    it), not when it was only reopened from memory — as the last one
    searched in any survey."""
    if "frame_id" in request.query_params or "license" in request.query_params:
        request.session["last_frame_id"] = frame_id
    request.session["last_frames"] = {**(request.session.get("last_frames") or {}), survey_type: frame_id}


def licence_group(frame_options: list[dict], frame_id: str) -> list[str]:
    """frame_id, then every other Frame ID this user can open that shares a
    licence number with it, in any quarter (frame_licences) — a search for
    one Frame ID shows them all, e.g. a current Frame ID and the older one a
    database view files the same establishment under. A database Frame ID
    without a licence number joins by name instead (same_establishment)."""
    target = frame_id.strip().lower()
    current = next((f for f in frame_options if f["frame_id"].strip().lower() == target), None)
    if not current:
        return [frame_id]
    return [current["frame_id"]] + [f["frame_id"] for f in frame_options
                                    if f is not current and same_establishment(current, f)]


def figure_score(row: dict, period: str, figures: list[list[str]]) -> tuple[int, int]:
    """How fully `row` reported `period`: (non-zero figures, non-empty figures)."""
    values = [text_val(row, period, cols) for cols in figures]
    return sum(1 for v in values if to_num(v)), sum(1 for v in values if v)


def licence_row(visible: list[dict], frame_ids: list[str], figures: list[list[str]]) -> tuple[dict, dict]:
    """One row for every Frame ID in `frame_ids` (from licence_group). The
    first supplies the plain columns (FRAME_ID, ESTABLISHMENT_NAME, ...); each
    quarter is taken whole from the Frame ID that reported the most figures
    for it — ties go to the earlier one — so two submissions are never mixed
    within one quarter. The quarter the database import holds comes from a
    Frame ID the import gives it to, even one whose figures are still empty,
    and never from the Excel upload (database._database_quarters_only): the
    first Frame ID's own imported figures when it has any, so a search shows
    the numbers imported for that Frame ID, whatever another one reported.
    Returns (row, sources): sources maps each quarter, in time order, to
    {"frame_id": where it came from, "also": other Frame IDs that reported
    figures for it too}. Both are empty if none is visible."""
    rows, database_periods = {}, {}
    for fid in frame_ids:
        records = [r for r in visible if r["frame_id"].strip().lower() == fid.strip().lower()]
        if records:
            rows[fid] = merged_row(records)
            database_periods[fid] = {key_period(k) for r in records if db.from_database(r) for k in r["data"]}
    if not rows:
        return {}, {}
    base = next(iter(rows))
    row = dict(rows[base])
    row_periods = {fid: set(get_periods(r)) for fid, r in rows.items()}
    sources = {}
    for p in set().union(*row_periods.values()):
        scores = {}
        for fid, r in rows.items():
            if p in row_periods[fid]:
                imported, reported = p in database_periods[fid], figure_score(r, p, figures)
                scores[fid] = (imported, imported and fid == base and any(reported), *reported)
        owner = max(scores, key=scores.get)  # first of equals wins
        sources[p] = {"frame_id": owner, "also": [f for f, s in scores.items() if f != owner and s[-1]]}
        if owner != base:
            for k in [k for k in row if key_period(k) == p]:
                del row[k]
            row.update((k, v) for k, v in rows[owner].items() if key_period(k) == p)
    return row, {p: sources[p] for p in get_periods(row)}


_all_choices_cache: dict[str, tuple[list, list[dict]]] = {}


def all_choices(survey_type: str) -> list[dict]:
    """frame_choices of all of `survey_type`'s records, whoever may open them."""
    records = db.all_records(survey_type)
    cached = _all_choices_cache.get(survey_type)
    if not cached or cached[0] is not records:
        cached = _all_choices_cache[survey_type] = (records, frame_choices(records))
    return cached[1]


def openable_records(user: dict, survey_type: str) -> list[dict]:
    """The records `user` can search and open: auth.visible_records, plus the
    Frame IDs only the database import has that are one of their
    establishments. The import names no usernames, so the assignment on the
    Excel upload's Frame ID carries over to the establishment's imported one."""
    visible = auth.visible_records(user, survey_type)
    if auth.sees_all_records(user) or not visible:
        return visible
    own = frame_choices(visible)
    mine = {f["frame_id"] for f in own}
    imported = {f["frame_id"] for f in all_choices(survey_type)
                if f["database"] and f["frame_id"] not in mine and any(same_establishment(f, o) for o in own)}
    return visible + [r for r in db.all_records(survey_type) if r["frame_id"] in imported]


def establishment_group(survey_type: str, frame_options: list[dict], frame_id: str) -> tuple[list[str], list[dict]]:
    """The Frame IDs to combine for `frame_id` and the records to read them
    from. A Frame ID the user may open (one of their frame_options) brings in
    every Frame ID that shares a licence number with it — the same
    establishment's other Frame IDs, e.g. the one a database view files its
    current quarter under — even when those are not the user's own; a Frame
    ID they may not open brings in nothing."""
    target = frame_id.strip().lower()
    if not any(f["frame_id"].strip().lower() == target for f in frame_options):
        return [frame_id], []
    return licence_group(all_choices(survey_type), frame_id), db.all_records(survey_type)


def add_record_details(meta: dict, row: dict, visible: list[dict], frame_options: list[dict], frame_ids: list[str],
                       sources: dict, lang: str) -> None:
    """Fill in the Record card's licence number — the current one, from the
    newest quarter of the combined `row`, with any it had before apart — every
    Frame ID this user can open that shares it (with the quarters each one
    supplied), who the Frame ID searched is assigned to, and the supervisor's
    name from the account list."""
    current = next((f for f in frame_options if f["frame_id"] == frame_ids[0]), None)
    meta["license"] = newest_licence(row)
    licences = frame_licences(row) | (current or {}).get("licenses", set())
    meta["earlier_licenses"] = sorted(l.upper() for l in licences - {meta["license"].strip().lower()})
    meta["old_frame_id"] = ", ".join((current or {}).get("old", ()))
    meta["license_frames"] = [{"frame_id": fid, "periods": [p for p, s in sources.items() if s["frame_id"] == fid]}
                              for fid in frame_ids]
    if len(frame_ids) > 1:
        # The auditor, enumerator and supervisor are the searched Frame ID's own,
        # from its current quarter — not those of another Frame ID with the same
        # licence that supplied the combined row's current quarter. A Frame ID
        # only the database import has names no usernames, so what it leaves
        # empty comes from the establishment's other Frame IDs.
        people = [assignment_meta(merged_row([r for r in visible if r["frame_id"].strip().lower() == fid.strip().lower()]), lang)
                  for fid in (frame_ids if current and current["database"] else frame_ids[:1])]
        meta.update({k: next((p[k] for p in people if p[k]), "") for k in people[0]})
    meta["supervisor_name"] = auth.account_name(meta.get("supervisor_username", ""))


def chronological(selected: list[str], available: list[str]) -> list[str]:
    """Selected periods in time order, whatever order the browser sent them."""
    return [p for p in available if p in selected]


def annual_isic_rows(source: str, frame_ids: list[str]) -> list[dict] | None:
    """Last 3 years of {YYYY}_ISIC4 data for these Frame IDs (one licence's,
    from licence_group) from an annual ISIC source (AES/FIS): each year from
    the first Frame ID that has a value for it. None if nothing was ever
    uploaded for any of them."""
    data: dict = {}
    for fid in frame_ids:
        for k, v in db.annual_isic_by_frame(source, fid).items():
            if not clean(data.get(k)):
                data[k] = v
    if not data:
        return None
    series = annual_isic_series(data)[-3:]
    rows = []
    prev = None
    for i, (year, isic4) in enumerate(series):
        changed = i > 0 and isic4 != prev
        rows.append({"year": year, "isic4": isic4, "is_base": i == 0, "changed": changed})
        prev = isic4
    return rows


# ------------------------------------------------------------------ auth ---

@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    if auth.current_user(request):
        return RedirectResponse("/dashboard")
    return RedirectResponse("/login")


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if auth.current_user(request):
        return RedirectResponse("/dashboard")
    return render(request, "login.html", error=None)


@app.post("/login", response_class=HTMLResponse)
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    user = auth.login(username.strip(), password.strip())
    if not user:
        db.add_log(username, "UNKNOWN", "LOGIN_FAILED", "Invalid username or password", client_ip(request))
        return render(request, "login.html", error=i18n.t("invalid_login", get_lang(request)))
    if user.get("suspended"):
        db.add_log(user["username"], user["authorization"], "LOGIN_SUSPENDED", "Account is suspended", client_ip(request))
        return render(request, "login.html", error=i18n.t("account_suspended", get_lang(request)))
    auth.set_session_user(request, user)
    db.add_log(user["username"], user["authorization"], "LOGIN_SUCCESS", "", client_ip(request))
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/logout")
def logout(request: Request):
    user = auth.current_user(request)
    if user:
        db.add_log(user["username"], user["authorization"], "LOGOUT", "", client_ip(request))
    request.session.clear()
    response = RedirectResponse("/login", status_code=303)
    response.headers["Clear-Site-Data"] = '"cache"'
    return response


# ------------------------------------------------------------ departments ---

def home_records(viewer: dict, survey_type: str, view: visibility.View) -> list[dict]:
    """The records of the Frame IDs Home lists for `viewer` (and a
    department's page counts): only the current quarter's assignments, so a
    Frame ID someone else has taken over since an earlier quarter is no
    longer listed as theirs; Admin -> Data visibility's record rules applied."""
    if auth.sees_all_records(viewer):
        # Admins and supervisors: every Frame ID the database import loaded
        # (or, without one, the current distribution).
        shown = auth.all_current_frames(survey_type)
        records = [r for r in auth.visible_records(viewer, survey_type) if r["frame_id"].strip() in shown]
    else:
        current = auth.current_frames(survey_type)  # the current distribution only, not older Frame IDs a database import files under this quarter
        assigned_in = auth.assignment_period(survey_type)  # the current quarter, or the file's newest when it leaves that out
        records = [r for r in auth.visible_records(viewer, survey_type, assigned_in) if r["frame_id"].strip() in current]
    return view.keep_records(records)


def department_entries(request: Request, user: dict, department: str) -> list[dict]:
    """What a department's tab and page (Economic / Social Surveys) show this
    user: each of its surveys with a page that opens for them (Admin -> Data
    visibility), and how many IDs Home lists for them in it — Frame IDs, or
    Sample IDs for a social survey. A survey they have no IDs in is left
    out, and a tab with no survey left (nav_departments). An admin sees every
    survey, with no IDs too, and those still being set up
    (surveys.for_department). Worked out once per request."""
    cache = getattr(request.state, "department_entries", None)
    if cache is None:
        cache = request.state.department_entries = {}
    if department in cache:
        return cache[department]
    viewer, identity = viewer_of(request, user)  # while an admin previews someone, what they would see
    admin = auth.is_admin(identity)
    entries = []
    for survey in surveys.for_department(department, admin=admin):
        if not survey.enabled:
            # Its pages open to admins already when they are built (the registry's admin_pages: LFS).
            entries.append({"survey": survey, "setup": True, "id_field": surveys.id_field(survey.code),
                            "pages": {"calculations": survey.admin_pages, "comparison": survey.admin_pages}})
            continue
        view = project_view(request, user, survey.code)
        if not view.landing():
            continue
        ids = {r["frame_id"] for r in home_records(viewer, survey.code, view)}
        if not ids and not admin:
            continue
        entries.append({"survey": survey, "setup": False, "id_field": surveys.id_field(survey.code),
                        "period": db.current_period(survey.code), "count": len(ids), "ids": sorted(ids),
                        "masked": view.page("home") is not None,  # Home's list hidden or masked: so is its count
                        "pages": {page: view.opens(page) for page in ("calculations", "comparison")}})
    cache[department] = entries
    return entries


def nav_departments(request: Request, user: dict) -> list[dict]:
    """The menu's department tabs: each department with a survey for this
    user (department_entries); for an admin, each with a survey registered.
    `active`: the tab of the page open now (a survey's pages: its department)."""
    parts = request.url.path.strip("/").lower().split("/")
    active = None
    if len(parts) > 1 and parts[0] == "surveys":
        active = parts[1]
    elif len(parts) > 1 and parts[0] in ("survey", "compare") and (department := surveys.department_of(parts[1])):
        active = department.code
    _, identity = viewer_of(request, user)
    admin = auth.is_admin(identity)
    return [{"department": department, "href": f"/surveys/{code}", "active": code == active}
            for code, department in surveys.DEPARTMENTS.items()
            if (surveys.for_department(code, admin=True) if admin else department_entries(request, user, code))]


@app.get("/surveys/{department}", response_class=HTMLResponse)
def department_page(request: Request, department: str):
    """Economic Surveys / Social Surveys: the department's surveys this user
    can open, with their IDs' count (department_entries)."""
    user = require_login(request)
    if not user:
        return RedirectResponse("/login")
    department = department.lower()
    if department not in surveys.DEPARTMENTS:
        return RedirectResponse("/dashboard")
    db.add_log(user["username"], user["authorization"], "DEPARTMENT_VIEW", department, client_ip(request))
    return render(request, "department.html", department=surveys.DEPARTMENTS[department],
                  entries=department_entries(request, user, department))


HOME_IDS_INLINE = 12  # a survey's IDs on Home shown at once up to this many; a longer list shows its count, a search and "Show all"


def latest_update(survey_type: str) -> dict | None:
    """When `survey_type`'s data last came in: the newer of its latest Excel
    upload (the whole file or one quarter) and its latest database import —
    the newest database records, or a later successful run that found
    nothing new, while it has database records. {"time": UTC ISO, "via":
    "upload" | "import"}, or None before either."""
    upload = db.latest_load_time(survey_type, database=False)
    imported = db.latest_load_time(survey_type, database=True)
    status = db_import.status(survey_type) if imported else None
    if status and status.get("ok") and status.get("time", "") > imported:
        imported = status["time"]
    if not upload and not imported:
        return None
    return {"time": imported, "via": "import"} if imported > upload else {"time": upload, "via": "upload"}


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):
    """Home: the signed-in user's access, per department (department_entries,
    so the same surveys as the menu's tabs): each survey with the IDs they
    can open — Frame IDs, or Sample IDs for a social survey —, when its data
    last came in, and why a department's tab is hidden when it has none."""
    user = require_login(request)
    if not user:
        return RedirectResponse("/login")
    # Only the current quarter's assignments: a Frame ID someone else has
    # taken over since an earlier quarter is no longer listed as yours.
    viewer, _ = viewer_of(request, user)  # while an admin previews someone, their Home page
    team = auth.team_members(viewer) if auth.is_controller(viewer) else None
    restricted = any(project_view(request, user, t).restricted for t in db.SURVEY_TYPES)  # Admin -> Data visibility
    departments, access = [], []
    for code, department in surveys.DEPARTMENTS.items():
        registered = surveys.for_department(code, admin=True)
        if not registered:
            continue
        listed = department_entries(request, user, code)
        shown = []
        for entry in listed:
            if entry["setup"]:  # admins only: a survey not switched on yet
                shown.append(entry)
                continue
            t = entry["survey"].code
            view = project_view(request, user, t)
            if not view.opens("home"):
                continue
            masked = view.page("home") == visibility.MASK
            a = {**entry, "type": t, "frame_ids": [] if masked else entry["ids"], "masked": masked,
                 "updated": latest_update(t)}
            shown.append(a)
            access.append(a)
            if team:  # a CONTROLLER's Home page: each employee's Frame IDs this quarter (and from the auditor list)
                assigned_in = auth.assignment_period(t)  # the current quarter, or the file's newest when it leaves that out
                assigned = [(r["frame_id"], auth.assigned_values(r["data"], assigned_in)) for r in home_records(viewer, t, view)]
                for member in team:
                    on_list = auth.listed_frames(t, member["tokens"]) or set()
                    member.setdefault("counts", {})[t] = RESTRICTED if masked else len(
                        {fid for fid, people in assigned if member["tokens"] & people or fid.strip() in on_list})
        departments.append({"department": department, "entries": shown, "tab_hidden": not listed,
                            "id_field": surveys.ID_FIELDS[registered[0].id_field]})  # what its units are known by
    db.add_log(user["username"], user["authorization"], "DASHBOARD_VIEW", "", client_ip(request))
    return render(request, "dashboard.html", home_departments=departments, access=access, team=team,
                  restricted_note=restricted, home_user=viewer, home_ids_inline=HOME_IDS_INLINE)


@app.get("/guide", response_class=HTMLResponse)
def guide(request: Request, tab: str = "qes"):
    user = require_login(request)
    if not user:
        return RedirectResponse("/login")
    db.add_log(user["username"], user["authorization"], "GUIDE_VIEW", tab, client_ip(request))
    tab = RENAMED_TYPES.get(tab.upper(), tab).lower()
    return render(request, "guide.html", guide_tab="fdi" if tab == "fdi" else "qes", departments=surveys.DEPARTMENTS)


# -------------------------------------------------------------- feedback ---

# The largest Feedback upload: every attachment at its limit, plus the answers.
FEEDBACK_MAX_BODY = feedback.MAX_FILES * feedback.MAX_FILE_BYTES + 1024 * 1024


def feedback_closed_for(user: dict) -> bool:
    """The admin closed the Feedback page, and `user` is not an admin."""
    return not feedback.is_open(db.get_settings()) and not auth.is_admin(user)


@app.get("/feedback", response_class=HTMLResponse)
def feedback_form(request: Request):
    """The Feedback page, for every signed-in user — while it is open
    (Admin -> Feedback); when closed, only admins get the form."""
    user = require_login(request)
    if not user:
        return RedirectResponse("/login")
    db.add_log(user["username"], user["authorization"], "FEEDBACK_VIEW", "", client_ip(request))
    ref = request.query_params.get("ref", "")  # after a submission without the page's script
    lang = get_lang(request)
    return render(request, "feedback.html", questions=feedback.QUESTIONS, areas=feedback.AREAS,
                  closed=feedback_closed_for(user),
                  limits={"text": feedback.TEXT_MAX, "files": feedback.MAX_FILES, "bytes": feedback.MAX_FILE_BYTES},
                  message=i18n.t("feedback_thanks", lang).replace("{ref}", ref) if re.fullmatch(r"FB-\d+", ref) else "",
                  error=request.query_params.get("error", ""))


def feedback_reply(request: Request, error: str = "", status: int = 400, ref: str = "", file_errors: list | None = None):
    """The Feedback form's answer: JSON for its script (the form keeps what
    was typed on an error and clears itself on success), else back to the page."""
    lang = get_lang(request)
    if wants_json(request):
        if error:
            return JSONResponse({"ok": False, "error": error, "file_errors": file_errors or []}, status_code=status)
        return JSONResponse({"ok": True, "ref": ref, "message": i18n.t("feedback_thanks", lang).replace("{ref}", ref)})
    return RedirectResponse(f"/feedback?error={quote(error)}" if error else f"/feedback?ref={quote(ref)}", status_code=303)


@app.post("/feedback")
async def feedback_submit(request: Request):
    """Save a Feedback-page submission (multipart/form-data). Every question
    is optional, but not all of them empty. The name, user ID and role come
    from the signed-in account, never from the form. At most
    feedback.MAX_PER_HOUR submissions per user per hour; attachments are
    checked by their content, not just their extension (feedback.check_file)."""
    user = require_login(request)
    if not user:
        if wants_json(request):
            return JSONResponse({"ok": False, "error": "signed_out"}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    lang = get_lang(request)
    if feedback_closed_for(user):
        return feedback_reply(request, i18n.t("feedback_closed", lang), status=403)
    try:
        length = int(request.headers.get("content-length") or 0)
    except ValueError:
        length = 0
    if length > FEEDBACK_MAX_BODY:
        return feedback_reply(request, i18n.t("feedback_error_too_large", lang), status=413)
    since = datetime.utcnow() - timedelta(hours=1)
    if db.feedback_count_since(user["username"], since) >= feedback.MAX_PER_HOUR:
        return feedback_reply(request, i18n.t("feedback_error_rate", lang), status=429)
    try:
        form = await request.form(max_files=feedback.MAX_FILES * 2, max_fields=20)
    except Exception:  # noqa: BLE001 — a malformed or oversized multipart body
        return feedback_reply(request, i18n.t("feedback_error_too_large", lang))
    stored: list[str] = []
    try:
        area = feedback.area_of(form.get("area"))
        answers = {q["field"]: feedback.clean_answer(form.get(q["field"])) for q in feedback.QUESTIONS}
        if any(len(text) > feedback.TEXT_MAX for text in answers.values()):
            return feedback_reply(request, i18n.t("feedback_error_too_long", lang))
        # An empty file box still sends a part with no file name: not an attachment.
        uploads = [f for f in form.getlist("files") if isinstance(f, FormFile) and (f.filename or "").strip()]
        if len(uploads) > feedback.MAX_FILES:
            return feedback_reply(request, i18n.t("feedback_error_too_many", lang))
        checked, file_errors = [], []
        for index, upload in enumerate(uploads):  # index: the file's place in the form's list
            name = feedback.safe_name(upload.filename)
            data = await upload.read(feedback.MAX_FILE_BYTES + 1)
            try:
                ext, content_type = feedback.check_file(upload.filename, data)
            except feedback.FileRejected as exc:
                file_errors.append({"index": index, "name": name, "error": i18n.t(exc.args[0], lang)})
                continue
            checked.append({"original_name": name, "ext": ext, "content_type": content_type, "data": data})
        if file_errors:
            return feedback_reply(request, "; ".join(f"{e['name']}: {e['error']}" for e in file_errors),
                                  file_errors=file_errors)
        if not area and not any(answers.values()) and not checked:
            return feedback_reply(request, i18n.t("feedback_error_empty", lang))
        files = []
        for f in checked:
            stored.append(feedback.store(f["data"], f["ext"]))
            files.append({"original_name": f["original_name"], "stored_name": stored[-1],
                          "content_type": f["content_type"], "size": len(f["data"])})
        ref = db.add_feedback({"user_id": user["username"], "user_name": user.get("name") or user["username"],
                               "role": user["authorization"], "area": area,
                               **{field: text or None for field, text in answers.items()}}, files)
    except Exception:  # noqa: BLE001 — keep no attachment of a submission that was not saved
        feedback.discard(stored)
        return feedback_reply(request, i18n.t("feedback_failed", lang), status=500)
    finally:
        await form.close()
    db.add_log(user["username"], user["authorization"], "FEEDBACK_SUBMITTED", f"{ref} ({len(files)} attachments)",
               client_ip(request))
    return feedback_reply(request, ref=ref)


@app.get("/feedback/files/{stored_name}")
def feedback_attachment(request: Request, stored_name: str, download: str = ""):
    """A feedback attachment — for an admin, or the person who sent it.
    View opens it in the browser (images, PDFs, text); ?download=1 saves it."""
    user = require_login(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    record = db.feedback_file(stored_name) if feedback.STORED_NAME.match(stored_name) else None
    path = feedback.stored_path(stored_name) if record else None
    if not record or not path:
        return PlainTextResponse("Not found", status_code=404)
    if not auth.is_admin(user) and auth.norm_user(record["user_id"]) != auth.norm_user(user["username"]):
        db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", f"/feedback/files ({record['ref']})",
                   client_ip(request))
        return PlainTextResponse("Forbidden", status_code=403)
    db.add_log(user["username"], user["authorization"], "FEEDBACK_FILE_DOWNLOAD" if download else "FEEDBACK_FILE_VIEW",
               record["ref"], client_ip(request))
    return FileResponse(path, media_type=record["content_type"], filename=feedback.download_name(record["original_name"]),
                        content_disposition_type="attachment" if download else "inline",
                        headers={"X-Content-Type-Options": "nosniff"})


# ----------------------------------------------------------------- admin ---

@app.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request):
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", "/admin", client_ip(request))
        return RedirectResponse("/dashboard")
    counts = {t: db.record_count(t) for t in db.SURVEY_TYPES}
    annual_isic_counts = {s: db.record_count(s) for s in db.ANNUAL_ISIC_SOURCES}
    database_counts = {k: db.record_count(k, database=True) for k in db_import.DATASETS}
    db.add_log(user["username"], user["authorization"], "ADMIN_PANEL_VIEW", "", client_ip(request))
    account_users = sorted(
        (_public_user(u) for u in db.list_users()),
        key=lambda account: (account["username"] or "").lower(),
    )
    settings = db.get_settings()
    database = {  # the password itself never goes back to the page
        "url": settings.get("db_url", ""), "user": settings.get("db_user", ""),
        "has_password": bool(settings.get("db_password")), "refresh_minutes": settings.get("refresh_minutes", "0"),
        "quarter": db_import.quarter_setting(settings), "quarters": db_import.quarter_choices(settings.get("db_quarter", "")),
        "row_quarters": db_import.ROW_QUARTERS,
        "datasets": [{"kind": k, "query": settings.get(f"query_{k}", ""), "status": db_import.status(k, settings),
                      "loaded": [p for p in (db.last_load(k, database=False), db.last_load(k, database=True)) if any(p)],
                      "stopped": db_import.import_stopped(k, settings)}
                     for k in db_import.DATASETS],
    }
    database["all_stopped"] = all(d["stopped"] for d in database["datasets"])
    # The open tab, and inside Data the open survey ("" for the database connection) — see admin_tabs.
    open_tab, open_survey = admin_tabs.open_tab(request.query_params, request.headers.get("referer", ""))
    open_part = admin_tabs.open_part(request.query_params, (open_tab, open_survey))  # a survey's files or its rules
    database["by_kind"] = {d["kind"]: d for d in database["datasets"]}
    teams = db.all_teams()
    controllers = []
    names = {u["username"].lower(): u["name"] or u["username"] for u in account_users}
    for c in (u for u in account_users if u["authorization"] == "CONTROLLER"):
        members = teams.get(c["username"].lower(), [])
        team = {m.lower() for m in members}
        candidates = [u for u in account_users if u["authorization"] != "ADMIN" and u["username"].lower() != c["username"].lower()]
        # Members set elsewhere (the Account sheet) that the list would not offer —
        # an admin, or a username without an account — stay listed, so saving keeps them.
        listed = {u["username"].lower() for u in candidates}
        candidates += [{"username": m, "name": names.get(m.lower(), ""), "job": ""} for m in members if m.lower() not in listed]
        controllers.append({**c, "team": team, "team_names": sorted(names.get(m.lower(), m) for m in members),
                            "candidates": sorted(candidates, key=lambda u: (u["username"].lower() not in team,
                                                                          (u["name"] or u["username"]).lower()))})
    return render(request, "admin.html", counts=counts, annual_isic_counts=annual_isic_counts,
                  database_counts=database_counts, database=database,
                  disclaimer_list=[{**d, "lines": disclaimers.lines(d["message"])} for d in db.list_disclaimers()],
                  disclaimer_roles=disclaimers.ROLES, disclaimer_placements=disclaimers.PLACEMENTS,
                  disclaimer_max=disclaimers.MAX_LENGTH,
                  feedback_areas=feedback.AREAS,
                  admin_departments=admin_departments(), open_tab=open_tab, open_survey=open_survey, open_part=open_part,
                  survey_rules={s.code: rules_catalogue.for_survey(s.code, get_lang(request))
                                for s in surveys.surveys(include_disabled=True)},
                  tab_url=admin_tabs.url, tab_filters=admin_tabs.filters(request.query_params),
                  survey_types=db.SURVEY_TYPES,
                  controllers=controllers, assignment_lists={t: assignment_summary(t) for t in db.SURVEY_TYPES},
                  frame_maps={t: frame_map_summary(t) for t in db.SURVEY_TYPES},
                  quarter_uploads={t: db.quarter_uploads(t) for t in db.SURVEY_TYPES},
                  upload_quarters={t: db_import.quarter_choices(kind=t) for t in db.SURVEY_TYPES},
                  users=account_users, user_roles=USER_ROLES, **action_logs_view(request.query_params),
                  **visibility_admin_view(request.query_params, account_users, get_lang(request)),
                  message=request.query_params.get("message"), error=request.query_params.get("error"),
                  section=request.query_params.get("section", ""))


def admin_departments() -> list[dict]:
    """Admin -> Data, per department (survey registry): its surveys' tabs, in
    registry order; its surveys with pages of their own (QES, FDI) and its
    ISIC reference data (AES, FIS) — each with an upload and an import slot —,
    its surveys with a Frame ID map (establishments only, so never a social
    survey's) and those still being set up (LFS), shown as "setup in
    progress" with no slot."""
    return [{"department": department, "tabs": [admin_tabs.survey_code(s.code) for s in listed],
             "surveys": [s.code for s in listed if s.enabled and s.role == surveys.SURVEY],
             "references": [s.code for s in listed if s.enabled and s.role == surveys.REFERENCE],
             "frame_maps": [s.code for s in listed if s.code in FRAME_MAP_TYPES],
             "setup": [s for s in listed if not s.enabled]}
            for department, listed in surveys.by_department(include_disabled=True)]


def survey_being_set_up(kind: str, lang: str) -> str:
    """Why an upload or import of `kind` is refused when it is a registered
    survey not switched on yet; "" for anything else."""
    survey = surveys.get(kind)
    if not survey or survey.enabled:
        return ""
    return i18n.t("admin_setup_refused", lang).replace("{survey}", survey.code)


LOG_DAYS_SHOWN = 30  # one month: the Admin page's Action logs table without a From time; every entry is kept, and the .xlsx download has them all
LOGS_SHOWN = 2000  # the Action logs table's rows at most; the .xlsx download has every match


def with_account_names(logs: list[dict]) -> list[dict]:
    """Each log entry plus its account's display name — empty when the
    username has no account (e.g. a failed login with an unknown name) —,
    and its department and survey ("" for none), worked out from its action
    and details (domain.log_scope)."""
    names = {auth.norm_user(u["username"]): u.get("name") or "" for u in db.list_users()}
    out = []
    for entry in logs:
        department, survey = log_scope.scope(entry.get("action"), entry.get("details"))
        out.append({**entry, "name": names.get(auth.norm_user(entry.get("username")), ""),
                    "department": department, "survey": survey})
    return out


def _uae_box(value: str, end: bool = False) -> tuple[str, str]:
    """A From / To box in UAE time — 2026-11-14T08:30, or a bare date — as
    (the box's value, the logs' UTC time text). To counts up to the end of
    its minute (a bare date: of its day). ("", "") when empty or not a time."""
    value = value.strip()
    try:
        moment, step = datetime.strptime(value, "%Y-%m-%dT%H:%M"), timedelta(minutes=1)
    except ValueError:
        try:
            moment, step = datetime.strptime(value, "%Y-%m-%d"), timedelta(days=1)
        except ValueError:
            return "", ""
        value = f"{value}T{'23:59' if end else '00:00'}"
    utc = moment - db.UAE_TZ.utcoffset(None) + (step if end else timedelta())
    return value, utc.isoformat(timespec="seconds") + "Z"


def log_filter(params) -> dict:
    """The Action logs filter in the query string: which logs (user, or
    system: the database imports); department (or General) and survey, on
    both (domain.log_scope); authorization and username or name (user logs)
    or result (system logs); From / To in UAE time. With the query string
    that repeats it."""
    from_box, start = _uae_box(params.get("log_from", ""))
    to_box, end = _uae_box(params.get("log_to", ""), end=True)
    system = params.get("log_tab", "") == "system"
    department = params.get("log_department", "").strip().lower()
    department = department if department in log_scope.DEPARTMENT_FILTERS else ""
    survey = surveys.get(params.get("log_survey", ""))
    # A survey outside the chosen department is ignored, as the page's list leaves it out then.
    survey = survey.code if survey and department in ("", survey.department) else ""
    result = params.get("log_result", "").strip()
    f = {"tab": "system" if system else "user", "from": from_box, "to": to_box, "start": start, "end": end,
         "role": "" if system else params.get("log_role", "").strip(),
         "user": "" if system else params.get("log_user", "").strip(),
         "department": department, "survey": survey,
         "result": result if system and result in db.IMPORT_RESULTS else ""}
    keys = ("role", "user", "department", "survey", "result", "from", "to")
    f["active"] = any(f[k] for k in keys)
    f["query"] = "&".join((["log_tab=system"] if system else []) + [f"log_{k}={quote(f[k])}" for k in keys if f[k]])
    return f


def filtered_logs(f: dict, limit: int | None = None, days: int | None = None) -> tuple[list[dict], int]:
    """The log entries `f` (log_filter) matches, newest first, with account
    names: the user logs, or the database imports with their result. The
    username box also matches the accounts whose name contains it. Without a
    From time: the last `days` days, if given, else any time."""
    text = normalize_header(f["user"])
    named = [u["username"] for u in db.list_users() if text and text in normalize_header(u.get("name") or "")]
    start = f["start"] or ((datetime.utcnow() - timedelta(days=days)).isoformat(timespec="seconds") + "Z" if days else "")
    keep = None
    if f["department"] or f["survey"]:
        def keep(entry: dict) -> bool:  # what each entry is about is worked out as it is read, not stored
            department, survey = log_scope.scope(entry["action"], entry["details"])
            return f["department"] in ("", department) and f["survey"] in ("", survey)
    rows, total = db.search_logs(f["role"], f["user"], named, start, f["end"], limit,
                                 system=f["tab"] == "system", result=f["result"], keep=keep)
    return with_account_names(rows), total


def action_logs_view(params) -> dict:
    """The Admin page's Action logs card: its filter, the roles, departments
    and surveys it offers (every registered survey, by department) and the
    newest entries it matches (the last LOG_DAYS_SHOWN days without a From
    time)."""
    f = log_filter(params)
    logs, total = filtered_logs(f, LOGS_SHOWN, LOG_DAYS_SHOWN)
    return {"logs": logs, "logs_total": total, "log_filter": f, "log_days": LOG_DAYS_SHOWN,
            "log_roles": sorted(set(db.log_roles()) | ({f["role"]} - {""})),
            "log_departments": surveys.by_department(include_disabled=True)}


def _public_user(user: dict | None) -> dict | None:
    if not user:
        return None
    return {
        "username": user.get("username") or "",
        "authorization": str(user.get("authorization") or "USER").upper(),
        "name": user.get("name") or "",
        "job": user.get("job") or "",
        "location": user.get("location") or "",
        "suspended": bool(user.get("suspended")),
    }


@app.post("/admin/users")
def admin_save_user(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    authorization: str = Form(""),
    name: str = Form(""),
    job: str = Form(""),
    location: str = Form(""),
    original_username: str = Form(""),
):
    """Create one account, or update the account named by original_username."""
    actor = require_login(request)
    if not actor or not auth.is_admin(actor):
        if actor:
            db.add_log(actor["username"], actor["authorization"], "ADMIN_ACCESS_DENIED", "/admin/users", client_ip(request))
        return RedirectResponse("/dashboard")
    username = username.strip()
    original = original_username.strip()
    role = authorization.strip().upper()
    password = password.strip()
    if not username:
        return RedirectResponse(f"/admin?section=users&error={quote('Username is required.')}#users", status_code=303)
    if role not in USER_ROLES:
        return RedirectResponse(
            f"/admin?section=users&error={quote('Authorization must be ' + ', '.join(USER_ROLES[:-1]) + ' or ' + USER_ROLES[-1] + '.')}#users",
            status_code=303,
        )
    try:
        action = db.save_user(
            {
                "username": username,
                "password": password,
                "authorization": role,
                "name": name.strip() or username,
                "job": job.strip(),
                "location": location.strip(),
            },
            original_username=original,
        )
    except ValueError as exc:
        return RedirectResponse(f"/admin?section=users&error={quote(str(exc))}#users", status_code=303)
    saved = db.get_user(username)
    if saved and actor["username"].lower() == (original or username).lower():
        auth.set_session_user(request, saved)
    db.add_log(actor["username"], actor["authorization"], action, username, client_ip(request))
    if saved and actor["username"].lower() == (original or username).lower() and not auth.is_admin(saved):
        return RedirectResponse("/dashboard", status_code=303)
    message = f"User {username} created." if action == "USER_CREATED" else f"User {username} updated."
    return RedirectResponse(f"/admin?section=users&message={quote(message)}#users", status_code=303)


@app.post("/admin/users/suspend")
def admin_suspend_user(request: Request, original_username: str = Form(""), suspended: str = Form("1")):
    """Suspend an account (suspended=1) — it can no longer sign in, and is
    signed out on its next click — or reactivate it (suspended=0)."""
    actor = require_login(request)
    if not actor or not auth.is_admin(actor):
        if actor:
            db.add_log(actor["username"], actor["authorization"], "ADMIN_ACCESS_DENIED", "/admin/users/suspend", client_ip(request))
        return RedirectResponse("/dashboard")
    username = original_username.strip()
    suspend = suspended.strip() != "0"
    if suspend and username.lower() == actor["username"].lower():
        return RedirectResponse(f"/admin?section=users&error={quote('You cannot suspend your own account.')}#users", status_code=303)
    try:
        account = db.set_user_suspended(username, suspend)
    except ValueError as exc:
        return RedirectResponse(f"/admin?section=users&error={quote(str(exc))}#users", status_code=303)
    db.add_log(actor["username"], actor["authorization"], "USER_SUSPENDED" if suspend else "USER_REACTIVATED",
               account["username"], client_ip(request))
    message = f"User {account['username']} {'suspended' if suspend else 'reactivated'}."
    return RedirectResponse(f"/admin?section=users&message={quote(message)}#users", status_code=303)


@app.post("/admin/users/remove")
def admin_remove_user(request: Request, original_username: str = Form("")):
    """Delete an account for good, and take it out of every controller team."""
    actor = require_login(request)
    if not actor or not auth.is_admin(actor):
        if actor:
            db.add_log(actor["username"], actor["authorization"], "ADMIN_ACCESS_DENIED", "/admin/users/remove", client_ip(request))
        return RedirectResponse("/dashboard")
    username = original_username.strip()
    if username.lower() == actor["username"].lower():
        return RedirectResponse(f"/admin?section=users&error={quote('You cannot remove your own account.')}#users", status_code=303)
    try:
        account = db.delete_user(username)
    except ValueError as exc:
        return RedirectResponse(f"/admin?section=users&error={quote(str(exc))}#users", status_code=303)
    db.add_log(actor["username"], actor["authorization"], "USER_REMOVED",
               f"{account['username']} ({account['authorization']}, {account['name'] or '-'})", client_ip(request))
    return RedirectResponse(f"/admin?section=users&message={quote('User ' + account['username'] + ' removed.')}#users", status_code=303)


@app.post("/admin/controllers/{controller}")
def admin_save_team(request: Request, controller: str, members: list[str] = Form(default=[])):
    """Set which employees a CONTROLLER oversees — they then see exactly the
    Frame IDs assigned to those employees (auth.team_tokens)."""
    actor = require_login(request)
    if not actor or not auth.is_admin(actor):
        if actor:
            db.add_log(actor["username"], actor["authorization"], "ADMIN_ACCESS_DENIED", f"/admin/controllers/{controller}", client_ip(request))
        return RedirectResponse("/dashboard")
    account = db.get_user(controller)
    if not account or str(account["authorization"]).upper() != "CONTROLLER":
        return RedirectResponse(f"/admin?section=controllers&error={quote(controller + ' is not a CONTROLLER account.')}#controllers", status_code=303)
    team = db.set_team(account["username"], members)
    db.add_log(actor["username"], actor["authorization"], "CONTROLLER_TEAM_SAVED",
               f"{account['username']}: {', '.join(team) or '(none)'}", client_ip(request))
    message = f"{account['name'] or account['username']}: {len(team)} employee{'s' if len(team) != 1 else ''} saved."
    return RedirectResponse(f"/admin?section=controllers&message={quote(message)}#controllers", status_code=303)


@app.get("/admin/logs/export.xlsx")
def download_logs_export(request: Request):
    """Admin-only activity-log export, oldest first: every entry ever
    recorded or, with the Action logs filter or from the System logs, every
    entry it matches (any time without a From time)."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", "/admin/logs/export.xlsx", client_ip(request))
        return RedirectResponse("/dashboard")
    f = log_filter(request.query_params)
    some = f["active"] or f["tab"] == "system"
    logs = filtered_logs(f)[0][::-1] if some else with_account_names(db.all_logs())
    content = build_logs_workbook(logs)
    db.add_log(user["username"], user["authorization"], "LOGS_EXPORTED",
               str(len(logs)) + (f" / {f['query']}" if some else ""), client_ip(request))
    return StreamingResponse(
        iter([content]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="activity_logs.xlsx"'},
    )


IMPORT_HISTORY_SHOWN = 500  # the history page's table; the .xlsx download has every match


def _history_survey(survey: str) -> str:
    return survey.upper() if survey.upper() in db_import.DATASETS else ""


def history_frame_ids(frames: list[dict], name: str, license: str) -> set[str]:
    """The Frame IDs, old ones too, of the `frames` (frame_choices) whose
    establishment name and licence number contain `name` and `license` (an
    empty one matches any), with the database's Frame IDs of those
    establishments: the history holds the database part's Frame IDs, and a
    view's row can lack the licence number (same_establishment)."""
    wanted_name, wanted_license = normalize_header(name), license.lower()
    hits = [f for f in frames
            if (not wanted_name or any(wanted_name in n for n in f["names"]))
            and (not wanted_license or any(wanted_license in lic for lic in (*f["licenses"], f["license"].lower())))]
    linked = [f for f in frames if f["database"] and any(same_establishment(f, h) for h in hits)]
    return {fid for f in hits + linked for fid in (f["frame_id"], *f["old"])}


def history_search(survey: str, frame_id: str, name: str, license: str, limit: int | None = None) -> tuple[list[dict], int]:
    """db.import_history for the page's search boxes, each entry with its
    establishment's name and licence number. The history holds only Frame
    IDs, so these come from the data loaded now: a Frame ID no longer in it
    has neither, and only its Frame ID finds it."""
    frames = [f for s in db.SURVEY_TYPES for f in all_choices(s)]
    only = history_frame_ids(frames, name, license) if name or license else None
    entries, total = db.import_history(survey, frame_id, limit, only)
    by_id: dict[str, dict] = {}
    for f in frames:
        for fid in (f["frame_id"], *f["old"]):
            by_id.setdefault(fid, f)
    return [{**e, "name": by_id.get(e["frame_id"], {}).get("name", ""),
             "license": by_id.get(e["frame_id"], {}).get("license", "")} for e in entries], total


def visible_history(request: Request, user: dict, entries: list[dict]) -> list[dict]:
    """The import history without what a data-visibility rule that includes
    admins hides from this admin (visibility.View.mask_history)."""
    views = {s: project_view(request, user, s) for s in {e["survey"] for e in entries}}
    return [shown for e in entries for shown in views[e["survey"]].mask_history([e])]


@app.get("/admin/import-history", response_class=HTMLResponse)
def admin_import_history(request: Request, survey: str = "", frame_id: str = "", name: str = "", license: str = ""):
    """Admin only: what each database import changed — per Frame ID, when new
    or changed values came in (UAE time) and which, old -> new. Searched by
    Frame ID, establishment name or licence number."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", "/admin/import-history", client_ip(request))
        return RedirectResponse("/dashboard")
    survey, frame_id, name, license = _history_survey(survey), frame_id.strip(), name.strip(), license.strip()
    entries, total = history_search(survey, frame_id, name, license, IMPORT_HISTORY_SHOWN)
    entries = visible_history(request, user, entries)
    db.add_log(user["username"], user["authorization"], "IMPORT_HISTORY_VIEW",
               " ".join(f for f in (survey, frame_id, name, license) if f), client_ip(request))
    return render(request, "import_history.html", entries=entries, total=total, survey=survey, frame_id=frame_id,
                  name=name, license=license, survey_groups=surveys.by_department(),
                  back=admin_tabs.url(admin_tabs.DATA, admin_tabs.survey_code(survey)))


@app.get("/admin/import-history.xlsx")
def download_import_history(request: Request, survey: str = "", frame_id: str = "", name: str = "", license: str = ""):
    """Admin only: the database import history (with the page's filters) as
    an Excel file, one row per changed value."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", "/admin/import-history.xlsx", client_ip(request))
        return RedirectResponse("/dashboard")
    entries, total = history_search(_history_survey(survey), frame_id.strip(), name.strip(), license.strip())
    entries = visible_history(request, user, entries)
    content = build_import_history_workbook(entries)
    db.add_log(user["username"], user["authorization"], "IMPORT_HISTORY_EXPORTED", str(total), client_ip(request))
    return StreamingResponse(
        iter([content]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="database_import_history.xlsx"'},
    )


@app.get("/admin/users/export.xlsx")
def download_users_export(request: Request):
    """Admin-only export of every user account, in the Admin page's order
    and columns (no passwords)."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", "/admin/users/export.xlsx", client_ip(request))
        return RedirectResponse("/dashboard")
    users = sorted((_public_user(u) for u in db.list_users()), key=lambda account: (account["username"] or "").lower())
    teams = db.all_teams()
    for u in users:  # a CONTROLLER's employees, in the form the Account sheet's Employees column takes
        u["employees"] = ", ".join(teams.get(u["username"].lower(), [])) if u["authorization"] == "CONTROLLER" else ""
        u["status"] = "Suspended" if u["suspended"] else "Active"
    content = build_users_workbook(users)
    db.add_log(user["username"], user["authorization"], "USERS_EXPORTED", str(len(users)), client_ip(request))
    return StreamingResponse(
        iter([content]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="users.xlsx"'},
    )


@app.get("/admin/variables/{survey_type}.xlsx")
def download_variable_reference(request: Request, survey_type: str):
    """Admin-only technical variable reference: every column the app looks
    for, the label auditors see, a description, and calc/comparison usage."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", f"/admin/variables/{survey_type}.xlsx", client_ip(request))
        return RedirectResponse("/dashboard")
    survey_type = survey_type.upper()
    if survey_type not in db.SURVEY_TYPES:
        return RedirectResponse("/admin?error=Unknown+survey+type", status_code=303)
    content = variable_reference.build_workbook(survey_type)
    db.add_log(user["username"], user["authorization"], "VARIABLE_REFERENCE_DOWNLOADED", survey_type, client_ip(request))
    filename = f"{survey_type}_variables.xlsx"
    return StreamingResponse(
        iter([content]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# The Frame ID map (old -> new) is for establishments only (survey registry).
FRAME_MAP_TYPES = [t for t in db.SURVEY_TYPES if surveys.uses_frame_map(t)]
UPLOAD_KINDS = {*db.SURVEY_TYPES, *db.ANNUAL_ISIC_SOURCES, "ACCOUNTS", *(f"ASSIGN_{t}" for t in db.SURVEY_TYPES),
                *(f"MAP_{t}" for t in FRAME_MAP_TYPES)}


def frame_map_summary(survey_type: str) -> dict | None:
    """The Admin page's view of a survey's Frame ID map (None without one):
    how many of its old Frame IDs the data files records under, those it
    does not, and old Frame IDs kept apart because the data also has their
    new one (database._apply_frame_map)."""
    rows = db.frame_map_rows(survey_type)
    if not rows:
        return None
    stored = db.stored_frame_ids(survey_type)
    return {
        "meta": json.loads(db.get_settings().get(f"frame_map_{survey_type}") or "{}"),
        "pairs": len(rows),
        "found": sum(1 for r in rows if r["old_id"].strip() in stored),
        "not_in_data": sorted(r["old_id"] for r in rows if r["old_id"].strip() not in stored),
        "both": sorted({r["frame_id"] for r in db.all_records(survey_type) if r.get("new_frame_id")}),
    }


def frame_map_redirect(message: str = "", error: str = "") -> RedirectResponse:
    text = f"message={quote(message)}" if message else f"error={quote(error)}"
    return RedirectResponse(f"/admin?section=framemap&{text}#framemap", status_code=303)


def assignment_summary(survey_type: str) -> dict | None:
    """The Admin page's view of a survey's auditor list (None without one):
    each auditor's Frame IDs, and what does not line up with the data or the
    accounts."""
    rows = db.assignments(survey_type)
    if rows is None:
        return None
    users = db.list_users()
    accounts = {auth.norm_user(u["username"]) for u in users} | {auth.norm_user(u["name"]) for u in users if u.get("name")}
    by_auditor: dict[str, dict] = {}
    for r in rows:
        a = by_auditor.setdefault(r["username"].lower(), {"username": r["username"], "name": r["name"], "frames": set()})
        a["frames"].add(r["frame_id"])
    auditors = sorted(by_auditor.values(), key=lambda a: (a["name"] or a["username"]).lower())
    listed = {r["frame_id"].strip() for r in rows}
    in_data = {r["frame_id"].strip() for r in db.all_records(survey_type)}
    owners = Counter(r["frame_id"] for r in rows)
    return {
        "meta": json.loads(db.get_settings().get(f"assignments_{survey_type}") or "{}"),
        "auditors": auditors,
        "frames": len(listed),
        "not_in_data": sorted(listed - in_data),
        "unassigned": len(in_data - listed),
        "no_account": [a for a in auditors if auth.norm_user(a["username"]) not in accounts
                       and auth.norm_user(a["name"]) not in accounts],
        "shared": sorted(f for f, n in owners.items() if n > 1),
    }


def assignments_redirect(message: str = "", error: str = "") -> RedirectResponse:
    text = f"message={quote(message)}" if message else f"error={quote(error)}"
    return RedirectResponse(f"/admin?section=assignments&{text}#assignments", status_code=303)


def upload_quarter(kind: str, quarter: str) -> str:
    """The quarter a QES / FDI file is uploaded as ("" for every quarter in
    it); ValueError for anything but Q#_YYYY."""
    quarter = (quarter or "").strip().upper()
    if quarter and (kind not in db.SURVEY_TYPES or not re.fullmatch(r"Q[1-4]_\d{4}", quarter)):
        raise ValueError("Unknown quarter.")
    if quarter and db_import.fit_quarter(kind, quarter) != quarter:
        raise ValueError(f"{kind} has no {period_label(quarter)}: it is collected in "
                         + ", ".join(f"Q{q}" for q in db_import.survey_quarters(kind)) + " only.")
    return quarter


def unknown_upload(request: Request, kind: str) -> RedirectResponse:
    """Back to Admin when there is no upload slot for `kind`, saying why for a
    survey still being set up."""
    refused = survey_being_set_up(kind, get_lang(request))
    return RedirectResponse(f"/admin?error={quote(refused)}" if refused else "/admin?error=Unknown+upload+type",
                            status_code=303)


@app.post("/admin/upload/{kind}/preview")
async def upload_preview(request: Request, kind: str, file: UploadFile = File(...), quarter: str = Form("")):
    """Step 1: stash the file and let the admin pick which sheet to import.
    For QES / FDI, `quarter` uploads it as that quarter alone (rows_for_quarter)."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", f"/admin/upload/{kind}/preview", client_ip(request))
        return RedirectResponse("/dashboard")
    kind = kind.upper()
    if kind not in UPLOAD_KINDS:
        return unknown_upload(request, kind)
    content = await file.read()
    try:
        quarter = upload_quarter(kind, quarter)
        names = excel_utils.sheet_names(content)
        token = tempstore.save(content, file.filename)
        return render(request, "choose_sheet.html", kind=kind, token=token,
                      filename=file.filename, sheet_names=names, quarter=quarter,
                      back=admin_tabs.url(*admin_tabs.for_upload(kind)))
    except Exception as exc:  # noqa: BLE001
        return RedirectResponse(f"/admin?error=Could+not+read+file:+{exc}", status_code=303)


@app.post("/admin/upload/{kind}/quarter/{quarter}/remove")
def remove_quarter_upload(request: Request, kind: str, quarter: str):
    """Remove one quarter's own upload: that quarter shows the whole-file upload's columns again."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED",
                       f"/admin/upload/{kind}/quarter/{quarter}/remove", client_ip(request))
        return RedirectResponse("/dashboard")
    kind = kind.upper()
    try:
        quarter = upload_quarter(kind, quarter)
    except ValueError as exc:
        return RedirectResponse(f"/admin?error={quote(str(exc))}", status_code=303)
    removed = db.remove_quarter_records(kind, quarter)
    db.add_log(user["username"], user["authorization"], f"{kind}_QUARTER_UPLOAD_REMOVED",
               f"{quarter} / {removed} records", client_ip(request))
    return RedirectResponse("/admin?message=" + quote(f"{kind} {period_label(quarter)}: its own upload removed "
                                                      f"({removed} records)"), status_code=303)


@app.post("/admin/upload/{kind}/confirm")
def upload_confirm(request: Request, kind: str, token: str = Form(...), sheet: str = Form(default="__ALL__"),
                   quarter: str = Form("")):
    """Step 2: import the chosen sheet (or all sheets) from the stashed file —
    for QES / FDI with `quarter`, as that quarter alone, in place of its
    previous one-quarter upload only."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", f"/admin/upload/{kind}/confirm", client_ip(request))
        return RedirectResponse("/dashboard")
    kind = kind.upper()
    if kind not in UPLOAD_KINDS:
        return unknown_upload(request, kind)
    loaded = tempstore.load(token)
    if not loaded:
        return RedirectResponse("/admin?error=Upload+expired,+please+try+again", status_code=303)
    content, filename = loaded
    try:
        if kind == "ACCOUNTS":
            users = excel_utils.parse_account_sheet(content, sheet)
            if not users or not any(u["authorization"] == "ADMIN" for u in users):
                raise ValueError("Include at least one ADMIN account in the Account sheet.")
            db.replace_users(users)
            for u in users:  # an Employees column, when the sheet has one, sets each CONTROLLER's team
                if u["authorization"] == "CONTROLLER" and u.get("employees") is not None:
                    db.set_team(u["username"], u["employees"])
            db.add_log(user["username"], user["authorization"], "AUTH_FILE_LOADED", f"{filename} / sheet: {sheet}", client_ip(request))
            msg = f"Account+database+loaded+({len(users)}+users)"
        elif kind.startswith("ASSIGN_"):
            survey = kind.removeprefix("ASSIGN_")
            entries = excel_utils.parse_assignment_sheet(content, sheet)
            db.replace_assignments(survey, entries, {"file": filename, "sheet": sheet, "by": user["username"]})
            s = assignment_summary(survey)
            notes = [f"{len(s['not_in_data'])} of its Frame IDs are not in the {survey} data" if s["not_in_data"] else "",
                     f"{s['unassigned']} {survey} Frame IDs are in nobody's list" if s["unassigned"] else "",
                     f"{len(s['no_account'])} auditors have no account" if s["no_account"] else ""]
            message = f"{survey} auditor list loaded: {len(s['auditors'])} auditors, {s['frames']} Frame IDs" + "".join(f"; {n}" for n in notes if n)
            db.add_log(user["username"], user["authorization"], f"{survey}_ASSIGNMENTS_UPLOADED",
                       f"{filename} / sheet: {sheet} / {message}", client_ip(request))
            return assignments_redirect(message=message)
        elif kind.startswith("MAP_"):
            survey = kind.removeprefix("MAP_")
            pairs, conflicts = excel_utils.parse_frame_map_sheet(content, sheet)
            db.replace_frame_map(survey, pairs, {"file": filename, "sheet": sheet, "by": user["username"],
                                                 "conflicts": conflicts})
            s = frame_map_summary(survey)
            message = (f"{survey} Frame ID map loaded: {s['pairs']} old Frame IDs, {s['found']} of them in the data"
                       + (f"; {len(conflicts)} old Frame IDs listed with two new ones (the first row counts)" if conflicts else ""))
            db.add_log(user["username"], user["authorization"], f"{survey}_FRAME_MAP_UPLOADED",
                       f"{filename} / sheet: {sheet} / {message}", client_ip(request))
            return frame_map_redirect(message=message)
        else:
            quarter = upload_quarter(kind, quarter)
            rows, notes = (excel_utils.rows_for_quarter(content, sheet, quarter) if quarter
                           else excel_utils.rows_for_survey(content, sheet))
            if not rows:
                raise ValueError("No records were imported. Make sure the sheet has a Frame ID / FRAME_ID column.")
            if surveys.uses_frame_map(kind) and (renamed := sum(1 for r in rows if db.row_new_frame_id(r["frame_id"], r["data"]))):
                notes.append(f"{renamed} rows also give a new Frame ID (e.g. Q2_2026_FRAME_ID): they show under it, "
                             f"and their old Frame ID still finds them")
            if quarter:
                # One quarter alone: replaces that quarter's previous own upload, and that
                # quarter of the whole-file upload (database._quarter_uploads_first).
                count = db.replace_quarter_records(kind, quarter, rows, filename)
                label = f"{kind} {period_label(quarter)}"
                action = f"{kind}_QUARTER_UPLOADED"
            else:
                # While the dataset has a database query, the upload holds the other
                # quarters: it replaces only the Excel part (database.replace_records).
                # Either way it replaces the quarters uploaded on their own too.
                if own := [u["quarter"] for u in db.quarter_uploads(kind)]:
                    notes.append(f"it replaces the quarters uploaded on their own too ({', '.join(own)})")
                keep = bool(db.get_settings().get(f"query_{kind}", "").strip())
                count = db.replace_records(kind, rows, filename, keep_database=keep)
                label, action = kind, f"{kind}_DATA_UPLOADED"
            if db.record_count(kind, database=True):
                notes.append(f"the database import's {db.record_count(kind, database=True)} records are kept, "
                             "and replace the Excel values for the quarter they hold")
            db.add_log(user["username"], user["authorization"], action,
                       f"{filename} / sheet: {sheet}" + (f" / quarter: {quarter}" if quarter else "")
                       + f" / records: {count}" + "".join(f" / {n}" for n in notes), client_ip(request))
            msg = quote(f"{label}: {count} records loaded" + "".join(f"; {n}" for n in notes))
        return RedirectResponse(f"/admin?message={msg}", status_code=303)
    except Exception as exc:  # noqa: BLE001
        return RedirectResponse(f"/admin?error={exc}", status_code=303)
    finally:
        tempstore.delete(token)


@app.post("/admin/assignments/{survey_type}/clear")
def admin_clear_assignments(request: Request, survey_type: str):
    """Remove a survey's auditor list: the data's assignment columns decide again."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", f"/admin/assignments/{survey_type}/clear", client_ip(request))
        return RedirectResponse("/dashboard")
    survey_type = survey_type.upper()
    if survey_type not in db.SURVEY_TYPES:
        return assignments_redirect(error="Unknown survey.")
    db.clear_assignments(survey_type)
    db.add_log(user["username"], user["authorization"], f"{survey_type}_ASSIGNMENTS_REMOVED", "", client_ip(request))
    return assignments_redirect(message=f"{survey_type} auditor list removed: the data's assignment columns decide again.")


@app.post("/admin/frame-map/{survey_type}/clear")
def admin_clear_frame_map(request: Request, survey_type: str):
    """Remove a survey's Frame ID map: records show under the Frame IDs they are filed under again."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", f"/admin/frame-map/{survey_type}/clear", client_ip(request))
        return RedirectResponse("/dashboard")
    survey_type = survey_type.upper()
    if survey_type not in db.SURVEY_TYPES:
        return frame_map_redirect(error="Unknown survey.")
    db.clear_frame_map(survey_type)
    db.add_log(user["username"], user["authorization"], f"{survey_type}_FRAME_MAP_REMOVED", "", client_ip(request))
    return frame_map_redirect(message=f"{survey_type} Frame ID map removed: records show under the Frame IDs the data files them under.")


@app.get("/admin/assignments/{survey_type}.xlsx")
def download_assignments(request: Request, survey_type: str):
    """A survey's current auditor list, in the layout it is uploaded in."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", f"/admin/assignments/{survey_type}.xlsx", client_ip(request))
        return RedirectResponse("/dashboard")
    survey_type = survey_type.upper()
    summary = assignment_summary(survey_type) if survey_type in db.SURVEY_TYPES else None
    if not summary:
        return assignments_redirect(error=f"{survey_type} has no auditor list.")
    db.add_log(user["username"], user["authorization"], f"{survey_type}_ASSIGNMENTS_DOWNLOADED", "", client_ip(request))
    return StreamingResponse(
        iter([build_assignments_workbook(summary["auditors"])]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{survey_type}_auditor_assignments.xlsx"'},
    )


def database_redirect(message: str = "", error: str = "") -> RedirectResponse:
    text = f"message={quote(message)}" if message else f"error={quote(error)}"
    return RedirectResponse(f"/admin?section=database&{text}#database", status_code=303)


def admin_only(request: Request, path: str, api: bool = False) -> tuple[dict | None, JSONResponse | RedirectResponse | None]:
    """(the signed-in admin, None), or (None, the answer for anyone else:
    401/403 for a page's script or an `api` endpoint, else a redirect) —
    logging a refused user."""
    user = require_login(request)
    if user and auth.is_admin(user):
        return user, None
    if user:
        db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", path, client_ip(request))
    if api or wants_json(request):
        return None, JSONResponse({"ok": False, "error": "forbidden" if user else "signed_out"},
                                  status_code=403 if user else 401)
    return None, RedirectResponse("/dashboard" if user else "/login", status_code=303)


def disclaimers_redirect(message: str = "", error: str = "", anchor: str = "disclaimers") -> RedirectResponse:
    text = f"message={quote(message)}" if message else f"error={quote(error)}"
    return RedirectResponse(f"/admin?section=disclaimers&{text}#{anchor}", status_code=303)


def save_disclaimer_form(request: Request, disclaimer_id: int | None, message: str, roles: list[str],
                         placement: str, active: str) -> RedirectResponse:
    """Add (no id) or change a disclaimer from its Admin form."""
    user, refused = admin_only(request, "/admin/disclaimers")
    if refused:
        return refused
    lang = get_lang(request)
    anchor = f"disclaimer-{disclaimer_id}" if disclaimer_id else "disclaimer-new"
    try:
        entry = disclaimers.prepare(message, roles, placement, active == "1")
    except disclaimers.DisclaimerError as exc:
        return disclaimers_redirect(error=i18n.t(exc.args[0], lang), anchor=anchor)
    saved = db.save_disclaimer(entry, user["username"], disclaimer_id)
    if saved is None:
        return disclaimers_redirect(error=i18n.t("disclaimer_error_not_found", lang))
    db.add_log(user["username"], user["authorization"], "DISCLAIMER_ADDED" if disclaimer_id is None else "DISCLAIMER_SAVED",
               f"#{saved}: {entry['placement']}, {','.join(entry['roles'])}, {'on' if entry['active'] else 'off'}",
               client_ip(request))
    return disclaimers_redirect(i18n.t("disclaimer_added" if disclaimer_id is None else "disclaimer_saved", lang),
                                anchor=f"disclaimer-{saved}")


@app.post("/admin/disclaimers")
def admin_add_disclaimer(request: Request, message: str = Form(""), roles: list[str] = Form(default=[]),
                         placement: str = Form("all"), active: str = Form("0")):
    """Admin -> Disclaimers: add one."""
    return save_disclaimer_form(request, None, message, roles, placement, active)


@app.post("/admin/disclaimers/{disclaimer_id}")
def admin_save_disclaimer(request: Request, disclaimer_id: int, message: str = Form(""),
                          roles: list[str] = Form(default=[]), placement: str = Form("all"), active: str = Form("0")):
    """Admin -> Disclaimers: change one (message, roles, pages, on / off)."""
    return save_disclaimer_form(request, disclaimer_id, message, roles, placement, active)


@app.post("/admin/disclaimers/{disclaimer_id}/delete")
def admin_delete_disclaimer(request: Request, disclaimer_id: int):
    user, refused = admin_only(request, "/admin/disclaimers")
    if refused:
        return refused
    lang = get_lang(request)
    if not db.delete_disclaimer(disclaimer_id):
        return disclaimers_redirect(error=i18n.t("disclaimer_error_not_found", lang))
    db.add_log(user["username"], user["authorization"], "DISCLAIMER_DELETED", f"#{disclaimer_id}", client_ip(request))
    return disclaimers_redirect(i18n.t("disclaimer_deleted", lang))


# ----------------------------------------------------- admin: data visibility ---

def visibility_redirect(message: str = "", error: str = "", edit: int | None = None) -> RedirectResponse:
    text = f"message={quote(message)}" if message else f"error={quote(error)}"
    return RedirectResponse(f"/admin?section=visibility&{text}{f'&vis_edit={edit}' if edit else ''}#visibility",
                            status_code=303)


async def visibility_form(request: Request) -> dict[str, list[str]]:
    """The rule form's fields, each as the list of values sent (ticked boxes)."""
    form = await request.form()
    return {key: [v for v in form.getlist(key) if isinstance(v, str)] for key in form.keys()}


def visibility_rule_from(form: dict) -> dict:
    """A checked rule from the form; visibility.VisibilityError if it is not one."""
    return visibility.prepare(form, db.SURVEY_TYPES, [u["username"] for u in db.list_users()])


def visibility_log(user: dict, request: Request, action: str, rule_id: int, rule: dict | None, lang: str = "en",
                   switched: str = "") -> None:
    """Log a rule change: "#3: <summary>", or for a switch on or off, `switched`
    ("#3: QES · on"). Either way the details start with the rule's project,
    so the Action logs place the entry under its survey (domain.log_scope)."""
    details = f"#{rule_id}" + (f": {visibility.describe(rule, lang)['summary']}" if rule else f": {switched}" if switched else "")
    db.add_log(user["username"], user["authorization"], action, details, client_ip(request))


@app.post("/admin/visibility")
async def admin_add_visibility_rule(request: Request):
    """Admin -> Data visibility: add a rule."""
    return await save_visibility_form(request, None)


@app.post("/admin/visibility/{rule_id:int}")
async def admin_save_visibility_rule(request: Request, rule_id: int):
    """Admin -> Data visibility: change a rule."""
    return await save_visibility_form(request, rule_id)


async def save_visibility_form(request: Request, rule_id: int | None):
    user, refused = admin_only(request, "/admin/visibility")
    if refused:
        return refused
    lang = get_lang(request)
    try:
        rule = visibility_rule_from(await visibility_form(request))
    except visibility.VisibilityError as exc:
        return visibility_redirect(error=i18n.t(exc.args[0], lang), edit=rule_id)
    saved = db.save_visibility_rule(rule, user, rule_id)
    if saved is None:
        return visibility_redirect(error=i18n.t("vis_error_not_found", lang))
    visibility_log(user, request, "VISIBILITY_RULE_ADDED" if rule_id is None else "VISIBILITY_RULE_SAVED", saved, rule)
    return visibility_redirect(i18n.t("vis_added" if rule_id is None else "vis_saved", lang).replace("{id}", str(saved)))


@app.post("/admin/visibility/{rule_id:int}/duplicate")
def admin_duplicate_visibility_rule(request: Request, rule_id: int):
    """A copy of a rule, switched off, opened for editing."""
    user, refused = admin_only(request, "/admin/visibility")
    if refused:
        return refused
    lang = get_lang(request)
    rule = db.get_visibility_rule(rule_id)
    if not rule:
        return visibility_redirect(error=i18n.t("vis_error_not_found", lang))
    copy = {**rule, "is_active": False}
    new_id = db.save_visibility_rule(copy, user, action="duplicate")
    visibility_log(user, request, "VISIBILITY_RULE_DUPLICATED", new_id, copy)
    return visibility_redirect(i18n.t("vis_duplicated", lang).replace("{id}", str(rule_id)).replace("{new}", str(new_id)),
                               edit=new_id)


@app.post("/admin/visibility/{rule_id:int}/active")
def admin_switch_visibility_rule(request: Request, rule_id: int, on: str = Form("1")):
    """Turn a rule on or off."""
    user, refused = admin_only(request, "/admin/visibility")
    if refused:
        return refused
    lang = get_lang(request)
    rule = db.get_visibility_rule(rule_id)
    if not rule:
        return visibility_redirect(error=i18n.t("vis_error_not_found", lang))
    active = on == "1"
    db.save_visibility_rule({**rule, "is_active": active}, user, rule_id, action="activate" if active else "deactivate")
    visibility_log(user, request, "VISIBILITY_RULE_ON" if active else "VISIBILITY_RULE_OFF", rule_id, None,
                   switched=f"{rule['project_id']} · {'on' if active else 'off'}")
    return visibility_redirect(i18n.t("vis_turned_on" if active else "vis_turned_off", lang).replace("{id}", str(rule_id)))


@app.post("/admin/visibility/{rule_id:int}/delete")
def admin_delete_visibility_rule(request: Request, rule_id: int):
    user, refused = admin_only(request, "/admin/visibility")
    if refused:
        return refused
    lang = get_lang(request)
    rule = db.get_visibility_rule(rule_id)
    if not rule or not db.delete_visibility_rule(rule_id, user):
        return visibility_redirect(error=i18n.t("vis_error_not_found", lang))
    visibility_log(user, request, "VISIBILITY_RULE_DELETED", rule_id, rule)
    return visibility_redirect(i18n.t("vis_deleted", lang).replace("{id}", str(rule_id)))


def _draft_key(user: dict) -> str:
    return f"vis_preview_draft_{user['username'].lower()}"


@app.post("/admin/visibility/preview")
async def admin_start_visibility_preview(request: Request):
    """Preview as a role or a user: the admin sees the pages as that person
    would, with the rules in force — and, from the rule form, the unsaved
    rule too (kept in main.db settings, not in the session cookie)."""
    user, refused = admin_only(request, "/admin/visibility")
    if refused:
        return refused
    lang = get_lang(request)
    form = await visibility_form(request)
    who = (form.get("preview_as") or [""])[0].strip()
    kind, _, value = who.partition(":")
    if not ((kind == "role" and value in visibility.ROLES) or (kind == "user" and db.get_user(value))):
        return visibility_redirect(error=i18n.t("vis_error_preview", lang))
    project = (form.get("project_id") or [""])[0].strip().upper()
    rule_text = (form.get("rule_id") or [""])[0].strip()
    rule_id = int(rule_text) if rule_text.isdigit() else None  # the saved rule the form edits, if any
    draft = None
    if (form.get("with_draft") or [""])[0] == "1":
        try:
            draft = visibility_rule_from(form)
        except visibility.VisibilityError as exc:
            return visibility_redirect(error=i18n.t(exc.args[0], lang), edit=rule_id)
        project = draft["project_id"]
    else:
        rule_id = None
    db.save_settings({_draft_key(user): json.dumps(draft) if draft else ""})
    request.session["vis_preview"] = {"type": kind, "value": db.get_user(value)["username"] if kind == "user" else value,
                                      "project": project, "draft": bool(draft), "rule_id": rule_id}
    db.add_log(user["username"], user["authorization"], "VISIBILITY_PREVIEW_STARTED",
               f"{who}{f' / {project}' if project else ''}{' / unsaved rule' if draft else ''}", client_ip(request))
    landing = project_view(request, user, project).landing() if project in db.SURVEY_TYPES else None
    return RedirectResponse(landing or "/dashboard", status_code=303)


@app.post("/admin/visibility/preview/stop")
def admin_stop_visibility_preview(request: Request):
    user, refused = admin_only(request, "/admin/visibility/preview/stop")
    if refused:
        return refused
    if request.session.pop("vis_preview", None) is not None:
        db.save_settings({_draft_key(user): ""})
        db.add_log(user["username"], user["authorization"], "VISIBILITY_PREVIEW_ENDED", "", client_ip(request))
    return RedirectResponse("/admin?section=visibility#visibility", status_code=303)


def visibility_admin_view(params, users: list[dict], lang: str) -> dict:
    """The Admin page's Data visibility card: the rules (with the page's
    filter by project, role or user), the rule being edited, the field lists
    and the audit log."""
    rules = db.list_visibility_rules()
    f = {"project": params.get("vis_project", "").strip().upper(), "role": params.get("vis_role", "").strip().upper(),
         "user": params.get("vis_user", "").strip()}
    account = next((u for u in users if u["username"].lower() == f["user"].lower()), None) if f["user"] else None

    def matches(rule: dict) -> bool:
        if f["project"] and rule["project_id"] != f["project"]:
            return False
        if f["role"] and not (rule["target_type"] == "everyone" or (rule["target_type"] == "role" and f["role"] in rule["target_ids"])):
            return False
        if f["user"]:
            viewer = account or {"username": f["user"], "authorization": ""}
            return visibility.applies(rule, viewer)
        return True

    try:
        editing = db.get_visibility_rule(int(params.get("vis_edit") or 0))
    except ValueError:
        editing = None
    today = visibility.uae_today()
    return {
        "vis_rules": [{**r, **visibility.describe(r, lang), "state": visibility.state(r, today)} for r in rules if matches(r)],
        "vis_total": len(rules), "vis_filter": {**f, "active": any(f.values())},
        "vis_edit_rule": editing,
        "vis_projects": [{"id": t, "label": SURVEY_LABELS.get(t, t)} for t in db.SURVEY_TYPES],
        "vis_catalog": {t: {"groups": visibility.FIELDS.get(t, {"identity": visibility.IDENTITY}),
                            "derived": visibility.DERIVED.get(t, {})} for t in db.SURVEY_TYPES},
        "vis_field_label": lambda field: i18n.t(visibility.FIELD_LABELS.get(field, f"vis_field_{field}"), lang),
        "vis_pages": visibility.PAGES, "vis_roles": visibility.ROLES, "vis_record_filters": visibility.RECORD_FILTERS,
        "vis_audit": [{**a, "before": visibility.describe(a["old_value"], lang)["summary"] if a["old_value"] else "",
                       "after": visibility.describe(a["new_value"], lang)["summary"] if a["new_value"] else ""}
                      for a in db.visibility_audit()],
    }


def feedback_area_label(area: str | None, lang: str) -> str:
    """QES / FDI / QES and FDI / Other, as the form's dropdown names them."""
    return i18n.t(f"feedback_area_{area.lower()}", lang) if area else ""


@app.post("/admin/feedback/page")
def admin_feedback_page(request: Request, on: str = Form("1")):
    """Open or close the Feedback page for users, supervisors and controllers.
    Closed, they see no Feedback tab and cannot send feedback; admins still
    can, to check it. Notes already sent stay in Admin -> Feedback."""
    user, refused = admin_only(request, "/admin/feedback/page")
    if refused:
        return refused
    on = on == "1"
    db.save_settings({feedback.KEY_OPEN: "1" if on else "0"})
    db.add_log(user["username"], user["authorization"], "FEEDBACK_PAGE_ON" if on else "FEEDBACK_PAGE_OFF", "",
               client_ip(request))
    message = i18n.t("feedback_page_turned_on" if on else "feedback_page_turned_off", get_lang(request))
    return RedirectResponse(f"/admin?message={quote(message)}#feedback", status_code=303)


@app.get("/admin/feedback/entries")
def admin_feedback_entries(request: Request, page: int = 1, area: str = "", q: str = ""):
    """Admin -> Feedback's list, as JSON: one page of rows, newest first —
    only what a collapsed row shows; a row's whole note comes from
    admin_feedback_entry when it is opened."""
    user, refused = admin_only(request, "/admin/feedback/entries", api=True)
    if refused:
        return refused
    lang = get_lang(request)
    area, q = feedback.area_of(area) or "", q.strip()[:200]
    rows, matched, total = db.feedback_page(area, q, page, feedback.PAGE_SIZE)
    pages = max(1, -(-matched // feedback.PAGE_SIZE))
    if page > pages:  # past the end (e.g. a filter narrowed the list): its last page
        page = pages
        rows, matched, total = db.feedback_page(area, q, page, feedback.PAGE_SIZE)
    return JSONResponse({
        "total": total, "matched": matched, "page": max(page, 1), "pages": pages,
        "items": [{"ref": r["ref"], "name": r["user_name"] or "-", "area": r["area"] or "",
                   "area_label": feedback_area_label(r["area"], lang), "time": db.uae_time(r["created_at"]),
                   "preview": feedback.preview(r), "files": r["file_count"]} for r in rows],
    })


@app.get("/admin/feedback/entries/{ref}")
def admin_feedback_entry(request: Request, ref: str):
    """One feedback note, whole, as JSON: who sent it (from their account
    when they sent it), every question of the form with its answer — the
    labels from the same feedback.QUESTIONS / i18n keys the form uses — and
    its attachments."""
    user, refused = admin_only(request, "/admin/feedback/entries", api=True)
    if refused:
        return refused
    lang = get_lang(request)
    entry = db.feedback_entry(ref)
    if not entry:
        return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
    return JSONResponse({
        "ok": True, "ref": entry["ref"], "name": entry["user_name"] or "-", "user_id": entry["user_id"] or "-",
        "role": (entry["role"] or "").upper(), "time": db.uae_time(entry["created_at"]),
        "questions": [{"label": i18n.t(q["label"], lang), "area": (entry["area"] or "") if q["area"] else None,
                       "area_label": feedback_area_label(entry["area"], lang) if q["area"] else "",
                       "text": entry.get(q["field"]) or ""} for q in feedback.QUESTIONS],
        "files": [{"name": f["original_name"], "size": feedback.size_label(f["size"]),
                   "view": f"/feedback/files/{f['stored_name']}", "download": f"/feedback/files/{f['stored_name']}?download=1"}
                  for f in entry["files"]],
    })


@app.post("/admin/database")
def admin_database_connection(request: Request, db_url: str = Form(""), db_user: str = Form(""),
                              db_password: str = Form(""), refresh_minutes: str = Form("0"), db_quarter: str = Form(""),
                              action: str = Form("save")):
    """Save the database connection (JDBC URL, credentials, auto-refresh, the
    quarter of the queries' unlabelled columns); with action=test, then try
    it. A blank password keeps the saved one."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", "/admin/database", client_ip(request))
        return RedirectResponse("/dashboard")
    db_url = db_url.strip()
    try:
        if db_url:
            db_import.parse_jdbc_url(db_url)
    except ValueError as exc:
        return database_redirect(error=str(exc))
    try:
        minutes = max(0, int(refresh_minutes.strip() or 0))
    except ValueError:
        return database_redirect(error="Auto-refresh must be a whole number of minutes (0 = off).")
    values = {"db_url": db_url, "db_user": db_user.strip(), "refresh_minutes": str(minutes)}
    try:
        values["db_quarter"] = db_import.clean_quarter(db_quarter or db_import.quarter_setting(db.get_settings()))
    except ValueError as exc:
        return database_redirect(error=str(exc))
    if db_password:
        values["db_password"] = db_password
    db.save_settings(values)
    db.add_log(user["username"], user["authorization"], "DB_CONNECTION_SAVED",
               f"{db_import.describe(db_url)} / auto-refresh: {minutes or 'off'} min / quarter: {values['db_quarter']}",
               client_ip(request))
    if action != "test":
        return database_redirect(message="Database connection saved.")
    try:
        message = db_import.test_connection(db.get_settings())
    except Exception as exc:  # noqa: BLE001
        db.add_log(user["username"], user["authorization"], "DB_CONNECTION_TEST_FAILED", str(exc), client_ip(request))
        return database_redirect(error=f"Connection failed: {exc}")
    db.add_log(user["username"], user["authorization"], "DB_CONNECTION_TESTED", message, client_ip(request))
    return database_redirect(message=message)


@app.post("/admin/database/importing")
def admin_database_importing_all(request: Request, on: str = Form("1")):
    """Stop (on=0) or resume (on=1) importing every dataset from the database."""
    return switch_database_import(request, db_import.DATASETS, on == "1")


@app.post("/admin/database/{kind}/importing")
def admin_database_importing(request: Request, kind: str, on: str = Form("1")):
    """Stop (on=0) or resume (on=1) importing one dataset from the database.
    Stopped, neither Import now nor the auto-refresh loads it; its query and
    the data it imported last stay."""
    return switch_database_import(request, [kind.upper()], on == "1")


def switch_database_import(request: Request, kinds: list[str], importing: bool) -> RedirectResponse:
    user, refused = admin_only(request, "/admin/database/importing")
    if refused:
        return refused
    if any(kind not in db_import.DATASETS for kind in kinds):
        return database_redirect(error=survey_being_set_up(kinds[0], get_lang(request)) or "Unknown dataset.")
    db_import.set_import_stopped(kinds, not importing)
    for kind in kinds:
        db.add_log(user["username"], user["authorization"],
                   f"{kind}_DB_IMPORT_RESUMED" if importing else f"{kind}_DB_IMPORT_STOPPED", "", client_ip(request))
    names = ", ".join(kinds)
    message = i18n.t("db_importing_resumed" if importing else "db_importing_stopped", get_lang(request))
    return database_redirect(message=message.replace("{kind}", names))


@app.post("/admin/database/{kind}")
def admin_database_query(request: Request, kind: str, query: str = Form(""), action: str = Form("save")):
    """Save one dataset's SELECT query; with action=preview, run it and say
    what it would load; with action=import, load it in place of the dataset."""
    user = require_login(request)
    if not user or not auth.is_admin(user):
        if user:
            db.add_log(user["username"], user["authorization"], "ADMIN_ACCESS_DENIED", f"/admin/database/{kind}", client_ip(request))
        return RedirectResponse("/dashboard")
    kind = kind.upper()
    if kind not in db_import.DATASETS:
        return database_redirect(error=survey_being_set_up(kind, get_lang(request)) or "Unknown dataset.")
    query = query.strip()
    try:
        if query:
            db_import.clean_query(query)
    except ValueError as exc:
        return database_redirect(error=f"{kind}: {exc}")
    if query != db.get_settings().get(f"query_{kind}", ""):
        db.save_settings({f"query_{kind}": query})
        db.add_log(user["username"], user["authorization"], f"{kind}_DB_QUERY_SAVED", query[:500], client_ip(request))
    if action == "preview":
        try:
            return database_redirect(message=f"{kind}: {db_import.preview(kind)}")
        except Exception as exc:  # noqa: BLE001
            return database_redirect(error=f"{kind}: {exc}")
    if action == "import":
        ok, message = db_import.import_dataset(kind, user["username"], user["authorization"], client_ip(request))
        return database_redirect(message=message) if ok else database_redirect(error=message)
    if query:
        return database_redirect(message=f"{kind}: query saved.")
    # No query: the database import is off for this dataset, so its records go too and the
    # Excel upload holds every quarter (pasting the query back and importing brings them back).
    message = f"{kind}: query cleared — this dataset is updated by Excel upload only."
    if removed := db.record_count(kind, database=True):
        db.replace_records(kind, [], db.DATABASE_SOURCE)
        message += f" Its {removed} database records were removed."
        db.add_log(user["username"], user["authorization"], f"{kind}_DB_RECORDS_REMOVED",
                   f"{removed} records; the query was cleared", client_ip(request))
    return database_redirect(message=message)


# ------------------------------------------------------------------- LFS ---
# Validation (/survey/lfs) and Comparison (/compare/lfs), built against the
# placeholder LFS layout and the draft rules (domain/lfs, lfs_service). They
# come before /survey/{survey_type} and /compare/{survey_type}, which would
# otherwise take these paths. Every view and download is logged with an LFS_
# action (or RECORD_ACCESS_DENIED "LFS / …"), which the log reads as the
# Social department's LFS.

def lfs_viewer(request: Request, user: dict) -> dict | None:
    """Whose Sample IDs the LFS pages show (viewer_of: the previewed user's
    while an admin previews one), when the pages open for them; else None."""
    viewer, identity = viewer_of(request, user)
    return viewer if lfs_service.pages_open(identity) else None


def lfs_context(d: lfs_service.Data, samples: set[str], lang: str) -> dict:
    """What both LFS pages need: the Sample ID search list (only IDs this
    user may open), whether there is any LFS data, and the draft notes."""
    return {"survey": lfs_service.survey(), "id_field": surveys.id_field(lfs_service.SURVEY),
            "sample_options": sorted(samples), "has_data": bool(d.people),
            "switched_on": lfs_service.switched_on(), "draft_note": lfs_rules.DRAFT_NOTE[1 if lang == "ar" else 0],
            "max_age_gain": lfs_rules.MAX_AGE_GAIN}


def lfs_sample(request: Request, user: dict, samples: set[str], sample_id: str) -> tuple[str | None, str | None]:
    """(the Sample ID searched, if this user may open it; the error to show
    when they may not or it does not exist — logged as for a Frame ID)."""
    if not sample_id.strip():
        return None, None
    found = lfs_service.find_sample(samples, sample_id)
    if found:
        return found, None
    db.add_log(user["username"], user["authorization"], "RECORD_ACCESS_DENIED",
               f"{lfs_service.SURVEY} / {sample_id.strip()}", client_ip(request))
    return None, i18n.t("lfs_not_found_or_access", get_lang(request))


def lfs_validation_data(request: Request, viewer: dict, user: dict) -> dict:
    """The Validation page's filters, household view and hits (also the
    download's, so the two always match)."""
    lang = get_lang(request)
    d = lfs_service.data()
    samples = lfs_service.openable(viewer, d)
    staff = lfs_service.staff_choices(d, samples)
    f = lfs_service.read_filter(request.query_params, d, staff)
    sid, error = lfs_sample(request, user, samples, f["sample_id"])
    house = None
    if sid:
        f["sample_id"] = sid
        quarters = list(d.grouped[sid])
        house = lfs_service.household_view(d, sid, f["quarter"] if f["quarter"] in quarters else quarters[-1], lang)
    scope = {sid} if sid else (set() if error else samples)
    hits = lfs_service.filtered_hits(d, scope, f)
    return {"d": d, "samples": samples, "staff": staff, "filter": f, "error": error, "household": house, "hits": hits,
            "summary": lfs_service.summary(lfs_service.filtered_hits(d, scope, f, by_rule=False), lang)}


@app.get("/survey/lfs", response_class=HTMLResponse)
def lfs_validation(request: Request):
    user = require_login(request)
    if not user:
        return RedirectResponse("/login")
    viewer = lfs_viewer(request, user)
    if not viewer:
        return RedirectResponse("/dashboard")
    lang = get_lang(request)
    v = lfs_validation_data(request, viewer, user)
    f = v["filter"]
    shown = lfs_service.hit_rows(v["d"], v["hits"][:lfs_service.HITS_SHOWN], lang)
    db.add_log(user["username"], user["authorization"], "LFS_VALIDATION_VIEW",
               f"{lfs_service.SURVEY} / {f['sample_id'] or 'all'} · {lfs_service.filter_text(f)}", client_ip(request))
    return render(request, "survey_lfs.html", filter=f, error=v["error"], household=v["household"],
                  rows=shown, hits_total=len(v["hits"]), summary=v["summary"], staff=v["staff"],
                  periods=v["d"].periods, rules=lfs_rules.RULES, severities=lfs_rules.SEVERITY_LABELS,
                  export_query="&".join(f"{k}={quote(f[k])}" for k in ("sample_id", "quarter", "rule", "severity", "staff") if f[k]),
                  **lfs_context(v["d"], v["samples"], lang))


@app.get("/survey/lfs/export.xlsx")
def lfs_validation_export(request: Request):
    """The Validation page's hits as .xlsx: the same filters and the same
    Sample IDs as the page, every match (the page shows HITS_SHOWN)."""
    user = require_login(request)
    if not user:
        return RedirectResponse("/login")
    viewer = lfs_viewer(request, user)
    if not viewer:
        return RedirectResponse("/dashboard")
    lang = get_lang(request)
    v = lfs_validation_data(request, viewer, user)
    f = v["filter"]
    content = lfs_service.export_workbook(lfs_service.hit_rows(v["d"], v["hits"], lang), f, lang)
    db.add_log(user["username"], user["authorization"], "LFS_VALIDATION_EXPORTED",
               f"{lfs_service.SURVEY} / {f['sample_id'] or 'all'} · {lfs_service.filter_text(f)} · {len(v['hits'])} hits",
               client_ip(request))
    return StreamingResponse(
        iter([content]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="lfs_validation.xlsx"'},
    )


@app.get("/compare/lfs", response_class=HTMLResponse)
def lfs_comparison(request: Request, sample_id: str = "", year: str = ""):
    """A household across the 4 quarters of a year (Q1-Q4): the newest year
    it has records in, or the one picked."""
    user = require_login(request)
    if not user:
        return RedirectResponse("/login")
    viewer = lfs_viewer(request, user)
    if not viewer:
        return RedirectResponse("/dashboard")
    lang = get_lang(request)
    d = lfs_service.data()
    samples = lfs_service.openable(viewer, d)
    sid, error = lfs_sample(request, user, samples, sample_id)
    result = None
    if sid:
        years = sorted({int(p[3:]) for p in d.grouped[sid]}, reverse=True)
        result = lfs_service.comparison_view(d, sid, int(year) if year.isdigit() and int(year) in years else years[0], lang)
    db.add_log(user["username"], user["authorization"], "LFS_COMPARISON_VIEW",
               f"{lfs_service.SURVEY} / {sid or sample_id.strip() or 'none'}" + (f" · {result['year']}" if result else ""),
               client_ip(request))
    return render(request, "compare_lfs.html", sample_id=sid or sample_id.strip(), error=error, result=result,
                  **lfs_context(d, samples, lang))


# ---------------------------------------------------------------- survey ---

def renamed_type_redirect(request: Request, survey_type: str) -> RedirectResponse:
    """The same page under the survey's new name, keeping the query string:
    /survey/fisq?frame_id=1 -> /survey/fdi?frame_id=1."""
    path = request.url.path.rsplit("/", 1)[0] + "/" + RENAMED_TYPES[survey_type.upper()].lower()
    query = request.url.query
    return RedirectResponse(path + (f"?{query}" if query else ""), status_code=301)


@app.get("/survey/{survey_type}", response_class=HTMLResponse)
def survey_search(request: Request, survey_type: str, frame_id: str = "", license: str = "",
                   mode: str = "compare", quarter: str = "", quarters: list[str] = Query(default=[])):
    if survey_type.upper() in RENAMED_TYPES:
        return renamed_type_redirect(request, survey_type)
    user = require_login(request)
    if not user:
        return RedirectResponse("/login")
    survey_type = survey_type.upper()
    if survey_type not in CALCULATED_TYPES:  # every survey with pages of its own today (QES, FDI); LFS has its own routes
        return RedirectResponse("/dashboard")
    lang = get_lang(request)
    viewer, _ = viewer_of(request, user)
    view = project_view(request, user, survey_type)  # Admin -> Data visibility
    if not view.opens("calculations"):
        return RedirectResponse(view.landing() or "/dashboard")

    visible = view.keep_records(openable_records(viewer, survey_type))
    frame_options = frame_choices(visible)
    hidden = view.fields("calculations")
    search_options = view.mask_choices(frame_options, hidden)
    frame_id = search_frame(request, survey_type, search_options, frame_id, license)

    result = None
    error = None
    row = None
    periods = []
    meta = None
    period_sources = {}

    if frame_id:
        frame_ids, pool = establishment_group(survey_type, frame_options, frame_id)
        pool = view.keep_records(pool)
        hidden = view.fields("calculations", view.masks_records([r for r in pool if r["frame_id"] in frame_ids]))
        row, sources = licence_row(pool, frame_ids, REPORTED_FIGURES.get(survey_type, []))
        if not row:
            error = i18n.t("not_found_or_access", lang)
            db.add_log(user["username"], user["authorization"], "RECORD_ACCESS_DENIED", f"{survey_type} / {frame_id}", client_ip(request))
        else:
            remember_frame(request, survey_type, frame_ids[0])
            if len(frame_ids) > 1:
                period_sources = sources
            periods = get_periods(row)
            if mode == "compare":
                # Default: current quarter + previous 3 (last 4 available periods).
                selected = chronological(quarters, periods) or periods[-LAST_N_PERIODS:]
            else:
                selected = [quarter] if quarter in periods else (periods[-1:] if periods else [])
            calc_fn = calc_qes if survey_type == "QES" else calc_fdi
            extra = {"lang": lang} if survey_type == "QES" else {}
            result = calc_fn(row, selected, mode, **extra) if periods else None
            if not periods:
                error = "No quarter/year period was detected in the uploaded columns for this record."
            else:
                meta = record_meta(row, lang)
                add_record_details(meta, row, visible, frame_options, frame_ids, sources, lang)
            db.add_log(user["username"], user["authorization"], "SURVEY_FRAME_VIEW", f"{survey_type} / {' + '.join(frame_ids)}", client_ip(request))

    # Beginning-of-quarter vs end-of-quarter asset equation, per calculated
    # quarter (FDI only) — بداية المدة و نهاية المدة.
    movement_map = {}
    if survey_type == "FDI" and result and result.get("calcs"):
        movement_map = {c["period"]: calc_fdi_period_movement(row, c["period"]) for c in result["calcs"]}

    # Granular survey-form line items, shown alongside the main figures —
    # read-only detail, not part of any calculation above.
    detail_map = {}
    if survey_type == "QES" and result and result.get("calcs"):
        detail_map = {c["period"]: qes_detail_groups(row, c["period"], lang) for c in result["calcs"]}
    elif survey_type == "FDI" and result and result.get("calcs"):
        detail_map = {c["period"]: fdi_component_groups(row, c["period"], lang) for c in result["calcs"]}

    # Admin -> Data visibility: every hidden value is taken out or masked here, before the page.
    result, meta = view.mask_result(result, hidden), view.mask_meta(meta, hidden)
    movement_map = {p: view.mask_calc(mv, hidden) for p, mv in movement_map.items()}
    detail_map = {p: view.mask_groups(groups, hidden, p) for p, groups in detail_map.items()}
    template = f"survey_{survey_type.lower()}.html"
    return render(request, template, survey_type=survey_type, frame_id=frame_id, mode=mode,
                  license=license.strip(), period_sources=period_sources,
                  quarter=quarter, quarters=quarters, frame_options=search_options, periods=periods,
                  search_options=search_choices(survey_type, search_options),
                  result=result, error=error, meta=meta, movement_map=movement_map,
                  detail_map=detail_map, **visibility_context(view, hidden))


# ------------------------------------------------------------- comparison ---

@app.get("/compare/{survey_type}", response_class=HTMLResponse)
def compare_view(request: Request, survey_type: str, frame_id: str = "", license: str = "",
                 periods: list[str] = Query(default=[])):
    if survey_type.upper() in RENAMED_TYPES:
        return renamed_type_redirect(request, survey_type)
    user = require_login(request)
    if not user:
        return RedirectResponse("/login")
    survey_type = survey_type.upper()
    if survey_type not in CALCULATED_TYPES:
        return RedirectResponse("/dashboard")
    lang = get_lang(request)
    viewer, _ = viewer_of(request, user)
    view = project_view(request, user, survey_type)  # Admin -> Data visibility
    if not view.opens("comparison"):
        return RedirectResponse(view.landing() or "/dashboard")

    visible = view.keep_records(openable_records(viewer, survey_type))
    frame_options = frame_choices(visible)
    hidden = view.fields("comparison")
    search_options = view.mask_choices(frame_options, hidden)
    frame_id = search_frame(request, survey_type, search_options, frame_id, license)
    error = None
    row = None
    all_periods = []
    calcs = []
    meta = None
    frame_ids = []
    period_sources = {}

    if frame_id:
        frame_ids, pool = establishment_group(survey_type, frame_options, frame_id)
        pool = view.keep_records(pool)
        hidden = view.fields("comparison", view.masks_records([r for r in pool if r["frame_id"] in frame_ids]))
        row, sources = licence_row(pool, frame_ids, REPORTED_FIGURES[survey_type])
        if not row:
            error = i18n.t("not_found_or_access", lang)
            db.add_log(user["username"], user["authorization"], "RECORD_ACCESS_DENIED", f"{survey_type} / {frame_id}", client_ip(request))
        else:
            remember_frame(request, survey_type, frame_ids[0])
            if len(frame_ids) > 1:
                period_sources = sources
            all_periods = get_periods(row)
            # Default: current quarter + previous 3 (last 4 available periods).
            chosen = chronological(periods, all_periods) or all_periods[-LAST_N_PERIODS:]
            calc_period_fn = (lambda p: calc_qes(row, [p], "single", lang)["first"]) if survey_type == "QES" else \
                              (lambda p: calc_fdi(row, [p], "single")["first"])
            calcs = [calc_period_fn(p) for p in chosen]
            if calcs:
                meta = record_meta(row, lang)
                add_record_details(meta, row, visible, frame_options, frame_ids, sources, lang)
            db.add_log(user["username"], user["authorization"], "PROJECT_COMPARISON_VIEW", f"{survey_type} / {' + '.join(frame_ids)}", client_ip(request))

    # First-to-last change across the compared quarters: Added value (QES),
    # Total equity as reported (FDI).
    headline = None
    if len(calcs) >= 2:
        key = "added_value" if survey_type == "QES" else "equity_in_form"
        first, last = calcs[0], calcs[-1]
        change = (last[key] or 0) - (first[key] or 0)
        percent = (change / abs(first[key]) * 100) if first[key] else 0.0
        headline = {"first": first, "last": last, "change": change, "percent": percent}

    # Inventory continuity check (QES only): start should equal previous end.
    inventory_rows = []
    if survey_type == "QES" and calcs:
        for i, c in enumerate(calcs):
            prev_end = calcs[i - 1]["end_inventory"] if i > 0 else None
            ok = i == 0 or abs((c["begin_inventory"] or 0) - (prev_end or 0)) < 0.01
            inventory_rows.append({"calc": c, "ok": ok, "is_base": i == 0})

    employee_rows = []
    if survey_type == "QES" and calcs:
        for i, c in enumerate(calcs):
            prev = calcs[i - 1]["employees"] if i > 0 else None
            change = (c["employees"] - prev) if i > 0 else 0
            change_pct = (change / abs(prev) * 100) if (i > 0 and prev) else 0
            employee_rows.append({"calc": c, "is_base": i == 0, "change": change, "change_pct": change_pct})

    # ISIC4 classification stability across the compared quarters (QES + FDI),
    # with the licence number each quarter was reported under. Many quarters'
    # files carry no licence number (FDI's older quarter blocks have no such
    # column), so those fall back to the licence of the Frame ID that reported
    # the quarter — flagged, so the page can tell the two apart.
    # Each quarter's ISIC4 and activity type are compared with the last earlier
    # quarter that has one, so a quarter without data (blank) reads "No data",
    # not "Changed". The activity type shows in the page's language but is
    # compared on the English text (the Arabic one when there is none).
    isic_rows = []
    if calcs:
        frame_licence = {f["frame_id"]: f["license"] for f in frame_options}
        shown_cols = (ACTIVITY_AR, ACTIVITY_EN) if lang == "ar" else (ACTIVITY_EN, ACTIVITY_AR)
        last_isic = last_activity = ""
        for i, c in enumerate(calcs):
            p = c["period"]
            isic = text_val(row, p, ["ISIC4"])
            activity = text_val(row, p, shown_cols[0]) or text_val(row, p, shown_cols[1])
            activity_key = (text_val(row, p, ACTIVITY_EN) or text_val(row, p, ACTIVITY_AR)).casefold()
            isic_changed = bool(isic and last_isic and isic != last_isic)
            activity_changed = bool(activity_key and last_activity and activity_key != last_activity)
            own_licence = text_val(row, p, LICENSE_NUMBER)
            owner = (period_sources.get(p) or {}).get("frame_id") or frame_ids[0]
            isic_rows.append({"period": p, "license": own_licence or frame_licence.get(owner, ""),
                              "license_in_quarter": bool(own_licence),
                              "isic4": isic, "activity": activity,
                              "isic_changed": isic_changed, "activity_changed": activity_changed,
                              "changed": isic_changed or activity_changed,
                              "no_data": not isic and not activity_key,
                              "is_base": i == 0})
            last_isic = isic or last_isic
            last_activity = activity_key or last_activity

    # Beginning-of-quarter vs end-of-quarter asset equation, within each
    # quarter (FDI only) — بداية المدة و نهاية المدة.
    movement_rows = []
    if survey_type == "FDI" and calcs:
        movement_rows = [mv for c in calcs if (mv := calc_fdi_period_movement(row, c["period"]))]

    # ±30% quarter-over-quarter movement flag (FDI only): flags any of the
    # 5 tracked totals that moved more than 30% since the previous selected
    # quarter, per the source form's validation rule.
    movement_flags = []
    if survey_type == "FDI" and calcs:
        for i, c in enumerate(calcs):
            if i == 0:
                continue
            prev = calcs[i - 1]
            for key, label_en, label_ar in FDI_FLAG_METRICS:
                prev_val, cur_val = prev.get(key) or 0, c.get(key) or 0
                if not prev_val:
                    continue
                change_pct = (cur_val - prev_val) / abs(prev_val) * 100
                if abs(change_pct) > 30:
                    movement_flags.append({
                        "period": c["period"], "key": key, "metric": label_ar if lang == "ar" else label_en,
                        "prev_value": prev_val, "value": cur_val, "change_pct": change_pct,
                    })

    # Granular survey-form line items, per compared quarter — read-only
    # detail, not part of any calculation above.
    detail_rows = []
    if survey_type == "QES" and calcs:
        detail_rows = [{"period": c["period"], "groups": qes_detail_groups(row, c["period"], lang)} for c in calcs]
    elif survey_type == "FDI" and calcs:
        detail_rows = [{"period": c["period"], "groups": fdi_component_groups(row, c["period"], lang)} for c in calcs]

    # Annual ISIC cross-check against the same Frame IDs' annual filing,
    # last 3 years — QES compares against AES, FDI compares against FIS
    # (the survey registry's annual_isic; none for a social survey).
    isic_source = surveys.annual_isic_source(survey_type) if frame_id else None
    aes_isic_rows = annual_isic_rows("AES", frame_ids) if isic_source == "AES" else None
    fis_isic_rows = annual_isic_rows("FIS", frame_ids) if isic_source == "FIS" else None

    chart = None
    if calcs:
        var_defs = CHART_VARIABLES[survey_type]
        chart = {
            "labels": [period_label(c["period"], lang) for c in calcs],
            "periods": [c["period"] for c in calcs],
            "variables": [{"key": k, "label": i18n.t(label_key, lang)} for k, label_key in var_defs],
            "series": {k: [c.get(k) or 0 for c in calcs] for k, _ in var_defs},
            "default": CHART_DEFAULT_VARIABLES[survey_type],
        }

    # Admin -> Data visibility: every table above is worked out from the real
    # figures, then each hidden value is taken out or masked, before the page.
    if view.restricted and calcs:
        masked = {c["period"]: view.mask_calc(c, hidden) for c in calcs}
        calcs = [masked[c["period"]] for c in calcs]
        inventory_rows = [{**ir, "calc": masked[ir["calc"]["period"]],
                           "ok": RESTRICTED if is_restricted(masked[ir["calc"]["period"]]["begin_inventory"])
                           or (i and is_restricted(calcs[i - 1]["end_inventory"])) else ir["ok"]}
                          for i, ir in enumerate(inventory_rows)]
        employee_rows = [{**er, "calc": masked[er["calc"]["period"]],
                          **({"change": RESTRICTED, "change_pct": RESTRICTED}
                             if is_restricted(masked[er["calc"]["period"]]["employees"]) else {})}
                         for er in employee_rows]
        if headline:
            key = "added_value" if survey_type == "QES" else "equity_in_form"
            if hidden.get(key) == visibility.REMOVE:
                headline = None
            else:
                headline = {**headline, "first": calcs[0], "last": calcs[-1]}
                if is_restricted(calcs[0][key]) or is_restricted(calcs[-1][key]):
                    headline.update(change=RESTRICTED, percent=RESTRICTED)
        isic_rows = view.mask_isic_rows(isic_rows, hidden)
        movement_rows = [view.mask_calc(mv, hidden) for mv in movement_rows]
        movement_flags = [f for f in movement_flags if not is_restricted(masked[f["period"]][f["key"]])]
        detail_rows = [{**d, "groups": view.mask_groups(d["groups"], hidden, d["period"])} for d in detail_rows]
        if view.page("isic") or hidden.get("isic_activity"):
            aes_isic_rows = fis_isic_rows = None
        chart = view.mask_chart(chart, hidden)
        meta = view.mask_meta(meta, hidden)

    template = f"compare_{survey_type.lower()}.html"
    return render(request, template, survey_type=survey_type, frame_id=frame_id, frame_ids=frame_ids,
                  license=license.strip(), period_sources=period_sources,
                  frame_options=search_options, search_options=search_choices(survey_type, search_options),
                  all_periods=all_periods, selected_periods=[c["period"] for c in calcs], calcs=calcs,
                  inventory_rows=inventory_rows, employee_rows=employee_rows, isic_rows=isic_rows,
                  movement_rows=movement_rows, movement_flags=movement_flags, detail_rows=detail_rows,
                  aes_isic_rows=aes_isic_rows, fis_isic_rows=fis_isic_rows,
                  headline=headline, error=error, meta=meta, chart=chart, **visibility_context(view, hidden))


# ------------------------------------------------------------------ main ---

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.app:app", host="127.0.0.1", port=8000, reload=True)
