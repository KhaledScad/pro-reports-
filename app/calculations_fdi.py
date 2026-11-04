"""
FDI (Foreign Direct Investment Survey) calculation engine — asset equation.

Column names follow the 20-10 variable list (app/survey_layouts.py); the
older names from the v45 JS port are still accepted after them. A database
quarter's four totals are its form codes; an Excel quarter's are the 20-10
names with current and non-current swapped (see _totals()):

  Total Assets       = CURR_AS_Q3_TOTAL + NCURR_AS_Q4_TOTAL
                       (Excel: Total_of _Non-Current_Assets + Total_of_Current_Assets)
  Total Liabilities  = CURR_LIAB_Q5_TOTAL + LNG_LIAB_Q6_TOTAL
                       (Excel: Total_of_Long-Term_Liabilities + Total_of_Current_Liabilities)
  Calculated Equity  = Total Assets - Total Liabilities
  Equation Diff      = Calculated Equity - Total_Equity (equity in form)
  Equity items check = (EQ_Q7_7_1 + 7.2_Paid-up_Capital_Stock + 7.3_Other_Equity) vs Total_Equity
"""
from __future__ import annotations

from .calc_common import text_val, num_val, get_periods, find_key

# Beginning-of-quarter / end-of-quarter asset-equation columns (بداية المدة /
# نهاية المدة): the same quarter's submission carries both an opening and a
# closing balance-sheet position, mirroring the "_Begining_Of_period" /
# "_End_of_period" suffix convention already used for QES's inventory fields.
# The main per-quarter calculation below reads the *_End_of_period column as
# its primary source (the closing/"as reported" position for the quarter),
# falling back to the old plain column name for any file that predates the
# begin/end split — so a quarter needs only the begin/end pair, not all three.
CURRENT_ASSETS_BEGIN = ["Current_Assets_Begining_Of_period", "Current_Assets_Beginning_Of_period", "Current_Assets_Start"]
CURRENT_ASSETS_END = ["Current_Assets_End_of_period", "Current_Assets_End"]
NON_CURRENT_ASSETS_BEGIN = ["Non_Current_Assets_Begining_Of_period", "Non_Current_Assets_Beginning_Of_period", "Non_Current_Assets_Start"]
NON_CURRENT_ASSETS_END = ["Non_Current_Assets_End_of_period", "Non_Current_Assets_End"]
TOTAL_ASSETS_FILE_BEGIN = ["Total_Assets_Begining_Of_period", "Total_Assets_Beginning_Of_period"]
TOTAL_ASSETS_FILE_END = ["Total_Assets_End_of_period"]
CURRENT_LIAB_BEGIN = ["Current_Liabilities_Begining_Of_period", "Current_Liabilities_Beginning_Of_period", "Current_Liabilities_Start"]
CURRENT_LIAB_END = ["Current_Liabilities_End_of_period", "Current_Liabilities_End"]
NON_CURRENT_LIAB_BEGIN = ["Non_Current_Liabilities_Begining_Of_period", "Non_Current_Liabilities_Beginning_Of_period",
                          "Total_of_Long_Term_Liabilities_Begining_Of_period", "Long_Term_Liabilities_Begining_Of_period",
                          "Non_Current_Liabilities_Start"]
NON_CURRENT_LIAB_END = ["Non_Current_Liabilities_End_of_period", "Non_Current_Liabilities_End",
                        "Total_of_Long_Term_Liabilities_End_of_period", "Long_Term_Liabilities_End_of_period"]
TOTAL_LIAB_FILE_BEGIN = ["Total_Liabilities_Begining_Of_period", "Total_Liabilities_Beginning_Of_period"]
TOTAL_LIAB_FILE_END = ["Total_Liabilities_End_of_period"]
EQUITY_IN_FORM_BEGIN = ["Equity_In_Form_Begining_Of_period", "Equity_In_Form_Beginning_Of_period",
                        "Equity_Form_Begining_Of_period", "Form_Equity_Begining_Of_period"]
EQUITY_IN_FORM_END = ["Equity_In_Form_End_of_period", "Equity_Form_End_of_period", "Form_Equity_End_of_period"]

