"""Action logs (filters, user / system split, repeated checks), the
Feedback page and Admin -> Feedback, and Admin -> Disclaimers."""
from tests import support
from app import app as app_module
from app import database as db

# Made-up log entries at fixed times (UTC). 2026-11-12T21:00Z is already
# 13 November in UAE time, so the From / To days are tested across midnight.
LOG_ROWS = [
    ("2026-11-10T08:00:00Z", "admin", "ADMIN", "LOGIN_SUCCESS", ""),
    ("2026-11-12T05:30:00Z", "fatima", "USER", "SURVEY_FRAME_VIEW", "QES / F101"),
    ("2026-11-12T21:00:00Z", "mohammed", "USER", "LOGIN_FAILED", "Invalid username or password"),
    ("2026-11-13T06:00:00Z", "SYSTEM", "SYSTEM", "QES_DB_IMPORTED",
     "QES: no changes since the last import (3 records, 0 updated) (auto-refresh)"),
    ("2026-11-13T07:00:00Z", "SYSTEM", "SYSTEM", "QES_DB_IMPORTED",
     "QES: 3 records imported (1 updated, 0 new, 0 removed) from Oracle db.example.invalid:1521/TESTSVC (auto-refresh)"),
    ("2026-11-13T08:00:00Z", "admin", "ADMIN", "FDI_DB_IMPORTED",
     "FDI: 2 records imported (0 updated, 0 new, 0 removed) from Oracle db.example.invalid:1521/TESTSVC"),
    ("2026-11-14T09:00:00Z", "SYSTEM", "SYSTEM", "FDI_DB_IMPORT_FAILED", "FDI: import failed — fake driver error"),
    ("2026-11-15T10:00:00Z", "ctrl", "CONTROLLER", "DASHBOARD_VIEW", ""),
]
FILTERS = {
    "everything": {},
    "role USER": {"log_role": "USER"},
    "username part 'fat'": {"log_user": "fat"},
    "account name 'Mohammed'": {"log_user": "Mohammed"},
    "from 2026-11-13 (UAE day)": {"log_from": "2026-11-13"},
    "to 2026-11-12 (UAE day)": {"log_to": "2026-11-12"},
    "from-to minutes": {"log_from": "2026-11-12T09:00", "log_to": "2026-11-13T01:00"},
    "not times": {"log_from": "yesterday", "log_to": "13/11/2026"},
    "system": {"log_tab": "system"},
    "system unchanged": {"log_tab": "system", "log_result": "unchanged"},
    "system changes": {"log_tab": "system", "log_result": "changes"},
    "system failed": {"log_tab": "system", "log_result": "failed"},
    "system FDI": {"log_tab": "system", "log_survey": "fdi"},
    "system unknown survey": {"log_tab": "system", "log_survey": "XYZ"},
    "user tab: survey applies, result ignored": {"log_survey": "QES", "log_result": "failed"},
}


