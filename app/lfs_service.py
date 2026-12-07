"""The LFS pages' data — Validation (/survey/lfs) and Comparison (/compare/lfs):
the LFS records read through the placeholder layout (domain/lfs), who may
open which Sample ID, the rule hits with the page's filters, what each page
shows, and the .xlsx export.

Until LFS is switched on (survey registry: enabled=False) only admins open
the pages, and lfs.db exists only where a test made it: the live server
shows "No LFS data yet". Uploads and imports stay off until the real LFS
columns are in.

Who opens which Sample ID, as for a Frame ID (auth.visible_records): an
admin or supervisor every one; anyone else those whose auditor, enumerator
or supervisor username names them — a controller, their team — in the
current quarter (the newest that names someone), with every quarter of
such a household.

Privacy: a household's records are read through layout.read_person, so
names, phone numbers, Emirates IDs and addresses never get this far.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from . import auth
from . import database as db
from . import i18n
from .calc_common import period_label
from .domain import surveys
from .domain.lfs import comparison, household, layout, rules
from .domain.lfs.household import Person
from .logs_export import HEADER_FILL, HEADER_FONT, WRAP

SURVEY = "LFS"
HITS_SHOWN = 1000  # the Validation page's hit list at most; the .xlsx download has every match
STAFF_ROLES = ("auditor", "enumerator")  # the Auditor / enumerator filter


def survey() -> surveys.Survey:
    return surveys.get(SURVEY)


def switched_on() -> bool:
    return survey().enabled


def pages_open(identity: dict | None) -> bool:
    """The LFS pages open for everyone signed in once LFS is switched on;
    before that, for admins only (the registry's admin_pages)."""
    return bool(identity) and (switched_on() or (survey().admin_pages and auth.is_admin(identity)))


# ------------------------------------------------------------------ data ---

@dataclass(frozen=True)
class Data:
    records: list                          # what it was read from (the cache's key)
    people: list[Person]
    grouped: dict[str, dict[str, list[Person]]]   # Sample ID -> quarter -> person rows
    hits: list[rules.Hit]                  # every rule hit, every household
    periods: list[str]                     # every quarter, in time order
    staff: dict[tuple[str, str], dict[str, set[str]]]  # (Sample ID, quarter) -> role -> usernames
    assignment_period: str | None          # the quarter whose staff decide who opens a household


_data_cache: dict[str, Data] = {}


def data() -> Data:
    """The LFS data, worked out once per change of lfs.db."""
    records = db.records_if_any(SURVEY)
    cached = _data_cache.get(SURVEY)
    if cached and cached.records is records:
        return cached
    people = household.people(records)
    grouped = household.households(people)
    staff: dict[tuple[str, str], dict[str, set[str]]] = {}
    for p in people:
        for role, username in p.staff:
            staff.setdefault((p.sample_id, p.period), {}).setdefault(role, set()).add(username)
    named = sorted({period for (_, period) in staff}, key=household.period_key)
    periods = household.periods(people)
    out = Data(records, people, grouped, rules.check_all(grouped), periods, staff,
               named[-1] if named else (periods[-1] if periods else None))
    _data_cache[SURVEY] = out
    return out


def openable(user: dict | None, d: Data) -> set[str]:
    """The Sample IDs `user` may open (module docstring)."""
    if not user:
        return set()
    if auth.sees_all_records(user):
        return set(d.grouped)
    tokens = auth.access_tokens(user)
    if not tokens:
        return set()
    return {sid for (sid, period), roles in d.staff.items() if period == d.assignment_period
            and tokens & {auth.norm_user(u) for names in roles.values() for u in names}}


def find_sample(choices: set[str], sample_id: str) -> str | None:
    """The Sample ID among `choices` that `sample_id` names (any case), else None."""
    wanted = sample_id.strip().lower()
    return next((sid for sid in choices if sid.lower() == wanted), None) if wanted else None


def staff_choices(d: Data, samples: set[str]) -> list[dict]:
    """The auditors and enumerators of these households, any quarter: {username, name}."""
    names = {u for (sid, _), roles in d.staff.items() if sid in samples for r in STAFF_ROLES for u in roles.get(r, ())}
    return sorted(({"username": u, "name": auth.account_name(u)} for u in names), key=lambda s: s["name"].lower())


# --------------------------------------------------------------- filters ---

def read_filter(params, d: Data, staff: list[dict]) -> dict:
    """The Validation page's filters from its query string, each kept only
    when it is one the page offers: quarter, rule, severity, staff (the
    username of one of `staff`, staff_choices) and sample_id."""
    quarter = params.get("quarter", "").strip()
    rule = params.get("rule", "").strip().upper()
    severity = params.get("severity", "").strip().lower()
    person = auth.norm_user(params.get("staff", ""))
    return {"quarter": quarter if quarter in d.periods else "",
            "rule": rule if rule in rules.BY_ID else "",
            "severity": severity if severity in rules.SEVERITIES else "",
            "staff": next((s["username"] for s in staff if person and auth.norm_user(s["username"]) == person), ""),
            "sample_id": params.get("sample_id", "").strip()}


def filter_text(f: dict) -> str:
    """The filters as the activity log records them."""
    parts = [f"{key}={f[key]}" for key in ("quarter", "rule", "severity", "staff") if f.get(key)]
    return ", ".join(parts) or "no filters"


def filtered_hits(d: Data, samples: set[str], f: dict, by_rule: bool = True) -> list[rules.Hit]:
    """The hits in these households that match the filters (`by_rule`
    False: every rule, for the summary's counts)."""
    staff = auth.norm_user(f["staff"])

    def staff_match(hit: rules.Hit) -> bool:
        roles = d.staff.get((hit.sample_id, hit.period), {})
        return any(auth.norm_user(u) == staff for r in STAFF_ROLES for u in roles.get(r, ()))

    return [h for h in d.hits if h.sample_id in samples
            and (not f["quarter"] or h.period == f["quarter"])
            and (not by_rule or not f["rule"] or h.rule_id == f["rule"])
            and (not f["severity"] or h.rule.severity == f["severity"])
            and (not staff or staff_match(h))]


# ------------------------------------------------------------- page rows ---

def _empty(lang: str) -> str:
    return i18n.t("lfs_empty_value", lang)


def value_text(key: str, value, lang: str) -> str:
    """A value involved in a hit, as the page shows it: a code with its
    label, a quarter as its name, an empty one as "(empty)"."""
    text = layout.value_text(value)
    if text == "":
        return _empty(lang)
    field = {"previous_sex": "sex"}.get(key, key)
    if field in layout.CODE_LISTS:
        entry = layout.find_code(field, text)
        return f"{entry.label(lang)} ({entry.code})" if entry else text
    if key in ("previous_quarter", "first_quarter"):
        return period_label(text, lang)
    return text


def rule_brief(hit: rules.Hit, lang: str) -> dict:
    r = hit.rule
    return {"id": r.id, "severity": r.severity, "severity_label": r.severity_label(lang),
            "description": r.description(lang)}


def person_row(p: Person, hits: list[rules.Hit], lang: str) -> dict:
    """A person as the household view and the roster show them, with the
    rules that hit them in that quarter."""
    own = [rule_brief(h, lang) for h in hits if h.sample_id == p.sample_id and h.period == p.period and h.line == p.line]
    return {"line": p.line, "relationship": p.relationship, "kind": p.kind,
            "relationship_label": layout.code_label("relationship_to_head", p.relationship, lang) or _empty(lang),
            "age": p.age_text or _empty(lang), "sex": p.sex, "sex_label": layout.code_label("sex", p.sex, lang) or _empty(lang),
            "nationality_label": layout.code_label("nationality_group", p.nationality_group, lang) or _empty(lang),
            "hits": own, "error": any(h["severity"] == rules.ERROR for h in own)}


def hit_rows(d: Data, hits: list[rules.Hit], lang: str) -> list[dict]:
    """The hit list's rows (and the export's)."""
    names: dict[str, str] = {}

    def people_of(hit: rules.Hit, role: str) -> str:
        found = sorted(d.staff.get((hit.sample_id, hit.period), {}).get(role, ()))
        return ", ".join(names.setdefault(u, auth.account_name(u)) for u in found)

    rows = []
    for h in hits:
        r = h.rule
        values = [(rules.value_label(k, lang), value_text(k, v, lang)) for k, v in h.values]
        rows.append({
            "sample_id": h.sample_id, "line": h.line, "period": h.period, "quarter": period_label(h.period, lang),
            "relationship_label": layout.code_label("relationship_to_head", h.relationship, lang) if h.line else "",
            "rule_id": r.id, "severity": r.severity, "severity_label": r.severity_label(lang),
            "description": r.description(lang), "involved": values,
            "values_text": " · ".join(f"{label}: {value}" for label, value in values),
            "auditor": people_of(h, "auditor"), "enumerator": people_of(h, "enumerator"),
        })
    return rows


def summary(hits: list[rules.Hit], lang: str) -> list[dict]:
    """Every rule, with how many of these hits are its own."""
    return [{"id": r.id, "group": rules.GROUPS[r.group][1 if lang == "ar" else 0], "description": r.description(lang),
             "severity": r.severity, "severity_label": r.severity_label(lang), "quarters": rules.quarters_text(r),
             "count": sum(1 for h in hits if h.rule_id == r.id)} for r in rules.RULES]


def household_view(d: Data, sample_id: str, period: str, lang: str) -> dict:
    """One household in one quarter (household.view), with every person's
    rule hits there and the household's own (no head)."""
    members = d.grouped[sample_id][period]
    hits = [h for h in d.hits if h.sample_id == sample_id and h.period == period]
    sections = household.view(members)
    return {"sample_id": sample_id, "period": period, "quarters": list(d.grouped[sample_id]),
            "sections": {name: [person_row(p, hits, lang) for p in people] for name, people in sections.items()},
            "household_hits": [rule_brief(h, lang) for h in hits if not h.line],
            "members": len(members)}


def comparison_view(d: Data, sample_id: str, year: int, lang: str) -> dict:
    """One household across the 4 quarters of `year` (comparison.compare), as the page shows it."""
    by_period = d.grouped[sample_id]
    hits = [h for h in d.hits if h.sample_id == sample_id]
    result = comparison.compare(by_period, year, hits)

    def roster(rows: list[dict]) -> list[dict]:
        out = []
        for row in rows:
            cells = []
            for cell in row["cells"]:
                person = cell["person"]
                cells.append({"period": cell["period"], "status": cell["status"], "changed": sorted(cell["changed"]),
                              "person": person_row(person, hits, lang) if person else None})
            out.append({"line": row["line"], "cells": cells,
                        "latest": person_row(row["latest"], hits, lang),
                        "events": [{"kind": kind, "period": p, "quarter": period_label(p, lang)} for kind, p in row["events"]]})
        return out

    across = [h for h in hits if h.period in result["quarters"] and h.rule.across_quarters]
    return {
        "year": year, "years": comparison.years(by_period),
        "quarters": [{"period": q, "label": period_label(q, lang), "present": q in by_period} for q in result["quarters"]],
        "heads": [{**h, "heads": [person_row(p, hits, lang) for p in h["heads"]]} for h in result["heads"]],
        "members": roster(result["members"]), "domestic_workers": roster(result["domestic_workers"]),
        "summary": result["summary"],
        "across_rows": hit_rows(d, sorted(across, key=lambda h: (household.period_key(h.period), household.line_key(h.line))), lang),
        "household_hits": [rule_brief(h, lang) | {"period": h.period} for h in result["household_hits"]],
    }


# ----------------------------------------------------------------- export ---

EXPORT_COLUMNS = [("sample_id", 14), ("line", 12), ("relationship_label", 22), ("quarter", 18), ("rule_id", 12),
                  ("severity_label", 12), ("description", 50), ("values_text", 60), ("auditor", 24), ("enumerator", 24)]
EXPORT_TITLES = {"sample_id": "lfs_sample_id", "line": "lfs_person_line", "relationship_label": "lfs_relationship",
                 "quarter": "lfs_quarter", "rule_id": "lfs_rule", "severity_label": "lfs_severity",
                 "description": "lfs_description", "values_text": "lfs_values", "auditor": "lfs_auditor",
                 "enumerator": "lfs_enumerator"}


def export_workbook(rows: list[dict], f: dict, lang: str) -> bytes:
    """The hit list as .xlsx, in the page's language (right to left in
    Arabic): the hits the page's filters match, then a sheet with those
    filters and the draft note."""
    wb = Workbook()
    ws = wb.active
    ws.title = i18n.t("lfs_export_sheet", lang)
    ws.sheet_view.rightToLeft = lang == "ar"
    for c, (key, width) in enumerate(EXPORT_COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(c)].width = width
        cell = ws.cell(row=1, column=c, value=i18n.t(EXPORT_TITLES[key], lang))
        cell.font, cell.fill, cell.alignment = HEADER_FONT, HEADER_FILL, WRAP
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(EXPORT_COLUMNS))}{len(rows) + 1}"
    for r, row in enumerate(rows, start=2):
        for c, (key, _) in enumerate(EXPORT_COLUMNS, start=1):
            ws.cell(row=r, column=c, value=row[key]).alignment = WRAP
    about = wb.create_sheet(i18n.t("lfs_export_filters_sheet", lang))
    about.sheet_view.rightToLeft = lang == "ar"
    about.column_dimensions["A"].width, about.column_dimensions["B"].width = 26, 60
    rule = rules.BY_ID.get(f["rule"])
    for line in ((i18n.t("lfs_filter_quarter", lang), period_label(f["quarter"], lang) if f["quarter"] else i18n.t("lfs_all", lang)),
                 (i18n.t("lfs_filter_rule", lang), f"{rule.id} {rule.description(lang)}" if rule else i18n.t("lfs_all", lang)),
                 (i18n.t("lfs_filter_severity", lang), rules.SEVERITY_LABELS[f["severity"]][1 if lang == "ar" else 0]
                  if f["severity"] else i18n.t("lfs_all", lang)),
                 (i18n.t("lfs_filter_staff", lang), auth.account_name(f["staff"]) if f["staff"] else i18n.t("lfs_all", lang)),
                 (i18n.t("lfs_sample_id", lang), f["sample_id"] or i18n.t("lfs_all", lang)),
                 (i18n.t("lfs_count", lang), len(rows)),
                 ("", rules.DRAFT_NOTE[1 if lang == "ar" else 0])):
        about.append(list(line))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