# Primary per-quarter lookups (used by the main "Asset equation comparison"
# and "Equity details" tables): the 20-10 variable names first, then the
# End-of-period column, then the old plain column name, then the database
# view's form codes (CURR_AS_Q3_TOTAL = form section Q3's total, …).
CURRENT_ASSETS = ["Total_of_Current_Assets"] + CURRENT_ASSETS_END + ["Current_Assets", "CURR_AS_Q3_TOTAL"]
NON_CURRENT_ASSETS = ["Total_of_Non_Current_Assets"] + NON_CURRENT_ASSETS_END + ["Non_Current_Assets", "NCURR_AS_Q4_TOTAL"]
TOTAL_ASSETS_FILE = TOTAL_ASSETS_FILE_END + ["Total_Assets"]
CURRENT_LIAB = ["Total_of_Current_Liabilities"] + CURRENT_LIAB_END + ["Current_Liabilities", "CURR_LIAB_Q5_TOTAL"]
NON_CURRENT_LIAB = ["Total_of_Long_Term_Liabilities"] + NON_CURRENT_LIAB_END + [
    "Non_Current_Liabilities", "Long_Term_Liabilities", "NonCurrent_Liabilities", "LNG_LIAB_Q6_TOTAL"]
TOTAL_LIAB_FILE = TOTAL_LIAB_FILE_END + ["Total_Liabilities"]
EQUITY_IN_FORM = ["Total_Equity"] + EQUITY_IN_FORM_END + ["Equity_In_Form", "Equity_Form", "Form_Equity", "EQ_Q7_TOTAL"]
EQUITY_CALCULATED_FILE = ["Equity_Calculated", "Calculated_Equity"]
DIFFERENCE_FILE = ["Difference_In_Equation"]
PAID_UP_CAPITAL = ["7.2_Paid-up_Capital_Stock", "Equity_7_2", "EQ_Q7_7_2"]
OTHER_EQUITY = ["7.3_Other_Equity", "Equity_7_3", "EQ_Q7_7_3_VAL"]
EQUITY_7_1 = ["EQ_Q7_7_1", "Equity_7_1"]

# The database view's form codes for current assets, non-current assets,
# current liabilities and non-current liabilities: a quarter that has them
# is a database quarter (see _totals()).
DB_TOTALS = ("CURR_AS_Q3_TOTAL", "NCURR_AS_Q4_TOTAL", "CURR_LIAB_Q5_TOTAL", "LNG_LIAB_Q6_TOTAL")

# The previous period's figures as the quarter's own form reports them (the
# database view's *_PREV columns): the "Prev" side of the result panel, put
# through the same checks as the quarter's own figures. A figure the record
# has no column for stays None (shown as a dash), never 0.
PREV_COLUMNS = {
    "current_assets": ["CURR_AS_Q3_TOTAL_PREV"],
    "non_current_assets": ["NCURR_AS_Q4_TOTAL_PREV"],
    "current_liabilities": ["CURR_LIAB_Q5_TOTAL_PREV"],
    "non_current_liabilities": ["LNG_LIAB_Q6_TOTAL_PREV"],
    "equity_in_form": ["EQ_Q7_TOTAL_PREV"],
    "equity_7_1": ["EQ_Q7_7_1_PREV"],
    "equity_7_2": ["EQ_Q7_7_2_PREV"],
    "equity_7_3": ["EQ_Q7_7_3_VAL_PREV"],
}

# A quarter's reported figures (not its names, codes or statuses) — how the
# search tells which Frame ID reported a quarter when one licence number has
# several Frame IDs.
FIGURES = [CURRENT_ASSETS, NON_CURRENT_ASSETS, CURRENT_LIAB, NON_CURRENT_LIAB,
           EQUITY_IN_FORM, PAID_UP_CAPITAL, OTHER_EQUITY]


def _equation(current_assets, non_current_assets, current_liab, non_current_liab,
              equity_in_form, equity_7_1, equity_7_2, equity_7_3) -> dict:
    """Totals, the asset equation and the 7.1 + 7.2 + 7.3 check. A figure may
    be None (not in the file); whatever depends on it is None too, status
    included."""
    def total(*values):
        return None if None in values else sum(values)

    def minus(a, b):
        return None if a is None or b is None else a - b

    total_assets = total(current_assets, non_current_assets)
    total_liabilities = total(current_liab, non_current_liab)
    calculated_equity = minus(total_assets, total_liabilities)
    equation_difference = minus(calculated_equity, equity_in_form)
    # Form items 7.1 + 7.2 + 7.3 add up to the total equity (item 7).
    equity_items_total = total(equity_7_1, equity_7_2, equity_7_3)
    equity_items_difference = minus(equity_items_total, equity_in_form)

    eq_ok = None if equation_difference is None else abs(equation_difference) < 0.01
    items_ok = None if equity_items_difference is None else abs(equity_items_difference) < 0.01
    return {
        "current_assets": current_assets,
        "non_current_assets": non_current_assets,
        "total_assets": total_assets,
        "current_liabilities": current_liab,
        "non_current_liabilities": non_current_liab,
        "total_liabilities": total_liabilities,
        "calculated_equity": calculated_equity,
        "equity_in_form": equity_in_form,
        "equation_difference": equation_difference,
        "equity_7_1": equity_7_1, "equity_7_2": equity_7_2, "equity_7_3": equity_7_3,
        "equity_items_total": equity_items_total,
        "equity_items_difference": equity_items_difference,
        "equity_items_status": None if items_ok is None else "Correct" if items_ok else "Flag / review",
        "status": None if None in (eq_ok, items_ok) else "Balanced" if eq_ok and items_ok else "Not balanced",
    }


