"""Admin -> Database connection, with a fake query function: the rows are
made up and no database server is ever contacted (tests/__init__.py also
blocks the real connect)."""
import copy
from unittest import mock

from tests import support
from app import database as db
from app import db_import

FAKE_URL = "jdbc:oracle:thin:@//db.example.invalid:1521/TESTSVC"
FAKE_PASSWORD = "made-up-password-123"


def view_row(frame_id: str, name: str, licence: str, revenue: int, auditor: str) -> dict:
    """One made-up row the way a QES database view names its columns."""
    return {"FRAME_ID": frame_id, "ESTABLISHMENT_NAME": name, "LIC_NO": licence, "ISIC4": "4610",
            "ACTIVITY_TYPE_EN": "Trade", "AUDITOR_NAME_EN": auditor, "T_3_TOTAL": revenue,
            "T_4_TOTAL": 125000, "T_4_COST_OF_SALES": 61000, "EMPLOYEE_COMPENSATION": 170000,
            "T_4_BANKING_CHARGES": 2700, "TOTAL_EMPLOYEES": 13, "T_5_TOTAL_END": 21000}


class FakeDatabase:
    """Stands in for db_import.fetch_rows: answers with `rows`, or raises `error`."""

    def __init__(self):
        self.rows = [view_row("F101", "Establishment 1 LLC", "CN-1000101", 450000, "Fatima Auditor"),
                     view_row("F102", "Establishment 2 LLC", "CN-1000102", 380000, "Mohammed Auditor"),
                     view_row("D903", "Establishment 3 LLC", "CN-1000103", 300000, "Fatima Auditor")]
        self.error = None
        self.queries = []

    def __call__(self, settings: dict, sql: str) -> list[dict]:
        self.queries.append(sql)
        if self.error:
            raise RuntimeError(self.error)
        if "DUAL" in sql.upper():
            return [{"1": 1}]
        return copy.deepcopy(self.rows)


