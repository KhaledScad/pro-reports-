"""The survey departments, step 5: the Action logs' Department and Survey
filters and Survey column, on the Admin page and in its .xlsx download. Each
entry's survey is worked out when the log is read, from its action and
details (app/domain/log_scope.py): nothing new is stored. Made-up log
entries and accounts only (tests/support.py)."""
import io
import re
import unittest
from unittest import mock

from openpyxl import load_workbook

from tests import support
from app import app as app_module
from app import database as db
from app.domain import log_scope, surveys

# Made-up entries at fixed times (UTC): (time, username, role, action, details), with the
# department and survey each is about. Old ones too: FISQ (FDI's earlier code), a role and
# details left empty by an older version.
ENTRIES = [
    (("2026-11-10T08:00:00Z", "admin", "ADMIN", "LOGIN_FAILED", "Invalid username or password"), ("general", "")),
    (("2026-11-10T09:00:00Z", "fatima", "USER", "SURVEY_FRAME_VIEW", "QES / F101"), ("economic", "QES")),
    (("2026-11-10T10:00:00Z", "fatima", "USER", "PROJECT_COMPARISON_VIEW", "FDI / F201 + F202"), ("economic", "FDI")),
    (("2026-11-10T11:00:00Z", "fatima", "USER", "DEPARTMENT_VIEW", "social"), ("social", "")),
    (("2026-11-10T12:00:00Z", "fatima", "USER", "FEEDBACK_SUBMITTED", "FB-000001 (0 attachments)"), ("general", "")),
    (("2026-11-10T13:00:00Z", "admin", "ADMIN", "USER_CREATED", "newuser"), ("general", "")),
    (("2026-11-10T14:00:00Z", "admin", "ADMIN", "AES_DATA_UPLOADED", "aes.xlsx / sheet: S / records: 3"), ("economic", "AES")),
    (("2026-11-10T15:00:00Z", "admin", "ADMIN", "FISQ_DATA_UPLOADED", "fisq.xlsx / sheet: S / records: 2"), ("economic", "FDI")),
    (("2026-11-10T16:00:00Z", "SYSTEM", "SYSTEM", "QES_DB_IMPORTED", "QES: 3 records imported (1 updated, 0 new, 0 removed)"),
     ("economic", "QES")),
    (("2026-11-10T17:00:00Z", "SYSTEM", "SYSTEM", "FISQ_DB_IMPORTED", "FISQ: 2 records imported (1 updated, 0 new, 0 removed)"),
     ("economic", "FDI")),
    (("2026-11-10T18:00:00Z", "sup", "SUPERVISOR", "ADMIN_ACCESS_DENIED", "/admin/upload/lfs/preview"), ("social", "LFS")),
    (("2026-11-10T19:00:00Z", "admin", "ADMIN", "VISIBILITY_RULE_ON", "#3"), ("general", "")),
    (("2026-11-10T20:00:00Z", "admin", "ADMIN", "VISIBILITY_RULE_ADDED", "#4: FDI · Entire project · Hidden from: USER · Mask"),
     ("economic", "FDI")),
    (("2026-11-10T21:00:00Z", "ctrl", None, "OLD_ACTION", None), ("general", "")),
]
SYSTEM_ACTIONS = {"QES_DB_IMPORTED", "FISQ_DB_IMPORTED"}
SINCE = {"log_from": "2026-11-01"}  # every entry, whatever today's date
# The page's own entries while a test reads it: they are General, and checked apart.
NOISE = {"ADMIN_PANEL_VIEW", "LOGS_EXPORTED", "LOGIN_SUCCESS"}
USER_ROW = re.compile(r"<tr><td>[^<]*</td><td>[^<]*</td><td>[^<]*</td><td>[^<]*</td><td>([^<]*)</td>"
                      r"<td>[^<]*</td><td>[^<]*</td><td>([^<]*)</td></tr>")
SYSTEM_ROW = re.compile(r'<tr><td style="white-space:nowrap;">[^<]*</td><td>([^<]*)</td>.*?<td>([^<]*)</td><td>[^<]*</td></tr>', re.S)


def seed() -> None:
    support.clear_logs()
    with db.get_conn("main") as conn:
        conn.executemany("INSERT INTO logs (time, username, role, action, details, ip_address) VALUES (?, ?, ?, ?, ?, '')",
                         [row for row, _ in ENTRIES])


def expected(tab: str, department: str = "", survey: str = "") -> list[tuple[str, str]]:
    """(action, survey) of the entries the filter keeps, newest first."""
    rows = [(row[3], scope) for row, scope in ENTRIES if (row[3] in SYSTEM_ACTIONS) == (tab == "system")]
    return [(action, s) for action, (d, s) in reversed(rows)
            if (not department or d == department) and (not survey or s == survey)]


