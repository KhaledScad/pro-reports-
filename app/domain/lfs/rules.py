"""The LFS validation rules: ONE registry (RULES). Every rule is a DRAFT, to
be confirmed by Data Review.

Each rule has an ID, an English and Arabic description, the layout fields
it reads, its condition (a function), a severity (Error / Warning) and the
quarters (1-4) it applies to. Every threshold is a named constant below, so
it changes in one place, and the descriptions are written from them.

Two kinds of rule:
  within a quarter   its condition gets one household's person rows of one
                     quarter: household structure, age, age vs relationship;
  across quarters    its condition gets one household's quarters of one
                     year (the 4 quarters, Q1-Q4, those present, in order)
                     and compares the same person line between them. A hit
                     is placed in the later quarter, so these apply to Q2-Q4.
A condition yields (person or None, values involved); None is the household
as a whole (no head). Across quarters it yields (quarter, person, values).

The values involved are (key, value) pairs: a layout column name, or one of
VALUE_LABELS.

Pure Python: it imports nothing from the app.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from . import layout
from .household import Person, heads, line_key, period_key, quarter_number, single_head

DRAFT = "DRAFT"
DRAFT_NOTE = ("DRAFT – to be confirmed by Data Review", "مسودة – بانتظار اعتمادها من مراجعة البيانات")
ERROR, WARNING = "error", "warning"
SEVERITIES = (ERROR, WARNING)
SEVERITY_LABELS = {ERROR: ("Error", "خطأ"), WARNING: ("Warning", "تنبيه")}

# ------------------------------------------------------------- thresholds ---
# DRAFT values: change them here.
AGE_MIN = 0                     # LFS-A01: lowest valid age
AGE_MAX = 110                   # LFS-A01: highest valid age
HEAD_MIN_AGE = 15               # LFS-A02: a household head is at least this old
SPOUSE_MIN_AGE = 15             # LFS-A03: a spouse is at least this old
DOMESTIC_WORKER_MIN_AGE = 18    # LFS-A04: a domestic worker is at least this old
PARENT_CHILD_MIN_GAP = 12       # LFS-R01, LFS-R02: years between a parent and their child, at least
MAX_AGE_GAIN = 1                # LFS-Q02: years an age may rise within the 4 quarters (a birthday)
ALL_QUARTERS = (1, 2, 3, 4)
LATER_QUARTERS = (2, 3, 4)      # rules across quarters: a hit goes in the later quarter

HOUSEHOLD, AGE, RELATIONSHIP, ACROSS = "household", "age", "relationship", "across_quarters"
GROUPS = {HOUSEHOLD: ("Household structure", "تركيبة الأسرة"), AGE: ("Age", "العمر"),
          RELATIONSHIP: ("Age vs relationship", "العمر وصلة القرابة"),
          ACROSS: ("Across quarters", "بين الأرباع")}

# Labels of the values involved that are not layout columns.
VALUE_LABELS = {
    "heads": ("Heads in the household", "عدد أرباب الأسرة"),
    "head_line": ("Head's person line", "سطر رب الأسرة"),
    "head_age": ("Head's age", "عمر رب الأسرة"),
    "age_gap": ("Years between them", "الفرق بالسنوات"),
    "previous_quarter": ("Earlier quarter", "الربع السابق"),
    "previous_age": ("Age in the earlier quarter", "العمر في الربع السابق"),
    "first_quarter": ("First quarter of the year", "أول ربع في السنة"),
    "first_age": ("Age in that quarter", "العمر في ذلك الربع"),
    "previous_sex": ("Sex in the earlier quarter", "الجنس في الربع السابق"),
    "previous_head_line": ("Head's line in the earlier quarter", "سطر رب الأسرة في الربع السابق"),
}

PersonHits = Iterable[tuple[Person | None, tuple[tuple[str, object], ...]]]
QuarterHits = Iterable[tuple[str, Person | None, tuple[tuple[str, object], ...]]]


@dataclass(frozen=True)
class Rule:
    id: str
    group: str
    description_en: str
    description_ar: str
    fields: tuple[str, ...]          # layout column names it reads
    condition: Callable
    severity: str                    # ERROR | WARNING
    quarters: tuple[int, ...]        # the quarters (1-4) it applies to
    across_quarters: bool = False
    status: str = DRAFT

    def description(self, lang: str = "en") -> str:
        return self.description_ar if lang == "ar" else self.description_en

    def severity_label(self, lang: str = "en") -> str:
        return SEVERITY_LABELS[self.severity][1 if lang == "ar" else 0]


@dataclass(frozen=True)
class Hit:
    """One rule hit: a household's person line in one quarter ("" line: the household as a whole)."""
    rule_id: str
    sample_id: str
    period: str
    line: str
    relationship: str
    values: tuple[tuple[str, object], ...]

    @property
    def rule(self) -> Rule:
        return BY_ID[self.rule_id]


