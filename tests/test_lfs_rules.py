"""LFS, step 7: the placeholder layout, the draft validation rules (each with
made-up rows that pass and rows that fail), the household view and the
Q1-Q4 comparison — pure domain code (app/domain/lfs), made-up rows only."""
import unittest

from app.domain.lfs import comparison, household, layout, rules
from app.domain.lfs.household import Person
from app.dummy_data import LFS_HOUSEHOLDS, LFS_PRIVATE_MARKER, lfs_dummy_records, lfs_dummy_rows


def code(kind: str) -> str:
    """The relationship code of a kind, whatever the code list says."""
    return next(c.code for c in layout.RELATIONSHIPS if c.kind == kind)


HEAD, SPOUSE, CHILD, PARENT, SIBLING = (code(k) for k in (layout.HEAD, layout.SPOUSE, layout.CHILD,
                                                           layout.PARENT, layout.SIBLING))
WORKER, OTHER = code(layout.DOMESTIC_WORKER), code(layout.NON_RELATIVE)


def person(line, relationship, age, sex="1", period="Q1_2026", sid="T1") -> Person:
    return Person(sid, str(line), period, relationship, "" if age is None else str(age), sex, "1")


def quarter(*members: Person) -> dict:
    """One household's rows in its quarter."""
    return {members[0].period: list(members)}


def hits(rule_id: str, by_period: dict) -> list[tuple[str, str]]:
    """(quarter, person line) of each hit of one rule."""
    return [(h.period, h.line) for h in rules.check_household(by_period, (rules.BY_ID[rule_id],))]


def over_quarters(*rows: tuple) -> dict:
    """A household over quarters: rows of (quarter number, line, relationship, age, sex)."""
    out: dict = {}
    for q, line, relationship, age, *sex in rows:
        p = person(line, relationship, age, sex[0] if sex else "1", period=f"Q{q}_2026")
        out.setdefault(p.period, []).append(p)
    return out


class Registry(unittest.TestCase):
    def test_the_draft_rules(self):
        self.assertEqual([r.id for r in rules.RULES], [
            "LFS-H01", "LFS-H02", "LFS-A01", "LFS-A02", "LFS-A03", "LFS-A04", "LFS-R01", "LFS-R02", "LFS-R03",
            "LFS-Q01", "LFS-Q02", "LFS-Q03", "LFS-Q04"])
        for r in rules.RULES:
            with self.subTest(rule=r.id):
                self.assertEqual(r.status, rules.DRAFT)
                self.assertTrue(r.description_en and r.description_ar)
                self.assertNotEqual(r.description_en, r.description_ar)
                self.assertIn(r.severity, rules.SEVERITIES)
                self.assertTrue(r.fields and set(r.fields) <= set(layout.NAMES))
                self.assertTrue(callable(r.condition))
                self.assertEqual(r.quarters, (2, 3, 4) if r.across_quarters else (1, 2, 3, 4))
        self.assertEqual(rules.ACROSS_IDS, ("LFS-Q01", "LFS-Q02", "LFS-Q03", "LFS-Q04"))

    def test_descriptions_carry_the_thresholds(self):
        self.assertIn(f"{rules.AGE_MIN}–{rules.AGE_MAX}", rules.BY_ID["LFS-A01"].description_en)
        self.assertIn(str(rules.HEAD_MIN_AGE), rules.BY_ID["LFS-A02"].description_ar)
        self.assertIn(str(rules.DOMESTIC_WORKER_MIN_AGE), rules.BY_ID["LFS-A04"].description_en)
        self.assertIn(str(rules.PARENT_CHILD_MIN_GAP), rules.BY_ID["LFS-R02"].description_en)
        self.assertEqual(rules.quarters_text(rules.BY_ID["LFS-Q01"]), "Q2–Q4")
        self.assertEqual(rules.quarters_text(rules.BY_ID["LFS-H01"]), "Q1–Q4")


class HouseholdStructure(unittest.TestCase):
    def test_h01_no_head(self):
        self.assertEqual(hits("LFS-H01", quarter(person(1, HEAD, 40), person(2, SPOUSE, 38))), [])
        self.assertEqual(hits("LFS-H01", quarter(person(1, SIBLING, 30), person(2, SIBLING, 28))), [("Q1_2026", "")])

    def test_h02_two_heads(self):
        self.assertEqual(hits("LFS-H02", quarter(person(1, HEAD, 40), person(2, SPOUSE, 38))), [])
        self.assertEqual(hits("LFS-H02", quarter(person(1, HEAD, 40), person(2, HEAD, 38), person(3, CHILD, 9))),
                         [("Q1_2026", "1"), ("Q1_2026", "2")])  # each head is marked