def combinations():
    """Every Department choice with every Survey choice the page offers for it."""
    for department in ("", *log_scope.DEPARTMENT_FILTERS):
        listed = surveys.surveys(None if not department else department, include_disabled=True) \
            if department != log_scope.GENERAL else ()
        for survey in ("", *(s.code for s in listed)):
            yield department, survey


def params(tab: str, department: str, survey: str) -> dict:
    out = dict(SINCE)
    if tab == "system":
        out["log_tab"] = "system"
    if department:
        out["log_department"] = department
    if survey:
        out["log_survey"] = survey
    return out


class ScopeOfAnEntry(unittest.TestCase):
    def test_each_made_up_entry(self):
        for (time, _, _, action, details), scope in ENTRIES:
            self.assertEqual(log_scope.scope(action, details), scope, (action, details))

    def test_more_actions(self):
        cases = {
            ("QES_ASSIGNMENTS_UPLOADED", "a.xlsx"): ("economic", "QES"),
            ("FDI_FRAME_MAP_REMOVED", ""): ("economic", "FDI"),
            ("FIS_DB_QUERY_SAVED", "SELECT 1 FROM DUAL"): ("economic", "FIS"),
            ("QES_QUARTER_UPLOAD_REMOVED", "Q2_2026 / 3 records"): ("economic", "QES"),
            ("RECORD_ACCESS_DENIED", "FDI / F999"): ("economic", "FDI"),
            ("VARIABLE_REFERENCE_DOWNLOADED", "QES"): ("economic", "QES"),
            ("IMPORT_HISTORY_VIEW", "QES D90"): ("economic", "QES"),
            ("IMPORT_HISTORY_VIEW", "D90"): ("general", ""),
            ("GUIDE_VIEW", "fdi"): ("economic", "FDI"),
            ("GUIDE_VIEW", "start"): ("general", ""),
            ("VISIBILITY_PREVIEW_STARTED", "role USER / QES / unsaved rule"): ("economic", "QES"),
            ("VISIBILITY_RULE_OFF", "#3: QES · off"): ("economic", "QES"),  # since 2026-12-08
            ("VISIBILITY_RULE_ON", "#3"): ("general", ""),  # before: no project named
            ("VISIBILITY_PREVIEW_STARTED", "user fatima"): ("general", ""),
            ("ADMIN_ACCESS_DENIED", "/admin/variables/fdi.xlsx"): ("economic", "FDI"),
            ("ADMIN_ACCESS_DENIED", "/admin/upload/assign_qes/preview"): ("economic", "QES"),
            ("ADMIN_ACCESS_DENIED", "/admin/users/export.xlsx"): ("general", ""),
            ("ADMIN_ACCESS_DENIED", "/feedback/files (FB-000001)"): ("general", ""),
            ("DEPARTMENT_VIEW", "economic"): ("economic", ""),
            ("DEPARTMENT_VIEW", "cultural"): ("general", ""),
            ("DB_CONNECTION_SAVED", "Oracle db.example.invalid"): ("general", ""),
            ("LOGS_EXPORTED", "12 / log_survey=QES"): ("general", ""),
            ("", ""): ("general", ""),
            (None, None): ("general", ""),
        }
        for (action, details), scope in cases.items():
            self.assertEqual(log_scope.scope(action, details), scope, (action, details))


def samples(code: str) -> dict[str, tuple[str, str]]:
    """One log entry of each kind that names a survey, written for `code`."""
    lower = code.lower()
    return {
        "action prefix (upload)": (f"{code}_DATA_UPLOADED", f"{lower}.xlsx / sheet: S / records: 1"),
        "action prefix (database import)": (f"{code}_DB_IMPORTED", f"{code}: 1 records imported (0 updated, 1 new, 0 removed)"),
        "details start": ("SURVEY_FRAME_VIEW", f"{code} / X1"),
        "guide tab": ("GUIDE_VIEW", lower),
        "admin refusal": ("ADMIN_ACCESS_DENIED", f"/admin/upload/{lower}/preview"),
        "rule switched": ("VISIBILITY_RULE_ON", f"#1: {code} · on"),
    }


