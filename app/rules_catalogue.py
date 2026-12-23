"""Admin -> Data -> a survey -> Rules: every rule and check the app applies
to each survey today, for admins to read. View only: nothing here changes a
result, and Phase 6c (EXTENSION_PLAN.md) is where they become editable.

Each entry says what it checks, its threshold (when it is flagged), its
severity and whether it is on. The numbers come from the code that applies
them where it names them (AVG_COMPENSATION_MIN, GROWTH_FLAG_PCT, the LFS
rule registry); the 0.01 tolerances are written in the checks themselves.
tests/test_admin_rules.py checks QES-02 to QES-04 and FDI-01 to FDI-03
against the behaviour, and the LFS list against its registry.

QES and FDI checks have no severity of their own in the code: theirs is how
the page marks them — a "Flag — …" box or ⚑ (FLAG), a word or figure in red
(RED), or plain text (NOTE). LFS rules carry theirs (Error / Warning) in
domain/lfs/rules.py, with their own thresholds.

A survey with no entry here shows "No rules listed"; a test makes every
registered survey have one.
"""
from __future__ import annotations

from dataclasses import dataclass

from .calculations_fdi import GROWTH_FLAG_PCT
from .calculations_qes import AVG_COMPENSATION_MIN
from .domain.lfs import rules as lfs_rules

Text = tuple[str, str]  # (English, Arabic)

FLAG, RED, NOTE = "flag", "red", "note"
SEVERITIES: dict[str, Text] = {
    FLAG: ("Flag", "تنبيه"),
    RED: ("Shown in red", "يظهر بالأحمر"),
    NOTE: ("Note", "ملاحظة"),
    **lfs_rules.SEVERITY_LABELS,  # error, warning
}
CALC: Text = ("Calculations page", "صفحة الاحتساب")
COMPARE: Text = ("Comparison page", "صفحة المقارنة")
ON: Text = ("On", "مفعّلة")
OFF: Text = ("Off", "متوقفة")
DRAFT: Text = ("Draft", "مسودة")


@dataclass(frozen=True)
class Check:
    id: str
    name: Text
    checks: Text
    threshold: Text
    severity: str
    where: tuple[Text, ...]
    on: bool = True
    draft: bool = False


_TOLERANCE: Text = ("A difference of 0.01 or more", "فرق 0.01 أو أكثر")
_ISIC_NAME: Text = ("ISIC classification stability", "استقرار تصنيف ISIC4")
_ISIC_CHECKS: Text = ("The ISIC4 code or activity type differs from the last earlier quarter that has one.",
                      "رمز ISIC4 أو نوع النشاط يختلف عن آخر ربع سابق يتوفر فيه.")
_MINIMUM = f"{AVG_COMPENSATION_MIN:,}"
_PCT = f"{GROWTH_FLAG_PCT:g}"

