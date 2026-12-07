"""LFS, step 7: the Validation (/survey/lfs) and Comparison (/compare/lfs)
pages — with no LFS data (as on the live server) and with the dummy
households (app/dummy_data.py) in a temporary lfs.db: the household view,
the filters, the export matching the page, privacy, access per role, both
languages and the activity log. Made-up accounts and households only."""
import html as html_lib
import importlib.util
import io
import re
import unittest
import zipfile

from openpyxl import load_workbook

from tests import support
from tests.test_surveys import lfs_switched_on
from app import lfs_service
from app import database as db
from app.domain.lfs import household, rules
from app.dummy_data import LFS_HOUSEHOLDS, LFS_PRIVATE_MARKER, LFS_PRIVATE_MARKER_AR, lfs_dummy_records

HITS_TABLE = re.compile(r'<table class="lfs-hits">.*?<tbody>(.*?)</tbody>', re.S)
ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.S)
ROW_WITH_CLASS = re.compile(r"<tr\b([^>]*)>(.*?)</tr>", re.S)
CELL = re.compile(r"<td\b[^>]*>(.*?)</td>", re.S)
RULE_ID = re.compile(r"LFS-[A-Z]\d\d")
OPTIONS = re.compile(r'<datalist id="sample_id_options">(.*?)</datalist>', re.S)
SECTION = re.compile(r"<h4>([^<]*)</h4>(.*?)(?=<h4>|$)", re.S)

ALL_SAMPLES = sorted(LFS_HOUSEHOLDS)
FATIMA = ["S1001", "S1002", "S1004", "S1005"]  # S1003 went to Mohammed in Q4, the current quarter
MOHAMMED = ["S1003", "S1006", "S1007", "S1008", "S1009"]


def text_of(fragment: str) -> str:
    return " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def flat(html: str) -> str:
    return " ".join(support.visible_text(html))


def hit_rows(html: str) -> list[tuple[str, str, str, str]]:
    """The hit list on a Validation page: (Sample ID, person line, quarter, rule)."""
    table = HITS_TABLE.search(html)
    if not table:
        return []
    out = []
    for row in ROW.findall(table.group(1)):
        cells = [text_of(c) for c in CELL.findall(row)]
        out.append((cells[0], cells[1], cells[3], RULE_ID.search(cells[4]).group(0)))
    return out


def export_rows(content: bytes) -> list[tuple[str, str, str, str]]:
    ws = load_workbook(io.BytesIO(content)).worksheets[0]
    return [(r[0], r[1] or "", r[3], r[4]) for r in ws.iter_rows(min_row=2, values_only=True)]


def options(html: str) -> list[str]:
    found = OPTIONS.search(html)
    return re.findall(r'<option value="([^"]*)">', found.group(1)) if found else []


def household_part(html: str) -> str:
    """The household view of a Validation page (up to the next card)."""
    return html.split('<div class="card lfs-household">', 1)[1].split('<div class="card">', 1)[0]


def sections(html: str) -> dict[str, list[str]]:
    """The household view's sections: heading -> the person lines in it."""
    out = {}
    for heading, body in SECTION.findall(household_part(html)):
        out[html_lib.unescape(heading).strip()] = [text_of(cells[0]) for cells in
                                                    (CELL.findall(r) for r in ROW.findall(body)) if cells]
    return out


def expected_hits(samples=ALL_SAMPLES, **f) -> list[rules.Hit]:
    """The domain's hits in these households, filtered as the page filters."""
    grouped = household.households(household.people(lfs_dummy_records()))
    return [h for h in rules.check_all(grouped) if h.sample_id in samples
            and (not f.get("quarter") or h.period == f["quarter"]) and (not f.get("rule") or h.rule_id == f["rule"])
            and (not f.get("severity") or h.rule.severity == f["severity"])]