# ------------------------------------------------------------- conditions ---

def _no_head(members: list[Person]) -> PersonHits:
    if not heads(members):
        yield None, (("heads", 0),)


def _several_heads(members: list[Person]) -> PersonHits:
    found = heads(members)
    if len(found) > 1:
        for head in found:
            yield head, (("heads", len(found)),)


def _age_invalid(members: list[Person]) -> PersonHits:
    for p in members:
        if p.age is None or not AGE_MIN <= p.age <= AGE_MAX:
            yield p, (("age", p.age_text),)


def _younger_than(kind: str, minimum: int):
    def condition(members: list[Person]) -> PersonHits:
        for p in members:
            if p.kind == kind and p.age is not None and p.age < minimum:
                yield p, (("age", p.age),)
    return condition


def _child_too_old(members: list[Person]) -> PersonHits:
    head = single_head(members)
    if head is None or head.age is None:
        return
    for p in members:
        if p.kind == layout.CHILD and p.age is not None and head.age - p.age < PARENT_CHILD_MIN_GAP:
            yield p, (("age", p.age), ("head_age", head.age), ("age_gap", head.age - p.age))


def _parent_too_young(members: list[Person]) -> PersonHits:
    head = single_head(members)
    if head is None or head.age is None:
        return
    for p in members:
        if p.kind == layout.PARENT and p.age is not None and p.age - head.age < PARENT_CHILD_MIN_GAP:
            yield p, (("age", p.age), ("head_age", head.age), ("age_gap", p.age - head.age))


def _relationship_unknown(members: list[Person]) -> PersonHits:
    for p in members:
        if p.kind is None:
            yield p, (("relationship_to_head", p.relationship),)


def _pairs(quarters: list[tuple[str, list[Person]]]):
    """Each person line in a quarter with the same line in the last earlier quarter that has it."""
    last: dict[str, Person] = {}
    for _, members in quarters:
        for p in members:
            if p.line in last:
                yield last[p.line], p
        for p in members:
            last[p.line] = p


def _age_decreased(quarters: list[tuple[str, list[Person]]]) -> QuarterHits:
    for before, now in _pairs(quarters):
        if before.age is not None and now.age is not None and now.age < before.age:
            yield now.period, now, (("previous_quarter", before.period), ("previous_age", before.age), ("age", now.age))


def _age_jumped(quarters: list[tuple[str, list[Person]]]) -> QuarterHits:
    first: dict[str, Person] = {}
    flagged: set[str] = set()
    for _, members in quarters:
        for p in members:
            if p.age is None:
                continue
            start = first.setdefault(p.line, p)
            if p is not start and p.line not in flagged and p.age - start.age > MAX_AGE_GAIN:
                flagged.add(p.line)  # once per person line and year
                yield p.period, p, (("first_quarter", start.period), ("first_age", start.age), ("age", p.age))