class DatabaseImport(support.GoldenTestCase):
    def setUp(self):
        support.reset_data()
        # The dummy Excel upload dated well before any import here, so Home's "Data last updated"
        # (app.latest_update) always names the import, not whichever came in the same second.
        with db.get_conn("QES") as conn:
            conn.execute("UPDATE records SET uploaded_at = '2026-11-01T08:00:00Z'")
        support.clear_caches()
        db.save_settings({"db_url": FAKE_URL, "db_user": "tester", "db_password": FAKE_PASSWORD,
                          "db_quarter": "Q3_2026", "query_QES": "SELECT * FROM FAKE_QES_VIEW"})
        self.fake = FakeDatabase()
        patcher = mock.patch.object(db_import, "fetch_rows", self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        support.clear_logs()

    def system_logs(self) -> list[list]:
        rows, _ = db.search_logs(system=True)
        return [[r["action"], r["username"], r["result"], r["details"]] for r in reversed(rows)]

    def test_import_sequence(self):
        out = {"first": db_import.import_dataset("QES", "admin", "ADMIN", "127.0.0.1")}
        out["counts after first"] = {"database": db.record_count("QES", database=True),
                                     "excel": db.record_count("QES", database=False)}
        out["same again"] = db_import.import_dataset("QES", "admin", "ADMIN", "127.0.0.1")
        out["automatic, no change"] = [db_import.import_dataset("QES", automatic=True) for _ in range(3)]
        self.fake.rows[0]["T_3_TOTAL"] = 470000
        out["one value changed"] = db_import.import_dataset("QES", automatic=True)
        support.clear_caches()
        admin = support.client("admin")
        out["pages"] = {
            "compare F101": support.page(admin, "/compare/qes?frame_id=F101"),
            "survey F103 (shares a licence with D903)": support.page(admin, "/survey/qes?frame_id=F103"),
            "survey F110 (not in the view)": support.page(admin, "/survey/qes?frame_id=F110"),
            "dashboard admin": support.page(admin, "/dashboard"),
            "dashboard fatima": support.page(support.client("fatima"), "/dashboard"),
            "history": support.page(admin, "/admin/import-history"),
            "history by name": support.page(admin, "/admin/import-history?name=establishment 3"),
            "history by licence": support.page(admin, "/admin/import-history?license=cn-1000101"),
            "history by Frame ID": support.page(admin, "/admin/import-history?frame_id=D90&survey=qes"),
        }
        del self.fake.rows[2]
        out["one row gone"] = db_import.import_dataset("QES", "admin", "ADMIN")
        self.fake.error = "fake driver error"
        out["failure"] = db_import.import_dataset("QES", "admin", "ADMIN")
        out["automatic failures"] = [db_import.import_dataset("QES", automatic=True) for _ in range(2)]
        out["status"] = db_import.status("QES")
        out["history"] = [[e["survey"], e["frame_id"], e["change_type"], e["quarter"], e["fields"], e["username"]]
                          for e in db.import_history()[0]]
        out["system logs"] = self.system_logs()
        out["queries run"] = len(self.fake.queries)
        self.assertGolden("db_import_sequence", out)

    def test_preview_and_test_connection(self):
        self.assertGolden("db_import_preview", {
            "preview": db_import.preview("QES"),
            "test connection": db_import.test_connection(db.get_settings()),
            "records after preview": db.record_count("QES", database=True),
        })

    def test_admin_database_card(self):
        admin = support.client("admin")
        out = {
            "save": support.answer(admin.post("/admin/database", {
                "db_url": FAKE_URL, "db_user": "tester", "db_password": "", "refresh_minutes": "15",
                "db_quarter": "Q3_2026", "action": "save"})),
            "save bad url": support.answer(admin.post("/admin/database", {"db_url": "jdbc:mysql://x/y"})),
            "save bad minutes": support.answer(admin.post("/admin/database", {"db_url": FAKE_URL,
                                                                              "refresh_minutes": "soon"})),
            "test": support.answer(admin.post("/admin/database", {"db_url": FAKE_URL, "action": "test",
                                                                  "db_quarter": "Q3_2026"})),
            "query bad": support.answer(admin.post("/admin/database/QES", {"query": "DELETE FROM X"})),
            "query preview": support.answer(admin.post("/admin/database/QES", {"query": "SELECT * FROM FAKE_QES_VIEW",
                                                                               "action": "preview"})),
            "query import": support.answer(admin.post("/admin/database/QES", {"query": "SELECT * FROM FAKE_QES_VIEW",
                                                                              "action": "import"})),
            "unknown dataset": support.answer(admin.post("/admin/database/XYZ", {"query": "SELECT 1"})),
        }
        admin_html = admin.get("/admin").text
        out["password kept"] = db.get_settings().get("db_password") == FAKE_PASSWORD
        out["password on the admin page"] = FAKE_PASSWORD in admin_html
        out["query cleared"] = support.answer(admin.post("/admin/database/QES", {"query": ""}))
        out["database records after clearing"] = db.record_count("QES", database=True)
        out["settings"] = {k: v for k, v in db.get_settings().items() if k != "db_password"}
        self.assertGolden("db_import_admin_card", out)


class ConnectionText(support.GoldenTestCase):
    def test_jdbc_urls(self):
        urls = ["jdbc:oracle:thin:@//db.example.invalid:1521/TESTSVC", "jdbc:oracle:thin:@db.example.invalid:1521:TSID",
                "jdbc:oracle:thin:someone/secret@//db.example.invalid/SVC",
                "jdbc:oracle:thin:@(DESCRIPTION=(ADDRESS=(HOST=db.example.invalid)(PORT=1521)))",
                "jdbc:oracle:thin:@ldap://directory.example.invalid/x", "jdbc:oracle:thin:@db.example.invalid:1521",
                "jdbc:sqlserver://sql.example.invalid:1433;databaseName=TestDB;encrypt=true",
                "jdbc:sqlserver://;databaseName=x", "jdbc:mysql://db.example.invalid/x", ""]
        out = {}
        for url in urls:
            try:
                out[url] = db_import.parse_jdbc_url(url)
            except ValueError as exc:
                out[url] = f"error: {exc}"
        out["describe"] = [db_import.describe(u) for u in urls]
        self.assertGolden("db_import_jdbc_urls", out)

    def test_query_guard(self):
        out = {}
        for sql in ("SELECT * FROM V", "  with x as (select 1) select * from x;", "DELETE FROM V",
                    "SELECT 1; DROP TABLE V", "", "select * from v for update"):
            try:
                out[sql] = db_import.clean_query(sql)
            except ValueError as exc:
                out[sql] = f"error: {exc}"
        self.assertGolden("db_import_query_guard", out)
