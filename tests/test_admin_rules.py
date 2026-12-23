"""Admin -> Data -> a survey -> Rules (app/rules_catalogue.py): every rule
and check the app applies to each survey, view only. The list covers every
registered survey and every LFS rule; its thresholds are the ones the checks
use; the tab opens from its address (&part=rules), holds no form, and reads in
Arabic too. Made-up accounts and dummy records only (tests/support.py)."""
import re
import unittest

from tests import support
from tests.test_admin_tabs import _Page, shown
from app import admin_tabs, rules_catalogue
from app.calculations_fdi import _equation
from app.calculations_qes import calc_qes_period
from app.config import AVG_COMPENSATION_MIN, GROWTH_FLAG_PCT
from app.domain import surveys
from app.domain.lfs import rules as lfs_rules

ARABIC = re.compile("[%s-%s]" % (chr(0x600), chr(0x6FF)))
FIELDS = re.compile(r"<(form|input|select|textarea|button)\b")
CODES = [c.lower() for c in surveys.codes(include_disabled=True)]


def entry(code: str, check_id: str) -> rules_catalogue.Check:
    return next(c for c in rules_catalogue.CATALOGUE[code][0] if c.id == check_id)


class Catalogue(unittest.TestCase):
    def test_every_registered_survey_has_its_list(self):
        self.assertEqual(set(rules_catalogue.CATALOGUE), {c.upper() for c in CODES})
        for code in CODES:
            listed = rules_catalogue.for_survey(code)
            self.assertTrue(listed["rules"] or listed["note"], code)  # a survey with no rules says why
        self.assertEqual(rules_catalogue.for_survey("XYZ")["note"], rules_catalogue.NONE_LISTED[0])

    def test_lfs_is_its_registry(self):
        self.assertEqual([c.id for c in rules_catalogue.LFS], [r.id for r in lfs_rules.RULES])
        for c, r in zip(rules_catalogue.LFS, lfs_rules.RULES):
            self.assertEqual((c.severity, c.checks, c.draft), (r.severity, (r.description_en, r.description_ar),
                                                              r.status == lfs_rules.DRAFT))
        self.assertLessEqual(set(rules_catalogue._LFS_THRESHOLDS), set(lfs_rules.BY_ID))
        self.assertEqual(entry("LFS", "LFS-A01").threshold[0], f"Missing, or outside {lfs_rules.AGE_MIN}–{lfs_rules.AGE_MAX}")

    def test_each_entry_is_complete_in_both_languages(self):
        for code, (checks, note) in rules_catalogue.CATALOGUE.items():
            ids = [c.id for c in checks]
            self.assertEqual(len(ids), len(set(ids)), code)
            for c in checks:
                with self.subTest(check=c.id):
                    self.assertIn(c.severity, rules_catalogue.SEVERITIES)
                    for text in (c.name, c.checks, c.threshold, *c.where):
                        self.assertTrue(text[0] and text[1])
                    for text in (c.name, c.checks):
                        self.assertNotEqual(text[0], text[1])
                        self.assertRegex(text[1], ARABIC)
            if note:
                self.assertRegex(note[1], ARABIC)

    def test_rows_in_each_language(self):
        en, ar = rules_catalogue.for_survey("qes"), rules_catalogue.for_survey("qes", "ar")
        self.assertEqual([r["id"] for r in en["rules"]], [c.id for c in rules_catalogue.QES])
        self.assertEqual(en["rules"][0]["where"], "Calculations page · Comparison page")
        self.assertEqual((en["rules"][0]["severity_label"], ar["rules"][0]["severity_label"]), ("Flag", "تنبيه"))
        self.assertEqual({r["on_label"] for r in ar["rules"]}, {"مفعّلة"})
        self.assertEqual({r["draft"] for r in rules_catalogue.for_survey("lfs", "ar")["rules"]}, {"مسودة"})