class NoData(unittest.TestCase):
    """The live server until LFS is switched on: no lfs.db, so no data."""

    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def test_admin_sees_no_lfs_data_yet(self):
        admin = support.client("admin")
        for path in ("/survey/lfs", "/compare/lfs", "/survey/lfs?sample_id=S1001", "/compare/lfs?sample_id=S1001"):
            with self.subTest(path=path):
                r = admin.get(path)
                self.assertEqual(r.status_code, 200)
                self.assertIn("No LFS data yet.", flat(r.text))
                self.assertIn("DRAFT – to be confirmed by Data Review", flat(r.text))
        ar = flat(support.client("admin", lang="ar").get("/survey/lfs").text)
        self.assertIn("لا توجد بيانات لمسح القوى العاملة بعد.", ar)
        self.assertFalse(db._db_path("LFS").exists())  # reading never creates lfs.db
        self.assertEqual(lfs_service.data().people, [])

    def test_only_admins_while_switched_off(self):
        for username in ("sup", "fatima", "ctrl", "nobody"):
            for path in ("/survey/lfs", "/compare/lfs", "/survey/lfs/export.xlsx"):
                with self.subTest(user=username, path=path):
                    r = support.client(username).get(path)
                    self.assertIn(r.status_code, (303, 307))
                    self.assertEqual(r.location, "/dashboard")
        signed_out = support.client().get("/survey/lfs")
        self.assertEqual(signed_out.location, "/login")


class Validation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()
        support.load_lfs()
        cls.admin = support.client("admin")

    def get(self, path: str, params=None, c=None) -> str:
        r = (c or self.admin).get(path, params=params)
        self.assertEqual(r.status_code, 200, path)
        return r.text

    def test_summary_by_rule(self):
        page = self.get("/survey/lfs")
        summary = page.split('<table class="lfs-summary">', 1)[1].split("</table>", 1)[0]
        counts = {text_of(cells[0]): int(text_of(cells[5])) for cells in (CELL.findall(r) for r in ROW.findall(summary)) if cells}
        self.assertEqual(list(counts), [r.id for r in rules.RULES])  # every rule, those with no hit too
        want = {r.id: sum(1 for h in expected_hits() if h.rule_id == r.id) for r in rules.RULES}
        self.assertEqual(counts, want)
        self.assertGreater(min(want.values()), 0)  # the dummy households hit every draft rule

    def test_hit_list(self):
        rows = hit_rows(self.get("/survey/lfs"))
        self.assertEqual(len(rows), len(expected_hits()))
        self.assertIn(("S1005", "1", "Quarter 4 - 2026", "LFS-A02"), rows)
        self.assertIn(("S1003", "Whole household", "Quarter 1 - 2026", "LFS-H01"), rows)
        text = flat(self.get("/survey/lfs", {"rule": "LFS-R01", "quarter": "Q1_2026"}))
        self.assertIn("Head's age: 40", text)  # the values involved
        self.assertIn("Years between them: -5", text)
        q03 = flat(self.get("/survey/lfs", {"rule": "LFS-Q03"}))
        self.assertIn("Sex in the earlier quarter: Male (1)", q03)  # a code with its label
        self.assertIn("Earlier quarter: Quarter 1 - 2026", q03)
        self.assertIn("Relationship to head: (empty)", flat(self.get("/survey/lfs", {"rule": "LFS-R03"})))

    def test_filters(self):
        for f in ({"quarter": "Q4_2026"}, {"rule": "LFS-A01"}, {"severity": "warning"},
                  {"quarter": "Q2_2026", "severity": "error"}, {"rule": "LFS-Q04", "quarter": "Q3_2026"}):
            with self.subTest(**f):
                want = [(h.sample_id, h.line or "Whole household", h.rule_id) for h in expected_hits(**f)]
                self.assertEqual([(s, line, rule) for s, line, _, rule in hit_rows(self.get("/survey/lfs", f))], want)
        mohammed = {s for s, *_ in hit_rows(self.get("/survey/lfs", {"staff": "mohammed"}))}
        self.assertEqual(mohammed, {"S1003", "S1006", "S1009"})  # S1003 only in Q4; S1007/S1008 have no hits
        s1003 = {q for s, _, q, _ in hit_rows(self.get("/survey/lfs", {"staff": "mohammed"})) if s == "S1003"}
        self.assertEqual(s1003, {"Quarter 4 - 2026"})
        # A value the page does not offer is ignored.
        self.assertEqual(len(hit_rows(self.get("/survey/lfs", {"rule": "NOPE", "quarter": "Q9_2026", "staff": "x"}))),
                         len(expected_hits()))

    def test_household_view(self):
        page = self.get("/survey/lfs", {"sample_id": "s1002"})  # any case
        self.assertEqual(sections(page), {"Primary person: household head": ["1"], "Family members": ["2", "3", "4"],
                                          "Domestic workers": ["5", "6"]})
        self.assertIn('<div class="lfs-primary">', page)  # the head, highlighted
        family = page.split("<h4>Family members</h4>", 1)[1].split("<h4>", 1)[0]
        self.assertEqual([text_of(CELL.findall(r)[1]) for r in ROW.findall(family) if CELL.findall(r)],
                         ["Spouse", "Son / Daughter", "Parent"])
        self.assertIn("Household in Quarter 4 - 2026", flat(page))
        self.assertEqual(hit_rows(page), [])  # a family with no hit
        q1 = flat(self.get("/survey/lfs", {"sample_id": "S1002", "quarter": "Q1_2026"}))
        self.assertIn("Household in Quarter 1 - 2026", q1)

    def test_household_view_marks_people_with_hits(self):
        page = self.get("/survey/lfs", {"sample_id": "S1005"})
        marked = {text_of(CELL.findall(row)[0]): RULE_ID.findall(row) for attrs, row in ROW_WITH_CLASS.findall(household_part(page))
                  if "lfs-hit" in attrs}
        self.assertEqual(marked, {"1": ["LFS-A02"], "2": ["LFS-A03"], "3": ["LFS-A04"], "4": ["LFS-R03"], "5": ["LFS-R03"]})
        self.assertEqual(sections(page)["Other members"], ["4", "5"])
        self.assertEqual({s for s, *_ in hit_rows(page)}, {"S1005"})  # only this household's hits
        no_head = self.get("/survey/lfs", {"sample_id": "S1003"})
        self.assertIn("No household head in this quarter.", flat(no_head))
        self.assertIn("LFS-H01", household_part(no_head).split("<h4>", 1)[0])  # the whole household's hit
        two_heads = self.get("/survey/lfs", {"sample_id": "S1004"})
        self.assertEqual(sections(two_heads)["Primary person: household head"], ["1", "2"])

    def test_unknown_sample_id(self):
        support.clear_logs()
        text = flat(self.get("/survey/lfs", {"sample_id": "S9999"}))
        self.assertIn("Sample ID not found, or you do not have access to it.", text)
        self.assertNotIn("Summary by rule", text)
        self.assertIn({"action": "RECORD_ACCESS_DENIED", "details": "LFS / S9999", "username": "admin"}, support.logs())


class Comparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()
        support.load_lfs()
        cls.admin = support.client("admin")

    def page(self, sid: str, c=None, **params) -> str:
        r = (c or self.admin).get("/compare/lfs", params={"sample_id": sid, **params})
        self.assertEqual(r.status_code, 200)
        return r.text

    def roster(self, html: str, title: str = "Members") -> dict[str, dict]:
        """A roster table: person line -> {events: its Joined / Left marks, cells: one per quarter}."""
        part = html.split(f"<h3>{title}</h3>", 1)[1].split("</table>", 1)[0]
        out = {}
        for cells in (CELL.findall(r) for r in ROW.findall(part)):
            if cells:
                line, _, events = text_of(cells[0]).partition(" ")
                out[line] = {"events": events, "cells": [text_of(c) for c in cells[1:]]}
        return out

    def test_joined_and_left(self):
        page = self.page("S1008")
        members = self.roster(page)
        self.assertEqual(list(members), ["1", "2", "3", "4"])
        self.assertEqual(members["3"]["cells"][2:], ["Not listed", "Not listed"])
        self.assertTrue(members["3"]["cells"][0].startswith("Son / Daughter"))
        self.assertEqual(members["3"]["events"], "Left: Quarter 3 - 2026")
        self.assertEqual(members["4"]["events"], "Joined: Quarter 2 - 2026")
        self.assertEqual(members["4"]["cells"][0], "Not listed")
        self.assertEqual(members["1"]["events"], "")
        workers = self.roster(page, "Domestic workers")
        self.assertEqual({line: w["events"] for line, w in workers.items()}, {"5": "Joined: Quarter 4 - 2026"})
        text = flat(page)
        for label, value in (("Members joined", "2"), ("Members left", "1"), ("Quarters present", "4 / 4")):
            self.assertRegex(text, rf"{label} {re.escape(value)}(?!\d)")

    def test_missing_quarter(self):
        page = self.page("S1007")
        for line, row in self.roster(page).items():
            self.assertEqual(row["cells"][2], "No record", line)
        heads = page.split("<h3>Household head per quarter</h3>", 1)[1].split("</table>", 1)[0]
        self.assertEqual(text_of(CELL.findall(heads)[2]), "No record")
        self.assertRegex(flat(page), r"Quarters present 3 / 4(?!\d)")
        self.assertNotIn("Left:", flat(page))  # a missing quarter is not "left"

    def test_head_changed(self):
        page = self.page("S1009")
        heads = [text_of(c) for c in CELL.findall(page.split("<h3>Household head per quarter</h3>", 1)[1].split("</table>", 1)[0])]
        self.assertTrue(heads[0].startswith("Person line 1"))
        self.assertIn("Head changed", heads[2])
        self.assertTrue(heads[2].startswith("Person line 2"))
        self.assertNotIn("Head changed", heads[1] + heads[3])
        across = page.split("<h3>Cross-quarter rule hits</h3>", 1)[1]
        self.assertEqual(RULE_ID.findall(across.split("</table>", 1)[0]),
                         ["LFS-Q01", "LFS-Q03", "LFS-Q04", "LFS-Q02"])  # by quarter, then line
        self.assertEqual(len(re.findall(r'class="lfs-changed"', page.split("<h3>Members</h3>", 1)[1].split("</table>", 1)[0])), 5)

    def test_no_household_head_and_unknown_id(self):
        self.assertIn("No household head in this quarter.", flat(self.page("S1003")))
        self.assertIn("Sample ID not found, or you do not have access to it.", flat(self.page("NOPE")))
        self.assertIn("2026", flat(self.page("S1001", year="1999")))  # a year it has no records in: its newest


