"""The survey departments, step 3: the menu's department tabs (Economic
Surveys, Social Surveys), their pages (/surveys/economic, /surveys/social) and
the Guides tab. Made-up accounts and dummy records only (tests/support.py)."""
import html as html_lib
import re
import unittest
from unittest import mock

from tests import support
from app import app as app_module
from app import database as db
from app import visibility

NAV = re.compile(r"<nav>(.*?)</nav>", re.S)
LINK = re.compile(r'<a href="([^"]+)" class="([^"]*)">([^<]*)</a>')
COUNT = re.compile(r"Frame IDs in [^:]+: (\d+)")  # a department page's count line
HOME_COUNT = re.compile(r"Frame IDs[^()]* in [^()]+ \((\d+)\)")  # Home's, after its list's title


def tabs(c, path: str = "/dashboard") -> list[tuple[str, str, bool]]:
    """The menu's tabs on `path`: (link, label, active)."""
    nav = NAV.search(c.get(path).text).group(1)
    return [(href, html_lib.unescape(label).strip(), "active" in cls) for href, cls, label in LINK.findall(nav)]


def department_tabs(c, path: str = "/dashboard") -> list[str]:
    return [href for href, _, _ in tabs(c, path) if href.startswith("/surveys/")]


def flat(html: str) -> str:
    """The page's visible text on one line."""
    return " ".join(support.visible_text(html))


def hide_pages_of(project: str):
    """project_view as if Admin -> Data visibility removed every page of `project`."""
    original = app_module.project_view

    def view(request, user, p):
        return visibility.View(p, {("project",): visibility.REMOVE}) if p == project else original(request, user, p)
    return mock.patch.object(app_module, "project_view", view)


class DepartmentTabs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def test_menu_for_an_admin(self):
        labels = [label for _, label, _ in tabs(support.client("admin"))]
        self.assertEqual(labels, ["Home", "Economic Surveys", "Social Surveys", "Guides", "Feedback", "Admin"])
        ar = [label for _, label, _ in tabs(support.client("admin", lang="ar"))]
        self.assertEqual(ar[:4], ["الرئيسية", "الاستبيانات الاقتصادية", "الاستبيانات الاجتماعية", "الأدلة"])

    def test_a_tab_only_with_a_survey_for_the_user(self):
        # No social survey is switched on yet (LFS is being set up): only admins get that tab.
        self.assertEqual(department_tabs(support.client("admin")), ["/surveys/economic", "/surveys/social"])
        for username in ("sup", "fatima", "ctrl"):
            self.assertEqual(department_tabs(support.client(username)), ["/surveys/economic"], username)
        self.assertEqual(department_tabs(support.client("nobody")), [])  # no Frame IDs: no tab

    def test_no_tab_when_every_page_is_hidden(self):
        with hide_pages_of("QES"), hide_pages_of("FDI"):
            self.assertEqual(department_tabs(support.client("fatima")), [])
            self.assertEqual(department_tabs(support.client("admin")), ["/surveys/economic", "/surveys/social"])

    def test_active_tab(self):
        c = support.client("admin")
        for path, want in (("/surveys/economic", "/surveys/economic"), ("/survey/qes", "/surveys/economic"),
                           ("/compare/fdi", "/surveys/economic"), ("/surveys/social", "/surveys/social"),
                           ("/survey/lfs", "/surveys/social"), ("/compare/lfs", "/surveys/social"),
                           ("/dashboard", "/dashboard"), ("/guide", "/guide")):
            self.assertEqual([href for href, _, on in tabs(c, path) if on], [want], path)


class DepartmentPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def page(self, username: str, path: str, lang: str = "en") -> str:
        r = support.client(username, lang=lang).get(path)
        self.assertEqual(r.status_code, 200, path)
        return r.text

    def test_economic_page(self):
        text = flat(self.page("admin", "/surveys/economic"))
        for want in ("Quarter Economic Survey", "Foreign Direct Investment Survey", "Calculations", "Comparison"):
            self.assertIn(want, text)
        for unwanted in ("AES", "FIS", "LFS", "Labour Force Survey", "Sample ID"):  # reference data: Admin only
            self.assertNotIn(unwanted, text)
        ar = flat(self.page("admin", "/surveys/economic", lang="ar"))
        self.assertIn("المسح الاقتصادي الربعي", ar)
        self.assertIn("أرقام الإطار", ar)

    def test_counts_are_home_counts(self):
        for username in ("admin", "sup", "fatima", "ctrl"):
            c = support.client(username)
            counts = COUNT.findall(flat(c.get("/surveys/economic").text))
            self.assertEqual(counts, HOME_COUNT.findall(flat(c.get("/dashboard").text)), username)
            self.assertEqual(len(counts), 2, username)  # QES and FDI
            self.assertTrue(all(int(n) > 0 for n in counts), username)

    def test_social_page_for_an_admin(self):
        page = self.page("admin", "/surveys/social")
        text = flat(page)
        self.assertIn("LFS: setup in progress", text)
        self.assertIn("Labour Force Survey", text)
        self.assertNotIn("Frame ID", text)  # never for a social survey
        # Its pages are built on placeholders and open to admins: Validation and Comparison.
        self.assertIn('<a class="btn small" href="/survey/lfs">Validation</a>', page)
        self.assertIn('<a class="btn small ghost" href="/compare/lfs">Comparison</a>', page)
        self.assertIn("Its pages open for admins only", text)
        ar = flat(self.page("admin", "/surveys/social", lang="ar"))
        self.assertIn("LFS: جارٍ الإعداد", ar)
        self.assertIn("مسح القوى العاملة", ar)
        self.assertIn("التحقق", ar)
        self.assertNotIn("الإطار", ar)

    def test_social_page_for_everyone_else(self):
        for username in ("sup", "fatima", "ctrl", "nobody"):
            text = flat(self.page(username, "/surveys/social"))
            self.assertNotIn("LFS", text, username)
            self.assertNotIn("Labour Force Survey", text, username)
            self.assertIn("You have no surveys in this department.", text, username)

    def test_no_surveys_for_a_user_without_ids(self):
        text = flat(self.page("nobody", "/surveys/economic"))
        self.assertIn("You have no surveys in this department.", text)
        self.assertNotIn("Quarter Economic Survey", text)

    def test_survey_with_no_ids_is_left_out(self):
        db.replace_records("FDI", [], "FDI_empty.xlsx")
        support.clear_caches()
        try:
            fatima = flat(self.page("fatima", "/surveys/economic"))
            self.assertIn("Quarter Economic Survey", fatima)
            self.assertNotIn("Foreign Direct Investment Survey", fatima)
            admin = flat(self.page("admin", "/surveys/economic"))  # an admin sees every survey, with none too
            self.assertIn("Foreign Direct Investment Survey", admin)
            self.assertRegex(admin, r"Foreign Direct Investment Survey .*Frame IDs[^:]*: 0(?!\d)")
        finally:
            support.reset_data()

    def test_survey_whose_pages_are_hidden_is_left_out(self):
        with hide_pages_of("QES"):
            text = flat(self.page("fatima", "/surveys/economic"))
        self.assertNotIn("Quarter Economic Survey", text)
        self.assertIn("Foreign Direct Investment Survey", text)

    def test_masked_list_masks_the_count(self):
        def mask_home(request, user, p):
            return visibility.View(p, {("page", "home"): visibility.MASK})
        with mock.patch.object(app_module, "project_view", mask_home):
            text = flat(self.page("fatima", "/surveys/economic"))
        self.assertIn("●●●●", text)
        self.assertEqual(COUNT.findall(text), [])

    def test_unknown_department_and_signed_out(self):
        self.assertEqual(support.client("admin").get("/surveys/cultural").location, "/dashboard")
        self.assertEqual(support.client().get("/surveys/economic").location, "/login")

    def test_page_view_is_logged(self):
        support.clear_logs()
        support.client("fatima").get("/surveys/social")
        entries, _ = db.search_logs(user="fatima")
        self.assertIn(("DEPARTMENT_VIEW", "social"), [(e["action"], e["details"]) for e in entries])


class Guides(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def test_survey_guides_grouped_by_department(self):
        text = flat(support.client("fatima").get("/guide").text)
        start = text.index("4. Survey guides", text.index("4. Survey guides") + 1)  # the section, not the contents chip
        economic = text.index("Economic Surveys", start)
        social = text.index("Social Surveys", start)
        self.assertLess(economic, text.index("QES", economic))
        self.assertLess(text.index("FDI", economic), social)
        self.assertEqual(text.index("LFS guide coming soon", start), text.index("LFS guide coming soon"))
        self.assertLess(social, text.index("LFS guide coming soon"))
        ar = flat(support.client("fatima", lang="ar").get("/guide").text)
        self.assertIn("دليل LFS قريباً", ar)
        self.assertIn("الاستبيانات الاجتماعية", ar)

    def test_survey_pages_still_link_their_own_guide(self):
        page = support.client("admin").get("/survey/qes").text
        self.assertIn('<a href="/guide?tab=qes">Guide</a>', page)
