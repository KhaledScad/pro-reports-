"""The LFS layout: every LFS column and code the pages use, in ONE place.

PLACEHOLDERS. The real column list and code lists come later from the
owner. Swapping them in means editing this file only: the rules, the pages,
the export and the dummy households all read the columns through it.

Each column has
  name               what the code calls it; it never changes (the rules and pages use it);
  header_en / _ar    its header in the English / Arabic upload file;
  db_column          its column in the database view (the import);
  label_en / _ar     what the pages and the export call it.
A record's value is found under any of the three headers, compared
normalised (normalize: lower case, no spaces or punctuation, Arabic letter
forms unified — the rule of calc_common.normalize_header).

The unit is a household, known by its Sample ID (records.frame_id in
lfs.db). Its records are person-level: one row per person line per quarter.

Privacy: the data may hold names, phone numbers, Emirates IDs or addresses.
Only the columns listed here are ever read from a record (read_person);
nothing else is copied, so those never reach a page, a search list or an
export. A household column whose header names such a field (PRIVATE_WORDS)
cannot be added to COLUMNS: _check refuses it when the app starts.

Pure Python: it imports nothing from the app.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

PLACEHOLDER = True  # every header, database column and code below; False once the real lists are in

_BOM = chr(0xFEFF)
_ARABIC = str.maketrans({"إ": "ا", "أ": "ا", "آ": "ا", "ة": "ه", "ى": "ي"})


def normalize(header) -> str:
    """A header as it is compared (calc_common.normalize_header's rule)."""
    text = "" if header is None else str(header).replace(_BOM, "").strip()
    return re.sub(r"[\s_\-.\\/()]+", "", text.translate(_ARABIC).lower())


@dataclass(frozen=True)
class Column:
    name: str
    header_en: str
    header_ar: str
    db_column: str
    label_en: str
    label_ar: str
    role: str = ""  # auditor / enumerator / supervisor: who has the household (staff usernames, not household data)

    def label(self, lang: str = "en") -> str:
        return self.label_ar if lang == "ar" else self.label_en

    @property
    def keys(self) -> frozenset[str]:
        """Its headers, normalised: what a record's key is matched on."""
        return frozenset(normalize(h) for h in (self.header_en, self.header_ar, self.db_column) if h)


# ---------------------------------------------------------------- columns ---
# PLACEHOLDER headers and database columns.
COLUMNS: tuple[Column, ...] = (
    # the household and the person
    Column("sample_id", "Sample_ID", "رقم العينة", "SAMPLE_ID", "Sample ID", "رقم العينة"),
    Column("person_line", "Person_Line_No", "رقم سطر الفرد", "PERSON_LINE_NO", "Person line", "رقم سطر الفرد"),
    Column("relationship_to_head", "Relationship_To_Head", "صلة القرابة برب الأسرة", "RELATIONSHIP_TO_HEAD",
           "Relationship to head", "صلة القرابة برب الأسرة"),
    Column("age", "Age", "العمر", "AGE", "Age", "العمر"),
    Column("sex", "Sex", "الجنس", "SEX", "Sex", "الجنس"),
    Column("nationality_group", "Nationality_Group", "فئة الجنسية", "NATIONALITY_GROUP",
           "Nationality group", "فئة الجنسية"),
    # the survey wave: Q1-Q4 of a year
    Column("quarter", "Quarter", "الربع", "QUARTER", "Quarter", "الربع"),
    Column("year", "Year", "السنة", "YEAR", "Year", "السنة"),
    # who has the household: access by Sample ID, and the Auditor / Enumerator filter
    Column("auditor_username", "Auditor_User_Name", "اسم مستخدم المدقق", "AUDITOR_USER_NAME",
           "Auditor", "المدقق", role="auditor"),
    Column("enumerator_username", "Enumerator_User_Name", "اسم مستخدم الباحث", "ENUMERATOR_USER_NAME",
           "Enumerator", "الباحث", role="enumerator"),
    Column("supervisor_username", "Supervisor_User_Name", "اسم مستخدم المشرف", "SUPERVISOR_USER_NAME",
           "Supervisor", "المشرف", role="supervisor"),
)
NAMES = tuple(c.name for c in COLUMNS)
STAFF_COLUMNS = tuple(c for c in COLUMNS if c.role)
REQUIRED = ("sample_id", "person_line", "relationship_to_head", "age", "sex", "nationality_group", "quarter", "year")

# Words in a header that mark a person's name, phone, ID or address. Such a
# household column is never read (module docstring).
PRIVATE_WORDS = (
    "name", "phone", "mobile", "telephone", "email", "emiratesid", "idnumber", "nationalid", "passport",
    "unifiednumber", "address", "street", "building", "villa", "flat", "makani", "latitude", "longitude",
    "اسم", "هاتف", "جوال", "متحرك", "بريد", "الهويه", "جواز", "عنوان", "الشارع", "المبني", "فيلا", "شقه",
)


# ------------------------------------------------------------------ codes ---

@dataclass(frozen=True)
class Code:
    code: str
    label_en: str
    label_ar: str
    kind: str = ""  # relationship codes: what the pages and rules go by (KINDS)

    def label(self, lang: str = "en") -> str:
        return self.label_ar if lang == "ar" else self.label_en


# The kinds of relationship to the household head. The rules and the
# household view use these, never the codes, so a new code list only
# changes RELATIONSHIPS. Family members show in this order.
HEAD, SPOUSE, CHILD, PARENT, SIBLING, OTHER_RELATIVE = "head", "spouse", "child", "parent", "sibling", "other_relative"
DOMESTIC_WORKER, NON_RELATIVE = "domestic_worker", "non_relative"
FAMILY_KINDS = (SPOUSE, CHILD, PARENT, SIBLING, OTHER_RELATIVE)
KINDS = (HEAD, *FAMILY_KINDS, DOMESTIC_WORKER, NON_RELATIVE)

# Relationship to the household head: PLACEHOLDER codes, until the real code list is in.
RELATIONSHIPS: tuple[Code, ...] = (
    Code("1", "Head", "رب الأسرة", HEAD),
    Code("2", "Spouse", "الزوج / الزوجة", SPOUSE),
    Code("3", "Son / Daughter", "الابن / الابنة", CHILD),
    Code("4", "Parent", "الأب / الأم", PARENT),
    Code("5", "Brother / Sister", "الأخ / الأخت", SIBLING),
    Code("6", "Other relative", "قريب آخر", OTHER_RELATIVE),
    Code("7", "Domestic worker", "عامل منزلي", DOMESTIC_WORKER),
    Code("8", "Other non-relative", "غير قريب آخر", NON_RELATIVE),
)
# PLACEHOLDER codes too.
SEXES: tuple[Code, ...] = (Code("1", "Male", "ذكر"), Code("2", "Female", "أنثى"))
NATIONALITY_GROUPS: tuple[Code, ...] = (Code("1", "Emirati", "مواطن"), Code("2", "Non-Emirati", "غير مواطن"))

CODE_LISTS = {"relationship_to_head": RELATIONSHIPS, "sex": SEXES, "nationality_group": NATIONALITY_GROUPS}


def code_text(value) -> str:
    """A code as text: 1, 1.0 and " 1 " are all "1"; "" when empty."""
    text = value_text(value)
    if re.fullmatch(r"\d+(\.0+)?", text):
        return str(int(float(text)))
    return text


def find_code(field: str, value) -> Code | None:
    """The entry of `field`'s code list for `value`, or None (not in the list, or empty)."""
    code = code_text(value)
    return next((c for c in CODE_LISTS.get(field, ()) if c.code == code), None) if code else None


def code_label(field: str, value, lang: str = "en") -> str:
    """What the pages show for a coded value: its label, or the value as
    given when it is not in the code list."""
    entry = find_code(field, value)
    return entry.label(lang) if entry else code_text(value)


def relationship_kind(value) -> str | None:
    """The kind (KINDS) of a relationship code; None when missing or not in the list."""
    entry = find_code("relationship_to_head", value)
    return entry.kind if entry else None


def column(name: str) -> Column:
    return _BY_NAME[name]


def label(name: str, lang: str = "en") -> str:
    return _BY_NAME[name].label(lang)


# --------------------------------------------------------------- reading ---

def value_text(value) -> str:
    """A cell as text: "" for empty, 45 for 45.0."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).replace(_BOM, "").strip()


def read_person(data: dict) -> dict[str, str]:
    """One record's values of the layout's columns, by internal name ("" when
    empty) — and nothing else: a column the layout does not list (a name,
    phone number, Emirates ID, address, ...) is never copied."""
    out = dict.fromkeys(NAMES, "")
    for key, value in data.items():
        name = _BY_KEY.get(normalize(key))
        if name and not out[name]:
            out[name] = value_text(value)
    return out


def period_of(person: dict) -> str | None:
    """The person row's quarter as Q#_YYYY (Q1-Q4), from its quarter and
    year columns ("Q2" or 2; 2026); None when either is missing or unreadable."""
    quarter = re.fullmatch(r"(?i)q?\s*([1-4])", person.get("quarter", "").strip())
    year = re.fullmatch(r"(\d{4})", person.get("year", "").strip())
    return f"Q{quarter.group(1)}_{year.group(1)}" if quarter and year else None


def is_private_header(header: str) -> bool:
    """A header naming a person's name, phone, ID or address (PRIVATE_WORDS)."""
    key = normalize(header)
    return any(word in key for word in PRIVATE_WORDS)


def _check(columns: tuple[Column, ...] = COLUMNS) -> None:
    """Refuse a layout the pages could not use, or one that would read private data."""
    names = [c.name for c in columns]
    if len(set(names)) != len(names) or set(REQUIRED) - set(names):
        raise ValueError("LFS layout: every column name once, and all of " + ", ".join(REQUIRED))
    seen: dict[str, str] = {}
    for c in columns:
        for key in c.keys:
            if seen.setdefault(key, c.name) != c.name:
                raise ValueError(f"LFS layout: header {key!r} is given to both {seen[key]} and {c.name}")
        if not c.role and any(is_private_header(h) for h in (c.header_en, c.header_ar, c.db_column)):
            raise ValueError(f"LFS layout: {c.name} would read a name, phone number, ID or address")
    for field, codes in CODE_LISTS.items():
        if len({c.code for c in codes}) != len(codes):
            raise ValueError(f"LFS layout: a {field} code is listed twice")
    if any(c.kind not in KINDS for c in RELATIONSHIPS) or HEAD not in {c.kind for c in RELATIONSHIPS}:
        raise ValueError("LFS layout: every relationship code needs a kind, and one is the head")


_check()
_BY_NAME = {c.name: c for c in COLUMNS}
_BY_KEY = {key: c.name for c in COLUMNS for key in c.keys}