def _totals(row: dict, period: str) -> tuple[float, float, float, float]:
    """Current assets, non-current assets, current liabilities and non-current
    liabilities. A database quarter (one with the form codes) reads them as
    they are. The FDI Excel files carry current and non-current swapped, for
    assets and liabilities alike (2026-11-03): their Total_of_Current_Assets
    holds non-current assets, and so on. So an Excel quarter reads each
    current figure from the non-current column and the reverse. The *_PREV
    columns are not swapped (calc_fdi_prev)."""
    if find_key(row, period, DB_TOTALS):
        return tuple(num_val(row, period, [code]) for code in DB_TOTALS)
    return (num_val(row, period, NON_CURRENT_ASSETS), num_val(row, period, CURRENT_ASSETS),
            num_val(row, period, NON_CURRENT_LIAB), num_val(row, period, CURRENT_LIAB))


def calc_fdi_period(row: dict, period: str) -> dict:
    return {
        "period": period,
        **_equation(*_totals(row, period),
                    num_val(row, period, EQUITY_IN_FORM), num_val(row, period, EQUITY_7_1),
                    num_val(row, period, PAID_UP_CAPITAL), num_val(row, period, OTHER_EQUITY)),
        "total_assets_file": num_val(row, period, TOTAL_ASSETS_FILE),
        "total_liabilities_file": num_val(row, period, TOTAL_LIAB_FILE),
        "file_equity": num_val(row, period, EQUITY_CALCULATED_FILE),
        "equity_in_form_prev": _prev_val(row, period, PREV_COLUMNS["equity_in_form"]),
        "equity_7_3_prev": _prev_val(row, period, PREV_COLUMNS["equity_7_3"]),
        "establishment_name": text_val(row, period, ["ESTABLISHMENT_NAME"]),
        "prev": calc_fdi_prev(row, period),
    }


def calc_fdi_prev(row: dict, period: str) -> dict:
    """The previous period's figures as `period`'s form reports them, with the
    same totals and checks as the quarter's own. `in_file` is False when the
    record has none of the *_PREV columns for the quarter (every figure None)."""
    prev = {name: _prev_val(row, period, codes) for name, codes in PREV_COLUMNS.items()}
    in_file = any(v is not None for v in prev.values())
    # A form without item 7.1 counts it as 0, as for the quarter's own figures.
    if in_file and prev["equity_7_1"] is None and find_key(row, period, EQUITY_7_1) is None:
        prev["equity_7_1"] = 0.0
    return {
        **_equation(prev["current_assets"], prev["non_current_assets"], prev["current_liabilities"],
                    prev["non_current_liabilities"], prev["equity_in_form"], prev["equity_7_1"],
                    prev["equity_7_2"], prev["equity_7_3"]),
        "in_file": in_file,
    }


def _prev_val(row: dict, period: str, prev_codes: list[str]) -> float | None:
    """A previous-period (*_PREV) value, or None when the file has no such column."""
    return num_val(row, period, prev_codes) if find_key(row, period, prev_codes) else None


