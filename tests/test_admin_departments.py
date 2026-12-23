"""The survey departments in Admin: each survey's upload and database-import
cards on its own tab, under its department (Economic Surveys, Social Surveys),
built from the survey registry; the department and survey of each import
history entry and import status. Made-up accounts and dummy records only
(tests/support.py)."""
import io
import re
import unittest

from openpyxl import load_workbook

from tests import support
from tests.test_admin import FILES, FORM, admin_routes, filled
from tests.test_admin_tabs import panels
from app import database as db
from app import db_import
from app.domain import surveys

UPLOAD_FORM = re.compile(r"/admin/upload/([a-z]+)/preview")  # a survey's data, not map_qes / assign_qes
MAP_FORM = re.compile(r"/admin/upload/map_(\w+)/preview")
QUERY_FORM = re.compile(r"/admin/database/(\w+)")
SETUP_SLOT = re.compile(r'<div class="[^"]*dept-setup[^"]*">\s*<h3[^>]*>(\w+)')


def flat(html: str) -> str:
    return " ".join(support.visible_text(html))


class AdminSections(unittest.TestCase):
    """Admin -> Data: a tab per department, then one per survey, with that
    survey's upload and database import (test_admin_tabs has the tabs themselves)."""

    @classmethod
    def setUpClass(cls):
        support.reset_data()
        cls.page = support.client("admin").get("/admin").text
        cls.panels = {p.surveys[0]: p for p in panels(cls.page)
                      if p.tab == "data" and p.surveys and "admin-surveys" not in p.css and p.part is None}

    def forms(self, code: str, pattern: re.Pattern) -> list[str]:
        """What `pattern` finds in the addresses of the forms on a survey's tab."""
        return [m[1] for f in self.panels[code].forms if (m := pattern.fullmatch(f.action)) and m[1] != "importing"]

    def test_one_tab_per_department_and_survey(self):
        rows = {tuple(p.surveys) for p in panels(self.page) if "admin-surveys" in p.css}
        departments = surveys.by_department(include_disabled=True)
        self.assertEqual([d.code for d, _ in departments], ["economic", "social"])
        self.assertEqual(rows, {tuple(s.code.lower() for s in listed) for _, listed in departments})
        self.assertEqual(sorted(self.panels), sorted([""] + [s.code.lower() for _, listed in departments for s in listed]))

    def test_every_survey_has_its_own_slots_only(self):
        for survey in surveys.surveys(include_disabled=True):
            code = survey.code.lower()
            with self.subTest(survey=survey.code):
                self.assertEqual(self.forms(code, UPLOAD_FORM), [code] if survey.enabled else [])
                self.assertEqual(self.forms(code, QUERY_FORM), [code] if survey.enabled else [])
                self.assertEqual(SETUP_SLOT.findall(self.panels[code].html), [] if survey.enabled else [survey.code] * 2)
                self.assertEqual(self.forms(code, MAP_FORM), [code] if surveys.uses_frame_map(survey.code) else [])
        self.assertEqual(self.forms("", UPLOAD_FORM) + self.forms("", QUERY_FORM) + self.forms("", MAP_FORM), [])

    def test_the_isic_reference_data_is_marked(self):
        for survey in surveys.surveys():
            hint = "ISIC cross-check on the QES/FDI comparison pages" in flat(self.panels[survey.code.lower()].html)
            self.assertEqual(hint, survey.role == surveys.REFERENCE, survey.code)
        self.assertEqual(re.findall(r'>(\w+) <span class="tab-hint">ISIC reference</span></a>', self.page), ["AES", "FIS"])

    def test_social_shows_lfs_as_setup_in_progress(self):
        text = flat(self.panels["lfs"].html)
        self.assertEqual(text.count("LFS setup in progress Labour Force Survey"), 2)  # its upload and its import
        for unwanted in ("Frame ID", "/admin/upload/", "/admin/frame-map/", "/admin/import-history"):
            self.assertNotIn(unwanted, self.panels["lfs"].html)

    def test_a_disabled_survey_has_no_upload_or_import_slot(self):
        for survey in surveys.surveys(include_disabled=True):
            if survey.enabled:
                continue
            code = survey.code.lower()
            for unwanted in (f"/admin/upload/{code}/", f'/admin/database/{code}"', f"/admin/database/{code}/",
                             f'name="query" id="query_{survey.code}"', f'id="query_{survey.code}"',
                             f"/admin/variables/{code}.xlsx"):
                self.assertNotIn(unwanted, self.page, survey.code)

    def test_arabic(self):
        page = support.client("admin", lang="ar").get("/admin").text
        tabs = flat(page[page.index('class="admin-subtabs"'):page.index('id="database"')])
        for name in ("الاتصال بقاعدة البيانات", "الاستبيانات الاقتصادية", "الاستبيانات الاجتماعية", "مرجع ISIC"):
            self.assertIn(name, tabs)
        social = flat(next(p.html for p in panels(page)
                           if p.surveys == ["lfs"] and "admin-surveys" not in p.css and p.part is None))
        self.assertIn("جارٍ الإعداد", social)
        self.assertIn("مسح القوى العاملة", social)


