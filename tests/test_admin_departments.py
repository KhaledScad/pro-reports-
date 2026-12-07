"""The survey departments, step 4: Admin's upload and database-import cards in
one collapsible section per department (Economic Surveys, Social Surveys),
built from the survey registry; the department and survey of each import
history entry and import status. Made-up accounts and dummy records only
(tests/support.py)."""
import io
import re
import unittest

from openpyxl import load_workbook

from tests import support
from tests.test_admin import FILES, FORM, admin_routes, filled
from app import database as db
from app import db_import
from app.domain import surveys

# One department's section: (where, department code, its HTML) — where is "uploads" or "database".
SECTION = re.compile(r'<details class="dept-section"[^>]*data-remember="(uploads|database)-(\w+)"[^>]*>(.*?)</details>', re.S)
UPLOAD_FORM = re.compile(r'action="/admin/upload/([a-z]+)/preview"')  # a survey's data, not map_qes / assign_qes
MAP_FORM = re.compile(r'action="/admin/upload/map_(\w+)/preview"')
QUERY_FORM = re.compile(r'action="/admin/database/(\w+)" class="field"')
SETUP_SLOT = re.compile(r'<div class="[^"]*dept-setup[^"]*">\s*<h3[^>]*>(\w+)')


def sections(html: str) -> dict[tuple[str, str], str]:
    return {(where, dept): body for where, dept, body in SECTION.findall(html)}


def flat(html: str) -> str:
    return " ".join(support.visible_text(html))


class AdminSections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()
        cls.page = support.client("admin").get("/admin").text
        cls.sections = sections(cls.page)

    def test_one_section_per_department_in_each_place(self):
        departments = [d.code for d, _ in surveys.by_department(include_disabled=True)]
        self.assertEqual(departments, ["economic", "social"])
        self.assertEqual(sorted(self.sections), sorted((w, d) for w in ("uploads", "database") for d in departments))

    def test_every_survey_in_its_department(self):
        for survey in surveys.surveys(include_disabled=True):
            for where in ("uploads", "database"):
                with self.subTest(survey=survey.code, where=where):
                    for (place, dept), body in self.sections.items():
                        if place != where:
                            continue
                        slots = (UPLOAD_FORM if where == "uploads" else QUERY_FORM).findall(body)
                        setup = SETUP_SLOT.findall(body)
                        mine = survey.code.lower() in slots or survey.code in setup
                        self.assertEqual(mine, dept == survey.department, dept)

    def test_economic_holds_the_surveys_and_the_isic_reference_data(self):
        uploads = self.sections[("uploads", "economic")]
        self.assertEqual(UPLOAD_FORM.findall(uploads), ["qes", "fdi", "aes", "fis"])
        self.assertEqual(QUERY_FORM.findall(self.sections[("database", "economic")]), ["qes", "fdi", "aes", "fis"])
        self.assertIn("ISIC cross-check", flat(uploads))  # the reference data's hint stays with it
        self.assertNotIn("ISIC cross-check", flat(self.sections[("uploads", "social")]))

    def test_frame_id_map_only_in_economic(self):
        self.assertEqual(self.page.count('id="framemap"'), 1)
        economic, social = self.sections[("uploads", "economic")], self.sections[("uploads", "social")]
        self.assertIn('id="framemap"', economic)
        self.assertEqual(MAP_FORM.findall(economic), ["qes", "fdi"])
        for unwanted in ('id="framemap"', "/admin/upload/map_", "/admin/frame-map/", "Frame ID map"):
            self.assertNotIn(unwanted, social)
        for survey in surveys.surveys(include_disabled=True):  # each map in its own department; none for LFS
            for (where, dept), body in self.sections.items():
                found = survey.code.lower() in MAP_FORM.findall(body)
                self.assertEqual(found, surveys.uses_frame_map(survey.code) and where == "uploads"
                                 and dept == survey.department, (survey.code, where, dept))

    def test_social_shows_lfs_as_setup_in_progress(self):
        for where in ("uploads", "database"):
            text = flat(self.sections[(where, "social")])
            self.assertIn("LFS setup in progress", text, where)
            self.assertIn("Labour Force Survey", text, where)
            self.assertNotIn("Frame ID", text, where)

    def test_a_disabled_survey_has_no_upload_or_import_slot(self):
        for survey in surveys.surveys(include_disabled=True):
            if survey.enabled:
                continue
            code = survey.code.lower()
            for unwanted in (f"/admin/upload/{code}/", f'/admin/database/{code}"', f"/admin/database/{code}/",
                             f'name="query" id="query_{survey.code}"', f'id="query_{survey.code}"',
                             f"/admin/variables/{code}.xlsx"):
                self.assertNotIn(unwanted, self.page, survey.code)

    def test_sections_start_open_and_remember_per_browser(self):
        tags = re.findall(r'<details class="dept-section"[^>]*>', self.page)
        self.assertEqual(len(tags), 4)
        self.assertTrue(all(re.search(r"\sopen(\s|>)", tag) for tag in tags), tags)
        keys = re.findall(r'data-remember="([\w-]+)"', " ".join(tags))
        self.assertEqual(len(keys), len(set(keys)))
        script = self.page[self.page.index("admin-dept:"):]
        script = script[:script.index("</script>")]
        for access in ("getItem", "setItem"):  # every use of the browser's storage is inside a try
            for use in re.finditer(access, script):
                self.assertRegex(script[:use.start()].rsplit("try", 1)[-1], r"^\s*\{[^}]*$", access)

    def test_arabic(self):
        page = support.client("admin", lang="ar").get("/admin").text
        found = sections(page)
        self.assertIn("الاستبيانات الاقتصادية", flat(found[("uploads", "economic")]))
        social = flat(found[("uploads", "social")])
        self.assertIn("الاستبيانات الاجتماعية", social)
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