class ActionLogs(support.GoldenTestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data(surveys=False)

    def setUp(self):
        support.clear_logs()
        with db.get_conn("main") as conn:
            conn.executemany("INSERT INTO logs (time, username, role, action, details, ip_address) "
                             "VALUES (?, ?, ?, ?, ?, '127.0.0.1')", LOG_ROWS)

    def test_filters(self):
        out = {}
        for name, params in FILTERS.items():
            f = app_module.log_filter(params)
            rows, total = app_module.filtered_logs(f)
            out[name] = {"filter": f, "total": total,
                         "rows": [[r["time"], r["action"], r["username"], r["name"], r.get("result")] for r in rows]}
        out["limit 2"] = [r["action"] for r in app_module.filtered_logs(app_module.log_filter({}), limit=2)[0]]
        out["roles offered"] = db.log_roles()
        self.assertGolden("logs_filters", out, times=True)

    def test_repeated_check_is_one_line(self):
        support.clear_logs()
        details = "QES: no changes since the last import (3 records, 0 updated) (auto-refresh)"
        for _ in range(3):
            db.add_repeated_log("SYSTEM", "SYSTEM", "QES_DB_IMPORTED", details, same=("QES_DB_IMPORT_FAILED",))
        db.add_log("SYSTEM", "SYSTEM", "QES_DB_IMPORT_FAILED", "QES: import failed — x")
        db.add_repeated_log("SYSTEM", "SYSTEM", "QES_DB_IMPORTED", details, same=("QES_DB_IMPORT_FAILED",))
        self.assertGolden("logs_repeated_check", [[e["action"], e["details"]] for e in db.all_logs()])

    def test_logs_card_pages(self):
        admin = support.client("admin")
        self.assertGolden("logs_card_pages", {
            "user tab, role USER, from a date": support.page(admin, "/admin?log_role=USER&log_from=2026-11-01"),
            "system tab, unchanged": support.page(
                admin, "/admin?log_tab=system&log_result=unchanged&log_from=2026-11-01"),
        })


class Feedback(support.GoldenTestCase):
    def setUp(self):
        support.reset_data(surveys=False)

    def test_send_read_and_close(self):
        fatima, admin = support.client("fatima"), support.client("admin")
        script = {"X-Requested-With": "fetch"}
        png = b"\x89PNG\r\n\x1a\n" + bytes(32)
        out = {
            "nothing filled in": support.answer(fatima.post("/feedback", {"area": ""}, headers=script)),
            "with a file": support.answer(fatima.post(
                "/feedback", {"area": "QES", "improve_text": "Make the <b>table</b> wider",
                              "suggestion_text": "Line one\nLine two"},
                files={"files": ("shot.png", png, "image/png")}, headers=script)),
            "file that is not what it says": support.answer(fatima.post(
                "/feedback", {"ux_text": "x"}, files={"files": ("fake.png", b"not an image", "image/png")},
                headers=script)),
            "without the page's script": support.answer(fatima.post("/feedback", {"ux_text": "plain form"})),
            "thank-you page": support.page(fatima, "/feedback?ref=FB-000002"),
        }
        listing = admin.get("/admin/feedback/entries").json()
        entry = admin.get(f"/admin/feedback/entries/{listing['items'][-1]['ref']}").json()
        view = entry["files"][0]["view"]
        attachment = admin.get(view)
        out.update({
            "list": listing, "entry": entry,
            "search": admin.get("/admin/feedback/entries?q=plain").json(),
            "unknown entry": support.answer(admin.get("/admin/feedback/entries/FB-999999")),
            "file for admin": [attachment.status_code, attachment.header("content-type"), attachment.body == png],
            "file download": support.client("fatima").get(view + "?download=1").header("content-disposition"),
            "file for someone else": support.client("nobody").get(view).status_code,
            "close the page": support.answer(admin.post("/admin/feedback/page", {"on": "0"})),
            "form when closed": support.page(fatima, "/feedback"),
            "send when closed": support.answer(fatima.post("/feedback", {"ux_text": "x"}, headers=script)),
            "admin form when closed": support.page(admin, "/feedback"),
        })
        self.assertGolden("feedback_flow", out)

    def test_five_per_hour(self):
        fatima = support.client("fatima")
        answers = [fatima.post("/feedback", {"ux_text": f"note {i}"}, headers={"X-Requested-With": "fetch"})
                   for i in range(6)]
        self.assertGolden("feedback_rate_limit", [[r.status_code, r.json()] for r in answers])


class Disclaimers(support.GoldenTestCase):
    def setUp(self):
        support.reset_data()

    def notice_lines(self, username: str, path: str) -> list[str]:
        text = support.page(support.client(username), path)["text"]
        return [line for line in text if "maintenance" in line.lower() or "notice" in line.lower()]

    def test_add_change_delete(self):
        admin = support.client("admin")
        out = {"add": support.answer(admin.post("/admin/disclaimers", {
            "message": "QES is available.\nFDI is under maintenance.", "roles": ["USER", "CONTROLLER"],
            "placement": "home", "active": "1"}))}
        out["add empty"] = support.answer(admin.post("/admin/disclaimers", {"message": "", "roles": ["USER"],
                                                                            "placement": "home", "active": "1"}))
        out["add without roles"] = support.answer(admin.post("/admin/disclaimers", {"message": "x", "placement": "home",
                                                                                    "active": "1"}))
        out["list"] = db.list_disclaimers()
        out["fatima home"] = self.notice_lines("fatima", "/dashboard")
        out["fatima survey page"] = self.notice_lines("fatima", "/survey/qes?frame_id=F101")
        out["admin home"] = self.notice_lines("admin", "/dashboard")
        out["change"] = support.answer(admin.post("/admin/disclaimers/1", {
            "message": "Planned maintenance notice", "roles": ["ADMIN", "USER"], "placement": "fdi", "active": "1"}))
        out["fatima fdi page"] = self.notice_lines("fatima", "/compare/fdi?frame_id=F101")
        out["fatima qes page"] = self.notice_lines("fatima", "/compare/qes?frame_id=F101")
        out["turn off"] = support.answer(admin.post("/admin/disclaimers/1", {
            "message": "Planned maintenance notice", "roles": ["USER"], "placement": "all", "active": "0"}))
        out["fatima home when off"] = self.notice_lines("fatima", "/dashboard")
        out["change unknown"] = support.answer(admin.post("/admin/disclaimers/99", {
            "message": "x", "roles": ["USER"], "placement": "all", "active": "1"}))
        out["delete"] = support.answer(admin.post("/admin/disclaimers/1/delete"))
        out["delete again"] = support.answer(admin.post("/admin/disclaimers/1/delete"))
        out["list after"] = db.list_disclaimers()
        self.assertGolden("disclaimers_flow", out)
