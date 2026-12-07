"""Which survey, and so which department, an activity-log entry is about —
worked out when the log is read, from what the entry already records (its
action and details), through the survey registry. Nothing extra is stored,
so entries written before the registry read the same way (FISQ_… is FDI).

An entry is about a survey when
  - its action starts with the survey's code, or an earlier one:
    QES_DB_IMPORTED, FDI_DATA_UPLOADED, QES_ASSIGNMENTS_UPLOADED,
    FDI_FRAME_MAP_REMOVED, AES_DB_QUERY_SAVED, FISQ_DB_IMPORTED (FDI);
  - its details start with the code, for the actions that write it there:
    "QES / F101" (a survey or comparison page, a refused record), "QES" (a
    variable reference download), "QES D90" (the import history searched
    for a survey), "#3: QES · …" (a Data visibility rule added, saved,
    duplicated, deleted, or — since 2026-12-08 — switched on or off:
    "#3: QES · on");
  - it opens a survey's guide (GUIDE_VIEW "qes"), previews Data visibility
    for a project (VISIBILITY_PREVIEW_STARTED "… / QES"), or is a refused
    visit to a survey's admin address (ADMIN_ACCESS_DENIED
    "/admin/upload/qes/preview").
A department page view (DEPARTMENT_VIEW "social") is about that department,
with no survey. Everything else — signing in, feedback, accounts, settings,
a rule switched on or off before 2026-12-08 ("#3" names no project) — is
General.

Only the display reads it this way: no stored entry is ever rewritten
(FISQ_DB_IMPORTED stays as it was written, shown under FDI).

Pure Python: it imports nothing from the app but the registry.
"""
from __future__ import annotations

import re

from . import surveys

GENERAL = "general"
DEPARTMENT_FILTERS = (*surveys.DEPARTMENTS, GENERAL)  # the log filter's Department choices, after All

# Actions whose details start with the survey code.
_DETAILS_FIRST = {"SURVEY_FRAME_VIEW", "PROJECT_COMPARISON_VIEW", "RECORD_ACCESS_DENIED",
                  "VARIABLE_REFERENCE_DOWNLOADED", "IMPORT_HISTORY_VIEW"}
_RULE_CHANGES = {"VISIBILITY_RULE_ADDED", "VISIBILITY_RULE_SAVED", "VISIBILITY_RULE_DUPLICATED",
                 "VISIBILITY_RULE_DELETED", "VISIBILITY_RULE_ON", "VISIBILITY_RULE_OFF"}
_RULE = re.compile(r"#\d+: (\w+) · ")


def survey_of(action: str | None, details: str | None) -> surveys.Survey | None:
    """The survey a log entry is about (module docstring), else None."""
    action, details = (action or "").strip(), (details or "").strip()
    if "_" in action and (survey := surveys.resolve(action.split("_", 1)[0])):
        return survey
    if action in _DETAILS_FIRST:
        return surveys.resolve(re.split(r"[\s/]+", details, maxsplit=1)[0])
    if action in _RULE_CHANGES:
        rule = _RULE.match(details)
        return surveys.resolve(rule.group(1)) if rule else None
    if action == "GUIDE_VIEW":
        return surveys.resolve(details)
    if action == "VISIBILITY_PREVIEW_STARTED":
        return next((s for part in details.split(" / ")[1:] if (s := surveys.resolve(part))), None)
    if action == "ADMIN_ACCESS_DENIED" and details.startswith("/admin/"):
        # a path part that is a survey's code: /admin/database/qes, /admin/variables/fdi.xlsx, assign_qes, map_fdi
        return next((s for part in re.split(r"[/._?=&]+", details.lower()) if (s := surveys.resolve(part))), None)
    return None


def scope(action: str | None, details: str | None) -> tuple[str, str]:
    """(department code or GENERAL, survey code or "") of a log entry."""
    survey = survey_of(action, details)
    if survey:
        return survey.department, survey.code
    if (action or "") == "DEPARTMENT_VIEW" and (details or "").strip() in surveys.DEPARTMENTS:
        return (details or "").strip(), ""
    return GENERAL, ""
