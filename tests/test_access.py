"""Who opens which Frame IDs: each role on the dummy data, with an auditor
list, with a controller team and with a Frame ID map."""
from tests import support
from app import app as app_module
from app import auth
from app import database as db


def frames_of(username: str) -> dict:
    """Per survey: the records the access rules give `username`, what the
    pages let them open, and what the search lists offer them."""
    user = support.user(username)
    out = {}
    for survey in db.SURVEY_TYPES:
        openable = app_module.openable_records(user, survey)
        options = app_module.frame_choices(openable)
        out[survey] = {
            "visible": sorted({r["frame_id"] for r in auth.visible_records(user, survey)}),
            "openable": sorted({r["frame_id"] for r in openable}),
            "search_list": [f["frame_id"] for f in app_module.search_choices(survey, options)],
        }
    return out


class Roles(support.GoldenTestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def test_frames_per_user(self):
        self.assertGolden("access_per_user", {u: frames_of(u) for u in support.ACTIVE_USERS})

    def test_current_quarter_and_frames(self):
        self.assertGolden("access_current", {survey: {
            "current_period": db.current_period(survey),
            "assignment_period": auth.assignment_period(survey),
            "current_frames": auth.current_frames(survey),
            "all_current_frames": auth.all_current_frames(survey),
            "database_frames": auth.database_frames(survey),
        } for survey in db.SURVEY_TYPES})

    def test_controller_team(self):
        ctrl = support.user("ctrl")
        self.assertGolden("access_controller_team", {
            "team": [{**m, "tokens": sorted(m["tokens"])} for m in auth.team_members(ctrl)],
            "tokens": auth.team_tokens(ctrl),
        })


class AuditorList(support.GoldenTestCase):
    def setUp(self):
        support.reset_data()

    def test_list_decides_for_users(self):
        db.replace_assignments("QES", [{"username": "nobody", "name": "", "frame_ids": ["F101", "F102"]},
                                       {"username": "fatima", "name": "Fatima Auditor", "frame_ids": ["F103"]}],
                               {"file": "auditor list.xlsx", "sheet": "List", "by": "admin"})
        with_list = {u: frames_of(u)["QES"] for u in ("nobody", "fatima", "ctrl", "auditor1", "admin")}
        summary = app_module.assignment_summary("QES")
        db.clear_assignments("QES")
        without_list = {u: frames_of(u)["QES"] for u in ("nobody", "fatima")}
        self.assertGolden("access_auditor_list", {"with_list": with_list, "summary": summary,
                                                  "after_removing_it": without_list})


class FrameMap(support.GoldenTestCase):
    def setUp(self):
        support.reset_data()

    def test_old_frame_ids_show_under_new_ones(self):
        db.replace_frame_map("QES", [{"old": "F101", "new": "N101", "name": "Establishment 1 LLC"}],
                             {"file": "map.xlsx", "sheet": "Map", "by": "admin", "conflicts": []})
        records = db.all_records("QES")
        admin = support.client("admin")
        self.assertGolden("access_frame_map", {
            "frames": sorted({r["frame_id"] for r in records}),
            "old_of_new": sorted({r.get("old_frame_id", "") for r in records if r["frame_id"] == "N101"}),
            "new_frame_id": [db.new_frame_id("QES", "f101"), db.new_frame_id("QES", "F102")],
            "summary": app_module.frame_map_summary("QES"),
            "search_old_id": support.page(admin, "/survey/qes?frame_id=F101"),
        })
