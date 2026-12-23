"""Which tab of the Admin page opens: Info, Data, Users or Logs — and inside
Data, the database connection or one survey (/admin?tab=data&survey=qes),
and inside a survey its files and imports or its rules (&part=rules).

An address without `tab` still opens the right one:

  an older link's section (/admin?section=visibility), and the filters of the
      logs (log_...) and of the visibility rules (vis_...);
  a finished action (an upload, an import, a removal) — back to the tab it
      was started from, which the browser names in the Referer header.

An older link's #anchor (/admin#logs) never reaches the server: the page's
own script opens its tab (admin.html).

Every card stays on the page whichever tab is open, so this decides what is
shown first and nothing else — not what an admin may do.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import parse_qsl, quote, urlsplit

from .domain import surveys

INFO, DATA, USERS, LOGS = "info", "data", "users", "logs"
TABS = (INFO, DATA, USERS, LOGS)
# The page's cards by the name older links and finished actions give them (?section=).
SECTIONS = {"disclaimers": INFO, "feedback": INFO, "database": DATA, "framemap": DATA, "users": USERS,
            "visibility": USERS, "controllers": USERS, "assignments": USERS, "logs": LOGS}
FILTERS = {LOGS: "log_", USERS: "vis_"}  # the parameters of the logs' and the visibility rules' filters
UPLOAD_PAGE = re.compile(r"/admin/upload/(\w+)/(?:preview|confirm)/?")
RULES = "rules"  # a survey's rules and checks, view only (rules_catalogue.py); "" is its files and imports

Place = tuple[str, str]  # (tab, the survey's code in lower case; "" outside Data and for the database connection)


def url(tab: str, survey: str = "", part: str = "") -> str:
    return f"/admin?tab={tab}" + (f"&survey={survey}" if survey else "") + (f"&part={part}" if survey and part else "")


def filters(params: Mapping[str, str]) -> dict[str, str]:
    """What each tab's own link adds to its address: the filter its cards
    show now, so leaving the tab and coming back keeps both in step."""
    return {tab: "".join(f"&{quote(name)}={quote(value)}" for name, value in params.items() if name.startswith(prefix) and value)
            for tab, prefix in FILTERS.items()}


def survey_code(value: str | None) -> str:
    """The survey as the address names it (qes), an earlier code included (fisq -> fdi); "" for anything else."""
    survey = surveys.resolve(value)
    return survey.code.lower() if survey else ""


def for_upload(kind: str) -> Place:
    """The tab an upload slot is on: the Account sheet and the auditor lists
    (assign_qes) under Users; a survey's data and its Frame ID map (map_qes)
    under its own tab."""
    kind = kind.lower()
    if kind == "accounts" or kind.startswith("assign_"):
        return USERS, ""
    return DATA, survey_code(kind.removeprefix("map_"))


def _named(params: Mapping[str, str]) -> Place | None:
    """The tab the address names itself."""
    tab, survey = params.get("tab", "").strip().lower(), survey_code(params.get("survey"))
    if tab == DATA or (survey and not tab):
        return DATA, survey
    return (tab, "") if tab in TABS else None


def _came_from(referer: str) -> Place | None:
    """The tab open on the Admin page the browser came from, or the tab of the
    upload it came from; None for any other page."""
    try:
        page = urlsplit(referer)
    except ValueError:  # not an address
        return None
    if page.path == "/admin":
        return open_tab(dict(parse_qsl(page.query)))
    upload = UPLOAD_PAGE.fullmatch(page.path)
    return for_upload(upload[1]) if upload else None


def open_tab(params: Mapping[str, str], referer: str = "") -> Place:
    """The tab to open for an Admin page address, and the survey inside Data."""
    if named := _named(params):
        return named
    section = params.get("section", "")
    tab = SECTIONS.get(section, "")
    if not tab:
        tab = next((t for t, prefix in FILTERS.items() if any(name.startswith(prefix) for name in params)), "")
    if tab == DATA or (not tab and (params.get("message") or params.get("error"))):
        back = _came_from(referer)
        if back and tab in ("", back[0]) and (section != "framemap" or surveys.uses_frame_map(back[1])):
            return back
    if section == "framemap":
        return DATA, next((s.code.lower() for s in surveys.surveys() if surveys.uses_frame_map(s.code)), "")
    return tab or INFO, ""


def open_part(params: Mapping[str, str], place: Place) -> str:
    """Inside a survey's tab, the part to open: its rules when the address
    asks for them (&part=rules), else its files and imports (""); "" outside a survey."""
    tab, survey = place
    return RULES if tab == DATA and survey and params.get("part", "").strip().lower() == RULES else ""
