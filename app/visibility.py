"""Admin -> Data visibility: rules that hide project data from roles, users
or everyone. They are applied on the server, before a page is drawn, so
hidden data never reaches the browser — not in a page, a search list, a
chart or a total.

A rule hides one scope of one project (a survey such as QES):
  project  the whole project;
  page     pages or parts of pages (PAGES);
  field    figures or identifying fields (FIELDS), together with every
           figure worked out from them (DERIVED) — a total never gives a
           hidden figure away;
  records  the records a filter matches (RECORD_FILTERS): Frame ID, licence
           number, region, stratum, ISIC4 or quarter (survey wave).
It applies to roles, users or everyone, and it either removes the data (it
does not appear at all) or masks it (shown as ●●●●, "Restricted"). A rule
can be switched off and can run between two dates (UAE days, both counted).

Admins are the super admins: a rule never applies to them unless it is for
everyone with "Include admins", or names them as users. They always keep
the Admin page, so they can change any rule.

Precedence, for each thing hidden (the project, a page, a field, a record
filter): the rules that name the user count first; without one, the role
and everyone rules count. Among those, removing wins over masking.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from . import calculations_fdi, calculations_qes
from .calc_common import clean, key_period, normalize_header
from .restricted import RESTRICTED
from .sanitize import plain_text

REMOVE, MASK = "remove", "mask"
METHODS = (REMOVE, MASK)
SCOPES = ("project", "page", "field", "records")
TARGETS = ("role", "user", "everyone")
ROLES = ("SUPERVISOR", "CONTROLLER", "USER")  # admins: "Include admins", or named as users
PAGES = ("home", "calculations", "comparison", "charts", "form_details", "isic")
SECTIONS = ("charts", "form_details", "isic")  # parts of the Calculations / Comparison pages
RECORD_FILTERS = ("frame_id", "license", "region", "stratum", "isic4", "quarter")
MAX_VALUES = 500
REASON_MAX = 1000

IDENTITY = ["establishment_name", "license_number", "people", "isic_activity"]
FIELDS = {
    "QES": {
        "figures": ["total_revenue", "total_expenses", "operations_cost", "raw_material", "bank_charges",
                    "employee_salary", "employees", "begin_inventory", "end_inventory", "fixed_assets", "comments"],
        "calculated": ["gross_output", "intermediate_consumption", "added_value", "profit", "average_salary"],
        "identity": IDENTITY,
    },
    "FDI": {
        "figures": ["current_assets", "non_current_assets", "current_liabilities", "non_current_liabilities",
                    "equity_in_form", "equity_7_1", "equity_7_2", "equity_7_3"],
        "calculated": ["total_assets", "total_liabilities", "calculated_equity"],
        "identity": IDENTITY,
    },
}

# A calculated figure and the figures it is worked out from: hiding any of
# these hides the calculated one too, the stronger way.
DERIVED = {
    "QES": {
        "gross_output": ["total_revenue", "begin_inventory", "end_inventory", "raw_material"],
        "intermediate_consumption": ["operations_cost", "bank_charges", "raw_material"],
        "added_value": ["gross_output", "intermediate_consumption"],
        "profit": ["total_revenue", "total_expenses", "begin_inventory", "end_inventory", "raw_material"],
        "average_salary": ["employee_salary", "employees"],
    },
    "FDI": {
        "total_assets": ["current_assets", "non_current_assets"],
        "total_liabilities": ["current_liabilities", "non_current_liabilities"],
        "calculated_equity": ["total_assets", "total_liabilities"],
    },
}

# The keys of a quarter's calculation (calc_qes_period / calc_fdi_period)
# each field gives its value to. A key under several fields hides when any
# of them does. FLAGS are yes / no checks: hidden, they read "no".
CALC_KEYS = {
    "QES": {
        "total_revenue": ["total_revenue"], "total_expenses": ["total_expenses"],
        "operations_cost": ["operations_cost", "operations_cost_from_ic"], "raw_material": ["raw_material"],
        "bank_charges": ["bank_charges"], "employee_salary": ["employee_salary", "compensation_exceeds_production"],
        "employees": ["employees"], "begin_inventory": ["begin_inventory"], "end_inventory": ["end_inventory"],
        "comments": ["comment_revenue", "comment_expense", "comment_inventory"],
        "gross_output": ["gross_output", "trade_margin", "total_production_zero", "total_production_negative",
                         "compensation_exceeds_production"],
        "intermediate_consumption": ["intermediate_consumption", "ic_from_file", "ic_pct"],
        "added_value": ["added_value", "av_pct", "validation_status"],
        "profit": ["profit", "profit_pct"],
        "average_salary": ["average_salary", "avg_compensation_low"],
        "isic_activity": ["business_type"],
    },
    "FDI": {
        "current_assets": ["current_assets"], "non_current_assets": ["non_current_assets"],
        "current_liabilities": ["current_liabilities"], "non_current_liabilities": ["non_current_liabilities"],
        "equity_in_form": ["equity_in_form", "equity_in_form_prev", "equation_difference",
                           "equity_items_difference", "equity_items_status", "status"],
        "equity_7_1": ["equity_7_1", "equity_items_total", "equity_items_difference", "equity_items_status", "status"],
        "equity_7_2": ["equity_7_2", "equity_items_total", "equity_items_difference", "equity_items_status", "status"],
        "equity_7_3": ["equity_7_3", "equity_7_3_prev", "equity_items_total", "equity_items_difference",
                       "equity_items_status", "status"],
        "total_assets": ["total_assets", "total_assets_file", "assets_change"],
        "total_liabilities": ["total_liabilities", "total_liabilities_file", "liabilities_change"],
        "calculated_equity": ["calculated_equity", "file_equity", "equation_difference", "status", "equity_change"],
        "establishment_name": ["establishment_name"],
    },
}
FLAGS = {"operations_cost_from_ic", "compensation_exceeds_production", "total_production_zero",
         "total_production_negative", "avg_compensation_low"}

# The survey-form detail groups (calculations_qes.DETAIL_GROUPS /
# calculations_fdi.COMPONENT_GROUPS, in order) and the field each belongs to.
_GROUP_FIELDS = {
    "QES": [["total_revenue"], ["total_expenses"], ["begin_inventory", "end_inventory"], ["fixed_assets"]],
    "FDI": [["current_assets"], ["non_current_assets"], ["current_liabilities"], ["non_current_liabilities"],
            ["equity_7_2"]],
}
_GROUP_TITLES = {
    "QES": [(en, ar) for en, ar, _ in calculations_qes.DETAIL_GROUPS],
    "FDI": [(g["title_en"], g["title_ar"]) for g in calculations_fdi.COMPONENT_GROUPS],
}

# The Record card's identifying fields.
META_KEYS = {
    "establishment_name": ["establishment_name"],
    "license_number": ["license", "earlier_licenses"],
    "people": ["auditor_name", "auditor_username", "enumerator_name", "enumerator_username",
               "supervisor_username", "supervisor_name"],
    "isic_activity": ["isic4", "isic4_desc", "activity_type"],
}

# The data columns a record filter reads (plain names, any quarter).
_FILTER_COLUMNS = {
    "license": {normalize_header(c) for c in calculations_qes.LICENSE_NUMBER},
    "region": {"regionid", "region"},
    "stratum": {"stratum"},
    "isic4": {"isic4"},
}
_LABEL = re.compile(r"^(?:(?:left|right)_)*(?:Q[1-4]_\d{4}_)?", re.IGNORECASE)
_QUARTER = re.compile(r"^Q[1-4]_\d{4}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class VisibilityError(ValueError):
    """args[0]: the i18n key of what is wrong with a rule."""


# Each field's label (i18n key); most are the pages' own labels.
FIELD_LABELS = {
    "total_revenue": "revenue", "total_expenses": "expenses", "operations_cost": "operations_cost",
    "raw_material": "raw_material", "bank_charges": "bank_charges", "employee_salary": "compensation",
    "employees": "employees", "begin_inventory": "inventory_start", "end_inventory": "inventory_end",
    "fixed_assets": "vis_field_fixed_assets", "comments": "comment", "gross_output": "gross_output",
    "intermediate_consumption": "intermediate_consumption", "added_value": "added_value", "profit": "profit",
    "average_salary": "average_salary", "current_assets": "current_assets", "non_current_assets": "non_current_assets",
    "current_liabilities": "current_liabilities", "non_current_liabilities": "non_current_liabilities",
    "equity_in_form": "total_equity", "equity_7_1": "equity_7_1", "equity_7_2": "paid_up_capital",
    "equity_7_3": "other_equity", "total_assets": "total_assets", "total_liabilities": "total_liabilities",
    "calculated_equity": "calculated_equity", "establishment_name": "establishment",
    "license_number": "license_number", "people": "vis_field_people", "isic_activity": "vis_field_isic_activity",
}


def fields_of(project: str) -> list[str]:
    groups = FIELDS.get(project, {"identity": IDENTITY})
    return [f for group in groups.values() for f in group]


def uae_today() -> str:
    """Today in the UAE (UTC+4), as YYYY-MM-DD: rules start and end on UAE days."""
    return (datetime.now(timezone.utc) + timedelta(hours=4)).date().isoformat()


def _stronger(a: str | None, b: str | None) -> str | None:
    return REMOVE if REMOVE in (a, b) else (a or b)


def _value(v) -> str:
    """A cell as compared by a record filter: trimmed, lower-case, 12.0 as 12."""
    return re.sub(r"^(\d+)\.0+$", r"\1", clean(v)).lower()


# ------------------------------------------------------------ the rules ---

def prepare(form: dict, projects: list[str], usernames: list[str]) -> dict:
    """A rule from the Admin form's fields, checked; VisibilityError otherwise.
    `form` maps each field to its value, or list of values."""
    def one(name: str) -> str:
        value = form.get(name, "")
        if isinstance(value, list):
            value = value[0] if value else ""
        return (value or "").strip()

    def many(name: str) -> list[str]:
        value = form.get(name, [])
        values = value if isinstance(value, list) else [value]
        return list(dict.fromkeys(v.strip() for v in values if v and v.strip()))

    project, scope, target, method = one("project_id"), one("scope_type"), one("target_type"), one("hide_method")
    if project not in projects:
        raise VisibilityError("vis_error_project")
    if scope not in SCOPES:
        raise VisibilityError("vis_error_scope")
    if scope == "page":
        scope_target = [p for p in many("pages") if p in PAGES]
        if not scope_target:
            raise VisibilityError("vis_error_pages")
    elif scope == "field":
        scope_target = [f for f in many("fields") if f in fields_of(project)]
        if not scope_target:
            raise VisibilityError("vis_error_fields")
    elif scope == "records":
        by = one("record_by")
        values = list(dict.fromkeys(v.strip() for v in re.split(r"[,;\n]+", one("record_values")) if v.strip()))
        if by not in RECORD_FILTERS or not values:
            raise VisibilityError("vis_error_records")
        if by == "quarter":
            values = [v.upper() for v in values]
            if not all(_QUARTER.match(v) for v in values):
                raise VisibilityError("vis_error_quarter")
        if len(values) > MAX_VALUES:
            raise VisibilityError("vis_error_too_many")
        scope_target = {"by": by, "values": values}
    else:
        scope_target = []
    if target == "role":
        target_ids = [r for r in many("roles") if r in ROLES]
        if not target_ids:
            raise VisibilityError("vis_error_roles")
    elif target == "user":
        known = {u.lower(): u for u in usernames}
        target_ids = [known[u.lower()] for u in many("users") if u.lower() in known]
        if not target_ids:
            raise VisibilityError("vis_error_users")
    elif target == "everyone":
        target_ids = []
    else:
        raise VisibilityError("vis_error_target")
    if method not in METHODS:
        raise VisibilityError("vis_error_method")
    start, end = one("start_date"), one("end_date")
    if (start and not _DATE.match(start)) or (end and not _DATE.match(end)) or (start and end and end < start):
        raise VisibilityError("vis_error_dates")
    reason = plain_text(one("reason"), multiline=True)
    if len(reason) > REASON_MAX:
        raise VisibilityError("vis_error_reason")
    return {"project_id": project, "scope_type": scope, "scope_target": scope_target, "target_type": target,
            "target_ids": target_ids, "hide_method": method,
            "include_admins": target == "everyone" and one("include_admins") == "1",
            "is_active": one("is_active") == "1", "start_date": start or None, "end_date": end or None,
            "reason": reason}


def state(rule: dict, today: str | None = None) -> str:
    """off, scheduled (starts later), ended, or on."""
    today = today or uae_today()
    if not rule["is_active"]:
        return "off"
    if rule.get("start_date") and today < rule["start_date"]:
        return "scheduled"
    if rule.get("end_date") and today > rule["end_date"]:
        return "ended"
    return "on"


def _level(rule: dict, viewer: dict) -> int:
    """How a rule applies to `viewer`: 2 names them, 1 by role or everyone, 0 not at all."""
    role = str(viewer.get("authorization") or "").upper()
    if rule["target_type"] == "user":
        name = str(viewer.get("username") or "").lower()
        return 2 if name and name in {u.lower() for u in rule["target_ids"]} else 0
    if role == "ADMIN":
        return 1 if rule["target_type"] == "everyone" and rule["include_admins"] else 0
    if rule["target_type"] == "everyone":
        return 1
    return 1 if role in rule["target_ids"] else 0


def applies(rule: dict, viewer: dict) -> bool:
    """Whether `rule` is for `viewer` (a user, by role or by everyone), whatever its dates."""
    return _level(rule, viewer) > 0


def describe(rule: dict, lang: str = "en") -> dict:
    """A rule in words, for the rules list and the audit log: scope, hidden
    from, method, dates, and all of it in one line (summary)."""
    from .i18n import t

    def listed(values: list[str], limit: int = 6) -> str:
        more = f" +{len(values) - limit}" if len(values) > limit else ""
        return ", ".join(values[:limit]) + more

    scope, target = rule["scope_type"], rule["scope_target"]
    if scope == "page":
        scope_text = listed([t(f"vis_page_{p}", lang) for p in target])
    elif scope == "field":
        scope_text = listed([t(FIELD_LABELS.get(f, f"vis_field_{f}"), lang) for f in target])
    elif scope == "records":
        scope_text = f"{t('vis_by_' + target['by'], lang)}: {listed(target['values'], 5)}"
    else:
        scope_text = t("vis_scope_project", lang)
    if rule["target_type"] == "role":
        hidden_from = listed([t(f"disclaimer_role_{r.lower()}", lang) for r in rule["target_ids"]])
    elif rule["target_type"] == "user":
        hidden_from = listed(rule["target_ids"])
    else:
        hidden_from = t("vis_everyone_admins" if rule["include_admins"] else "vis_everyone", lang)
    method = t(f"vis_method_short_{rule['hide_method']}", lang)
    start, end = rule.get("start_date"), rule.get("end_date")
    dates = f"{start or '…'} – {end or '…'}" if start or end else ""
    summary = (f"{rule['project_id']} · {scope_text} · {t('vis_hide_from', lang)}: {hidden_from} · {method}"
               f" · {t('vis_state_on' if rule['is_active'] else 'vis_state_off', lang)}" + (f" · {dates}" if dates else ""))
    return {"scope_text": scope_text, "hidden_from_text": hidden_from, "method_text": method, "dates_text": dates,
            "summary": summary}


def _items(rule: dict) -> list[tuple]:
    scope, target = rule["scope_type"], rule["scope_target"]
    if scope == "project":
        return [("project",)]
    if scope == "page":
        return [("page", p) for p in target]
    if scope == "field":
        return [("field", f) for f in target]
    return [("records", target["by"], tuple(sorted({_value(v) for v in target["values"]})))]


def view_for(viewer: dict | None, project: str, rules: list[dict], today: str | None = None) -> "View":
    """What `viewer` may see of `project` under `rules` (the rules in force today)."""
    today = today or uae_today()
    best: dict[tuple, tuple[int, str]] = {}
    for rule in rules:
        if not viewer or rule["project_id"] != project or state(rule, today) != "on":
            continue
        level = _level(rule, viewer)
        if not level:
            continue
        for item in _items(rule):
            held = best.get(item)
            if not held or level > held[0]:
                best[item] = (level, rule["hide_method"])
            elif level == held[0]:
                best[item] = (level, _stronger(held[1], rule["hide_method"]))
    return View(project, {item: method for item, (_, method) in best.items()})


# -------------------------------------------------------------- the view ---

class View:
    """One viewer's visibility of one project: which pages open, which
    records are left out, and which values each page must hide or mask."""

    def __init__(self, project: str, items: dict[tuple, str]):
        self.project = project
        self.items = items
        self.project_method = items.get(("project",))
        self.record_rules = [(item[1], set(item[2]), method) for item, method in items.items() if item[0] == "records"]
        self.restricted = bool(items)

    def page(self, page: str) -> str | None:
        """How `page` (or page part) is hidden: remove, mask or None."""
        method = _stronger(self.items.get(("page", page)), self.project_method)
        if page in SECTIONS:
            method = _stronger(method, self.items.get(("page", "comparison")) if page != "form_details" else None)
            if page == "isic":
                method = _stronger(method, self.items.get(("field", "isic_activity")))
        return method

    def opens(self, page: str) -> bool:
        return self.page(page) != REMOVE

    def landing(self) -> str | None:
        """The project page a link should open: Calculations, else Comparison, else none."""
        for page in ("calculations", "comparison"):
            if self.opens(page):
                return f"/{'survey' if page == 'calculations' else 'compare'}/{self.project.lower()}"
        return None

    def fields(self, page: str, masked_records: bool = False) -> dict[str, str]:
        """Every field `page` must hide, and how: the field rules, the figures
        worked out from them, and — when the project, the page or one of the
        records shown is masked — every field masked."""
        hidden = {item[1]: method for item, method in self.items.items() if item[0] == "field"}
        whole =_stronger(self.page(page), MASK if masked_records else None)
        if whole:
            for f in fields_of(self.project):
                hidden[f] = _stronger(hidden.get(f), MASK if whole == MASK else REMOVE)
        changed = True
        while changed:  # a calculated figure follows the figures it is worked out from
            changed = False
            for derived, inputs in DERIVED.get(self.project, {}).items():
                method = None
                for f in inputs:
                    method = _stronger(method, hidden.get(f))
                if method and _stronger(hidden.get(derived), method) != hidden.get(derived):
                    hidden[derived] = _stronger(hidden.get(derived), method)
                    changed = True
        return hidden

    # ------------------------------------------------------- records ---

    def _matches(self, record: dict, by: str, values: set[str]) -> bool:
        if by == "frame_id":
            return any(_value(record.get(k)) in values for k in ("frame_id", "old_frame_id") if record.get(k))
        names = _FILTER_COLUMNS[by]
        return any(normalize_header(_LABEL.sub("", k)) in names and _value(v) in values
                   for k, v in record["data"].items())

    def removed_quarters(self) -> set[str]:
        return {v.upper() for by, values, m in self.record_rules if by == "quarter" and m == REMOVE for v in values}

    def masked_quarters(self) -> set[str]:
        return {v.upper() for by, values, m in self.record_rules if by == "quarter" and m == MASK for v in values}

    def keep_records(self, records: list[dict]) -> list[dict]:
        """`records` without those a remove rule hides; a removed quarter's
        columns are taken out of copies (the shared records stay whole)."""
        rules = [(by, values) for by, values, m in self.record_rules if m == REMOVE and by != "quarter"]
        quarters = self.removed_quarters()
        if not rules and not quarters:
            return records
        out = []
        for r in records:
            if any(self._matches(r, by, values) for by, values in rules):
                continue
            if quarters and any(key_period(k) in quarters for k in r["data"]):
                r = {**r, "data": {k: v for k, v in r["data"].items() if key_period(k) not in quarters}}
            out.append(r)
        return out

    def masks_records(self, records: list[dict]) -> bool:
        """Whether a mask rule matches any of `records` (all their values are then masked)."""
        return any(self._matches(r, by, values) for r in records
                   for by, values, m in self.record_rules if m == MASK and by != "quarter")

    # ---------------------------------------------------------- values ---

    def _calc_hidden(self, hidden: dict[str, str]) -> set[str]:
        return {k for f in hidden for k in CALC_KEYS.get(self.project, {}).get(f, [])}

    def mask_calc(self, calc: dict | None, hidden: dict[str, str]) -> dict | None:
        """A copy of one quarter's calculation with the hidden values replaced."""
        if not calc:
            return calc
        keys = self._calc_hidden(hidden)
        if calc.get("period") in self.masked_quarters():
            keys = {k for k in calc if k not in ("period", "business_class", "has_cost_of_goods", "prev", "in_file")}
        out = {k: ((False if k in FLAGS else RESTRICTED) if k in keys else v) for k, v in calc.items()}
        for nested in ("prev", "begin", "end"):
            if isinstance(calc.get(nested), dict):
                out[nested] = {k: (RESTRICTED if k in keys and v is not None else v) for k, v in calc[nested].items()}
        return out

    def mask_result(self, result: dict | None, hidden: dict[str, str]) -> dict | None:
        if not result or not result.get("calcs"):
            return result
        calcs = [self.mask_calc(c, hidden) for c in result["calcs"]]
        out = {**result, "calcs": calcs, "first": calcs[0]}
        if "last" in result:
            out["last"] = calcs[-1]
        return out

    def mask_groups(self, groups: list[dict], hidden: dict[str, str], period: str | None = None) -> list[dict]:
        """Survey-form detail groups: a removed field's group left out, a
        masked one's values masked."""
        titles = _GROUP_TITLES.get(self.project, [])
        owners = _GROUP_FIELDS.get(self.project, [])
        whole = _stronger(MASK if period in self.masked_quarters() else None, self.page("form_details"))
        out = []
        for g in groups:
            index = next((i for i, pair in enumerate(titles) if g["title"] in pair), None)
            method = whole
            for f in (owners[index] if index is not None else []):
                method = _stronger(method, hidden.get(f))
            if method == REMOVE:
                continue
            if method == MASK:
                g = {**g, "rows": [{**r, "value": RESTRICTED, **({"prev": RESTRICTED} if r.get("prev") is not None else {})}
                                   for r in g["rows"]]}
            out.append(g)
        return out

    def mask_meta(self, meta: dict | None, hidden: dict[str, str]) -> dict | None:
        """The Record card's identifying fields: removed ones emptied, masked ones masked."""
        if not meta:
            return meta
        out = dict(meta)
        for field, keys in META_KEYS.items():
            method = hidden.get(field)
            for k in keys:
                if method and k in out:
                    out[k] = ([] if isinstance(out[k], list) else "") if method == REMOVE else RESTRICTED
        return out

    def mask_choices(self, choices: list[dict], hidden: dict[str, str]) -> list[dict]:
        """The Frame ID search list: hidden names masked or left out; a hidden
        licence number is never listed, and cannot be searched."""
        name, licence = hidden.get("establishment_name"), hidden.get("license_number")
        if not name and not licence:
            return choices
        return [{**c, **({"name": "" if name == REMOVE else str(RESTRICTED)} if name else {}),
                 **({"license": "", "licenses": set(), "names": set()} if licence else {})} for c in choices]

    def mask_chart(self, chart: dict | None, hidden: dict[str, str]) -> dict | None:
        """Trend charts without the hidden variables (a chart cannot show
        ●●●●); None without any left. A masked charts section keeps only
        {"restricted": True} for its placeholder."""
        if not chart:
            return chart
        method = self.page("charts")
        if method == REMOVE:
            return None
        if method == MASK or self.masked_quarters() & set(chart.get("periods", ())):
            return {"restricted": True}
        keys = self._calc_hidden(hidden)
        variables = [v for v in chart["variables"] if v["key"] not in keys]
        if not variables:
            return None
        return {**chart, "variables": variables, "series": {v["key"]: chart["series"][v["key"]] for v in variables},
                "default": [k for k in chart["default"] if k not in keys] or [variables[0]["key"]]}

    def mask_isic_rows(self, rows: list[dict], hidden: dict[str, str]) -> list[dict]:
        """The ISIC check table: a hidden licence number masked or left out;
        ISIC and activity masked when that section is (removing it drops the table)."""
        section, licence = self.page("isic"), hidden.get("license_number")
        if section == REMOVE:
            return []
        out = []
        for r in rows:
            r = dict(r)
            if licence:
                r["license"] = "" if licence == REMOVE else RESTRICTED
                r["license_in_quarter"] = True
            if section == MASK or r.get("period") in self.masked_quarters():
                r.update(isic4=RESTRICTED, activity=RESTRICTED, changed=False, isic_changed=False,
                         activity_changed=False, no_data=False, restricted=True)
            out.append(r)
        return out


    def column_field(self, column: str) -> str | None:
        """The field a stored data column belongs to (its quarter label and
        _PREV ending ignored), or None."""
        name = normalize_header(_LABEL.sub("", column))
        name = name[:-4] if name.endswith("prev") else name
        for field, names in _COLUMNS.get(self.project, {}).items():
            if name in names:
                return field
        for prefix, field in _COLUMN_PREFIXES.get(self.project, ()):
            if name.startswith(prefix):
                return field
        return None

    def mask_history(self, entries: list[dict]) -> list[dict]:
        """Admin -> Database import history, for an admin a rule includes:
        the entries of removed records or quarters left out, each hidden
        field's old and new values left out or masked, and the hidden
        name or licence number of the establishment too."""
        if not self.restricted:
            return entries
        if self.project_method == REMOVE:
            return []
        hidden = self.fields("history")
        removed_frames = {v for by, values, m in self.record_rules if by == "frame_id" and m == REMOVE for v in values}
        masked_frames = {v for by, values, m in self.record_rules if by == "frame_id" and m == MASK for v in values}
        out = []
        for e in entries:
            frame, quarter = _value(e["frame_id"]), (e.get("quarter") or "").upper()
            if frame in removed_frames or quarter in self.removed_quarters():
                continue
            whole = MASK if frame in masked_frames or quarter in self.masked_quarters() else None
            fields = []
            for column, old, new in e["fields"]:
                field = self.column_field(column)
                method = _stronger(whole, hidden.get(field) if field else None)
                if method != REMOVE:
                    fields.append([column, str(RESTRICTED), str(RESTRICTED)] if method == MASK else [column, old, new])
            e = {**e, "fields": fields}
            for field, key in (("establishment_name", "name"), ("license_number", "license")):
                if hidden.get(field) and e.get(key):
                    e[key] = "" if hidden[field] == REMOVE else str(RESTRICTED)
            out.append(e)
        return out


