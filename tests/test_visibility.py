"""Admin -> Data visibility: the rules, their precedence, and — on the real
pages, with the dummy data — that hidden data never reaches the browser.
Also Admin -> Database connection -> Stop importing."""
import re
from unittest import mock

from tests import support
from app import app as app_module
from app import database as db
from app import db_import, visibility
from app.calc_common import fmt, get_periods
from app.calculations_fdi import calc_fdi
from app.calculations_qes import calc_qes
from app.restricted import RESTRICTED

ADMIN = {"username": "admin", "name": "Admin Person", "authorization": "ADMIN"}


def make_rule(**changes) -> dict:
    """A made-up rule: by default it masks QES revenue from the USER role."""
    rule = {"project_id": "QES", "scope_type": "field", "scope_target": ["total_revenue"], "target_type": "role",
            "target_ids": ["USER"], "hide_method": "mask", "include_admins": False, "is_active": True,
            "start_date": None, "end_date": None, "reason": "test"}
    rule.update(changes)
    return rule


def add_rule(**changes) -> int:
    rule_id = db.save_visibility_rule(make_rule(**changes), ADMIN)
    support.clear_caches()
    return rule_id


def latest(survey: str, frame_id: str) -> dict:
    """The newest quarter's real figures of a dummy Frame ID."""
    row = app_module.merged_row([r for r in db.all_records(survey) if r["frame_id"] == frame_id])
    period = get_periods(row)[-1]
    return (calc_qes(row, [period]) if survey == "QES" else calc_fdi(row, [period]))["first"]


class Restricted(support.GoldenTestCase):
    def test_a_hidden_value_never_turns_into_a_number(self):
        self.assertFalse(RESTRICTED)
        self.assertIs(RESTRICTED + 5, RESTRICTED)
        self.assertIs(10 - RESTRICTED, RESTRICTED)
        self.assertIs(abs(round(RESTRICTED, 2)) / 3, RESTRICTED)
        self.assertFalse(RESTRICTED > 0 or RESTRICTED < 0 or 0 < RESTRICTED or RESTRICTED >= 30)
        self.assertIs(fmt(RESTRICTED), RESTRICTED)
        self.assertEqual(str(RESTRICTED), "●●●●")
        self.assertIn("●●●●", RESTRICTED.__html__())
        self.assertIsNone(app_module.growth_flag(RESTRICTED, 100))
        self.assertIsNone(app_module.growth_flag(100, RESTRICTED))
        self.assertEqual(app_module.trend_cls(100, RESTRICTED), "")