def _sex_changed(quarters: list[tuple[str, list[Person]]]) -> QuarterHits:
    for before, now in _pairs(quarters):
        if before.sex and now.sex and before.sex != now.sex:
            yield now.period, now, (("previous_quarter", before.period), ("previous_sex", before.sex), ("sex", now.sex))


def _head_changed(quarters: list[tuple[str, list[Person]]]) -> QuarterHits:
    previous = None
    for period, members in quarters:
        head = single_head(members)
        if head is None:
            continue  # no head, or two: LFS-H01 / LFS-H02 say so
        if previous and previous[1].line != head.line:
            yield period, head, (("previous_quarter", previous[0]), ("previous_head_line", previous[1].line),
                                 ("head_line", head.line))
        previous = (period, head)


# --------------------------------------------------------------- registry ---

def _rule(rule_id, group, en, ar, fields, condition, severity, quarters=ALL_QUARTERS, across=False) -> Rule:
    return Rule(rule_id, group, en, ar, tuple(fields), condition, severity, tuple(quarters), across)


RULES: tuple[Rule, ...] = (
    # household structure
    _rule("LFS-H01", HOUSEHOLD, "No household head", "لا يوجد رب أسرة",
          ["relationship_to_head"], _no_head, ERROR),
    _rule("LFS-H02", HOUSEHOLD, "More than one household head", "أكثر من رب أسرة واحد",
          ["relationship_to_head"], _several_heads, ERROR),
    # age
    _rule("LFS-A01", AGE, f"Age missing, or outside {AGE_MIN}–{AGE_MAX}",
          f"العمر مفقود أو خارج النطاق {AGE_MIN}–{AGE_MAX}", ["age"], _age_invalid, ERROR),
    _rule("LFS-A02", AGE, f"Household head younger than {HEAD_MIN_AGE}", f"عمر رب الأسرة أقل من {HEAD_MIN_AGE}",
          ["age", "relationship_to_head"], _younger_than(layout.HEAD, HEAD_MIN_AGE), ERROR),
    _rule("LFS-A03", AGE, f"Spouse younger than {SPOUSE_MIN_AGE}", f"عمر الزوج / الزوجة أقل من {SPOUSE_MIN_AGE}",
          ["age", "relationship_to_head"], _younger_than(layout.SPOUSE, SPOUSE_MIN_AGE), WARNING),
    _rule("LFS-A04", AGE, f"Domestic worker younger than {DOMESTIC_WORKER_MIN_AGE}",
          f"عمر العامل المنزلي أقل من {DOMESTIC_WORKER_MIN_AGE}",
          ["age", "relationship_to_head"], _younger_than(layout.DOMESTIC_WORKER, DOMESTIC_WORKER_MIN_AGE), WARNING),
    # age vs relationship
    _rule("LFS-R01", RELATIONSHIP,
          f"Son/daughter is older than the head, or less than {PARENT_CHILD_MIN_GAP} years younger",
          f"الابن / الابنة أكبر سناً من رب الأسرة، أو أصغر منه بأقل من {PARENT_CHILD_MIN_GAP} سنة",
          ["age", "relationship_to_head"], _child_too_old, WARNING),
    _rule("LFS-R02", RELATIONSHIP,
          f"Parent of the head is less than {PARENT_CHILD_MIN_GAP} years older than the head",
          f"والد / والدة رب الأسرة أكبر منه بأقل من {PARENT_CHILD_MIN_GAP} سنة",
          ["age", "relationship_to_head"], _parent_too_young, WARNING),
    _rule("LFS-R03", RELATIONSHIP, "Relationship code missing or not in the code list",
          "رمز صلة القرابة مفقود أو غير موجود في قائمة الرموز", ["relationship_to_head"], _relationship_unknown, ERROR),
    # across quarters: the same Sample ID and person line
    _rule("LFS-Q01", ACROSS, "Age decreased since an earlier quarter", "انخفض العمر عن ربع سابق",
          ["age"], _age_decreased, ERROR, LATER_QUARTERS, across=True),
    _rule("LFS-Q02", ACROSS, f"Age increased by more than {MAX_AGE_GAIN} within the 4 quarters",
          f"ارتفع العمر بأكثر من {MAX_AGE_GAIN} خلال الأرباع الأربعة",
          ["age"], _age_jumped, WARNING, LATER_QUARTERS, across=True),
    _rule("LFS-Q03", ACROSS, "Sex changed since an earlier quarter", "تغيّر الجنس عن ربع سابق",
          ["sex"], _sex_changed, ERROR, LATER_QUARTERS, across=True),
    _rule("LFS-Q04", ACROSS, "Household head changed since an earlier quarter", "تغيّر رب الأسرة عن ربع سابق",
          ["relationship_to_head", "person_line"], _head_changed, WARNING, LATER_QUARTERS, across=True),
)
BY_ID = {r.id: r for r in RULES}
ACROSS_IDS = tuple(r.id for r in RULES if r.across_quarters)