QES = (
    Check("QES-01", ("Total compensation more than Total production", "إجمالي التعويضات أكبر من الإنتاج الإجمالي"),
          ("A quarter's total compensation is above 0 and more than its Total production.",
           "إجمالي تعويضات الربع أكبر من 0 وأكبر من الإنتاج الإجمالي للربع."),
          ("Compensation > Total production", "التعويضات > الإنتاج الإجمالي"), FLAG, (CALC, COMPARE)),
    Check("QES-02", ("Total production is 0", "الإنتاج الإجمالي يساوي 0"),
          ("The quarter produced nothing: its Total production is 0.",
           "لم ينتج الربع شيئاً: الإنتاج الإجمالي يساوي 0."),
          ("Between −0.01 and +0.01", "بين ‎−0.01 و‎+0.01"), FLAG, (CALC,)),
    Check("QES-03", ("Total production is negative", "الإنتاج الإجمالي سالب"),
          ("The quarter's Total production is below 0.", "الإنتاج الإجمالي للربع أقل من 0."),
          ("−0.01 or less", "‎−0.01 أو أقل"), FLAG, (CALC,)),
    Check("QES-04", ("Average compensation too low", "متوسط التعويضات منخفض"),
          ("Average compensation (Total compensation ÷ Employees ÷ 3) is below the minimum; also when no "
           "compensation or no employees were reported.",
           "متوسط التعويضات (إجمالي التعويضات ÷ عدد الموظفين ÷ 3) أقل من الحد الأدنى، وكذلك عند عدم الإبلاغ "
           "عن تعويضات أو عن موظفين."),
          (f"Less than {_MINIMUM} a month per employee", f"أقل من {_MINIMUM} شهرياً لكل موظف"), FLAG, (CALC,)),
    Check("QES-05", ("Value added status", "حالة القيمة المضافة"),
          ("The Status line says whether Value added is positive, negative or zero.",
           "يبيّن سطر الحالة ما إذا كانت القيمة المضافة موجبة أو سالبة أو صفراً."),
          ("Above, below or equal to 0", "أكبر من 0 أو أقل منه أو يساويه"), NOTE, (CALC,)),
    Check("QES-06", ("Inventory continuity", "استمرارية المخزون"),
          ("Each quarter's opening inventory equals the previous compared quarter's closing inventory.",
           "مخزون بداية كل ربع يساوي مخزون نهاية الربع السابق في المقارنة."),
          _TOLERANCE, RED, (COMPARE,)),
    Check("QES-07", _ISIC_NAME, _ISIC_CHECKS, ("Any change", "أي تغيير"), RED, (COMPARE,)),
    Check("QES-08", ("Value added, first to last quarter", "القيمة المضافة من أول ربع إلى آخر ربع"),
          ("The bar above the trend charts is red when Value added fell from the first to the last compared "
           "quarter, green when it did not.",
           "يظهر الشريط أعلى الرسوم البيانية باللون الأحمر عندما تنخفض القيمة المضافة من أول ربع إلى آخر ربع "
           "في المقارنة، وباللون الأخضر خلاف ذلك."),
          ("A fall (a change below 0)", "انخفاض (تغيّر أقل من 0)"), RED, (COMPARE,)),
)

FDI = (
    Check("FDI-01", ("Asset equation", "معادلة الأصول"),
          ("Calculated equity (Total assets − Total liabilities) equals Total equity in the form, for the quarter's "
           "own figures and for the previous period's (Prev); the quarter is Not balanced otherwise.",
           "حقوق الملكية المحتسبة (إجمالي الأصول − إجمالي المطلوبات) تساوي حقوق الملكية في الاستمارة، لأرقام "
           "الربع نفسه ولأرقام الفترة السابقة؛ وإلا فالربع غير متوازن."),
          _TOLERANCE, FLAG, (CALC,)),
    Check("FDI-02", ("Equity items 7.1 + 7.2 + 7.3", "بنود حقوق الملكية 7.1 + 7.2 + 7.3"),
          ("Items 7.1 + 7.2 + 7.3 add up to Total equity in the form, for the quarter and for Prev; the quarter "
           "is Not balanced otherwise.",
           "مجموع البنود 7.1 + 7.2 + 7.3 يساوي حقوق الملكية في الاستمارة، للربع وللفترة السابقة؛ وإلا فالربع "
           "غير متوازن."),
          _TOLERANCE, FLAG, (CALC,)),
    Check("FDI-03", (f"Growth rate ±{_PCT}%", f"معدل النمو ‎±{_PCT}%"),
          ("Each of the 5 reported figures (current and non-current assets, current and non-current liabilities, "
           "Total equity) against the previous selected quarter. No rate when the previous figure is 0.",
           "كل رقم من الأرقام الخمسة المبلغ عنها (الأصول المتداولة وغير المتداولة، والمطلوبات المتداولة وغير "
           "المتداولة، وحقوق الملكية) مقارنةً بالربع المختار السابق. لا يُحسب معدل عندما يكون الرقم السابق 0."),
          (f"−{_PCT}% or less, or +{_PCT}% or more", f"‎−{_PCT}% أو أقل، أو ‎+{_PCT}% أو أكثر"), FLAG, (COMPARE,)),
    Check("FDI-04", _ISIC_NAME, _ISIC_CHECKS, ("Any change", "أي تغيير"), RED, (COMPARE,)),
    Check("FDI-05", ("Total equity, first to last quarter", "حقوق الملكية من أول ربع إلى آخر ربع"),
          ("The bar under Asset equation comparison is red when Total equity changed from the first to the last "
           "compared quarter, green when it did not.",
           "يظهر الشريط أسفل جدول مقارنة معادلة الأصول باللون الأحمر عندما تتغيّر حقوق الملكية من أول ربع إلى "
           "آخر ربع في المقارنة، وباللون الأخضر خلاف ذلك."),
          ("A change of 0.01 or more", "تغيّر 0.01 أو أكثر"), RED, (COMPARE,)),
)