class Rules(support.GoldenTestCase):
    def test_form_checks(self):
        users = ["fatima", "mohammed"]
        good = {"project_id": "QES", "scope_type": "field", "fields": ["total_revenue", "profit", "current_assets"],
                "target_type": "user", "users": ["FATIMA", "ghost"], "hide_method": "remove", "is_active": "1",
                "start_date": "2026-12-01", "end_date": "2026-12-31", "reason": "<b>Board</b> request"}
        cases = {
            "good": good,
            "records by quarter": {**good, "scope_type": "records", "record_by": "quarter", "record_values": "q3_2026, Q2_2026"},
            "bad quarter": {**good, "scope_type": "records", "record_by": "quarter", "record_values": "2026Q3"},
            "everyone with admins": {**good, "target_type": "everyone", "include_admins": "1"},
            "role with admins box": {**good, "target_type": "role", "roles": ["USER", "ADMIN"], "include_admins": "1"},
            "no project": {**good, "project_id": "LFS"},
            "no fields of the project": {**good, "fields": ["current_assets"]},
            "no pages": {**good, "scope_type": "page", "pages": ["nope"]},
            "no users": {**good, "users": ["ghost"]},
            "no roles": {**good, "target_type": "role", "roles": ["ADMIN"]},
            "end before start": {**good, "start_date": "2026-12-31", "end_date": "2026-12-01"},
            "no method": {**good, "hide_method": "blur"},
        }
        out = {}
        for name, form in cases.items():
            try:
                out[name] = visibility.prepare(form, ["QES", "FDI"], users)
            except visibility.VisibilityError as exc:
                out[name] = f"error: {exc.args[0]}"
        self.assertGolden("visibility_form_checks", out)

    def test_precedence(self):
        fatima, sup = {"username": "fatima", "authorization": "USER"}, {"username": "sup", "authorization": "SUPERVISOR"}
        admin = {"username": "admin", "authorization": "ADMIN"}
        role_remove = make_rule(hide_method="remove")
        user_mask = make_rule(target_type="user", target_ids=["fatima"])
        everyone_mask = make_rule(target_type="everyone", target_ids=[], scope_target=["profit"])
        # A rule naming the user wins over a role rule: masked, not removed.
        self.assertEqual(visibility.view_for(fatima, "QES", [role_remove, user_mask]).fields("calculations")["total_revenue"], "mask")
        # Same level: removing wins.
        self.assertEqual(visibility.view_for(fatima, "QES", [role_remove, make_rule()]).fields("calculations")["total_revenue"], "remove")
        # Not this user's role, nor this project.
        self.assertFalse(visibility.view_for(sup, "QES", [role_remove]).restricted)
        self.assertFalse(visibility.view_for(fatima, "FDI", [role_remove]).restricted)
        # Admins: only "everyone" with include_admins, or named.
        self.assertFalse(visibility.view_for(admin, "QES", [role_remove, everyone_mask]).restricted)
        self.assertTrue(visibility.view_for(admin, "QES", [{**everyone_mask, "include_admins": True}]).restricted)
        self.assertTrue(visibility.view_for(admin, "QES", [make_rule(target_type="user", target_ids=["ADMIN"])]).restricted)
        # Off, not yet started, already ended.
        for changes in ({"is_active": False}, {"start_date": "2026-12-02"}, {"end_date": "2026-11-30"}):
            with self.subTest(**changes):
                self.assertFalse(visibility.view_for(fatima, "QES", [make_rule(**changes)], today="2026-12-01").restricted)
        self.assertTrue(visibility.view_for(fatima, "QES", [make_rule(start_date="2026-12-01", end_date="2026-12-01")],
                                            today="2026-12-01").restricted)

    def test_worked_out_figures_follow(self):
        fatima = {"username": "fatima", "authorization": "USER"}
        view = visibility.view_for(fatima, "QES", [make_rule(scope_target=["raw_material"], hide_method="remove"),
                                                   make_rule(scope_target=["employees"])])
        hidden = view.fields("calculations")
        self.assertEqual({k: hidden[k] for k in ("raw_material", "gross_output", "intermediate_consumption",
                                                 "added_value", "profit")}, dict.fromkeys(
            ("raw_material", "gross_output", "intermediate_consumption", "added_value", "profit"), "remove"))
        self.assertEqual((hidden["employees"], hidden["average_salary"]), ("mask", "mask"))
        self.assertNotIn("total_revenue", hidden)
        fdi = visibility.view_for(fatima, "FDI", [make_rule(project_id="FDI", scope_target=["current_assets"])])
        self.assertEqual({k: v for k, v in fdi.fields("comparison").items()},
                         {"current_assets": "mask", "total_assets": "mask", "calculated_equity": "mask"})