def _calc_asset_equation(row: dict, period: str, current_assets_keys, non_current_assets_keys,
                          total_assets_file_keys, current_liab_keys, non_current_liab_keys,
                          total_liab_file_keys, equity_in_form_keys) -> dict:
    current_assets = num_val(row, period, current_assets_keys)
    non_current_assets = num_val(row, period, non_current_assets_keys)
    total_assets_file = num_val(row, period, total_assets_file_keys)
    current_liab = num_val(row, period, current_liab_keys)
    non_current_liab = num_val(row, period, non_current_liab_keys)
    total_liab_file = num_val(row, period, total_liab_file_keys)
    equity_in_form = num_val(row, period, equity_in_form_keys)

    total_assets = current_assets + non_current_assets
    total_liabilities = current_liab + non_current_liab
    calculated_equity = total_assets - total_liabilities
    equation_difference = calculated_equity - equity_in_form

    return {
        "current_assets": current_assets,
        "non_current_assets": non_current_assets,
        "total_assets": total_assets,
        "total_assets_file": total_assets_file,
        "current_liabilities": current_liab,
        "non_current_liabilities": non_current_liab,
        "total_liabilities": total_liabilities,
        "total_liabilities_file": total_liab_file,
        "equity_in_form": equity_in_form,
        "calculated_equity": calculated_equity,
        "equation_difference": equation_difference,
        "status": "balanced" if abs(equation_difference) < 0.01 else "needs_review",
    }


def calc_fdi_period_movement(row: dict, period: str) -> dict | None:
    """Beginning-of-quarter vs end-of-quarter asset-equation position for the
    same quarter (بداية المدة / نهاية المدة) — the within-quarter movement,
    as distinct from the quarter-over-quarter comparison in calc_fdi().
    None when the file has no beginning-of-period totals for the quarter (the
    20-10 layout carries only the closing totals)."""
    begin_keys = (CURRENT_ASSETS_BEGIN, NON_CURRENT_ASSETS_BEGIN, CURRENT_LIAB_BEGIN,
                  NON_CURRENT_LIAB_BEGIN, EQUITY_IN_FORM_BEGIN)
    if not any(find_key(row, period, keys) for keys in begin_keys):
        return None
    begin = _calc_asset_equation(row, period, CURRENT_ASSETS_BEGIN, NON_CURRENT_ASSETS_BEGIN,
                                  TOTAL_ASSETS_FILE_BEGIN, CURRENT_LIAB_BEGIN, NON_CURRENT_LIAB_BEGIN,
                                  TOTAL_LIAB_FILE_BEGIN, EQUITY_IN_FORM_BEGIN)
    end = _calc_asset_equation(row, period, CURRENT_ASSETS_END, NON_CURRENT_ASSETS_END,
                                TOTAL_ASSETS_FILE_END, CURRENT_LIAB_END, NON_CURRENT_LIAB_END,
                                TOTAL_LIAB_FILE_END, EQUITY_IN_FORM_END)
    return {
        "period": period,
        "begin": begin,
        "end": end,
        "assets_change": end["total_assets"] - begin["total_assets"],
        "liabilities_change": end["total_liabilities"] - begin["total_liabilities"],
        "equity_change": end["calculated_equity"] - begin["calculated_equity"],
    }


# ---------------------------------------------------------------------
# Survey-form items from the 20-10 variable list (form sections Q3-Q6),
# each with the same item's previous-period value (the *_PREV column).
# Display-only: the totals above (CURR_AS_Q3_TOTAL, or an Excel quarter's Total_of_... columns) are read
# from their own columns — these items are only part of each total, so
# they are never summed into it. The 20-10 layout carries them for the two
# latest quarters only; the upload step gives them their quarter prefix.
# The database view carries items A-C (Q3, Q4) and A-B (Q5, Q6) instead,
# and paid-up capital's items D and E (7.2); an item shows only when the
# record has its column. Items the FDI form describes are labelled in its
# own wording; the rest keep "Item X".
# ---------------------------------------------------------------------
_TO_INVESTORS = ("Issued to foreign direct investors or non-resident fellow enterprises",
                 "على مستثمرين أجانب مباشرين أو مؤسسات زميلة غير مقيمة")
_TO_OTHERS = ("Issued to other non-residents and to residents", "على آخرين غير مقيمين وعلى مقيمين")
_FROM_INVESTORS = ("Issued from foreign direct investors or non-resident fellow enterprises",
                   "من مستثمرين أجانب مباشرين أو مؤسسات زميلة غير مقيمة")
_FROM_OTHERS = ("Issued from other non-residents and from residents", "من آخرين غير مقيمين ومن مقيمين")
FORM_ITEM_LABELS = {
    "CURR_AS_Q3_A": _TO_INVESTORS, "CURR_AS_Q3_B": _TO_OTHERS,
    "NCURR_AS_Q4_A": _TO_INVESTORS, "NCURR_AS_Q4_B": _TO_OTHERS,
    "CURR_LIAB_Q5A": _FROM_INVESTORS, "CURR_LIAB_Q5B": _FROM_OTHERS,
    "LNG_LIAB_Q6A": _FROM_INVESTORS, "LNG_LIAB_Q6B": _FROM_OTHERS,
    "EQ_Q7_7_2D": ("Common shares (incl. additional paid-up capital)", "أسهم عادية (تشمل رأس المال الإضافي المدفوع)"),
    "EQ_Q7_7_2E": ("Preferred shares", "أسهم ممتازة"),
}