def _names(*column_lists) -> set[str]:
    return {normalize_header(c) for columns in column_lists for c in columns}


_q, _f = calculations_qes, calculations_fdi
_PEOPLE = _names(["AUDITOR_NAME", "AUDITOR_NAME_EN", "AUDITOR_NAME_AR", "ENUMERATOR_NAME", "ENUMERATOR_NAME_EN",
                  "ENUMERATOR_NAME_AR", "Auditor_User_Name", "ENUMERATOR_User_name", "AUD_Supervisor_USER_Name",
                  "Supervisor_USER_Name", "ENU_Supervisor_User_Name"])
_IDENTITY_COLUMNS = {"establishment_name": _names(["ESTABLISHMENT_NAME"]), "license_number": _names(_q.LICENSE_NUMBER),
                     "people": _PEOPLE,
                     "isic_activity": _names(["ISIC4", "ISIC4_DESC_EN", "ISIC4_DESC_AR"], _q.ACTIVITY_EN, _q.ACTIVITY_AR)}
# Each field's stored columns (exact names), then column-name beginnings for
# the survey-form items (T3_ revenue lines, CURR_AS_Q3_ items, ...).
_COLUMNS = {
    "QES": {"total_revenue": _names(_q.REVENUE, ["MAIN_REVENUE"]), "total_expenses": _names(_q.EXPENSES),
            "operations_cost": _names(_q.OPS_COST), "raw_material": _names(_q.RAW_MATERIAL),
            "bank_charges": _names(_q.BANK_CHARGES), "employee_salary": _names(_q.EMP_SALARY),
            "employees": _names(_q.EMPLOYEES), "begin_inventory": _names(_q.INV_BEGIN, _q.INV_BEGIN_TRADE),
            "end_inventory": _names(_q.INV_END, _q.INV_END_TRADE),
            "comments": _names(_q.COMMENT_REV, _q.COMMENT_EXP, _q.COMMENT_INV),
            "gross_output": _names(["TOTAL_PRODUCTION", "TRADE_MARGIN"]),
            "intermediate_consumption": _names(_q.IC_FILE), "added_value": _names(["VALUE_ADDED"]),
            **_IDENTITY_COLUMNS},
    "FDI": {"current_assets": _names(_f.CURRENT_ASSETS, _f.CURRENT_ASSETS_BEGIN),
            "non_current_assets": _names(_f.NON_CURRENT_ASSETS, _f.NON_CURRENT_ASSETS_BEGIN),
            "current_liabilities": _names(_f.CURRENT_LIAB, _f.CURRENT_LIAB_BEGIN),
            "non_current_liabilities": _names(_f.NON_CURRENT_LIAB, _f.NON_CURRENT_LIAB_BEGIN),
            "equity_in_form": _names(_f.EQUITY_IN_FORM, _f.EQUITY_IN_FORM_BEGIN),
            "equity_7_2": _names(_f.PAID_UP_CAPITAL), "equity_7_3": _names(_f.OTHER_EQUITY),
            "total_assets": _names(_f.TOTAL_ASSETS_FILE, _f.TOTAL_ASSETS_FILE_BEGIN),
            "total_liabilities": _names(_f.TOTAL_LIAB_FILE, _f.TOTAL_LIAB_FILE_BEGIN),
            "calculated_equity": _names(_f.EQUITY_CALCULATED_FILE, _f.DIFFERENCE_FILE),
            **_IDENTITY_COLUMNS},
}
_COLUMN_PREFIXES = {
    "QES": [("t3", "total_revenue"), ("t4", "total_expenses"),
            ("t5", "end_inventory"), ("t6", "fixed_assets"), ("comment", "comments")],
    "FDI": [("ncurrasq4", "non_current_assets"), ("currasq3", "current_assets"), ("currliabq5", "current_liabilities"),
            ("lngliabq6", "non_current_liabilities"), ("eqq772", "equity_7_2"), ("eqq7d", "equity_7_2"),
            ("eqq7e", "equity_7_2"), ("eqq773", "equity_7_3"), ("eqq771", "equity_7_1")],
}


def is_shown(hidden: dict[str, str], *fields: str) -> bool:
    """False when any of `fields` is removed: its row or column is left out."""
    return not any(hidden.get(f) == REMOVE for f in fields)