class Pages(support.GoldenTestCase):
    def setUp(self):
        support.reset_data()

    def test_masked_figure_never_reaches_the_browser(self):
        add_rule()  # QES revenue masked from USERs
        real = latest("QES", "F101")
        fatima = support.client("fatima").get("/survey/qes?frame_id=F101").text
        admin = support.client("admin").get("/survey/qes?frame_id=F101").text
        for key in ("total_revenue", "gross_output", "added_value", "profit"):
            with self.subTest(figure=key):
                self.assertNotIn(fmt(real[key]), fatima)
                self.assertIn(fmt(real[key]), admin)
        self.assertIn("●●●●", fatima)
        self.assertIn(fmt(real["total_expenses"]), fatima)  # not hidden
        self.assertIn("Some data is restricted for your role.", fatima)
        self.assertNotIn("Some data is restricted", admin)
        compare = support.client("fatima").get("/compare/qes?frame_id=F101").text
        self.assertNotIn(fmt(real["added_value"]), compare)
        self.assertNotIn('"total_revenue"', compare)  # nor in the trend charts' figures
        self.assertGolden("visibility_page_masked_revenue", support.visible_text(compare))

    def test_removed_figure_and_its_rows_are_gone(self):
        add_rule(hide_method="remove", scope_target=["employee_salary", "establishment_name"])
        real = latest("QES", "F101")
        text = support.client("fatima").get("/survey/qes?frame_id=F101").text
        self.assertNotIn(fmt(real["employee_salary"]), text)
        self.assertNotIn(fmt(real["average_salary"]), text)
        self.assertNotIn("Establishment 1 LLC", text)
        self.assertNotIn("●●●●", text)
        self.assertGolden("visibility_page_removed_fields", support.visible_text(
            support.client("fatima").get("/compare/qes?frame_id=F101").text))

    def test_whole_project_removed(self):
        add_rule(project_id="FDI", scope_type="project", scope_target=[], hide_method="remove")
        fatima, admin = support.client("fatima"), support.client("admin")
        self.assertEqual(fatima.get("/survey/fdi?frame_id=F101").location, "/dashboard")
        self.assertEqual(fatima.get("/compare/fdi").location, "/dashboard")
        home = fatima.get("/dashboard").text
        self.assertNotIn('href="/survey/fdi"', home)
        self.assertNotIn("Project: FDI", home)
        self.assertIn("Project: QES", home)
        self.assertIn('href="/survey/fdi"', admin.get("/dashboard").text)

    def test_page_removed_and_section_masked(self):
        add_rule(scope_type="page", scope_target=["comparison"], hide_method="remove", target_type="user",
                 target_ids=["fatima"])
        add_rule(project_id="FDI", scope_type="page", scope_target=["charts"], hide_method="mask")
        fatima = support.client("fatima")
        self.assertEqual(fatima.get("/compare/qes?frame_id=F101").location, "/survey/qes")
        self.assertNotIn('href="/compare/qes', fatima.get("/survey/qes?frame_id=F101").text)
        fdi = fatima.get("/compare/fdi?frame_id=F101").text
        self.assertIn("Restricted for your role.", fdi)
        self.assertNotIn("initTrendCharts", fdi)

    def test_records_removed_and_quarter_masked(self):
        add_rule(scope_type="records", scope_target={"by": "frame_id", "values": ["F101"]}, hide_method="remove",
                 target_type="everyone", target_ids=[])
        add_rule(scope_type="records", scope_target={"by": "quarter", "values": ["Q3_2026"]}, target_type="everyone",
                 target_ids=[])
        fatima = support.client("fatima")
        self.assertIn("not found", fatima.get("/survey/qes?frame_id=F101").text)
        home = support.visible_text(fatima.get("/dashboard").text)
        qes_card = home[home.index("Project: QES"):home.index("Project: FDI")]  # the rules are for QES only
        self.assertNotIn("F101", qes_card)
        self.assertIn("F103", qes_card)
        self.assertIn("F101", home[home.index("Project: FDI"):])
        real = latest("QES", "F103")  # Q3 2026 figures, masked
        page = fatima.get("/survey/qes?frame_id=F103").text
        self.assertNotIn(fmt(real["total_revenue"]), page)
        self.assertIn("●●●●", page)
        self.assertIn("F101", support.client("admin").get("/dashboard").text)  # admins are not included

    def test_identity_masked_in_search_lists(self):
        add_rule(scope_target=["establishment_name", "license_number"])
        page = support.client("fatima").get("/survey/qes?frame_id=F101").text
        self.assertNotIn("Establishment 1 LLC", page)
        self.assertNotIn("CN-1000101", page)
        self.assertRegex(page, r'id="license"[^>]*\bdisabled\b')  # no licence number to search by
        # A typed licence number finds nothing (only the box echoes what was typed).
        by_licence = support.client("fatima").get("/survey/qes?license=CN-1000101").text
        self.assertIn("not found", by_licence)
        self.assertNotIn("Establishment 1 LLC", by_licence)

    def test_everyone_including_admins(self):
        add_rule(target_type="everyone", target_ids=[], include_admins=True, scope_target=["profit"])
        real = latest("QES", "F101")
        self.assertNotIn(fmt(real["profit"]), support.client("admin").get("/survey/qes?frame_id=F101").text)
        self.assertIn("Data visibility", support.client("admin").get("/admin").text)  # the Admin page stays