class Age(unittest.TestCase):
    def test_a01_missing_or_out_of_range(self):
        ok = quarter(person(1, HEAD, rules.AGE_MAX), person(2, CHILD, rules.AGE_MIN), person(3, SPOUSE, 45))
        self.assertEqual(hits("LFS-A01", ok), [])
        bad = quarter(person(1, HEAD, None), person(2, CHILD, rules.AGE_MIN - 1), person(3, SPOUSE, rules.AGE_MAX + 1),
                      person(4, PARENT, "old"))
        self.assertEqual(hits("LFS-A01", bad), [("Q1_2026", "1"), ("Q1_2026", "2"), ("Q1_2026", "3"), ("Q1_2026", "4")])

    def test_a02_head_too_young(self):
        self.assertEqual(hits("LFS-A02", quarter(person(1, HEAD, rules.HEAD_MIN_AGE), person(2, CHILD, 3))), [])
        self.assertEqual(hits("LFS-A02", quarter(person(1, HEAD, rules.HEAD_MIN_AGE - 1))), [("Q1_2026", "1")])

    def test_a03_spouse_too_young(self):
        self.assertEqual(hits("LFS-A03", quarter(person(1, HEAD, 30), person(2, SPOUSE, rules.SPOUSE_MIN_AGE))), [])
        self.assertEqual(hits("LFS-A03", quarter(person(1, HEAD, 30), person(2, SPOUSE, rules.SPOUSE_MIN_AGE - 1))),
                         [("Q1_2026", "2")])

    def test_a04_domestic_worker_too_young(self):
        ok = quarter(person(1, HEAD, 30), person(2, WORKER, rules.DOMESTIC_WORKER_MIN_AGE), person(3, CHILD, 4))
        self.assertEqual(hits("LFS-A04", ok), [])
        bad = quarter(person(1, HEAD, 30), person(2, WORKER, rules.DOMESTIC_WORKER_MIN_AGE - 1))
        self.assertEqual(hits("LFS-A04", bad), [("Q1_2026", "2")])


class AgeAndRelationship(unittest.TestCase):
    def test_r01_child_older_or_too_close(self):
        gap = rules.PARENT_CHILD_MIN_GAP
        ok = quarter(person(1, HEAD, 40), person(2, CHILD, 40 - gap), person(3, CHILD, 2))
        self.assertEqual(hits("LFS-R01", ok), [])
        bad = quarter(person(1, HEAD, 40), person(2, CHILD, 40 - gap + 1), person(3, CHILD, 41))
        self.assertEqual(hits("LFS-R01", bad), [("Q1_2026", "2"), ("Q1_2026", "3")])
        # Without exactly one head, or the head's age, there is nothing to compare with.
        self.assertEqual(hits("LFS-R01", quarter(person(1, HEAD, 40), person(2, HEAD, 40), person(3, CHILD, 41))), [])
        self.assertEqual(hits("LFS-R01", quarter(person(1, HEAD, None), person(3, CHILD, 41))), [])

    def test_r02_parent_too_close(self):
        gap = rules.PARENT_CHILD_MIN_GAP
        self.assertEqual(hits("LFS-R02", quarter(person(1, HEAD, 40), person(2, PARENT, 40 + gap))), [])
        bad = quarter(person(1, HEAD, 40), person(2, PARENT, 40 + gap - 1), person(3, PARENT, 39))
        self.assertEqual(hits("LFS-R02", bad), [("Q1_2026", "2"), ("Q1_2026", "3")])

    def test_r03_relationship_code(self):
        ok = quarter(*(person(i, c.code, 30) for i, c in enumerate(layout.RELATIONSHIPS, start=1)))
        self.assertEqual(hits("LFS-R03", ok), [])
        self.assertEqual(hits("LFS-R03", quarter(person(1, HEAD, 40), person(2, "", 3), person(3, "99", 5))),
                         [("Q1_2026", "2"), ("Q1_2026", "3")])


