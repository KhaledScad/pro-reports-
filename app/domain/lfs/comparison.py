"""One LFS household across the 4 quarters of a year (Q1-Q4): the head in
each quarter, the member roster (a row per person line, a column per
quarter), who joined and who left, the values that changed, and a summary.

A quarter the household has no record in is NO_RECORD — never zero, and
never a reason to call a member "left". A member is
  joined  in a quarter they are in, when the household's previous quarter
          with a record did not list them (not in its first quarter);
  left    in a quarter with a record that does not list them, when the
          household's previous quarter with a record did.
A value changed when it differs from the same person line's value in the
last earlier quarter that has them. An age that rises by 0 to
rules.MAX_AGE_GAIN years is a birthday, not a change.

Pure Python: it imports nothing from the app.
"""
from __future__ import annotations

from . import layout
from .household import Person, heads, line_key, period_key
from .rules import MAX_AGE_GAIN, Hit

NO_RECORD, ABSENT, PRESENT = "no_record", "absent", "present"
JOINED, LEFT = "joined", "left"
COMPARED = ("age", "sex", "relationship_to_head")


def year_quarters(year: int) -> list[str]:
    return [f"Q{q}_{year}" for q in (1, 2, 3, 4)]


def years(by_period: dict[str, list[Person]]) -> list[int]:
    """The years a household has records in, newest first."""
    return sorted({period_key(p)[0] for p in by_period}, reverse=True)


def changed_fields(before: Person, now: Person) -> set[str]:
    out = set()
    if before.age_text != now.age_text:
        birthday = before.age is not None and now.age is not None and 0 <= now.age - before.age <= MAX_AGE_GAIN
        if not birthday:
            out.add("age")
    if before.sex != now.sex:
        out.add("sex")
    if before.relationship != now.relationship:
        out.add("relationship_to_head")
    return out


def compare(by_period: dict[str, list[Person]], year: int, hits: list[Hit]) -> dict:
    """The household (quarter -> person rows, household.households) in
    `year`'s four quarters, with its rule `hits`:
      quarters  Q1_YYYY..Q4_YYYY;  present  those with a record;
      heads     per quarter: {period, present, heads, changed};
      members / domestic_workers   roster rows {line, cells, events, hits}:
                a cell per quarter {period, status, person, changed};
      summary   {quarters_present, quarters, joined, left, fields_changed,
                 across_hits, across_by_rule}."""
    quarters = year_quarters(year)
    present = [q for q in quarters if q in by_period]
    in_year = [h for h in hits if h.period in quarters]

    head_rows, previous = [], None
    for q in quarters:
        found = heads(by_period[q]) if q in by_period else []
        single = found[0] if len(found) == 1 else None
        head_rows.append({"period": q, "present": q in by_period, "heads": found,
                          "changed": bool(single and previous and previous.line != single.line)})
        previous = single or previous

    rows = []
    for line in sorted({p.line for q in present for p in by_period[q]}, key=line_key):
        cells, events, last, was_there = [], [], None, None
        for q in quarters:
            if q not in by_period:
                cells.append({"period": q, "status": NO_RECORD, "person": None, "changed": set()})
                continue
            person = next((p for p in by_period[q] if p.line == line), None)
            if person is None:
                if was_there:
                    events.append((LEFT, q))
                cells.append({"period": q, "status": ABSENT, "person": None, "changed": set()})
                was_there = False
                continue
            if was_there is False:
                events.append((JOINED, q))
            cells.append({"period": q, "status": PRESENT, "person": person,
                          "changed": changed_fields(last, person) if last else set()})
            last, was_there = person, True
        rows.append({"line": line, "cells": cells, "events": events, "latest": last,
                     "hits": [h for h in in_year if h.line == line]})

    def is_domestic(row: dict) -> bool:
        return row["latest"].kind == layout.DOMESTIC_WORKER

    across = [h for h in in_year if h.rule.across_quarters]
    return {
        "year": year, "quarters": quarters, "present": present, "heads": head_rows,
        "members": [r for r in rows if not is_domestic(r)],
        "domestic_workers": [r for r in rows if is_domestic(r)],
        "household_hits": [h for h in in_year if not h.line],
        "summary": {
            "quarters_present": len(present), "quarters": len(quarters),
            "joined": sum(1 for r in rows for kind, _ in r["events"] if kind == JOINED),
            "left": sum(1 for r in rows for kind, _ in r["events"] if kind == LEFT),
            "fields_changed": sum(len(c["changed"]) for r in rows for c in r["cells"]),
            "head_changed": sum(1 for h in head_rows if h["changed"]),
            "across_hits": len(across),
            "across_by_rule": {rule_id: sum(1 for h in across if h.rule_id == rule_id)
                               for rule_id in dict.fromkeys(h.rule_id for h in across)},
        },
    }
