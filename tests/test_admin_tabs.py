"""The Admin page's tabs (app/admin_tabs.py): Info, Data (the database
connection, then each department's surveys), Users and Logs. Which tab an
address opens, older links included; every card and form still on the page,
on its tab; and an action coming back to the tab it was started from.
Made-up accounts and dummy records only (tests/support.py)."""
import re
import unittest
from dataclasses import dataclass, field
from html.parser import HTMLParser

from tests import support
from app import admin_tabs, db_import
from app.domain import surveys

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SURVEY_FORMS = ("/admin/upload/{0}/preview", "/admin/database/{0}")
# Every card by the id older links know it by -> the tab it is on now, and the survey inside Data.
CARDS = {"disclaimers": "info", "feedback": "info", "database": "data", "framemap": "data/qes",
         "uploads-economic": "data/qes", "database-economic": "data/qes", "uploads-social": "data/lfs",
         "database-social": "data/lfs", "users": "users", "visibility": "users", "controllers": "users",
         "assignments": "users", "logs": "logs"}
TAB_FORMS = {  # the forms outside the survey tabs, with nothing uploaded and no rule yet
    "info": ["/admin/disclaimers", "/admin/feedback/page"],
    "data": ["/admin/database", "/admin/database/importing"],
    "users": ["/admin/users", "/admin/visibility", "/admin", "/admin/visibility/preview", "/admin/controllers/ctrl",
              "/admin/upload/assign_qes/preview", "/admin/upload/assign_fdi/preview", "/admin/upload/accounts/preview"],
    "logs": ["/admin#logs"],
}


@dataclass
class Form:
    action: str
    place: str


@dataclass
class Panel:
    """A part of the page that belongs to a tab: the row of a department's surveys, or cards."""
    tab: str
    surveys: list[str] | None
    hidden: bool
    css: str
    start: int
    html: str = ""
    forms: list[Form] = field(default_factory=list)
    part: str | None = None  # inside a survey: its files and imports (""), or its rules