class Privacy(unittest.TestCase):
    """Names, phone numbers, Emirates IDs and addresses never reach a page or an export."""

    @classmethod
    def setUpClass(cls):
        support.reset_data()
        support.load_lfs()

    def assertClean(self, content: str, where: str) -> None:
        for marker in (LFS_PRIVATE_MARKER, LFS_PRIVATE_MARKER_AR, "Person S1", "784-", "Villa "):
            self.assertNotIn(marker, content, where)

    def test_pages_and_exports(self):
        for lang in ("en", "ar"):
            c = support.client("admin", lang=lang)
            paths = ["/survey/lfs", "/compare/lfs"]
            for sid in ALL_SAMPLES:
                paths += [f"/survey/lfs?sample_id={sid}", f"/compare/lfs?sample_id={sid}"]
                for q in (1, 2, 3, 4):
                    paths.append(f"/survey/lfs?sample_id={sid}&quarter=Q{q}_2026")
            for path in paths:
                self.assertClean(c.get(path).text, f"{lang} {path}")
            for path in ("/survey/lfs/export.xlsx", "/survey/lfs/export.xlsx?sample_id=S1005"):
                content = c.get(path).body
                with zipfile.ZipFile(io.BytesIO(content)) as z:
                    self.assertClean(" ".join(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".xml")),
                                     f"{lang} {path}")

    def test_search_list_holds_sample_ids_only(self):
        page = support.client("admin").get("/survey/lfs").text
        self.assertEqual(options(page), ALL_SAMPLES)
        self.assertNotIn("<option value=\"S1001\">S", page)

    def test_read_through_the_layout(self):
        self.assertNotIn(LFS_PRIVATE_MARKER, repr(lfs_service.data().people))
        self.assertNotIn(LFS_PRIVATE_MARKER, repr(lfs_service.data().hits))


