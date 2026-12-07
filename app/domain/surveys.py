"""The survey registry: every survey the tool knows, in one place.

For each survey: its code, its English and Arabic names, its department
(economic or social), the ID its units are known by (the Frame ID of an
economic survey's establishment, the Sample ID of a social survey's unit),
the quarters it is collected in, the columns that identify a unit besides
that ID, and what the tool does with it:

  role "survey"     its own pages (Calculations, Comparison), Home and the
                    navigation;
  role "reference"  annual reference data for a check on another survey's
                    pages (AES / FIS: the ISIC cross-check) — Admin only.

Everything that lists surveys reads this module, so adding a survey means
one entry in SURVEYS, plus its layout and calculations.

Pure Python: it imports nothing from the app.
"""
from __future__ import annotations

from dataclasses import dataclass

ECONOMIC, SOCIAL = "economic", "social"
FRAME_ID, SAMPLE_ID = "frame_id", "sample_id"
SURVEY, REFERENCE = "survey", "reference"
ALL_QUARTERS = (1, 2, 3, 4)


@dataclass(frozen=True)
class Department:
    code: str
    label_en: str
    label_ar: str

    def label(self, lang: str = "en") -> str:
        return self.label_ar if lang == "ar" else self.label_en


@dataclass(frozen=True)
class IdField:
    """The ID a survey's units are known by. `headers`: the header texts,
    normalised (lower case, without spaces or punctuation — see
    calc_common.normalize_header), that mark the ID column of a sheet or a
    query."""
    code: str
    label_en: str
    label_ar: str
    headers: frozenset[str] = frozenset()

    def label(self, lang: str = "en") -> str:
        return self.label_ar if lang == "ar" else self.label_en


@dataclass(frozen=True)
class Survey:
    code: str                        # also its database file (qes.db), URL part (/survey/qes) and log prefix (QES_…)
    label_en: str
    label_ar: str
    department: str                  # ECONOMIC | SOCIAL
    id_field: str                    # FRAME_ID | SAMPLE_ID
    quarters: tuple[int, ...] = ALL_QUARTERS  # the quarters it is collected in; () for an annual filing
    role: str = SURVEY               # SURVEY | REFERENCE
    calculations: bool = False       # it has formulas: its Calculations and Comparison pages work out figures
    # Its units are establishments: licence grouping, the Frame ID map (old ->
    # new), name alignment and the annual ISIC check apply. Never for a social survey.
    establishments: bool = False
    key_columns: tuple[str, ...] = ()  # columns that identify a unit besides its ID (the licence number)
    old_codes: tuple[str, ...] = ()    # earlier codes, still in old links, logs and database file names

    def label(self, lang: str = "en") -> str:
        return self.label_ar if lang == "ar" else self.label_en


# The licence number of an establishment, under each name the files and the
# database views use (calculations_qes.LICENSE_NUMBER).
LICENCE_COLUMNS = ("Licence_Number", "License_Number", "LIC_NO")

DEPARTMENTS: dict[str, Department] = {
    ECONOMIC: Department(ECONOMIC, "Economic Surveys", "الاستبيانات الاقتصادية"),
    SOCIAL: Department(SOCIAL, "Social Surveys", "الاستبيانات الاجتماعية"),
}

ID_FIELDS: dict[str, IdField] = {
    FRAME_ID: IdField(FRAME_ID, "Frame ID", "رقم الإطار", frozenset({
        "frameid", "frame", "id", "establishmentid", "establishmentnumber",
        "رقمالاطار", "الاطار", "رقمالمنشاة", "رقمالمنشأة",
    })),
    # Its header texts come with the LFS column list.
    SAMPLE_ID: IdField(SAMPLE_ID, "Sample ID", "رقم العينة"),
}

SURVEYS: tuple[Survey, ...] = (
    Survey("QES", "Quarter Economic Survey", "المسح الاقتصادي الربعي", ECONOMIC, FRAME_ID,
           calculations=True, establishments=True, key_columns=LICENCE_COLUMNS),
    Survey("FDI", "Foreign Direct Investment Survey", "مسح الاستثمار الأجنبي المباشر", ECONOMIC, FRAME_ID,
           quarters=(1, 2, 3), calculations=True, establishments=True, key_columns=LICENCE_COLUMNS,
           old_codes=("FISQ",)),
    # Annual ISIC reference data for the QES / FDI comparison pages (no full name in the app yet).
    Survey("AES", "AES", "AES", ECONOMIC, FRAME_ID, quarters=(), role=REFERENCE, establishments=True),
    Survey("FIS", "FIS", "FIS", ECONOMIC, FRAME_ID, quarters=(), role=REFERENCE, establishments=True),
)


def _check() -> None:
    """Refuse a registry entry the rest of the app could not handle."""
    seen: set[str] = set()
    for s in SURVEYS:
        for code in (s.code, *s.old_codes):
            if code != code.upper() or code in seen:
                raise ValueError(f"survey code {code!r}: not upper case, or used twice")
            seen.add(code)
        if s.department not in DEPARTMENTS or s.id_field not in ID_FIELDS or s.role not in (SURVEY, REFERENCE):
            raise ValueError(f"survey {s.code}: unknown department, ID field or role")
        if s.department == SOCIAL and s.establishments:
            raise ValueError(f"survey {s.code}: a social survey's units are not establishments")
        if any(q not in ALL_QUARTERS for q in s.quarters):
            raise ValueError(f"survey {s.code}: quarters must be among 1-4")


_check()
_BY_CODE = {s.code: s for s in SURVEYS}
_BY_OLD_CODE = {old: s for s in SURVEYS for old in s.old_codes}


def get(code: str | None) -> Survey | None:
    """The survey with this current code (any case), else None."""
    return _BY_CODE.get((code or "").strip().upper())


def resolve(code: str | None) -> Survey | None:
    """The survey with this current or earlier code (FISQ -> FDI), else None."""
    key = (code or "").strip().upper()
    return _BY_CODE.get(key) or _BY_OLD_CODE.get(key)


def surveys(department: str | None = None, role: str | None = None) -> tuple[Survey, ...]:
    """The surveys, in registry order — of one department and one role, if given."""
    return tuple(s for s in SURVEYS
                 if (department is None or s.department == department) and (role is None or s.role == role))


def codes(department: str | None = None, role: str | None = None) -> list[str]:
    return [s.code for s in surveys(department, role)]


def department_of(code: str | None) -> Department | None:
    """The department of the survey with this current or earlier code."""
    survey = resolve(code)
    return DEPARTMENTS[survey.department] if survey else None


def id_field(code: str | None) -> IdField:
    """The ID field of the survey with this current or earlier code; the
    Frame ID for anything else, as everywhere before the registry."""
    survey = resolve(code)
    return ID_FIELDS[survey.id_field if survey else FRAME_ID]


def quarters(code: str | None) -> tuple[int, ...]:
    """The quarter numbers the survey with this current code is collected in;
    all four for an annual filing or an unknown code."""
    survey = get(code)
    return survey.quarters if survey and survey.quarters else ALL_QUARTERS


def renamed() -> dict[str, str]:
    """Current code -> its earlier code, for surveys whose database files
    were first created under the earlier one (FDI -> FISQ)."""
    return {s.code: s.old_codes[0] for s in SURVEYS if s.old_codes}