class DisabledSurveyRefused(unittest.TestCase):
    """Posting to a survey that is not switched on yet changes nothing, and says why."""

    def setUp(self):
        support.reset_data()
        self.admin = support.client("admin")
        self.disabled = [s.code for s in surveys.surveys(include_disabled=True) if not s.enabled]
        self.assertTrue(self.disabled)

    def state(self) -> dict:
        return {"settings": db.get_settings(), "records": {t: db.record_count(t) for t in db_import.DATASETS}}

    def test_upload_and_import_refused(self):
        before = self.state()
        for code in self.disabled:
            for path, data in ((f"/admin/upload/{code.lower()}/preview", None),
                               (f"/admin/upload/{code.lower()}/confirm", {"token": "0" * 32}),
                               (f"/admin/database/{code.lower()}", {"query": "SELECT 1 FROM DUAL", "action": "import"}),
                               (f"/admin/database/{code.lower()}/importing", {"on": "0"})):
                with self.subTest(path=path):
                    r = self.admin.post(path, data or {}, files=FILES if data is None else None)
                    self.assertEqual(r.status_code, 303)
                    self.assertIn(f"{code}%3A%20setup%20in%20progress", r.location)
        self.assertEqual(before, self.state())
        page = flat(self.admin.get(r.location).text)
        self.assertIn("setup in progress — no upload or database import until it is switched on", page)
        ar = support.client("admin", lang="ar").post(f"/admin/database/{self.disabled[0].lower()}", {"action": "import"})
        self.assertIn("%D8%AC%D8%A7%D8%B1%D9%8D", ar.location)  # جارٍ

    def test_stop_all_leaves_out_a_disabled_survey(self):
        r = self.admin.post("/admin/database/importing", {"on": "0"})
        self.assertEqual(r.status_code, 303)
        settings = db.get_settings()
        for code in self.disabled:
            self.assertNotIn(f"import_stopped_{code}", settings)
        for code in db_import.DATASETS:
            self.assertTrue(db_import.import_stopped(code, settings), code)


class NonAdminsRefusedForEverySurvey(unittest.TestCase):
    """Every Admin route with a survey in its path refuses non-admins, for every
    registered survey — the one still being set up too."""

    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def test_refused(self):
        settings = db.get_settings()
        codes = [s.code for s in surveys.surveys(include_disabled=True)]
        for who in (None, "sup", "ctrl", "fatima"):
            c = support.client(who)
            for method, path in admin_routes():
                if "{kind" not in path and "{survey_type" not in path:
                    continue
                for code in codes:
                    url = re.sub(r"\{kind[^}]*\}|\{survey_type[^}]*\}", code.lower(), path)
                    url = filled(url)
                    with self.subTest(who=who or "signed out", route=f"{method} {url}"):
                        r = c.get(url) if method == "GET" else c.post(url, FORM, files=FILES)
                        self.assertIn(r.status_code, (303, 307, 401, 403))
                        if r.status_code in (303, 307):
                            self.assertIn(r.location.split("?")[0], ("/dashboard", "/login"))
        self.assertEqual(settings, db.get_settings())


class ImportHistoryAndStatus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()
        for survey in ("QES", "FDI"):
            db.add_import_history(survey, [{"frame_id": "F101", "change": "updated", "quarter": "Q3_2026",
                                            "fields": [["Revenue", 1, 2]]}], "admin")

    def test_history_page_shows_department_and_survey(self):
        page = support.client("admin").get("/admin/import-history").text
        self.assertIn("<th>By</th><th>Department</th></tr>", page)  # last: the other columns keep their places
        rows = re.findall(r"<tr>\s*<td[^>]*>[^<]*</td>\s*<td>([^<]*)</td>.*?<td>([^<]*)</td>\s*</tr>", page, re.S)
        self.assertEqual(sorted(rows), [("FDI", "Economic Surveys"), ("QES", "Economic Surveys")])
        ar = support.client("admin", lang="ar").get("/admin/import-history").text
        self.assertIn("<th>القسم</th></tr>", ar)
        self.assertRegex(ar, r"<td>الاستبيانات الاقتصادية</td>\s*</tr>")

    def test_history_filter_grouped_by_department(self):
        page = support.client("admin").get("/admin/import-history").text
        self.assertRegex(page, r'<optgroup label="Economic Surveys">\s*<option value="QES"')

    def test_history_download_has_the_department(self):
        r = support.client("admin").get("/admin/import-history.xlsx")
        ws = load_workbook(io.BytesIO(r.body)).active
        header = [c.value for c in ws[1]]
        self.assertEqual(header, ["Time (UAE)", "Survey", "Frame ID", "Name", "License Number", "Change", "Quarter",
                                  "Column", "Old value", "New value", "By", "Department"])  # the new column last
        self.assertEqual(sorted((row[1], row[-1]) for row in ws.iter_rows(min_row=2, values_only=True)),
                         [("FDI", "Economic Surveys"), ("QES", "Economic Surveys")])

    def test_import_status_shows_department_and_survey(self):
        db_import._save_status("QES", True, "Imported 3 rows.")
        try:
            text = flat(support.client("admin").get("/admin").text)
            self.assertRegex(text, r"Economic Surveys · QES — Last database import .+?: Imported 3 rows\.")
        finally:
            db.save_settings({"status_QES": ""})


if __name__ == "__main__":
    unittest.main()
