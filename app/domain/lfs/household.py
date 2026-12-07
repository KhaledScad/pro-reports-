"""LFS households: the person rows read through the layout, grouped by
household (Sample ID) and quarter, and one quarter's household as the pages
show it — the head first, the family grouped under them, domestic workers
apart.

Pure Python: it imports nothing from the app.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import layout


@dataclass(frozen=True)
class Person:
    """One person line of one household in one quarter: the layout's columns
    only (layout.read_person), so never a name, phone, ID or address."""
    sample_id: str
    line: str
    period: str                      # Q#_YYYY
    relationship: str                # the code as given; "" when missing
    age_text: str                    # as given; see age
    sex: str
    nationality_group: str
    staff: tuple[tuple[str, str], ...] = ()  # (role, username) of the assignment columns that name someone

    @property
    def age(self) -> int | None:
        """The age in whole years; None when missing or not a number."""
        text = self.age_text.strip()
        return int(float(text)) if re.fullmatch(r"-?\d+(\.0+)?", text) else None

    @property
    def kind(self) -> str | None:
        """Its relationship kind (layout.KINDS); None when the code is missing or not in the list."""
        return layout.relationship_kind(self.relationship)

    def usernames(self, *roles: str) -> set[str]:
        return {username for role, username in self.staff if not roles or role in roles}


def period_key(period: str) -> tuple[int, int]:
    """Q#_YYYY in time order: (year, quarter)."""
    m = re.fullmatch(r"Q([1-4])_(\d{4})", period or "")
    return (int(m.group(2)), int(m.group(1))) if m else (0, 0)


def quarter_number(period: str) -> int:
    return period_key(period)[1]


def line_key(line: str) -> tuple:
    """Person lines in number order (2 before 10), then any others."""
    return (0, int(line), "") if line.isdigit() else (1, 0, line)


def people(records: list[dict]) -> list[Person]:
    """The person rows of lfs.db's records ({frame_id: Sample ID, data}). A
    row without a readable quarter and year is left out: it belongs to no
    quarter. The Sample ID column wins over the record's key."""
    out = []
    for record in records:
        row = layout.read_person(record.get("data") or {})
        period = layout.period_of(row)
        sample_id = row["sample_id"] or layout.value_text(record.get("frame_id"))
        if not period or not sample_id:
            continue
        out.append(Person(
            sample_id=sample_id, line=layout.code_text(row["person_line"]), period=period,
            relationship=layout.code_text(row["relationship_to_head"]), age_text=row["age"],
            sex=layout.code_text(row["sex"]), nationality_group=layout.code_text(row["nationality_group"]),
            staff=tuple((c.role, row[c.name]) for c in layout.STAFF_COLUMNS if row[c.name]),
        ))
    return out


def households(persons: list[Person]) -> dict[str, dict[str, list[Person]]]:
    """Sample ID -> quarter (in time order) -> its person rows (in line order)."""
    grouped: dict[str, dict[str, list[Person]]] = {}
    for p in persons:
        grouped.setdefault(p.sample_id, {}).setdefault(p.period, []).append(p)
    return {sid: {period: sorted(quarters[period], key=lambda p: line_key(p.line))
                  for period in sorted(quarters, key=period_key)}
            for sid, quarters in sorted(grouped.items())}


def periods(persons: list[Person]) -> list[str]:
    """Every quarter in the data, in time order."""
    return sorted({p.period for p in persons}, key=period_key)


def heads(members: list[Person]) -> list[Person]:
    return [p for p in members if p.kind == layout.HEAD]


def single_head(members: list[Person]) -> Person | None:
    """The household head, when there is exactly one."""
    found = heads(members)
    return found[0] if len(found) == 1 else None


# Sections of the household view.
PRIMARY, FAMILY, DOMESTIC, OTHERS = "primary", "family", "domestic_workers", "others"


def section_of(person: Person) -> str:
    """Where a person shows in the household view: the head as the primary
    person; spouse, children, parents and other relatives as family;
    domestic workers apart; anyone else (another non-relative, or a
    relationship code missing or not in the list) under Others."""
    kind = person.kind
    if kind == layout.HEAD:
        return PRIMARY
    if kind in layout.FAMILY_KINDS:
        return FAMILY
    if kind == layout.DOMESTIC_WORKER:
        return DOMESTIC
    return OTHERS


def view(members: list[Person]) -> dict[str, list[Person]]:
    """One quarter's household, by section (section_of): the head(s) first;
    family by relationship (spouse, children, parents, siblings, other
    relatives), then line; the others by line."""
    out: dict[str, list[Person]] = {PRIMARY: [], FAMILY: [], DOMESTIC: [], OTHERS: []}
    for p in sorted(members, key=lambda p: line_key(p.line)):
        out[section_of(p)].append(p)
    out[FAMILY].sort(key=lambda p: (layout.FAMILY_KINDS.index(p.kind), line_key(p.line)))
    return out
