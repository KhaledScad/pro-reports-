"""The survey departments, step 6: Home's access panel, by department. Each
survey the user can open, with the IDs they can open — Frame IDs, or Sample
IDs for a social survey — through the same access rules as the survey pages,
and when its data last came in; a department with none says why its tab is
hidden. Made-up accounts and dummy records only (tests/support.py)."""
import json
import re
import unittest
from unittest import mock

from tests import support
from app import app as app_module
from app import database as db
from app.domain import surveys

CHIP = re.compile(r'<span class="chip">([^<]+)</span>')
CARD = re.compile(r"<strong>Project: (\w+)</strong>")
LABEL = {"admin": "All Frame IDs in", "sup": "All Frame IDs in", "ctrl": "Frame IDs assigned to your team in",
         "fatima": "Frame IDs assigned to you in"}


def flat(html: str) -> str:
    return " ".join(support.visible_text(html))


def panel(html: str) -> dict[str, str]:
    """Home's access panel: each department's part of the page, by code."""
    start = html.index('<div class="home-dept"')
    parts = re.split(r'<div class="home-dept" data-department="(\w+)">', html[start:html.index("<script>", start)])
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def cards(section: str) -> dict[str, str]:
    """A department's survey cards, by survey code."""
    parts = CARD.split(section)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