def _items(*codes: tuple[str, ...]) -> list[tuple[str, str, list[str]]]:
    """One (letter, column, *other names for the same column) per item; the
    first name the record has is read, and its _PREV twin for the previous period."""
    items = []
    for letter, code, *other_names in codes:
        if code in FORM_ITEM_LABELS:
            en, ar = FORM_ITEM_LABELS[code]
            label_en, label_ar = f"{letter} — {en}", f"{letter} — {ar}"
        else:
            label_en, label_ar = f"Item {letter}", f"البند {letter}"
        items.append((label_en, label_ar, [code, *other_names]))
    return items


COMPONENT_GROUPS = [
    {
        "title_en": "Current assets — form items (Q3)",
        "title_ar": "الأصول المتداولة — بنود الاستمارة (Q3)",
        "components": _items(("A", "CURR_AS_Q3_A"), ("B", "CURR_AS_Q3_B"), ("C", "CURR_AS_Q3_C"),
                             ("D", "CURR_AS_Q3_D"), ("E", "CURR_AS_Q3_E")),
    },
    {
        "title_en": "Non-current assets — form items (Q4)",
        "title_ar": "الأصول غير المتداولة — بنود الاستمارة (Q4)",
        "components": _items(("A", "NCURR_AS_Q4_A"), ("B", "NCURR_AS_Q4_B"), ("C", "NCURR_AS_Q4_C"),
                             ("D", "NCURR_AS_Q4_D"), ("E", "NCURR_AS_Q4_E")),
    },
    {
        "title_en": "Current liabilities — form items (Q5)",
        "title_ar": "المطلوبات المتداولة — بنود الاستمارة (Q5)",
        "components": _items(("A", "CURR_LIAB_Q5A"), ("B", "CURR_LIAB_Q5B"), ("C", "CURR_LIAB_Q5C"),
                             ("D", "CURR_LIAB_Q5D")),
    },
    {
        "title_en": "Long-term liabilities — form items (Q6)",
        "title_ar": "المطلوبات طويلة الأجل — بنود الاستمارة (Q6)",
        "components": _items(("A", "LNG_LIAB_Q6A"), ("B", "LNG_LIAB_Q6B"), ("C", "LNG_LIAB_Q6C"),
                             ("D", "LNG_LIAB_Q6D")),
    },
    {
        "title_en": "Paid-up capital — form items (7.2)",
        "title_ar": "رأس المال المدفوع — بنود الاستمارة (7.2)",
        # Excel file name first, then the database view's (EQ_Q7_D / EQ_Q7_E).
        "components": _items(("D", "EQ_Q7_7_2D", "EQ_Q7_D"), ("E", "EQ_Q7_7_2E", "EQ_Q7_E")),
    },
]


def fdi_component_groups(row: dict, period: str, lang: str = "en") -> list[dict]:
    """Survey-form item breakdown for display alongside the main
    asset-equation calculation — read-only, not part of any formula above.
    Each item carries its previous-period value as `prev` (None if absent)."""
    groups = []
    for g in COMPONENT_GROUPS:
        items = []
        for label_en, label_ar, codes in g["components"]:
            if find_key(row, period, codes) is None:
                continue
            prev_codes = [f"{c}_PREV" for c in codes]
            prev = num_val(row, period, prev_codes) if find_key(row, period, prev_codes) else None
            items.append({"label": label_ar if lang == "ar" else label_en,
                          "value": num_val(row, period, codes), "prev": prev})
        if items:
            groups.append({"title": g["title_ar"] if lang == "ar" else g["title_en"], "rows": items})
    return groups


def available_periods(row: dict) -> list[str]:
    return get_periods(row)


def calc_fdi(row: dict, periods: list[str], mode: str = "single") -> dict:
    periods = [p for p in periods if p in get_periods(row)] or get_periods(row)
    calcs = [calc_fdi_period(row, p) for p in periods]
    if mode == "compare" and len(calcs) >= 2:
        return {"mode": "compare", "periods": periods, "calcs": calcs, "first": calcs[0], "last": calcs[-1]}
    return {"mode": "single", "periods": periods, "calcs": calcs, "first": calcs[0] if calcs else None}