class AcrossQuarters(unittest.TestCase):
    def test_q01_age_decreased(self):
        self.assertEqual(hits("LFS-Q01", over_quarters((1, 1, HEAD, 40), (2, 1, HEAD, 40), (4, 1, HEAD, 41))), [])
        self.assertEqual(hits("LFS-Q01", over_quarters((1, 1, HEAD, 40), (3, 1, HEAD, 39))), [("Q3_2026", "1")])

    def test_q02_age_rose_more_than_a_birthday(self):
        self.assertEqual(hits("LFS-Q02", over_quarters((1, 1, HEAD, 40), (2, 1, HEAD, 40), (3, 1, HEAD, 41))), [])
        rising = over_quarters((1, 1, HEAD, 40), (2, 1, HEAD, 41), (3, 1, HEAD, 42), (4, 1, HEAD, 43))
        self.assertEqual(hits("LFS-Q02", rising), [("Q3_2026", "1")])  # once, where it first goes past MAX_AGE_GAIN

    def test_q03_sex_changed(self):
        self.assertEqual(hits("LFS-Q03", over_quarters((1, 1, HEAD, 40, "1"), (2, 1, HEAD, 40, "1"))), [])
        self.assertEqual(hits("LFS-Q03", over_quarters((1, 1, HEAD, 40, "1"), (2, 1, HEAD, 40, ""))), [])  # missing: not a change
        self.assertEqual(hits("LFS-Q03", over_quarters((1, 1, HEAD, 40, "1"), (2, 1, HEAD, 40, "2"))), [("Q2_2026", "1")])

    def test_q04_head_changed(self):
        same = over_quarters((1, 1, HEAD, 40), (1, 2, SPOUSE, 38), (2, 1, HEAD, 40), (2, 2, SPOUSE, 38))
        self.assertEqual(hits("LFS-Q04", same), [])
        changed = over_quarters((1, 1, HEAD, 40), (1, 2, SPOUSE, 38), (2, 1, SIBLING, 40), (2, 2, SIBLING, 38),
                                (3, 1, SPOUSE, 40), (3, 2, HEAD, 38))
        self.assertEqual(hits("LFS-Q04", changed), [("Q3_2026", "2")])  # Q2 has no head: LFS-H01 says so

    def test_compared_within_one_year(self):
        # The 4 quarters are Q1-Q4 of one year: Q4 2025 and Q1 2026 are not compared.
        by_period = {"Q4_2025": [person(1, HEAD, 40, period="Q4_2025")], "Q1_2026": [person(1, HEAD, 38)]}
        self.assertEqual(hits("LFS-Q01", by_period), [])

    def test_only_in_the_later_quarter(self):
        everything = rules.check_household(over_quarters((1, 1, HEAD, 40, "1"), (2, 1, HEAD, 30, "2")))
        self.assertEqual(sorted({h.rule_id for h in everything if h.period == "Q1_2026"}), [])
        self.assertEqual(sorted(h.rule_id for h in everything if h.period == "Q2_2026"), ["LFS-Q01", "LFS-Q03"])


class Layout(unittest.TestCase):
    def test_only_layout_columns_are_read(self):
        row = {"Sample_ID": "S1", "رقم سطر الفرد": "01", "AGE": 45.0, "Quarter": "Q2", "Year": 2026,
               "Name": "Someone", "Phone": "050", "Emirates_ID": "784", "Address": "Villa 1", "الاسم": "شخص"}
        person = layout.read_person(row)
        self.assertEqual(set(person), set(layout.NAMES))
        self.assertEqual((person["sample_id"], person["age"]), ("S1", "45"))
        self.assertEqual(layout.code_text(person["person_line"]), "1")
        self.assertEqual(layout.period_of(person), "Q2_2026")
        self.assertNotIn("Someone", person.values())

    def test_a_private_column_cannot_be_added(self):
        for header in ("Mobile_Number", "Emirates ID", "Home Address", "اسم الفرد"):
            extra = layout.Column("x", header, "", "", "x", "x")
            with self.subTest(header=header), self.assertRaises(ValueError):
                layout._check(layout.COLUMNS + (extra,))

    def test_codes(self):
        self.assertTrue(layout.PLACEHOLDER)
        self.assertEqual(layout.code_label("relationship_to_head", 7.0, "en"), "Domestic worker")
        self.assertEqual(layout.code_label("relationship_to_head", "7", "ar"), "عامل منزلي")
        self.assertEqual(layout.code_label("relationship_to_head", "99"), "99")  # not in the list: as given
        self.assertIsNone(layout.relationship_kind(""))
        self.assertEqual(layout.period_of({"quarter": "5", "year": "2026"}), None)

    def test_dummy_rows_hold_private_columns_the_reader_drops(self):
        headers, rows = lfs_dummy_rows()
        self.assertTrue(any(layout.is_private_header(h) for h in headers))
        people = household.people(lfs_dummy_records())
        self.assertEqual(len(people), len(rows))
        self.assertNotIn(LFS_PRIVATE_MARKER, repr(people))
        self.assertEqual(set(household.households(people)), set(LFS_HOUSEHOLDS))