def _check() -> None:
    for r in RULES:
        if r.severity not in SEVERITIES or r.group not in GROUPS or not set(r.quarters) <= set(ALL_QUARTERS):
            raise ValueError(f"{r.id}: unknown severity or group, or a quarter outside 1-4")
        if set(r.fields) - set(layout.NAMES):
            raise ValueError(f"{r.id}: reads a field the layout does not have")
    if len(BY_ID) != len(RULES):
        raise ValueError("LFS rules: an ID is used twice")


_check()


# ----------------------------------------------------------------- checks ---

def check_household(by_period: dict[str, list[Person]], rules: tuple[Rule, ...] = RULES) -> list[Hit]:
    """Every hit of `rules` in one household: quarter -> its person rows
    (household.households). Rules across quarters compare the quarters of the
    same year, Q1-Q4."""
    hits: list[Hit] = []

    def add(rule: Rule, period: str, person: Person | None, values, members: list[Person]) -> None:
        if quarter_number(period) not in rule.quarters:
            return
        sample_id = person.sample_id if person else members[0].sample_id
        hits.append(Hit(rule.id, sample_id, period, person.line if person else "",
                        person.relationship if person else "", tuple(values)))

    ordered = sorted(by_period.items(), key=lambda item: period_key(item[0]))
    for period, members in ordered:
        for rule in rules:
            if not rule.across_quarters:
                for person, values in rule.condition(members):
                    add(rule, period, person, values, members)
    by_year: dict[int, list[tuple[str, list[Person]]]] = {}
    for period, members in ordered:
        by_year.setdefault(period_key(period)[0], []).append((period, members))
    for quarters in by_year.values():
        for rule in rules:
            if rule.across_quarters:
                for period, person, values in rule.condition(quarters):
                    add(rule, period, person, values, dict(quarters)[period])
    return hits


def check_all(grouped: dict[str, dict[str, list[Person]]]) -> list[Hit]:
    """Every hit in every household (household.households), by Sample ID,
    quarter, person line and rule."""
    order = {r.id: i for i, r in enumerate(RULES)}
    hits = [h for by_period in grouped.values() for h in check_household(by_period)]
    return sorted(hits, key=lambda h: (h.sample_id, period_key(h.period), line_key(h.line), order[h.rule_id]))


def value_label(key: str, lang: str = "en") -> str:
    """The label of a value involved: a layout column's, or VALUE_LABELS'."""
    if key in VALUE_LABELS:
        return VALUE_LABELS[key][1 if lang == "ar" else 0]
    return layout.label(key, lang) if key in layout.NAMES else key


def quarters_text(rule: Rule) -> str:
    """The quarters a rule applies to: Q1–Q4, Q2–Q4, or a list."""
    q = rule.quarters
    if q == tuple(range(q[0], q[-1] + 1)) and len(q) > 1:
        return f"Q{q[0]}–Q{q[-1]}"
    return ", ".join(f"Q{n}" for n in q)
