"""The Admin uploads through the real two-step pages (preview, confirm) and
the Admin downloads — dummy and made-up workbooks only."""
import io

from openpyxl import load_workbook

from tests import support
from app import database as db

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def read_workbook(content: bytes, rows: int | None = None) -> dict:
    """Each sheet's size and first `rows` rows (all without a limit)."""
    wb = load_workbook(io.BytesIO(content), read_only=True)
    try:
        return {ws.title: {"rows": ws.max_row, "columns": ws.max_column,
                           "first": [list(r) for r in ws.iter_rows(max_row=rows, values_only=True)]}
                for ws in wb.worksheets}
    finally:
        wb.close()


class Uploads(support.GoldenTestCase):
    def setUp(self):
        support.reset_data()
        self.admin = support.client("admin")

    def two_step(self, kind: str, filename: str, content: bytes, quarter: str = "") -> dict:
        preview, confirm = support.upload(self.admin, kind, filename, content, quarter)
        return {"preview": support.answer(preview), "confirm": support.answer(confirm) if confirm else None}

    def test_survey_whole_file(self):
        out = {"qes": self.two_step("qes", "QES dummy.xlsx", support.dummy_workbook("QES", 12)),
               "fdi": self.two_step("FDI", "FDI dummy.xlsx", support.dummy_workbook("FDI", 5))}
        out["counts"] = {t: db.record_count(t) for t in db.SURVEY_TYPES}
        out["last_load"] = {t: db.last_load(t) for t in db.SURVEY_TYPES}
        self.assertGolden("upload_survey_whole_file", out)

    def test_survey_one_quarter_then_remove(self):
        out = {"upload Q2_2026": self.two_step("FDI", "FDI q2.xlsx", support.dummy_workbook("FDI", 3), "Q2_2026")}
        out["quarter_uploads"] = db.quarter_uploads("FDI")
        out["page F101"] = support.page(self.admin, "/compare/fdi?frame_id=F101")
        out["page F110 (not in the quarter file)"] = support.page(self.admin, "/compare/fdi?frame_id=F110")
        out["remove"] = support.answer(self.admin.post("/admin/upload/FDI/quarter/Q2_2026/remove"))
        out["after remove"] = db.quarter_uploads("FDI")
        out["remove a bad quarter"] = support.answer(self.admin.post("/admin/upload/FDI/quarter/Q9_2026/remove"))
        self.assertGolden("upload_one_quarter", out)

    def test_refused_uploads(self):
        no_frame = support.workbook_bytes("S", ["NAME", "VALUE"], [["a", 1]])
        self.assertGolden("upload_refused", {
            "FDI has no Q4": self.two_step("FDI", "f.xlsx", support.dummy_workbook("FDI", 2), "Q4_2025"),
            "bad quarter text": self.two_step("QES", "q.xlsx", support.dummy_workbook("QES", 2), "2026Q1"),
            "not a workbook": self.two_step("QES", "q.xlsx", b"plain text, not a workbook"),
            "unknown kind": self.two_step("XYZ", "q.xlsx", support.dummy_workbook("QES", 2)),
            "no Frame ID column": self.two_step("QES", "q.xlsx", no_frame),
            "expired token": support.answer(self.admin.post("/admin/upload/QES/confirm", {"token": "f" * 32})),
            "counts after": {t: db.record_count(t) for t in db.SURVEY_TYPES},
        })

    def test_annual_isic_cross_check(self):
        aes = support.workbook_bytes("AES", ["FRAME_ID", "2023_ISIC4", "2024_ISIC4", "2025_ISIC4"],
                                     [["F101", "4610", "4610", "4620"], ["F102", "2599", "2599", "2599"]])
        fis = support.workbook_bytes("FIS", ["FRAME_ID", "2024_ISIC4", "2025_ISIC4"], [["F104", "4923", "4923"]])
        out = {"aes": self.two_step("AES", "aes.xlsx", aes), "fis": self.two_step("FIS", "fis.xlsx", fis)}
        out["compare QES F101"] = support.page(self.admin, "/compare/qes?frame_id=F101")
        out["compare FDI F104"] = support.page(self.admin, "/compare/fdi?frame_id=F104")
        self.assertGolden("upload_annual_isic", out)

    def test_accounts(self):
        good = support.workbook_bytes("Account", ["Username", "Password", "Authorization", "Name", "Job", "Location",
                                                  "Employees"], [
            ["admin", "pw-admin", "ADMIN", "Admin Person", "Administrator", "Test City", ""],
            ["fatima", "pw-fatima", "USER", "Fatima Auditor", "Auditor", "Test City", ""],
            ["ctrl", "pw-ctrl", "CONTROLLER", "Team Controller", "Controller", "Test City", "fatima, newperson"],
            ["newperson", "pw-new", "USER", "New Person", "Enumerator", "Test City", ""],
        ])
        no_admin = support.workbook_bytes("Account", ["Username", "Password", "Authorization"],
                                          [["solo", "pw", "USER"]])
        out = {"upload": self.two_step("ACCOUNTS", "accounts.xlsx", good)}
        out["users"] = [[u["username"], u["authorization"], u["name"], u["suspended"]]
                        for u in sorted(db.list_users(), key=lambda u: u["username"])]
        out["teams"] = db.all_teams()
        out["without an admin"] = self.two_step("accounts", "accounts.xlsx", no_admin)
        out["users after refusal"] = sorted(u["username"] for u in db.list_users())
        self.assertGolden("upload_accounts", out)

    def test_auditor_list_upload_download_clear(self):
        content = support.workbook_bytes("List", ["Concat_Frame ID", "Auditor Name", "Auditor_User_Name"], [
            ["F101, F103, F999", "Fatima Auditor", "fatima"], ["F102", "Someone Else", "nosuchuser"]])
        out = {"upload": self.two_step("ASSIGN_QES", "list.xlsx", content)}
        r = self.admin.get("/admin/assignments/QES.xlsx")
        out["download"] = {"status": r.status_code, "type": r.header("content-type"),
                           "disposition": r.header("content-disposition"), "book": read_workbook(r.body)}
        out["clear"] = support.answer(self.admin.post("/admin/assignments/QES/clear"))
        out["download after clear"] = support.answer(self.admin.get("/admin/assignments/QES.xlsx"))
        out["clear unknown survey"] = support.answer(self.admin.post("/admin/assignments/XYZ/clear"))
        self.assertGolden("upload_auditor_list", out)

    def test_frame_map_upload_clear(self):
        content = support.workbook_bytes("Map", ["NEW_FRAME_ID", "OLD_FRAME_ID", "ENTERPRISE_NAME_EN"], [
            ["N101", "F101", "Establishment 1 LLC"], ["N500", "F500", "not in the data"],
            ["N777", "F101", "listed twice"]])
        out = {"upload": self.two_step("MAP_QES", "map.xlsx", content)}
        out["dashboard"] = support.page(self.admin, "/dashboard")
        out["clear"] = support.answer(self.admin.post("/admin/frame-map/QES/clear"))
        out["clear unknown survey"] = support.answer(self.admin.post("/admin/frame-map/XYZ/clear"))
        self.assertGolden("upload_frame_map", out)


class Downloads(support.GoldenTestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def test_downloads(self):
        admin = support.client("admin")
        support.clear_logs()
        admin.get("/dashboard")
        out = {}
        for name, path, rows in (("logs", "/admin/logs/export.xlsx", None),
                                 ("logs filtered", "/admin/logs/export.xlsx?log_role=ADMIN", None),
                                 ("users", "/admin/users/export.xlsx", None),
                                 ("variables QES", "/admin/variables/QES.xlsx", 4),
                                 ("variables FDI", "/admin/variables/fdi.xlsx", 4),
                                 ("import history", "/admin/import-history.xlsx", None)):
            r = admin.get(path)
            out[name] = {"status": r.status_code, "type": r.header("content-type"),
                         "disposition": r.header("content-disposition"), "book": read_workbook(r.body, rows)}
        out["variables unknown"] = support.answer(admin.get("/admin/variables/XYZ.xlsx"))
        self.assertGolden("downloads", out)