class AdminCard(support.GoldenTestCase):
    def setUp(self):
        support.reset_data()
        self.admin = support.client("admin")

    def post(self, path: str, form: dict) -> dict:
        return support.answer(self.admin.post(path, form))

    def test_add_edit_duplicate_switch_delete(self):
        form = {"project_id": "QES", "scope_type": "field", "fields": ["total_revenue"], "target_type": "role",
                "roles": ["USER"], "hide_method": "mask", "is_active": "1", "reason": "Pilot"}
        steps = {
            "add": self.post("/admin/visibility", form),
            "add without fields": self.post("/admin/visibility", {**form, "fields": []}),
            "edit": self.post("/admin/visibility/1", {**form, "hide_method": "remove"}),
            "edit unknown": self.post("/admin/visibility/99", form),
            "duplicate": self.post("/admin/visibility/1/duplicate", {}),
            "turn off": self.post("/admin/visibility/1/active", {"on": "0"}),
            "turn on": self.post("/admin/visibility/1/active", {"on": "1"}),
            "delete copy": self.post("/admin/visibility/2/delete", {}),
            "delete again": self.post("/admin/visibility/2/delete", {}),
        }
        steps["rules"] = [[r["rule_id"], r["hide_method"], r["is_active"], r["created_by"]] for r in db.list_visibility_rules()]
        steps["audit"] = [[a["action"], a["rule_id"], a["admin_username"], bool(a["old_value"]), bool(a["new_value"])]
                          for a in db.visibility_audit()]
        steps["logs"] = [e["action"] for e in db.all_logs() if e["action"].startswith("VISIBILITY")]
        html = self.admin.get("/admin?section=visibility&vis_role=USER").text
        tabs = re.search(r'(?s)<div class="admin-tabs".*?</div>', html)[0]
        self.assertEqual(support.visible_text(tabs), ["Info", "Data", "Users", "Logs"])
        # The whole page but that row of tabs, whose "Users" is not one of the card's.
        card = support.visible_text(html.replace(tabs, "", 1))
        self.assertEqual(len(card), len(support.visible_text(html)) - 4)  # nothing else is left out
        steps["card lines"] = [line for line in card if "Revenue" in line or "Removed" in line or "Users" == line]
        self.assertGolden("visibility_admin_steps", steps)

    def test_preview_with_an_unsaved_rule(self):
        real = latest("QES", "F101")
        form = {"project_id": "QES", "scope_type": "field", "fields": ["total_revenue"], "target_type": "role",
                "roles": ["USER"], "hide_method": "mask", "is_active": "1", "preview_as": "user:fatima", "with_draft": "1"}
        start = self.admin.post("/admin/visibility/preview", form)
        self.assertEqual(start.location, "/survey/qes")
        page = self.admin.get("/survey/qes?frame_id=F101").text
        self.assertIn("Preview", page)
        self.assertNotIn(fmt(real["total_revenue"]), page)
        self.assertEqual(db.list_visibility_rules(), [])  # nothing saved
        nobody = self.admin.post("/admin/visibility/preview", {**form, "preview_as": "user:nobody", "with_draft": ""})
        self.assertIn("No Frame IDs are assigned to you", self.admin.get(nobody.location).text)
        self.assertEqual(self.admin.post("/admin/visibility/preview/stop").location, "/admin?section=visibility#visibility")
        self.assertIn(fmt(real["total_revenue"]), self.admin.get("/survey/qes?frame_id=F101").text)
        self.assertNotIn("Preview —", self.admin.get("/dashboard").text)
        bad = self.admin.post("/admin/visibility/preview", {**form, "preview_as": "user:ghost"})
        self.assertIn("error=", bad.location)

    def test_import_history_hides_for_included_admins(self):
        db.add_import_history("QES", [{"frame_id": "F101", "change": "updated", "quarter": "Q3_2026",
                                       "fields": [["T_3_TOTAL", 777001, 777002], ["T_4_TOTAL", 888001, 888002]]}], "tester")
        before = self.admin.get("/admin/import-history").text
        add_rule(target_type="everyone", target_ids=[], include_admins=True)  # revenue masked, admins included
        after = self.admin.get("/admin/import-history").text
        self.assertTrue(any(v in before for v in ("777002", "777,002")))
        self.assertFalse(any(v in after for v in ("777001", "777,001", "777002", "777,002")))
        self.assertTrue(any(v in after for v in ("888002", "888,002")))  # expenses are not hidden


class StopImporting(support.GoldenTestCase):
    def setUp(self):
        support.reset_data()
        db.save_settings({"db_url": "jdbc:oracle:thin:@//db.example.invalid:1521/TESTSVC", "db_quarter": "Q3_2026",
                          "query_QES": "SELECT * FROM FAKE_VIEW"})
        rows = [{"FRAME_ID": "F101", "T_3_TOTAL": 1, "LIC_NO": "CN-1000101"}]
        patcher = mock.patch.object(db_import, "fetch_rows", lambda settings, sql: [dict(r) for r in rows])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_stop_and_resume(self):
        admin = support.client("admin")
        out = {"stop QES": support.answer(admin.post("/admin/database/qes/importing", {"on": "0"})),
               "stopped": db_import.import_stopped("QES"),
               "import while stopped": support.answer(admin.post("/admin/database/QES", {
                   "query": "SELECT * FROM FAKE_VIEW", "action": "import"})),
               "automatic while stopped": db_import.import_dataset("QES", automatic=True),
               "records from the database": db.record_count("QES", database=True),
               "card": [line for line in support.page(admin, "/admin")["text"] if line in ("Stopped", "Importing")],
               "resume all": support.answer(admin.post("/admin/database/importing", {"on": "1"})),
               "import after resuming": db_import.import_dataset("QES", "admin", "ADMIN")[0],
               "stop all": support.answer(admin.post("/admin/database/importing", {"on": "0"})),
               "all stopped": [db_import.import_stopped(k) for k in db_import.DATASETS],
               "unknown dataset": support.answer(admin.post("/admin/database/xyz/importing", {"on": "0"})),
               "logs": [e["action"] for e in db.all_logs() if "_DB_IMPORT_" in e["action"]]}
        self.assertGolden("db_import_stop", out)