# Entries about no survey, which no survey's code may claim.
GENERAL_SAMPLES = [("LOGIN_SUCCESS", ""), ("LOGIN_FAILED", "Invalid username or password"), ("LOGOUT", ""),
                   ("USER_CREATED", "newuser"), ("USER_UPDATED", "newuser"), ("USER_REMOVED", "x (USER, -)"),
                   ("FEEDBACK_SUBMITTED", "FB-000001 (0 attachments)"), ("DASHBOARD_VIEW", ""),
                   ("ADMIN_PANEL_VIEW", ""), ("DB_CONNECTION_SAVED", "x"), ("DISCLAIMER_ADDED", "#1: all"),
                   ("LOGS_EXPORTED", "3"), ("USERS_EXPORTED", "3"), ("AUTH_FILE_LOADED", "a.xlsx / sheet: S"),
                   ("CONTROLLER_TEAM_SAVED", "ctrl: fatima"), ("IMPORT_HISTORY_EXPORTED", "3")]


def unplaced(survey: surveys.Survey) -> list[str]:
    """What the Action logs would not place right for `survey`: an entry of
    its own (under its code or an earlier one) not under it and its
    department, or an entry about no survey that its code would claim."""
    problems = []
    for code in (survey.code, *survey.old_codes):
        for kind, (action, details) in samples(code).items():
            if (got := log_scope.scope(action, details)) != (survey.department, survey.code):
                problems.append(f"{code}, {kind}: {got}")
    problems += [f"{action} claimed" for action, details in GENERAL_SAMPLES
                 if log_scope.scope(action, details) != (log_scope.GENERAL, "")]
    return problems


class EverySurveyIsPlaced(unittest.TestCase):
    """Every survey in the registry, LFS too, gets its log entries placed under
    itself — so a survey added without log support fails here."""

    def test_every_registered_survey(self):
        listed = surveys.surveys(include_disabled=True)
        self.assertIn("LFS", [s.code for s in listed])
        for survey in listed:
            with self.subTest(survey=survey.code):
                self.assertEqual(unplaced(survey), [])

    def test_a_survey_without_log_support_fails(self):
        for code in ("AB_C", "USER"):  # its code can't start an action / takes over USER_… entries
            fake = surveys.Survey(code, "Made up", "Made up", surveys.SOCIAL, surveys.SAMPLE_ID)
            with mock.patch.dict(surveys._BY_CODE, {code: fake}):
                self.assertNotEqual(unplaced(fake), [], code)