class _Page(HTMLParser):
    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.lines = [0]
        for line in html.splitlines(keepends=True):
            self.lines.append(self.lines[-1] + len(line))
        self.html, self.open, self.panels = html, [], []
        self.ids: dict[str, tuple[str, bool]] = {}   # id, or an older link's name -> (place, shown)
        self.links: list[tuple[str, str, bool]] = []  # the tabs: (address, words, marked as the open one)
        self.in_link = False
        self.stray: list[str] = []  # closing tags with nothing to close
        self.feed(html)

    def at(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def place(self) -> str:
        """tab, or tab/survey, of the innermost panel being read."""
        inside = [p for _, p in self.open if p]
        return "/".join(filter(None, (inside[-1].tab, (inside[-1].surveys or [""])[0]))) if inside else ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        panel = None
        if tag == "a" and "data-tab" in attrs:
            self.links.append((attrs["href"], "", "aria-current" in attrs))
            self.in_link = True
        elif "data-tab" in attrs:
            listed = attrs.get("data-surveys")
            panel = Panel(attrs["data-tab"], None if listed is None else listed.split(" "), "hidden" in attrs,
                          attrs.get("class") or "", self.at(), part=attrs.get("data-part"))
            self.panels.append(panel)
        if tag not in VOID:
            self.open.append((tag, panel))
        shown = not any(p.hidden for _, p in self.open if p)
        for name in filter(None, [attrs.get("id"), *(attrs.get("data-anchor") or "").split()]):
            self.ids.setdefault(name, (self.place(), shown))
        if tag == "form":
            for _, p in self.open:
                if p:
                    p.forms.append(Form(attrs.get("action", ""), self.place()))

    def handle_data(self, data):
        if self.in_link:
            href, words, marked = self.links[-1]
            self.links[-1] = (href, " ".join((words + " " + data).split()), marked)

    def handle_endtag(self, tag):
        self.in_link = self.in_link and tag != "a"
        if tag in VOID:
            return
        if tag not in [was for was, _ in self.open]:
            self.stray.append(tag)
            return
        while True:
            was, panel = self.open.pop()
            if panel:
                panel.html = self.html[panel.start:self.at()]
            if was == tag:
                return


def panels(html: str) -> list[Panel]:
    return _Page(html).panels


def shown(html: str) -> list[str]:
    """The tabs whose cards show: tab, or tab/survey ("data/" is the database connection)."""
    page = _Page(html)
    outer = [p for p in page.panels if p.surveys is None and not p.hidden]
    inner = [p for p in page.panels if p.surveys is not None and not p.hidden and "admin-surveys" not in p.css
             and p.part is None]
    return [p.tab if p.tab != "data" else f"data/{inner[0].surveys[0] if len(inner) == 1 else '?'}" for p in outer]


class WhichTab(unittest.TestCase):
    def check(self, query: str, expected: tuple[str, str], referer: str = ""):
        params = dict(part.partition("=")[::2] for part in query.split("&") if part)
        self.assertEqual(admin_tabs.open_tab(params, referer), expected, (query, referer))

    def test_the_address_names_it(self):
        for query, expected in {
            "": ("info", ""), "tab=info": ("info", ""), "tab=data": ("data", ""), "tab=users": ("users", ""),
            "tab=logs": ("logs", ""), "tab=data&survey=fdi": ("data", "fdi"), "tab=data&survey=LFS": ("data", "lfs"),
            "tab=data&survey=fisq": ("data", "fdi"), "survey=qes": ("data", "qes"), "tab=data&survey=xyz": ("data", ""),
            "tab=users&survey=qes": ("users", ""), "tab=nowhere": ("info", ""), "tab=nowhere&survey=qes": ("info", ""),
            "tab=logs&section=users": ("logs", ""),
        }.items():
            self.check(query, expected)

    def test_older_links(self):
        for query, expected in {
            "section=disclaimers": ("info", ""), "section=feedback": ("info", ""), "section=database": ("data", ""),
            "section=framemap": ("data", "qes"), "section=users": ("users", ""), "section=visibility": ("users", ""),
            "section=controllers": ("users", ""), "section=assignments": ("users", ""), "section=logs": ("logs", ""),
            "section=other": ("info", ""), "section=visibility&vis_edit=3": ("users", ""), "vis_role=USER": ("users", ""),
            "log_tab=system": ("logs", ""), "log_department=&log_survey=&log_role=": ("logs", ""),
        }.items():
            self.check(query, expected)

    def test_back_to_the_tab_an_action_was_started_from(self):
        host = "http://10.0.0.1:8000"
        for query, referer, expected in (
            ("message=done", "/admin?tab=data&survey=fdi", ("data", "fdi")),
            ("error=bad", "/admin/upload/qes/preview", ("data", "qes")),
            ("message=done", "/admin/upload/aes/confirm", ("data", "aes")),
            ("message=done", "/admin/upload/accounts/preview", ("users", "")),
            ("message=done", "/admin/upload/assign_fdi/preview", ("users", "")),
            ("message=done", "/admin?tab=info", ("info", "")),
            ("message=done", "/admin?section=users&message=before", ("users", "")),
            ("section=framemap&message=done", "/admin/upload/map_fdi/preview", ("data", "fdi")),
            ("section=framemap&message=done", "/admin?tab=data&survey=aes", ("data", "qes")),  # AES has no map
            ("section=database&message=done", "/admin?tab=data&survey=fis", ("data", "fis")),
            ("section=database&message=done", "/admin?tab=data", ("data", "")),
            ("section=database&error=setup", "/admin?tab=data&survey=lfs", ("data", "lfs")),
            ("section=database&message=done", "/admin?tab=logs", ("data", "")),  # its own card decides
            ("section=users&message=done", "/admin?tab=data&survey=qes", ("users", "")),
            ("message=done", "/survey/qes", ("info", "")), ("message=done", "", ("info", "")),
            ("", "/admin?tab=logs", ("info", "")),  # the Admin link in the header: a new visit
        ):
            self.check(query, expected, host + referer if referer else "")
        for bad in ("http://[bad/admin?tab=logs", "no address", "http://"):
            self.check("message=done", ("info", ""), bad)

    def test_addresses_read_back(self):
        for tab in admin_tabs.TABS:
            self.check(admin_tabs.url(tab).partition("?")[2], (tab, ""))
        for survey in surveys.codes(include_disabled=True):
            code = survey.lower()
            self.check(admin_tabs.url("data", code).partition("?")[2], ("data", code))
            query = admin_tabs.url("data", code, admin_tabs.RULES).partition("?")[2]
            self.check(query, ("data", code))
            params = dict(part.partition("=")[::2] for part in query.split("&"))
            self.assertEqual(admin_tabs.open_part(params, ("data", code)), admin_tabs.RULES)


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()
        cls.admin = support.client("admin")
        cls.page = _Page(cls.admin.get("/admin").text)
        cls.codes = [s.lower() for s in surveys.codes(include_disabled=True)]

    def test_the_tabs(self):
        expected = [("/admin?tab=info", "Info"), ("/admin?tab=data", "Data"), ("/admin?tab=users", "Users"),
                    ("/admin?tab=logs", "Logs"), ("/admin?tab=data", "Database connection"),
                    ("/admin?tab=data&survey=qes", "Economic Surveys"), ("/admin?tab=data&survey=lfs", "Social Surveys"),
                    ("/admin?tab=data&survey=qes", "QES"), ("/admin?tab=data&survey=fdi", "FDI"),
                    ("/admin?tab=data&survey=aes", "AES ISIC reference"), ("/admin?tab=data&survey=fis", "FIS ISIC reference"),
                    ("/admin?tab=data&survey=lfs", "LFS"),
                    # inside each survey: its files and imports, and its rules
                    ("/admin?tab=data&survey=qes", "Files and imports"),
                    ("/admin?tab=data&survey=qes&part=rules", "Rules"),
                    ("/admin?tab=data&survey=fdi", "Files and imports"),
                    ("/admin?tab=data&survey=fdi&part=rules", "Rules"),
                    ("/admin?tab=data&survey=aes", "Files and imports"),
                    ("/admin?tab=data&survey=aes&part=rules", "Rules"),
                    ("/admin?tab=data&survey=fis", "Files and imports"),
                    ("/admin?tab=data&survey=fis&part=rules", "Rules"),
                    ("/admin?tab=data&survey=lfs", "Files and imports"),
                    ("/admin?tab=data&survey=lfs&part=rules", "Rules")]
        self.assertEqual([(href, words) for href, words, _ in self.page.links], expected)

    def test_only_the_open_tab_shows(self):
        for address, expected in [("/admin", "info"), ("/admin?tab=info", "info"), ("/admin?tab=users", "users"),
                                  ("/admin?tab=logs", "logs"), ("/admin?tab=data", "data/"), ("/admin?log_tab=system", "logs"),
                                  ("/admin?section=visibility&vis_role=USER", "users"),
                                  *((f"/admin?tab=data&survey={c}", f"data/{c}") for c in self.codes)]:
            with self.subTest(address=address):
                html = self.admin.get(address).text
                self.assertEqual(shown(html), [expected])
                page = _Page(html)
                rows = [p for p in page.panels if "admin-surveys" in p.css and not p.hidden and expected.startswith("data")]
                survey = expected.partition("/")[2]
                self.assertEqual([survey in p.surveys for p in rows], [True] if survey else [])
                marked = [words for _, words, on in page.links if on]
                # Data, then the department, the survey and its files and imports
                self.assertEqual(len(marked), 1 if not expected.startswith("data") else 2 if not survey else 4, marked)

    def test_every_card_is_on_its_tab(self):
        for card, place in CARDS.items():
            self.assertEqual(self.page.ids[card][0], place, card)  # what /admin#card opens
        for code in self.codes:
            for card in ("database", *(["framemap"] if surveys.uses_frame_map(code) else [])):
                if surveys.get(code).enabled:
                    self.assertEqual(self.page.ids[f"{card}-{code}"][0], f"data/{code}")
        ids = re.findall(r'\sid="([^"]+)"', re.sub(r"(?s)<script.*?</script>", "", self.page.html))
        self.assertEqual(sorted(ids), sorted(set(ids)))  # no id twice
        self.assertEqual((self.page.stray, self.page.open), ([], []))  # every panel closes where it should

    def test_every_form_is_on_its_tab(self):
        found: dict[str, set[str]] = {}
        for p in self.page.panels:
            if p.surveys is None:
                for form in p.forms:
                    found.setdefault(form.place, set()).add(form.action)
        expected = {tab: set(actions) for tab, actions in TAB_FORMS.items()}
        for code in db_import.DATASETS:
            forms = {f.format(code.lower()) for f in SURVEY_FORMS}
            expected[f"data/{code.lower()}"] = forms | ({f"/admin/upload/map_{code.lower()}/preview"}
                                                        if surveys.uses_frame_map(code) else set())
        self.assertEqual(found, expected)

    def test_the_tabs_keep_the_filters_shown(self):
        html = self.admin.get("/admin", params={"tab": "logs", "log_tab": "system", "log_survey": "FDI", "log_from": ""}).text
        self.assertIn(("/admin?tab=logs&log_tab=system&log_survey=FDI", "Logs", True), _Page(html).links)
        html = self.admin.get("/admin", params={"section": "visibility", "vis_user": 'a&b"'}).text
        self.assertIn(("/admin?tab=users&vis_user=a%26b%22", "Users", True), _Page(html).links)

    def test_arabic(self):
        html = support.client("admin", lang="ar").get("/admin").text
        self.assertIn('dir="rtl"', html)
        self.assertEqual([words for _, words, _ in _Page(html).links],
                         ["معلومات", "البيانات", "المستخدمون", "السجلات", "الاتصال بقاعدة البيانات",
                          "الاستبيانات الاقتصادية", "الاستبيانات الاجتماعية", "QES", "FDI", "AES مرجع ISIC",
                          "FIS مرجع ISIC", "LFS", "الملفات والاستيراد", "القواعد", "الملفات والاستيراد", "القواعد", "الملفات والاستيراد", "القواعد", "الملفات والاستيراد", "القواعد", "الملفات والاستيراد", "القواعد"])

    def test_non_admins_are_still_refused(self):
        for who in ("sup", "ctrl", "fatima", None):
            for address in ("/admin?tab=users", "/admin?tab=data&survey=qes"):
                r = support.client(who).get(address)
                self.assertIn(r.status_code, (303, 307))
                self.assertIn(r.location, ("/dashboard", "/login"))


class BackToTheTab(unittest.TestCase):
    """Each action, from its own tab: the page it comes back to opens that tab and shows the message there."""

    def setUp(self):
        support.reset_data()
        self.admin = support.client("admin")

    def after(self, place: str, path: str, form: dict, files: dict | None = None) -> str:
        tab, _, survey = place.partition("/")
        referer = "http://testserver" + admin_tabs.url(tab, survey)
        r = self.admin.post(path, form, files=files, headers={"referer": referer})
        if r.status_code == 200:  # the sheet choice: its own form, then back to Admin
            self.assertIn(f'href="{admin_tabs.url(tab, survey).replace("&", "&amp;")}"', r.text)  # Cancel
            token = re.search(r'name="token" value="(\w+)"', r.text)[1]
            r = self.admin.post(path.replace("/preview", "/confirm"), {"token": token, "sheet": "__ALL__"},
                                headers={"referer": f"http://testserver{path}"})
            referer = f"http://testserver{path}"
        self.assertEqual(r.status_code, 303, path)
        html = self.admin.get(r.location.partition("#")[0], headers={"referer": referer}).text
        self.assertEqual(shown(html), [place], path)
        self.assertEqual(html.count("data-notice>"), 1, path)
        before = html[:html.index("data-notice>")]
        inside = [p for p in _Page(html).panels if "data-notice>" in p.html]
        self.assertFalse(any(p.hidden for p in inside), path)  # it can be read
        return "card" if inside else "top" if 'class="admin-tabs"' in before else "?"

    def test_actions(self):
        broken = {"file": ("x.xlsx", b"not a workbook", "application/octet-stream")}
        for place, path, form, files, where in (
            ("info", "/admin/disclaimers", {"message": "Hello", "roles": ["USER"], "placement": "all", "active": "1"}, None, "card"),
            ("info", "/admin/feedback/page", {"on": "0"}, None, "top"),
            ("data/", "/admin/database", {"db_url": "jdbc:mysql://x/y"}, None, "card"),
            ("data/", "/admin/database/importing", {"on": "0"}, None, "card"),
            ("data/qes", "/admin/database/qes", {"query": "", "action": "save"}, None, "card"),
            ("data/fdi", "/admin/database/fdi", {"query": "DELETE FROM X", "action": "import"}, None, "card"),
            ("data/aes", "/admin/database/aes/importing", {"on": "0"}, None, "card"),
            ("data/fis", "/admin/database/fis/importing", {"on": "0"}, None, "card"),
            ("data/fdi", "/admin/frame-map/fdi/clear", {}, None, "card"),
            ("data/fdi", "/admin/upload/fdi/preview", {}, broken, "top"),
            ("data/qes", "/admin/upload/qes/quarter/Q3_2026/remove", {}, None, "top"),
            ("data/lfs", "/admin/upload/lfs/preview", {}, broken, "top"),
            ("data/lfs", "/admin/database/lfs", {"query": "SELECT 1", "action": "import"}, None, "card"),
            ("users", "/admin/users", {"username": ""}, None, "card"),
            ("users", "/admin/visibility/99/delete", {}, None, "card"),
            ("users", "/admin/controllers/nobody", {"members": []}, None, "card"),
            ("users", "/admin/assignments/fdi/clear", {}, None, "card"),
            ("users", "/admin/upload/accounts/preview", {}, broken, "top"),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.after(place, path, form, files), where)

    def test_uploads_through_the_sheet_choice(self):
        for place, kind, headers, row in (
            ("data/fis", "fis", ["FRAME_ID", "2025_ISIC4"], ["F101", "4711"]),
            ("data/fdi", "map_fdi", ["NEW_FRAME_ID", "OLD FRAME_ID"], ["F900", "F101"]),
            ("users", "assign_fdi", ["Concat_Frame ID", "Auditor Name", "Auditor_User_Name"], ["F101", "Fatima Auditor", "fatima"]),
        ):
            with self.subTest(kind=kind):
                files = {"file": (f"{kind}.xlsx", support.workbook_bytes("Sheet1", headers, [row]), "application/octet-stream")}
                self.after(place, f"/admin/upload/{kind}/preview", {}, files)

    def test_import_history_goes_back_to_the_survey(self):
        for address, back in (("/admin/import-history", "/admin?tab=data"),
                              ("/admin/import-history?survey=FDI", "/admin?tab=data&amp;survey=fdi")):
            self.assertIn(f'href="{back}">Back to Admin', self.admin.get(address).text)


if __name__ == "__main__":
    unittest.main()
