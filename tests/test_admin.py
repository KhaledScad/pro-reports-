"""Signing in and out, the admin's account actions, and the rule that every
/admin route refuses everyone who is not an admin."""
import re

from fastapi.routing import APIRoute

from tests import support
from app import app as app_module
from app import database as db
from tests.asgi_client import Client

# Values for the routes' path parameters, and a form that satisfies every
# admin route's fields — so each refusal comes from the access check itself.
PATH_VALUES = {"kind": "QES", "survey_type": "QES", "quarter": "Q3_2026", "controller": "ctrl",
               "disclaimer_id": "1", "ref": "FB-000001", "rule_id": "1"}
FORM = {"token": "0" * 32, "sheet": "__ALL__", "username": "intruder", "password": "x", "authorization": "ADMIN",
        "original_username": "admin", "suspended": "1", "message": "hello", "roles": "USER", "placement": "all",
        "active": "1", "members": "fatima", "query": "SELECT 1 FROM DUAL", "action": "save", "on": "0",
        "db_url": "", "refresh_minutes": "0"}
FILES = {"file": ("x.xlsx", b"not a workbook", "application/octet-stream")}


def routes() -> list[list]:
    return sorted([sorted(r.methods), r.path, r.name] for r in app_module.app.routes if isinstance(r, APIRoute))


def admin_routes() -> list[tuple[str, str]]:
    return [(method, path) for methods, path, _ in routes() if path.startswith("/admin") for method in methods]


def filled(path: str) -> str:
    return re.sub(r"\{(\w+)[^}]*\}", lambda m: PATH_VALUES[m.group(1)], path)


def state() -> dict:
    """What a refused request must leave as it was."""
    return {"users": [(u["username"], u["authorization"], u["suspended"]) for u in db.list_users()],
            "records": {t: db.record_count(t) for t in db.SURVEY_TYPES + db.ANNUAL_ISIC_SOURCES},
            "settings": db.get_settings(), "disclaimers": db.list_disclaimers(), "teams": db.all_teams()}


class AdminOnly(support.GoldenTestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def test_route_table(self):
        self.assertGolden("routes", routes())

    def test_everyone_else_is_refused(self):
        before = state()
        for who in (None, "sup", "ctrl", "fatima"):
            c = support.client(who)
            for method, path in admin_routes():
                with self.subTest(who=who or "signed out", route=f"{method} {path}"):
                    url = filled(path)
                    r = c.get(url) if method == "GET" else c.post(url, FORM, files=FILES)
                    self.assertIn(r.status_code, (303, 307, 401, 403))
                    if r.status_code in (303, 307):
                        self.assertIn(r.location.split("?")[0], ("/dashboard", "/login"))
        self.assertEqual(before, state())

    def test_refusals_are_logged(self):
        support.clear_logs()
        support.client("fatima").get("/admin/users/export.xlsx")
        self.assertEqual([(e["action"], e["details"]) for e in db.all_logs() if e["action"] == "ADMIN_ACCESS_DENIED"],
                         [("ADMIN_ACCESS_DENIED", "/admin/users/export.xlsx")])


class SignIn(support.GoldenTestCase):
    def setUp(self):
        support.reset_data()

    def test_sign_in_and_out(self):
        support.clear_logs()
        c = Client(app_module.app)
        steps = {
            "wrong password": support.answer(c.post("/login", {"username": "fatima", "password": "wrong"})),
            "unknown user": support.answer(c.post("/login", {"username": "ghost", "password": "x"})),
            "suspended": support.answer(c.post("/login", {"username": "gone", "password": "pw-gone"})),
            "spaces and capitals": support.answer(c.post("/login", {"username": " FATIMA ", "password": " pw-fatima "})),
            "login page when signed in": support.page(c, "/login"),
            "logout": support.page(c, "/logout"),
            "after logout": support.page(c, "/dashboard"),
        }
        other = support.client("mohammed")
        db.set_user_suspended("mohammed", True)
        steps["suspended while signed in"] = support.page(other, "/dashboard")
        steps["logs"] = [[e["action"], e["username"], e["role"], e["details"]] for e in db.all_logs()]
        self.assertGolden("admin_sign_in", steps)


class AccountActions(support.GoldenTestCase):
    def setUp(self):
        support.reset_data()

    def test_admin_manages_accounts(self):
        c = support.client("admin")
        steps = []

        def post(step: str, path: str, form: dict) -> None:
            steps.append([step, support.answer(c.post(path, form))])

        new = {"username": "newbie", "password": "pw-newbie", "authorization": "USER", "name": "New Person",
               "job": "Auditor", "location": "Test City"}
        post("create", "/admin/users", new)
        post("create again", "/admin/users", new)
        post("create without password", "/admin/users", {**new, "username": "nopw", "password": ""})
        post("unknown role", "/admin/users", {**new, "username": "boss", "authorization": "BOSS"})
        post("no username", "/admin/users", {**new, "username": ""})
        post("rename, password kept", "/admin/users", {**new, "username": "newbie2", "password": "",
                                                       "original_username": "newbie"})
        post("demote the only admin", "/admin/users", {"username": "admin", "authorization": "USER",
                                                       "name": "Admin Person", "original_username": "admin"})
        post("suspend own account", "/admin/users/suspend", {"original_username": "admin", "suspended": "1"})
        post("suspend fatima", "/admin/users/suspend", {"original_username": "fatima", "suspended": "1"})
        steps.append(["fatima signs in while suspended", support.answer(
            Client(app_module.app).post("/login", {"username": "fatima", "password": "pw-fatima"}))])
        post("reactivate fatima", "/admin/users/suspend", {"original_username": "fatima", "suspended": "0"})
        post("remove own account", "/admin/users/remove", {"original_username": "admin"})
        post("remove newbie2", "/admin/users/remove", {"original_username": "newbie2"})
        post("remove unknown", "/admin/users/remove", {"original_username": "ghost"})
        post("save team", "/admin/controllers/ctrl", {"members": ["fatima", "mohammed", "ctrl", "FATIMA"]})
        post("team of a non-controller", "/admin/controllers/fatima", {"members": ["mohammed"]})
        steps.append(["newbie2 signs in after removal", support.answer(
            Client(app_module.app).post("/login", {"username": "newbie2", "password": "pw-newbie"}))])
        self.assertGolden("admin_account_actions", {
            "steps": steps, "teams": db.all_teams(),
            "users": [[u["username"], u["authorization"], u["name"], u["suspended"]]
                      for u in sorted(db.list_users(), key=lambda u: u["username"])],
        })

    def test_own_role_change_leaves_admin(self):
        # An admin who takes their own admin rights away (another admin exists) goes to Home.
        db.save_user({"username": "admin2", "password": "pw-admin2", "authorization": "ADMIN",
                      "name": "Second Admin", "job": "", "location": ""})
        c = support.client("admin")
        r = c.post("/admin/users", {"username": "admin", "authorization": "USER", "name": "Admin Person",
                                    "original_username": "admin"})
        self.assertGolden("admin_own_role_change", {"answer": support.answer(r),
                                                    "then admin page": support.page(c, "/admin")})