class Filters(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data(surveys=False)

    def setUp(self):
        seed()

    def rows(self, tab: str, department: str, survey: str) -> list[tuple[str, str]]:
        f = app_module.log_filter(params(tab, department, survey))
        found, total = app_module.filtered_logs(f)
        self.assertEqual(total, len(found))
        return [(r["action"], r["survey"]) for r in found]

    def test_each_combination(self):
        tried = 0
        for tab in ("user", "system"):
            for department, survey in combinations():
                with self.subTest(tab=tab, department=department or "All", survey=survey or "All"):
                    self.assertEqual(self.rows(tab, department, survey), expected(tab, department, survey))
                    tried += 1
        self.assertGreater(tried, 15)

    def test_general_entries(self):
        general = self.rows("user", "general", "")
        self.assertEqual([a for a, _ in general],
                         ["OLD_ACTION", "VISIBILITY_RULE_ON", "USER_CREATED", "FEEDBACK_SUBMITTED", "LOGIN_FAILED"])
        self.assertTrue(all(s == "" for _, s in general))
        self.assertEqual(self.rows("system", "general", ""), [])  # every database import is about a survey

    def test_survey_outside_its_department_is_ignored(self):
        f = app_module.log_filter(params("user", "social", "QES"))
        self.assertEqual((f["department"], f["survey"]), ("social", ""))
        self.assertEqual(self.rows("user", "social", "QES"), expected("user", "social"))
        self.assertEqual(app_module.log_filter(params("user", "general", "FDI"))["survey"], "")
        self.assertEqual(app_module.log_filter(params("user", "", "XYZ"))["survey"], "")
        self.assertEqual(app_module.log_filter(params("user", "cultural", ""))["department"], "")

    def test_filter_kept_in_links(self):
        f = app_module.log_filter(params("system", "economic", "fdi"))
        self.assertEqual((f["department"], f["survey"]), ("economic", "FDI"))
        self.assertIn("log_department=economic", f["query"])
        self.assertIn("log_survey=FDI", f["query"])
        self.assertTrue(f["active"])


class PageAndExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data(surveys=False)
        cls.admin = support.client("admin")

    def setUp(self):
        seed()

    def page_rows(self, tab: str, department: str = "", survey: str = "") -> list[tuple[str, str]]:
        html = self.admin.get("/admin", params=params(tab, department, survey)).text
        card = html[html.index('id="logs"'):]
        if tab == "system":
            by_details = {row[4]: row[3] for row, _ in ENTRIES}
            return [(by_details[d], s) for s, d in SYSTEM_ROW.findall(card)]
        return [(a, "" if s == "-" else s) for a, s in USER_ROW.findall(card) if a not in NOISE]

    def export_rows(self, tab: str, department: str = "", survey: str = "") -> list[tuple[str, str]]:
        r = self.admin.get("/admin/logs/export.xlsx", params=params(tab, department, survey))
        ws = load_workbook(io.BytesIO(r.body)).active
        header = [c.value for c in ws[1]]
        self.assertEqual(header[-1], "Survey")  # last: the earlier columns keep their places
        action, survey_col = header.index("Action"), len(header) - 1
        return [(row[action], row[survey_col] or "") for row in ws.iter_rows(min_row=2, values_only=True)
                if row[action] not in NOISE]

    def test_page_shows_the_filtered_rows_and_survey_column(self):
        for tab, department, survey in (("user", "", ""), ("user", "economic", ""), ("user", "economic", "FDI"),
                                        ("user", "social", ""), ("user", "social", "LFS"), ("user", "general", ""),
                                        ("system", "", ""), ("system", "economic", "FDI")):
            with self.subTest(tab=tab, department=department or "All", survey=survey or "All"):
                self.assertEqual(self.page_rows(tab, department, survey), expected(tab, department, survey))

    def test_export_matches_the_page(self):
        for tab, department, survey in (("user", "", ""), ("user", "economic", "QES"), ("user", "social", ""),
                                        ("user", "general", ""), ("system", "economic", "FDI")):
            with self.subTest(tab=tab, department=department or "All", survey=survey or "All"):
                page = self.page_rows(tab, department, survey)
                self.assertEqual(self.export_rows(tab, department, survey), page[::-1])  # the export is oldest first

    def test_old_entries_still_display(self):
        rows = dict((a, s) for a, s in self.page_rows("user"))
        self.assertEqual(rows["OLD_ACTION"], "")  # no role, no details: shown, as General
        self.assertEqual(rows["FISQ_DATA_UPLOADED"], "FDI")  # FDI's earlier code
        self.assertIn(("FISQ_DB_IMPORTED", "FDI"), self.page_rows("system", "", "FDI"))

    def test_nothing_stored_is_rewritten(self):
        self.page_rows("user")
        self.page_rows("system", "economic", "FDI")
        self.export_rows("user", "economic", "FDI")
        stored = [(r["time"], r["username"], r["role"], r["action"], r["details"])
                  for r in db.all_logs() if r["action"] not in NOISE]
        self.assertEqual(stored, [row for row, _ in ENTRIES])  # FISQ_… stays FISQ_…: FDI is only how it is shown

    def test_a_rule_switched_on_or_off_names_its_survey(self):
        rule_id = db.save_visibility_rule(
            {"project_id": "FDI", "scope_type": "project", "scope_target": [], "target_type": "role",
             "target_ids": ["USER"], "hide_method": "mask", "include_admins": False, "is_active": True,
             "start_date": None, "end_date": None, "reason": "test"},
            {"username": "admin", "name": "Admin Person", "authorization": "ADMIN"})
        try:
            for on, state in (("0", "off"), ("1", "on")):
                self.assertEqual(self.admin.post(f"/admin/visibility/{rule_id}/active", {"on": on}).status_code, 303)
                entry = db.search_logs(user="admin", limit=1)[0][0]
                self.assertEqual((entry["action"], entry["details"]),
                                 (f"VISIBILITY_RULE_{state.upper()}", f"#{rule_id}: FDI · {state}"))
                self.assertEqual(log_scope.scope(entry["action"], entry["details"]), ("economic", "FDI"))
        finally:
            db.delete_visibility_rule(rule_id, {"username": "admin", "name": "Admin Person", "authorization": "ADMIN"})
            support.clear_caches()

    def test_survey_list_follows_the_department(self):
        html = self.admin.get("/admin", params=SINCE).text
        card = html[html.index('id="logs"'):]
        groups = dict(re.findall(r'<optgroup label="[^"]+" data-department="(\w+)">(.*?)</optgroup>', card, re.S))
        for department, listed in surveys.by_department(include_disabled=True):
            self.assertEqual(re.findall(r'<option value="(\w+)"', groups[department.code]),
                             [s.code for s in listed], department.code)
        self.assertIn('<option value="general"', card)
        ar = support.client("admin", lang="ar").get("/admin", params=SINCE).text
        self.assertIn(">عام</option>", ar)
        self.assertIn("الاستبيانات الاجتماعية", ar[ar.index('id="logs"'):])


if __name__ == "__main__":
    unittest.main()