# The LFS registry's thresholds, written from its named constants (the rules without one: "—").
_L = lfs_rules
_LFS_THRESHOLDS: dict[str, Text] = {
    "LFS-A01": (f"Missing, or outside {_L.AGE_MIN}–{_L.AGE_MAX}", f"مفقود أو خارج {_L.AGE_MIN}–{_L.AGE_MAX}"),
    "LFS-A02": (f"Younger than {_L.HEAD_MIN_AGE}", f"أقل من {_L.HEAD_MIN_AGE}"),
    "LFS-A03": (f"Younger than {_L.SPOUSE_MIN_AGE}", f"أقل من {_L.SPOUSE_MIN_AGE}"),
    "LFS-A04": (f"Younger than {_L.DOMESTIC_WORKER_MIN_AGE}", f"أقل من {_L.DOMESTIC_WORKER_MIN_AGE}"),
    "LFS-R01": (f"A gap under {_L.PARENT_CHILD_MIN_GAP} years", f"فرق أقل من {_L.PARENT_CHILD_MIN_GAP} سنة"),
    "LFS-R02": (f"A gap under {_L.PARENT_CHILD_MIN_GAP} years", f"فرق أقل من {_L.PARENT_CHILD_MIN_GAP} سنة"),
    "LFS-Q02": (f"A rise of more than {_L.MAX_AGE_GAIN}", f"ارتفاع بأكثر من {_L.MAX_AGE_GAIN}"),
}


def _lfs_check(rule: lfs_rules.Rule) -> Check:
    quarters = lfs_rules.quarters_text(rule)
    return Check(rule.id, lfs_rules.GROUPS[rule.group], (rule.description_en, rule.description_ar),
                 _LFS_THRESHOLDS.get(rule.id, ("—", "—")), rule.severity,
                 ((f"Quarters {quarters}", f"الأرباع {quarters}"),), draft=rule.status == lfs_rules.DRAFT)


LFS = tuple(_lfs_check(r) for r in lfs_rules.RULES)

_REFERENCE_NOTE = ("No rules or checks of its own: {code} gives reference data (each Frame ID's annual ISIC4 codes). "
                   "They fed the ISIC cross-check on the {survey} Comparison page, which no page has shown since 2026-10-30.",
                   "لا توجد قواعد أو فحوصات خاصة به: يوفّر {code} بيانات مرجعية (رموز ISIC4 السنوية لكل رقم إطار). "
                   "كانت تُستخدم في مطابقة تصنيف ISIC4 في صفحة مقارنة {survey}، ولا تعرضها أي صفحة منذ 2026-10-30.")

CATALOGUE: dict[str, tuple[tuple[Check, ...], Text | None]] = {
    "QES": (QES, None),
    "FDI": (FDI, None),
    "AES": ((), tuple(s.format(code="AES", survey="QES") for s in _REFERENCE_NOTE)),
    "FIS": ((), tuple(s.format(code="FIS", survey="FDI") for s in _REFERENCE_NOTE)),
    "LFS": (LFS, ("LFS is not switched on yet. Every rule below is a draft, to be confirmed by Data Review.",
                  "لم يُفعَّل LFS بعد. جميع القواعد أدناه مسودات بانتظار اعتمادها من مراجعة البيانات.")),
}
NONE_LISTED: Text = ("No rules listed for this survey yet.", "لا توجد قواعد مدرجة لهذا المسح بعد.")


def for_survey(code: str, lang: str = "en") -> dict:
    """The Rules tab of survey `code`, in the page's language: {"rules": [row, ...], "note": str}."""
    i = 1 if lang == "ar" else 0
    checks, note = CATALOGUE.get(code.upper(), ((), NONE_LISTED))
    rows = [{"id": c.id, "name": c.name[i], "checks": c.checks[i], "threshold": c.threshold[i],
             "severity": c.severity, "severity_label": SEVERITIES[c.severity][i],
             "where": " · ".join(w[i] for w in c.where), "on": c.on, "on_label": (ON if c.on else OFF)[i],
             "draft": DRAFT[i] if c.draft else ""}
            for c in checks]
    return {"rules": rows, "note": note[i] if note else ""}