class HouseholdView(unittest.TestCase):
    def setUp(self):
        self.grouped = household.households(household.people(lfs_dummy_records()))

    def lines(self, sid: str, period: str = "Q4_2026") -> dict:
        return {section: [p.line for p in people] for section, people in household.view(self.grouped[sid][period]).items()}

    def test_head_first_family_grouped_workers_apart(self):
        self.assertEqual(self.lines("S1002"), {"primary": ["1"], "family": ["2", "3", "4"],
                                               "domestic_workers": ["5", "6"], "others": []})
        family = household.view(self.grouped["S1002"]["Q4_2026"])["family"]
        self.assertEqual([p.kind for p in family], [layout.SPOUSE, layout.CHILD, layout.PARENT])

    def test_no_head_two_heads_and_unknown_codes(self):
        self.assertEqual(self.lines("S1003")["primary"], [])
        self.assertEqual(self.lines("S1004")["primary"], ["1", "2"])
        self.assertEqual(self.lines("S1005")["others"], ["4", "5"])  # code missing / not in the list
        self.assertEqual(self.lines("S1006")["others"], ["7"])  # another non-relative


class Comparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grouped = household.households(household.people(lfs_dummy_records()))
        cls.hits = rules.check_all(cls.grouped)

    def compare(self, sid: str) -> dict:
        return comparison.compare(self.grouped[sid], 2026, [h for h in self.hits if h.sample_id == sid])

    def test_joined_and_left(self):
        result = self.compare("S1008")
        events = {r["line"]: r["events"] for r in result["members"] + result["domestic_workers"]}
        self.assertEqual(events, {"1": [], "2": [], "3": [("left", "Q3_2026")], "4": [("joined", "Q2_2026")],
                                  "5": [("joined", "Q4_2026")]})
        self.assertEqual([r["line"] for r in result["domestic_workers"]], ["5"])
        self.assertEqual((result["summary"]["joined"], result["summary"]["left"]), (2, 1))
        son = next(r for r in result["members"] if r["line"] == "3")
        self.assertEqual([c["status"] for c in son["cells"]], ["present", "present", "absent", "absent"])

    def test_missing_quarter_is_no_record(self):
        result = self.compare("S1007")
        self.assertEqual(result["present"], ["Q1_2026", "Q2_2026", "Q4_2026"])
        self.assertEqual(result["summary"]["quarters_present"], 3)
        for row in result["members"]:
            self.assertEqual(row["cells"][2]["status"], comparison.NO_RECORD)
            self.assertIsNone(row["cells"][2]["person"])
            self.assertEqual(row["events"], [])  # a missing quarter is not "left"

    def test_head_changed_and_values_changed(self):
        result = self.compare("S1009")
        self.assertEqual([h["changed"] for h in result["heads"]], [False, False, True, False])
        changed = {(r["line"], c["period"]): c["changed"] for r in result["members"] for c in r["cells"] if c["changed"]}
        self.assertEqual(changed, {("2", "Q2_2026"): {"age"}, ("3", "Q2_2026"): {"sex"},
                                   ("1", "Q3_2026"): {"relationship_to_head"}, ("2", "Q3_2026"): {"relationship_to_head"},
                                   ("4", "Q4_2026"): {"age"}})
        self.assertEqual(result["summary"]["across_by_rule"], {"LFS-Q01": 1, "LFS-Q03": 1, "LFS-Q04": 1, "LFS-Q02": 1})

    def test_a_birthday_is_not_a_change(self):
        result = self.compare("S1001")
        self.assertEqual(result["summary"]["fields_changed"], 0)
        self.assertEqual(result["summary"]["across_hits"], 0)


if __name__ == "__main__":
    unittest.main()