class Thresholds(unittest.TestCase):
    """The numbers on the Rules tab are those the checks use."""

    @staticmethod
    def qes(revenue="0", salary="0", employees="0") -> dict:  # one quarter of an "Other" activity: Total production = revenue
        row = {"Q1_2026_Total_Revenue": revenue, "Q1_2026_Employee_Salary": salary, "Q1_2026_TOTAL_EMPLOYEES": employees}
        return calc_qes_period(row, "Q1_2026")

    def test_qes_total_production(self):
        self.assertEqual(entry("QES", "QES-02").threshold[0], "Between −0.01 and +0.01")
        self.assertEqual(entry("QES", "QES-03").threshold[0], "−0.01 or less")
        for revenue, zero, negative in (("0.009", True, False), ("-0.009", True, False), ("0.01", False, False),
                                        ("-0.01", False, True), ("-5", False, True)):
            c = self.qes(revenue)
            self.assertEqual((c["total_production_zero"], c["total_production_negative"]), (zero, negative), revenue)

    def test_qes_average_compensation(self):
        self.assertIn(f"{AVG_COMPENSATION_MIN:,} a month", entry("QES", "QES-04").threshold[0])
        self.assertFalse(self.qes("1", str(AVG_COMPENSATION_MIN * 3 * 2), "2")["avg_compensation_low"])
        self.assertTrue(self.qes("1", str(AVG_COMPENSATION_MIN * 3 * 2 - 0.06), "2")["avg_compensation_low"])
        self.assertTrue(self.qes("1")["avg_compensation_low"])  # nothing reported: flagged too, as the tab says

    def test_fdi_growth_rate(self):
        self.assertEqual(entry("FDI", "FDI-03").threshold[0], f"−{GROWTH_FLAG_PCT}% or less, or +{GROWTH_FLAG_PCT}% or more")
        flag = support.app_module.growth_flag
        self.assertEqual(support.app_module.GROWTH_FLAG_PCT, GROWTH_FLAG_PCT)
        for prev, cur, flagged in ((100, 130, True), (100, 129.99, False), (100, 70, True), (100, 70.01, False),
                                   (0, 500, False)):
            self.assertEqual(flag(prev, cur) is not None, flagged, (prev, cur))

    def test_fdi_equation_tolerance(self):
        self.assertEqual(entry("FDI", "FDI-01").threshold[0], "A difference of 0.01 or more")
        balanced = _equation(100, 0, 0, 0, 99.991, 99.991, 0, 0)
        self.assertEqual(balanced["status"], "Balanced")
        self.assertEqual(_equation(100, 0, 0, 0, 99.99, 99.99, 0, 0)["status"], "Not balanced")   # 0.01 off
        self.assertEqual(_equation(100, 0, 0, 0, 100, 99.99, 0, 0)["equity_items_status"], "Flag / review")


class RulesTab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()
        cls.admin = support.client("admin")

    def open_parts(self, html: str) -> list[tuple[list[str], str]]:
        return [(p.surveys, p.part) for p in _Page(html).panels if p.part is not None and not p.hidden]

    def test_the_address_opens_it(self):
        for code in CODES:
            with self.subTest(survey=code):
                html = self.admin.get(f"/admin?tab=data&survey={code}&part=rules").text
                self.assertEqual(shown(html), [f"data/{code}"])
                self.assertEqual(self.open_parts(html), [([code], "rules")])
                marked = [words for _, words, on in _Page(html).links if on]
                self.assertEqual((len(marked), marked[0], marked[-1]), (4, "Data", "Rules"))  # Data, department, survey, Rules
                self.assertTrue(marked[2].startswith(code.upper()), marked)
                self.assertIn(f'id="rules-{code}"', html)

    def test_files_and_imports_otherwise(self):
        for query in ("tab=data&survey=qes", "tab=data&survey=qes&part=other", "survey=qes&part="):
            self.assertEqual(self.open_parts(self.admin.get(f"/admin?{query}").text), [(["qes"], "")], query)
        for params, place in (({"part": "rules"}, ("data", "")), ({"part": "rules"}, ("users", "")),
                              ({"part": " RULES "}, ("data", "fdi")), ({}, ("data", "fdi"))):
            self.assertEqual(admin_tabs.open_part(params, place), "rules" if place == ("data", "fdi") and params else "")

    def test_every_check_is_listed_and_nothing_can_be_changed(self):
        page = _Page(self.admin.get("/admin?tab=data&survey=qes&part=rules").text)
        for p in (p for p in page.panels if p.part == "rules"):
            code = p.surveys[0].upper()
            text = " ".join(support.visible_text(p.html))
            with self.subTest(survey=code):
                self.assertEqual(FIELDS.findall(p.html), [])  # view only
                for c in rules_catalogue.CATALOGUE[code][0]:
                    for words in (c.id, c.name[0], c.threshold[0], rules_catalogue.SEVERITIES[c.severity][0]):
                        self.assertIn(words, text)
                note = rules_catalogue.CATALOGUE[code][1]
                if note:
                    self.assertIn(note[0], text)

    def test_arabic(self):
        html = support.client("admin", lang="ar").get("/admin?tab=data&survey=fdi&part=rules").text
        rules = next(p for p in _Page(html).panels if p.part == "rules" and p.surveys == ["fdi"])
        text = " ".join(support.visible_text(rules.html))
        for c in rules_catalogue.FDI:
            self.assertIn(c.name[1], text)
        self.assertIn("القواعد والفحوصات", text)

    def test_non_admins_are_refused(self):
        for who in ("sup", "fatima", None):
            r = support.client(who).get("/admin?tab=data&survey=qes&part=rules")
            self.assertIn(r.status_code, (303, 307))


if __name__ == "__main__":
    unittest.main()