class Export(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()
        support.load_lfs()

    def test_export_matches_the_page(self):
        c = support.client("admin")
        for f in ({}, {"quarter": "Q4_2026"}, {"rule": "LFS-A01"}, {"severity": "error", "quarter": "Q2_2026"},
                  {"staff": "fatima"}, {"sample_id": "S1006"}, {"sample_id": "S1009", "rule": "LFS-Q02"},
                  {"rule": "LFS-H02", "staff": "mohammed"}):
            with self.subTest(**f):
                page = hit_rows(c.get("/survey/lfs", params=f).text)
                r = c.get("/survey/lfs/export.xlsx", params=f)
                self.assertEqual(r.header("content-type"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.assertEqual([(s, line or "Whole household", q, rule) for s, line, q, rule in export_rows(r.body)], page)

    def test_the_download_link_carries_the_filters(self):
        page = support.client("admin").get("/survey/lfs", params={"rule": "LFS-A01", "quarter": "Q1_2026", "x": "1"}).text
        self.assertIn('href="/survey/lfs/export.xlsx?quarter=Q1_2026&amp;rule=LFS-A01"', page)

    def test_arabic_export(self):
        content = support.client("admin", lang="ar").get("/survey/lfs/export.xlsx", params={"sample_id": "S1005"}).body
        wb = load_workbook(io.BytesIO(content))
        ws = wb.worksheets[0]
        self.assertTrue(ws.sheet_view.rightToLeft)
        self.assertEqual(ws.cell(1, 1).value, "رقم العينة")
        self.assertIn("عمر رب الأسرة أقل من 15", [row[6] for row in ws.iter_rows(min_row=2, values_only=True)])
        self.assertIn("مسودة – بانتظار اعتمادها من مراجعة البيانات", [row[1] for row in wb.worksheets[1].iter_rows(values_only=True)])


class AccessPerRole(unittest.TestCase):
    """Who opens which Sample ID once LFS is switched on (its quarters and key
    columns here are made up for the test: tests.test_surveys.lfs_switched_on)."""

    @classmethod
    def setUpClass(cls):
        support.reset_data()
        support.load_lfs()

    def test_sample_ids_per_role(self):
        want = {"admin": ALL_SAMPLES, "sup": ALL_SAMPLES, "fatima": FATIMA, "mohammed": MOHAMMED,
                "ctrl": FATIMA, "auditor1": [], "nobody": []}
        with lfs_switched_on():
            for username, samples in want.items():
                with self.subTest(user=username):
                    c = support.client(username)
                    page = c.get("/survey/lfs").text
                    self.assertEqual(options(page), samples)
                    self.assertEqual(options(c.get("/compare/lfs").text), samples)
                    self.assertEqual(sorted({s for s, *_ in hit_rows(page)}),
                                     sorted({h.sample_id for h in expected_hits(samples)}))
                    exported = {s for s, *_ in export_rows(c.get("/survey/lfs/export.xlsx").body)}
                    self.assertEqual(exported, {h.sample_id for h in expected_hits(samples)})
                    if not samples:
                        self.assertIn("You have no Sample IDs to open.", flat(page))

    def test_a_sample_id_that_is_not_theirs(self):
        with lfs_switched_on():
            fatima = support.client("fatima")
            for path in ("/survey/lfs?sample_id=S1006", "/compare/lfs?sample_id=S1006", "/survey/lfs?sample_id=S1003"):
                with self.subTest(path=path):
                    text = flat(fatima.get(path).text)
                    self.assertIn("Sample ID not found, or you do not have access to it.", text)
                    self.assertNotIn("Household in", text)
            self.assertEqual(export_rows(fatima.get("/survey/lfs/export.xlsx?sample_id=S1006").body), [])
            self.assertIn("Household in", flat(fatima.get("/survey/lfs?sample_id=S1001").text))
            self.assertIn("Household head per quarter", flat(fatima.get("/compare/lfs?sample_id=S1001").text))

    def test_switched_off_again(self):
        self.assertFalse(lfs_service.switched_on())
        self.assertEqual(support.client("fatima").get("/survey/lfs").location, "/dashboard")


class Arabic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()
        support.load_lfs()
        cls.c = support.client("admin", lang="ar")

    def test_validation_in_arabic(self):
        page = self.c.get("/survey/lfs", params={"sample_id": "S1002"}).text
        self.assertIn('<html lang="ar" dir="rtl">', page)
        self.assertEqual(list(sections(page)), ["الشخص الرئيسي: رب الأسرة", "أفراد العائلة", "العمالة المنزلية"])
        text = flat(page)
        for want in ("التحقق", "رقم العينة", "الزوج / الزوجة", "الأب / الأم", "العمالة المنزلية", "ملخص حسب القاعدة",
                     "مسودة – بانتظار اعتمادها من مراجعة البيانات", "الربع الرابع - 2026", "غير مواطن"):
            self.assertIn(want, text)
        rules_page = flat(self.c.get("/survey/lfs").text)
        for r in rules.RULES:
            self.assertIn(r.description_ar, rules_page)
        self.assertNotIn("Primary person", text)

    def test_comparison_in_arabic(self):
        text = flat(self.c.get("/compare/lfs", params={"sample_id": "S1008"}).text)
        for want in ("المقارنة", "رب الأسرة في كل ربع", "انضم: الربع الثاني - 2026", "غادر: الربع الثالث - 2026",
                     "غير مدرج", "العمالة المنزلية", "أفراد انضموا"):
            self.assertIn(want, text)
        self.assertIn("لا يوجد سجل", flat(self.c.get("/compare/lfs", params={"sample_id": "S1007"}).text))


class ActivityLog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()
        support.load_lfs()

    def test_every_view_and_export_is_logged(self):
        support.clear_logs()
        c = support.client("admin")
        support.clear_logs()
        c.get("/survey/lfs")
        c.get("/survey/lfs", params={"sample_id": "S1005", "rule": "LFS-A02"})
        c.get("/survey/lfs/export.xlsx", params={"quarter": "Q4_2026"})
        c.get("/compare/lfs", params={"sample_id": "S1008"})
        c.get("/compare/lfs")
        self.assertEqual([(e["action"], e["details"]) for e in support.logs()], [
            ("LFS_VALIDATION_VIEW", "LFS / all · no filters"),
            ("LFS_VALIDATION_VIEW", "LFS / S1005 · rule=LFS-A02"),
            ("LFS_VALIDATION_EXPORTED", f"LFS / all · quarter=Q4_2026 · {len(expected_hits(quarter='Q4_2026'))} hits"),
            ("LFS_COMPARISON_VIEW", "LFS / S1008 · 2026"),
            ("LFS_COMPARISON_VIEW", "LFS / none"),
        ])

    @unittest.skipUnless(importlib.util.find_spec("app.domain.log_scope"),
                         "the log's department and survey come with step 5 (domain.log_scope)")
    def test_logged_as_social_lfs(self):
        from app.domain import log_scope
        support.clear_logs()
        c = support.client("admin")
        support.clear_logs()
        for path in ("/survey/lfs", "/survey/lfs?sample_id=S1001", "/survey/lfs/export.xlsx", "/compare/lfs?sample_id=S1001",
                     "/survey/lfs?sample_id=NOPE", "/compare/lfs?sample_id=NOPE"):
            c.get(path)
        entries = support.logs()
        self.assertEqual(len(entries), 8)  # the two refused searches log their page view too
        for e in entries:
            self.assertEqual(log_scope.scope(e["action"], e["details"]), ("social", "LFS"), e)



class Golden(support.GoldenTestCase):
    """What a person reads on the LFS pages, in English and Arabic (golden files)."""
    PAGES = [
        ("lfs_validation", "en", "/survey/lfs"),
        ("lfs_validation_S1005", "en", "/survey/lfs?sample_id=S1005"),
        ("lfs_validation_S1003_Q1", "en", "/survey/lfs?sample_id=S1003&quarter=Q1_2026"),
        ("lfs_validation_filtered", "en", "/survey/lfs?quarter=Q4_2026&severity=warning&staff=mohammed"),
        ("lfs_comparison_S1007", "en", "/compare/lfs?sample_id=S1007"),
        ("lfs_comparison_S1008", "en", "/compare/lfs?sample_id=S1008"),
        ("lfs_comparison_S1009", "en", "/compare/lfs?sample_id=S1009"),
        ("ar_lfs_validation_S1002", "ar", "/survey/lfs?sample_id=S1002"),
        ("ar_lfs_comparison_S1008", "ar", "/compare/lfs?sample_id=S1008"),
    ]

    def test_pages(self):
        support.reset_data()
        support.load_lfs()
        for name, lang, path in self.PAGES:
            with self.subTest(page=name):
                self.assertGolden(f"page_{name}", support.page(support.client("admin", lang=lang), path))

    def test_no_data(self):
        support.reset_data()
        self.assertGolden("page_lfs_no_data", {f"{lang} {path}": support.page(support.client("admin", lang=lang), path)
                                               for lang in ("en", "ar") for path in ("/survey/lfs", "/compare/lfs")})

if __name__ == "__main__":
    unittest.main()
