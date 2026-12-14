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

A survey can be registered before it is switched on (enabled=False): its
name, department and ID label are known, but the lists the app reads leave it
out — no upload or import slot, no survey page, no database file — and only an
admin sees it, on its department's page, as "setup in progress". Details not
given yet are PENDING, never guessed; it cannot be switched on without them.
With admin_pages, its pages are built already and open to admins only (LFS:
on placeholder columns), empty until it has data.

Pure Python: it imports nothing from the app.
"""
from __future__ import annotations

from dataclasses import dataclass

ECONOMIC, SOCIAL = "economic", "social"
FRAME_ID, SAMPLE_ID = "frame_id", "sample_id"
SURVEY, REFERENCE = "survey", "reference"
ALL_QUARTERS = (1, 2, 3, 4)
PENDING = None  # a detail of a survey not given yet (see LFS)


@dataclass(frozen=True)
class Department:
    code: str
    label_en: str
    label_ar: str

    def label(self, lang: str = "en") -> str:
        return self.label_ar if lang == "ar" else self.label_en


@dataclass(frozen=True)
class IdField:
    """The ID a survey's units are known by, and its plural ("Frame IDs").
    `headers`: the header texts, normalised (lower case, without spaces or
    punctuation — see calc_common.normalize_header), that mark the ID column
    of a sheet or a query."""
    code: str
    label_en: str
    label_ar: str
    plural_en: str
    plural_ar: str
    headers: frozenset[str] = frozenset()

    def label(self, lang: str = "en") -> str:
        return self.label_ar if lang == "ar" else self.label_en

    def plural(self, lang: str = "en") -> str:
        return self.plural_ar if lang == "ar" else self.plural_en


@dataclass(frozen=True)
class Survey:
    code: str                        # also its database file (qes.db), URL part (/survey/qes) and log prefix (QES_…)
    label_en: str
    label_ar: str
    department: str                  # ECONOMIC | SOCIAL
    id_field: str                    # FRAME_ID | SAMPLE_ID
    # The quarters it is collected in; () for an annual filing; PENDING if not given yet.
    quarters: tuple[int, ...] | None = ALL_QUARTERS
    role: str = SURVEY               # SURVEY | REFERENCE
    calculations: bool = False       # it has formulas: its Calculations and Comparison pages work out figures
    # Its units are establishments: licence grouping, the Frame ID map (old ->
    # new), name alignment and the annual ISIC check apply. Never for a social survey.
    establishments: bool = False
    # Columns that identify a unit besides its ID (the licence number); PENDING if not given yet.
    key_columns: tuple[str, ...] | None = ()
    old_codes: tuple[str, ...] = ()    # earlier codes, still in old links, logs and database file names
    annual_isic: str = ""            # the reference survey its pages cross-check the ISIC against (QES: AES)
    enabled: bool = True             # False: registered, not switched on yet (module docstring)
    # Its two pages' names (i18n keys): /survey/<code> and /compare/<code>.
    pages: tuple[str, str] = ("calculations", "comparison")
    admin_pages: bool = False        # its pages open to admins before it is switched on (module docstring)

    def label(self, lang: str = "en") -> str:
        return self.label_ar if lang == "ar" else self.label_en

    @property
    def db_file(self) -> str:
        """Its database file, with the same `records` table as every survey
        (database._local_path); lfs.db for LFS."""
        return f"{self.code.lower()}.db"


# The licence number of an establishment, under each name the files and the
# database views use (calculations_qes.LICENSE_NUMBER).
LICENCE_COLUMNS = ("Licence_Number", "License_Number", "LIC_NO")

DEPARTMENTS: dict[str, Department] = {
    ECONOMIC: Department(ECONOMIC, "Economic Surveys", "الاستبيانات الاقتصادية"),
    SOCIAL: Department(SOCIAL, "Social Surveys", "الاستبيانات الاجتماعية"),
}

ID_FIELDS: dict[str, IdField] = {
    FRAME_ID: IdField(FRAME_ID, "Frame ID", "رقم الإطار", "Frame IDs", "أرقام الإطار", frozenset({
        "frameid", "frame", "id", "establishmentid", "establishmentnumber",
        "رقمالاطار", "الاطار", "رقمالمنشاة", "رقمالمنشأة",
    })),
    # Its header texts come with the LFS column list.
    SAMPLE_ID: IdField(SAMPLE_ID, "Sample ID", "رقم العينة", "Sample IDs", "أرقام العينة"),
}

SURVEYS: tuple[Survey, ...] = (
    Survey("QES", "Quarter Economic Survey", "المسح الاقتصادي الربعي", ECONOMIC, FRAME_ID,
           calculations=True, establishments=True, key_columns=LICENCE_COLUMNS, annual_isic="AES"),
    Survey("FDI", "Foreign Direct Investment Survey", "مسح الاستثمار الأجنبي المباشر", ECONOMIC, FRAME_ID,
           quarters=(1, 2, 3), calculations=True, establishments=True, key_columns=LICENCE_COLUMNS,
           old_codes=("FISQ",), annual_isic="FIS"),
    # Annual ISIC reference data for the QES / FDI comparison pages (no full name in the app yet).
    Survey("AES", "AES", "AES", ECONOMIC, FRAME_ID, quarters=(), role=REFERENCE, establishments=True),
    Survey("FIS", "FIS", "FIS", ECONOMIC, FRAME_ID, quarters=(), role=REFERENCE, establishments=True),
    # The first social survey, registered but not switched on: its quarters and
    # key columns come with the LFS details. Its Sample ID goes in the records
    # table's frame_id column of lfs.db (database.init_db), once enabled. Its
    # Validation and Comparison pages are built on placeholders (domain/lfs).
    Survey("LFS", "Labour Force Survey", "مسح القوى العاملة", SOCIAL, SAMPLE_ID,
           quarters=PENDING, key_columns=PENDING, enabled=False,
           pages=("lfs_validation", "comparison"), admin_pages=True),
)


def _check() -> None:
    """Refuse a registry entry the rest of the app could not handle."""
    seen: set[str] = set()
    by_code = {s.code: s for s in SURVEYS}
    for s in SURVEYS:
        for code in (s.code, *s.old_codes):
            if code != code.upper() or code in seen:
                raise ValueError(f"survey code {code!r}: not upper case, or used twice")
            seen.add(code)
        if s.department not in DEPARTMENTS or s.id_field not in ID_FIELDS or s.role not in (SURVEY, REFERENCE):
            raise ValueError(f"survey {s.code}: unknown department, ID field or role")
        if s.department == SOCIAL and s.establishments:
            raise ValueError(f"survey {s.code}: a social survey's units are not establishments")
        if any(q not in ALL_QUARTERS for q in s.quarters or ()):
            raise ValueError(f"survey {s.code}: quarters must be among 1-4")
        if s.enabled and (s.quarters is PENDING or s.key_columns is PENDING):
            raise ValueError(f"survey {s.code}: its quarters and key columns are needed before it is enabled")
        reference = by_code.get(s.annual_isic)
        if s.annual_isic and not (s.establishments and reference and reference.role == REFERENCE):
            raise ValueError(f"survey {s.code}: the annual ISIC check needs establishments and a reference survey")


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


def surveys(department: str | None = None, role: str | None = None,
            include_disabled: bool = False) -> tuple[Survey, ...]:
    """The enabled surveys, in registry order — of one department and one
    role, if given; with include_disabled, also those not switched on yet."""
    return tuple(s for s in SURVEYS
                 if (s.enabled or include_disabled)
                 and (department is None or s.department == department) and (role is None or s.role == role))


def codes(department: str | None = None, role: str | None = None, include_disabled: bool = False) -> list[str]:
    return [s.code for s in surveys(department, role, include_disabled)]


def for_department(department: str, admin: bool = False) -> tuple[Survey, ...]:
    """The surveys with pages of their own that a department's tab and page
    list: the enabled ones, and to an admin also those still being set up
    (shown as "setup in progress"). A non-admin never sees a disabled one."""
    return surveys(department, SURVEY, include_disabled=admin)


def by_department(include_disabled: bool = False) -> list[tuple[Department, tuple[Survey, ...]]]:
    """Each department with its surveys, both in registry order — every role,
    and with include_disabled also those not switched on yet; a department
    with none is left out (Admin's upload and import sections)."""
    return [(department, listed) for department in DEPARTMENTS.values()
            if (listed := surveys(department.code, include_disabled=include_disabled))]


def department_of(code: str | None) -> Department | None:
    """The department of the survey with this current or earlier code."""
    survey = resolve(code)
    return DEPARTMENTS[survey.department] if survey else None


def department_label(code: str | None, lang: str = "en") -> str:
    """The name of the department of the survey with this current or earlier
    code, in `lang`; "" for anything else."""
    department = department_of(code)
    return department.label(lang) if department else ""


def id_field(code: str | None) -> IdField:
    """The ID field of the survey with this current or earlier code; the
    Frame ID for anything else, as everywhere before the registry."""
    survey = resolve(code)
    return ID_FIELDS[survey.id_field if survey else FRAME_ID]


def quarters(code: str | None) -> tuple[int, ...]:
    """The quarter numbers the enabled survey with this current code is
    collected in; all four for an annual filing or an unknown code, as before
    the registry. A survey not switched on yet has no quarter list here (its
    quarters may still be PENDING) and nothing asks for one."""
    survey = get(code)
    return survey.quarters if survey and survey.enabled and survey.quarters else ALL_QUARTERS


# What applies to establishments only — never to a social survey's units,
# whatever else it has (database.all_records, app.FRAME_MAP_TYPES, the
# comparison page's ISIC cross-check).

def uses_frame_map(code: str | None) -> bool:
    """Admin -> Frame ID map (old Frame ID -> new) applies to its records: an
    enabled survey with pages of its own whose units are establishments."""
    survey = get(code)
    return bool(survey and survey.enabled and survey.role == SURVEY and survey.establishments)


def aligns_column_names(code: str | None) -> bool:
    """Its database import's columns take its Excel upload's spelling
    (database._align_database_names): establishment data only."""
    survey = get(code)
    return bool(survey and survey.establishments)


def quarters_in_column_names(code: str | None) -> bool:
    """Its records keep each quarter in Q#_YYYY_ column names
    (Q3_2026_Total_Revenue), so reading them places, replaces and keeps
    quarters by those names (database.all_records): establishment data only.
    A social survey's person rows give the quarter as a value (LFS: its
    Quarter and Year columns), and none of that applies to them."""
    survey = get(code)
    return bool(survey and survey.establishments)


def annual_isic_source(code: str | None) -> str | None:
    """The reference survey whose annual ISIC filing its comparison page
    cross-checks (QES: AES, FDI: FIS); None for any other survey."""
    survey = get(code)
    return survey.annual_isic if survey and survey.establishments and survey.annual_isic else None


def renamed() -> dict[str, str]:
    """Current code -> its earlier code, for surveys whose database files
    were first created under the earlier one (FDI -> FISQ)."""
    return {s.code: s.old_codes[0] for s in SURVEYS if s.old_codes}