class PanelPerRole(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def home(self, username: str, lang: str = "en") -> dict[str, str]:
        return panel(support.client(username, lang=lang).get("/dashboard").text)

    def test_every_department_in_order(self):
        for username in ("admin", "sup", "ctrl", "fatima", "nobody"):
            self.assertEqual(list(self.home(username)), list(surveys.DEPARTMENTS), username)

    def test_economic_surveys_and_frame_ids(self):
        for username, label in LABEL.items():
            user = db.get_user(username)
            economic = cards(self.home(username)["economic"])
            self.assertEqual(list(economic), ["QES", "FDI"], username)  # never the ISIC reference data
            for code, card in economic.items():
                with self.subTest(user=username, survey=code):
                    text = flat(card)
                    self.assertIn(label, text)
                    self.assertIn("Data last updated (UAE time)", text)
                    shown = set(CHIP.findall(card))
                    self.assertTrue(shown)
                    # The same rule as the survey pages: every ID listed opens there.
                    self.assertLessEqual(shown, {r["frame_id"] for r in app_module.openable_records(user, code)})
                    self.assertIn(f"({len(shown)})", text)  # the count first

    def test_home_lists_what_the_department_page_counts(self):
        for username in ("admin", "sup", "ctrl", "fatima"):
            c = support.client(username)
            home = cards(panel(c.get("/dashboard").text)["economic"])
            counts = re.findall(r"Frame IDs in [^:]+: (\d+)", flat(c.get("/surveys/economic").text))
            self.assertEqual([str(len(CHIP.findall(card))) for card in home.values()], counts, username)

    def test_social_for_an_admin(self):
        social = self.home("admin")["social"]
        text = flat(social)
        self.assertIn("LFS: setup in progress", text)
        self.assertIn("Its units will be known by Sample IDs", text)
        self.assertNotIn("Frame ID", text)
        self.assertNotIn('class="chip"', social)
        ar = flat(self.home("admin", lang="ar")["social"])
        self.assertIn("LFS: جارٍ الإعداد", ar)
        self.assertIn("أرقام العينة", ar)
        self.assertNotIn("الإطار", ar)

    def test_a_user_in_one_department_only(self):
        for username in ("sup", "ctrl", "fatima"):  # LFS is not switched on: no one but admins has a social survey
            home = self.home(username)
            self.assertTrue(cards(home["economic"]), username)
            self.assertEqual(flat(home["social"]), "Social Surveys You have no Sample IDs you can open in the Social "
                                                   "Surveys this quarter, so that tab is hidden. An admin manages access.")
        ar = flat(self.home("fatima", lang="ar")["social"])
        self.assertIn("ليست لديك أرقام العينة يمكنك فتحها في الاستبيانات الاجتماعية هذا الربع، لذا هذا التبويب مخفي.", ar)

    def test_no_department_at_all(self):
        home = self.home("nobody")
        self.assertEqual(cards(home["economic"]), {})
        self.assertIn("You have no Frame IDs you can open in the Economic Surveys this quarter, so that tab is hidden.",
                      flat(home["economic"]))
        self.assertIn("You have no Sample IDs you can open in the Social Surveys this quarter", flat(home["social"]))

    def test_a_long_list_shows_its_count_then_a_search_and_show_all(self):
        with mock.patch.object(app_module, "HOME_IDS_INLINE", 3):
            card = cards(self.home("admin")["economic"])["QES"]
        ids = CHIP.findall(card)
        self.assertGreater(len(ids), 3)
        self.assertLess(card.index(f"({len(ids)})"), card.index('class="id-search"'))
        self.assertIn(f"Show all ({len(ids)})", flat(card))
        self.assertIn("<details class=\"id-all\">", card)  # closed until "Show all" or a search
        short = cards(self.home("fatima")["economic"])["QES"]
        self.assertLessEqual(len(CHIP.findall(short)), app_module.HOME_IDS_INLINE)
        self.assertNotIn("id-search", short)


class SampleIdLabels(unittest.TestCase):
    """A social survey on Home: its IDs are Sample IDs, never Frame IDs. LFS is
    not switched on yet, so its entry is made up here, as Home would get it."""

    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def home_with_lfs(self, username: str, lang: str = "en") -> dict[str, str]:
        lfs = surveys.get("LFS")
        entry = {"survey": lfs, "setup": False, "id_field": surveys.id_field("LFS"), "period": "Q3_2026", "count": 2,
                 "ids": ["S-0001", "S-0002"], "masked": False, "pages": {"calculations": True, "comparison": False}}

        def social_only(request, user, department):
            return [entry] if department == surveys.SOCIAL else []
        with mock.patch.object(app_module, "department_entries", social_only), \
                mock.patch.object(app_module, "latest_update", lambda t: {"time": "2026-12-01T06:00:00Z", "via": "import"}):
            return panel(support.client(username, lang=lang).get("/dashboard").text)

    def test_sample_id_labels(self):
        home = self.home_with_lfs("fatima")
        social = flat(home["social"])
        self.assertIn("Project: LFS Labour Force Survey", social)
        self.assertRegex(social, r"Sample IDs assigned to you in [^(]+ \(2\)")
        self.assertIn("S-0001 S-0002", social)
        self.assertIn("Data last updated (UAE time): <TIME> · database import", social)
        self.assertNotIn("Frame ID", social)
        # In one department only, the other way round: the economic tab's message.
        self.assertIn("You have no Frame IDs you can open in the Economic Surveys", flat(home["economic"]))
        ar = flat(self.home_with_lfs("fatima", lang="ar")["social"])
        self.assertIn("أرقام العينة المخصصة لك في", ar)
        self.assertIn("مسح القوى العاملة", ar)
        self.assertNotIn("الإطار", ar)

    def test_admin_and_supervisor_labels(self):
        self.assertRegex(flat(self.home_with_lfs("admin")["social"]), r"All Sample IDs in [^(]+ \(2\)")
        self.assertRegex(flat(self.home_with_lfs("sup")["social"]), r"All Sample IDs in [^(]+ \(2\)")


class LatestUpdate(unittest.TestCase):
    """For each survey, the newer of its latest Excel upload and its latest database import."""

    def setUp(self):
        support.reset_data()
        self.set_times(excel="2026-11-01T08:00:00Z")

    def tearDown(self):
        db.save_settings({"status_QES": ""})
        support.reset_data()

    @staticmethod
    def set_times(excel: str | None = None, database: str | None = None, database_rows: int = 0) -> None:
        """Made-up load times on the dummy QES records; the first `database_rows` become the database part."""
        with db.get_conn("QES") as conn:
            if database_rows:
                ids = [r["id"] for r in conn.execute("SELECT id FROM records ORDER BY id LIMIT ?", (database_rows,))]
                conn.executemany("UPDATE records SET source_file = ? WHERE id = ?",
                                 [(db.DATABASE_SOURCE + "Oracle db.example.invalid", i) for i in ids])
            if excel:
                conn.execute("UPDATE records SET uploaded_at = ? WHERE substr(COALESCE(source_file, ''), 1, ?) != ?",
                             (excel, len(db.DATABASE_SOURCE), db.DATABASE_SOURCE))
            if database:
                conn.execute("UPDATE records SET uploaded_at = ? WHERE substr(COALESCE(source_file, ''), 1, ?) = ?",
                             (database, len(db.DATABASE_SOURCE), db.DATABASE_SOURCE))
        support.clear_caches()

    @staticmethod
    def status(time: str, ok: bool) -> None:
        db.save_settings({"status_QES": json.dumps({"time": time, "ok": ok, "message": "QES: made up"})})

    def test_excel_only(self):
        self.assertEqual(app_module.latest_update("QES"), {"time": "2026-11-01T08:00:00Z", "via": "upload"})

    def test_database_import_newer(self):
        self.set_times(database="2026-11-05T08:00:00Z", database_rows=3)
        self.assertEqual(app_module.latest_update("QES"), {"time": "2026-11-05T08:00:00Z", "via": "import"})

    def test_a_later_run_that_found_nothing_new(self):
        self.set_times(database="2026-11-05T08:00:00Z", database_rows=3)
        self.status("2026-11-06T08:00:00Z", ok=True)
        self.assertEqual(app_module.latest_update("QES"), {"time": "2026-11-06T08:00:00Z", "via": "import"})

    def test_a_failed_run_does_not_count(self):
        self.set_times(database="2026-11-05T08:00:00Z", database_rows=3)
        self.status("2026-11-06T08:00:00Z", ok=False)
        self.assertEqual(app_module.latest_update("QES"), {"time": "2026-11-05T08:00:00Z", "via": "import"})

    def test_excel_upload_newer(self):
        self.set_times(database="2026-11-05T08:00:00Z", database_rows=3)
        self.set_times(excel="2026-11-07T08:00:00Z")
        self.status("2026-11-06T08:00:00Z", ok=True)
        self.assertEqual(app_module.latest_update("QES"), {"time": "2026-11-07T08:00:00Z", "via": "upload"})

    def test_no_database_records_no_import_time(self):
        self.status("2026-11-09T08:00:00Z", ok=True)  # e.g. the query was cleared since
        self.assertEqual(app_module.latest_update("QES"), {"time": "2026-11-01T08:00:00Z", "via": "upload"})

    def test_nothing_loaded(self):
        db.replace_records("FDI", [], "FDI_empty.xlsx")
        self.assertIsNone(app_module.latest_update("FDI"))

    def test_home_shows_it_in_uae_time(self):
        self.set_times(database="2026-11-05T08:00:00Z", database_rows=3)
        card = cards(panel(support.client("admin").get("/dashboard").text)["economic"])["QES"]
        self.assertIn("Data last updated (UAE time): 2026-11-05 12:00:00 &middot; database import", card)


if __name__ == "__main__":
    unittest.main()
