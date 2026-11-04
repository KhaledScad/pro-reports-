"""
Admin-only downloadable XLSX variable reference for QES and FDI.

Unlike `guide.html` (deliberately worded for end users, with no raw
spreadsheet column names), this file is FOR the people preparing the
upload spreadsheets — it lists every technical column name in the 20-10
variable list, the label auditors see for it in the tool, a description,
and whether it feeds the Calculation page, the Comparison page, or both.
Its last sheet shows the exact upload layout with dummy records under it.

Per-quarter columns carry the quarter in front (`Q3_2026_Total_Revenue`);
that convention, and how merged-file prefixes are handled on upload, is
noted once in the sheet header rather than on every row.
"""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .calculations_qes import DETAIL_GROUPS as QES_DETAIL_GROUPS
from .calculations_fdi import COMPONENT_GROUPS as FDI_COMPONENT_GROUPS
from .dummy_data import dummy_rows

HEADER_FILL = PatternFill(start_color="1F2937", end_color="1F2937", fill_type="solid")
HEADER_FONT = Font(color="FFFFFF", bold=True)
SECTION_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
SECTION_FONT = Font(bold=True, color="991B1B")
WRAP = Alignment(wrap_text=True, vertical="top")

COLUMNS = [
    "Section", "Technical column name(s)", "Label shown to auditors (EN)",
    "Label shown to auditors (AR)", "Description (EN)", "الوصف (AR)", "Used in",
]
COLUMN_WIDTHS = [22, 46, 26, 26, 58, 58, 16]

_NOT_USED_EN = "Kept with the record; not shown or used by the tool."
_NOT_USED_AR = "تُحفظ مع السجل؛ لا تعرضها الأداة ولا تستخدمها."

# Who's-who columns shared by both layouts (calc_common.record_meta(), auth.py).
ASSIGNMENT_ROWS = [
    ("Assignment", "Auditor_User_Name", "—", "—",
     "Login username of the auditor. A user whose Job is Auditor only sees records with their username here, in any quarter.",
     "اسم دخول المدقق. المستخدم الذي وظيفته مدقق يرى فقط السجلات التي تحمل اسم مستخدمه هنا، في أي ربع.", "Both"),
    ("Assignment", "ENUMERATOR_User_name", "—", "—",
     "Login username of the enumerator / Key Account Manager; the same per-quarter matching for that role.",
     "اسم دخول الباحث / مدير الحساب الرئيسي؛ بنفس المطابقة لكل ربع لهذا الدور.", "Both"),
    ("Assignment", "AUD_Supervisor_USER_Name", "Supervisor name", "اسم المشرف",
     "Username of the auditor's supervisor. A Supervisor sees records with their username here or in ENU_Supervisor_User_Name; the Record card shows this account's name from the account list.",
     "اسم مستخدم مشرف المدقق. يرى المشرف السجلات التي تحمل اسم مستخدمه هنا أو في ENU_Supervisor_User_Name؛ وتعرض بطاقة السجل اسم صاحب هذا الحساب من قائمة الحسابات.", "Both"),
    ("Assignment", "ENU_Supervisor_User_Name", "—", "—",
     "Username of the enumerator's supervisor; also gives that Supervisor access to the record.",
     "اسم مستخدم مشرف الباحث؛ يمنح هذا المشرف أيضاً صلاحية الوصول إلى السجل.", "Both"),
]

_ISIC_ROW = ("Identification", "ISIC4", "ISIC4", "ISIC4",
             "Four-digit ISIC classification code, shown on the Record card. Feeds the ISIC classification-stability check on the Comparison page.",
             "رمز التصنيف ISIC4 المكوّن من أربعة أرقام، يظهر في بطاقة السجل. يغذي فحص استقرار تصنيف ISIC4 في صفحة المقارنة.", "Both")
_STRATUM_ROW = ("Identification", "STRATUM", "Stratum", "الطبقة",
                "Sample stratum, shown on the Record card.", "طبقة العينة، تظهر في بطاقة السجل.", "Both")
_LICENCE_DESC_EN = ("Searchable from the License Number box and shown on the Record card. A search for any Frame ID "
                    "combines every Frame ID with the same number into one record, each quarter taken from the Frame ID "
                    "that reported it; the card lists them. The newest quarter's non-empty value is used.")
_LICENCE_DESC_AR = ("يمكن البحث به من خانة رقم الرخصة ويظهر في بطاقة السجل. البحث بأي رقم إطار يدمج كل أرقام الإطار "
                    "التي تحمل الرقم نفسه في سجل واحد، ويؤخذ كل ربع من رقم الإطار الذي أورده؛ وتعرضها البطاقة. "
                    "يُستخدم أحدث رقم غير فارغ من الأرباع.")

QES_IDENTIFICATION_ROWS = [
    ("Identification", "FRAME_ID", "Frame ID", "رقم الإطار",
     "Uniquely identifies the establishment, one row per Frame ID. Used to find every quarter's figures for it, and to search on the Calculation/Comparison pages.",
     "يحدد المنشأة بشكل فريد، صف واحد لكل رقم إطار. يُستخدم لاسترجاع أرقام كل ربع لها، وللبحث في صفحتي الاحتساب والمقارنة.", "Both"),
    ("Identification", "ESTABLISHMENT_NAME (the other quarter blocks' copies: Left_Right_ / Right_ / Right_Right_ESTABLISHMENT_NAME)",
     "Establishment", "المنشأة", "Establishment's display name.", "الاسم المعروض للمنشأة.", "Both"),
    ("Identification", "Licence_Number (the other quarter blocks' copies: Left_Right_ / Right_ / Right_Right_Licence_Number)",
     "License Number", "رقم الرخصة", _LICENCE_DESC_EN, _LICENCE_DESC_AR, "Both"),
    ("Identification", "YEAR, QUARTER", "—", "—",
     "Year and quarter of the block of columns. The three QES blocks labelled Q2_2026 (Q2_2026_ / Right_Q2_2026_ / Right_Right_Q2_2026_) hold each establishment's latest records in turn, so the tool reads these values for every record to tell which quarter each block holds (mostly Q2 2026, Q1 2026, Q4 2025). A block whose label is unique, such as Q3_2026_, is taken as labelled.",
     "السنة والربع لمجموعة الأعمدة. تحمل مجموعات QES الثلاث المسماة Q2_2026 (Q2_2026_ و Right_Q2_2026_ و Right_Right_Q2_2026_) أحدث سجلات كل منشأة بالتتابع، لذا تقرأ الأداة هذه القيم لكل سجل لتحديد الربع الذي تحمله كل مجموعة (غالباً الربع الثاني 2026 والربع الأول 2026 والربع الرابع 2025). أما المجموعة ذات التسمية الفريدة مثل Q3_2026_ فتؤخذ كما سُمّيت.", "Both"),
    _STRATUM_ROW,
    ("Identification", "REGION_ID, ADDRESS", "—", "—", _NOT_USED_EN, _NOT_USED_AR, "—"),
    ("Identification", "ACTIVITY_TYPE_EN, ACTIVITY_TYPE_AR", "Activity type", "نوع النشاط",
     "Free-text business activity as reported. Scanned for activity keywords (trade/industry/construction/transport, EN+AR) as a fallback classification signal alongside the ISIC4 code range.",
     "النشاط التجاري كنص حر كما ورد. يُفحص بحثاً عن كلمات مفتاحية للنشاط (تجارة/صناعة/إنشاءات/نقل، عربي وإنجليزي) كإشارة تصنيف احتياطية إلى جانب نطاق رمز ISIC4.",
     "Both"),
    ("Identification", "ISIC4", "ISIC4", "ISIC4",
     "Four-digit ISIC classification code. The first two digits drive automatic business-activity classification (Trade 45–47, Industry 10–33, Construction 41–43, Transport 49–53, else Other). Also feeds the ISIC classification-stability check on the Comparison page.",
     "رمز التصنيف ISIC4 المكوّن من أربعة أرقام. أول رقمين يحددان تصنيف النشاط تلقائياً (تجارة 45–47، صناعة 10–33، إنشاءات 41–43، نقل 49–53، وإلا أخرى). يغذي أيضاً فحص استقرار تصنيف ISIC4 في صفحة المقارنة.",
     "Both"),
    ("Identification", "ISIC4_DESC_EN, ISIC4_DESC_AR", "ISIC4 description", "وصف ISIC4",
     "Text description of the ISIC4 code. Also scanned for activity keywords as a fallback classification signal.",
     "وصف نصي لرمز ISIC4. يُفحص أيضاً بحثاً عن كلمات مفتاحية للنشاط كإشارة تصنيف احتياطية.", "Both"),
    ("Assignment", "AUDITOR_NAME_EN, AUDITOR_NAME_AR", "Auditor", "المدقق",
     "Auditor's name, shown on the Record card.", "اسم المدقق، يظهر في بطاقة السجل.", "Both"),
    ("Assignment", "ENUMERATOR_NAME_EN, ENUMERATOR_NAME_AR", "Enumerator", "الباحث",
     "Enumerator's name, shown on the Record card.", "اسم الباحث، يظهر في بطاقة السجل.", "Both"),
    *ASSIGNMENT_ROWS,
]

FDI_IDENTIFICATION_ROWS = [
    ("Identification", "FRAMEID (Right_FRAMEID, the merged copy, is ignored)", "Frame ID", "رقم الإطار",
     "Uniquely identifies the establishment, one row per Frame ID. Used to find every quarter's figures for it, and to search on the Calculation/Comparison pages.",
     "يحدد المنشأة بشكل فريد، صف واحد لكل رقم إطار. يُستخدم لاسترجاع أرقام كل ربع لها، وللبحث في صفحتي الاحتساب والمقارنة.", "Both"),
    ("Identification", "ESTABLISHMENT_NAME (second quarter's copy: Right_ESTABLISHMENT_NAME)",
     "Establishment", "المنشأة", "Establishment's display name.", "الاسم المعروض للمنشأة.", "Both"),
    ("Identification", "LICENSE_NUMBER (second quarter's copy: Right_LICENSE_NUMBER)",
     "License Number", "رقم الرخصة", _LICENCE_DESC_EN, _LICENCE_DESC_AR, "Both"),
    _STRATUM_ROW,
    ("Identification", "VISIT_STATUS_EN, VISIT_STATUS_AR", "Visit status", "حالة الزيارة",
     "Outcome of the quarter's visit, shown on the Record card.", "نتيجة زيارة الربع، تظهر في بطاقة السجل.", "Both"),
    _ISIC_ROW,
    ("Identification", "ISIC4_DESC_EN, ISIC4_DESC_AR", "—", "—", _NOT_USED_EN, _NOT_USED_AR, "—"),
    ("Assignment", "AUDITOR_NAME (appears twice in each quarter; either copy works)", "Auditor", "المدقق",
     "Auditor's name, shown on the Record card.", "اسم المدقق، يظهر في بطاقة السجل.", "Both"),
    ("Assignment", "ENUMERATOR_NAME", "Enumerator", "الباحث",
     "Enumerator's name, shown on the Record card.", "اسم الباحث، يظهر في بطاقة السجل.", "Both"),
    *ASSIGNMENT_ROWS,
]

QES_ROWS = [
    ("Revenue, expenses & cost of goods", "Total_Revenue", "Revenue", "الإيرادات",
     "Total revenue for the quarter. Feeds Total production, Profit, Profit %.",
     "إجمالي الإيرادات خلال الربع. يغذي الإنتاج الإجمالي، الربح، ونسبة الربح.", "Both"),
    ("Revenue, expenses & cost of goods", "Total_Expenses", "Expenditure", "المصروفات",
     "Total expenses for the quarter. Feeds Profit. For Trade it already includes the net purchases (Raw material) — the Trade Profit formula backs them out again to avoid double-counting.",
     "إجمالي المصروفات خلال الربع. يغذي الربح. بالنسبة للتجارة، يتضمن أصلاً صافي المشتريات (المواد الأولية) — وتطرحها معادلة ربح التجارة مرة أخرى لتفادي احتسابها مرتين.", "Both"),
    ("Revenue, expenses & cost of goods", "Operations_Cost", "Operations cost", "المصاريف التشغيلية",
     "Feeds Intermediate consumption: Operations cost + Banking charges + Raw material for Industry, Operations cost + Banking charges for every other activity. When empty but IC is given, it is worked out as IC − Banking charges (− Raw material for Industry).",
     "يغذي الاستهلاك الوسيط: المصاريف التشغيلية + العمولات البنكية + المواد الأولية للصناعة، والمصاريف التشغيلية + العمولات البنكية لكل نشاط آخر. وإذا كان فارغاً مع وجود IC، يُحتسب = IC − العمولات البنكية (− المواد الأولية للصناعة).", "Both"),
    ("Revenue, expenses & cost of goods", "RAW_Material", "Raw material", "المواد الأولية",
     "For Industry: raw material used in production — feeds Intermediate consumption. For Trade: net purchases for resale — feeds Total production and Profit. Not used for Construction/Transport/Other.",
     "للصناعة: المواد الأولية المستخدمة في الإنتاج — تغذي الاستهلاك الوسيط. للتجارة: صافي المشتريات لغرض إعادة البيع — تغذي الإنتاج الإجمالي والربح. لا تُستخدم للإنشاءات/النقل/أخرى.", "Both"),
    ("Revenue, expenses & cost of goods", "Total_Finished_Goods_Begining_Of_period",
     "Inventory start", "المخزون، أول المدة",
     "Combined finished-goods + work-in-progress inventory value at the start of the quarter (Industry; Trade only when its resale-goods columns are empty). Feeds Total production; checked against the previous quarter's Inventory end in the Inventory continuity check.",
     "قيمة مخزون البضاعة التامة وغير التامة الصنع مجتمعة في بداية الربع (للصناعة؛ وللتجارة فقط إذا كان عمودا بضاعة إعادة البيع فارغين). يغذي الإنتاج الإجمالي؛ ويُقارَن بمخزون آخر المدة للربع السابق في فحص استمرارية المخزون.", "Both"),
    ("Revenue, expenses & cost of goods", "Total_Finished_Goods_End_of_period",
     "Inventory end", "المخزون، آخر المدة",
     "Same as Inventory start, at the close of the quarter.",
     "نفس مخزون أول المدة، في نهاية الربع.", "Both"),
    ("Revenue, expenses & cost of goods", "T_5_OPENING_INVENTORY_TRADE",
     "Inventory start (Trade)", "المخزون، أول المدة (التجارة)",
     "Trade's inventory of goods for resale at the start of the quarter. Feeds Trade's Total production.",
     "مخزون بضاعة إعادة البيع للتجارة في بداية الربع. يغذي الإنتاج الإجمالي للتجارة.", "Both"),
    ("Revenue, expenses & cost of goods", "T_5_CLSOING_INVENTORY_TRADE",
     "Inventory end (Trade)", "المخزون، آخر المدة (التجارة)",
     "Trade's inventory of goods for resale at the close of the quarter (\"CLSOING\" as spelt in the file).",
     "مخزون بضاعة إعادة البيع للتجارة في نهاية الربع (CLSOING كما وردت في الملف).", "Both"),
    ("Revenue, expenses & cost of goods", "IC", "Intermediate consumption (as reported)", "الاستهلاك الوسيط (كما ورد)",
     "If present and non-zero, used directly instead of the activity's formula (for Industry it always equals Operations cost + Bank charges + Raw material in the 20-10 data).",
     "إذا وُجدت وكانت غير صفرية، تُستخدم مباشرة بدلاً من معادلة النشاط (للصناعة تساوي دائماً المصاريف التشغيلية + العمولات البنكية + المواد الأولية في بيانات 20-10).", "Both"),
    ("Revenue, expenses & cost of goods", "Banking_Charges", "Banking Charges", "العمولات البنكية",
     "Feeds Intermediate consumption for every activity (Operations cost + Banking charges, + Raw material for Industry); also shown in the Expense details.",
     "يغذي الاستهلاك الوسيط لكل الأنشطة (المصاريف التشغيلية + العمولات البنكية، + المواد الأولية للصناعة)؛ ويظهر أيضاً في تفاصيل المصروفات.", "Both"),
    ("Revenue, expenses & cost of goods", "FUND_FOR_RESEARCH", "—", "—", _NOT_USED_EN, _NOT_USED_AR, "—"),
    ("Employment", "Employee_Salary", "Total compensation", "إجمالي التعويضات",
     "Total employee compensation for the quarter. Feeds Average compensation (÷ Employees ÷ 3). Flagged when it is more than Total production.",
     "إجمالي تعويضات الموظفين خلال الربع. يغذي متوسط التعويضات (÷ عدد الموظفين ÷ 3). يُشار إليه بتنبيه عندما يكون أكبر من الإنتاج الإجمالي.", "Both"),
    ("Employment", "TOTAL_EMPLOYEES", "Employees", "عدد الموظفين",
     "Headcount for the quarter. Feeds Average compensation; also shown in the Employee comparison table with the period-over-period change (count and %).",
     "عدد الموظفين خلال الربع. يغذي متوسط التعويضات؛ ويظهر أيضاً في جدول مقارنة الموظفين مع التغيّر بين الفترات (بالعدد والنسبة).", "Both"),
    ("Comments", "Comment_Revenue", "Revenue comment", "ملاحظة الإيرادات",
     "Free-text auditor note shown alongside the revenue figure.", "ملاحظة نصية من المدقق تظهر بجانب رقم الإيرادات.", "Calculation"),
    ("Comments", "Comment_Expense", "Expense comment", "ملاحظة المصروفات",
     "Free-text auditor note shown alongside the expenditure figure.", "ملاحظة نصية من المدقق تظهر بجانب رقم المصروفات.", "Calculation"),
    ("Comments", "Comment_Inventory", "Inventory comment", "ملاحظة المخزون",
     "Free-text auditor note shown alongside the inventory figures.", "ملاحظة نصية من المدقق تظهر بجانب أرقام المخزون.", "Calculation"),
]

FDI_ROWS = [
    ("Assets", "CURR_AS_Q3_TOTAL (database) / Total_of _Non-Current_Assets (Excel)", "Current assets", "الأصول المتداولة",
     "Total current assets at the end of the quarter. Feeds Total assets. A database quarter reads CURR_AS_Q3_TOTAL. An Excel quarter reads Total_of _Non-Current_Assets: the FDI Excel files carry current and non-current swapped. In the 20-10 layout the Q1 2026 copy of Total_of _Non-Current_Assets has no quarter prefix; the tool attaches it to Q1 2026 by its position.",
     "إجمالي الأصول المتداولة في نهاية الربع. يغذي إجمالي الأصول. يُقرأ ربع قاعدة البيانات من CURR_AS_Q3_TOTAL، وربع Excel من Total_of _Non-Current_Assets: لأن ملفات Excel لمسح FDI تحمل المتداولة وغير المتداولة بالعكس. في تخطيط 20-10 نسخة الربع الأول 2026 من Total_of _Non-Current_Assets بلا بادئة الربع؛ تنسبها الأداة إلى الربع الأول 2026 حسب موقعها.", "Both"),
    ("Assets", "NCURR_AS_Q4_TOTAL (database) / Total_of_Current_Assets (Excel)", "Non-current assets", "الأصول غير المتداولة",
     "Total non-current assets (property, equipment, ...). Feeds Total assets. A database quarter reads NCURR_AS_Q4_TOTAL. An Excel quarter reads Total_of_Current_Assets: the FDI Excel files carry current and non-current swapped.",
     "إجمالي الأصول غير المتداولة (ممتلكات، معدات، ...). يغذي إجمالي الأصول. يُقرأ ربع قاعدة البيانات من NCURR_AS_Q4_TOTAL، وربع Excel من Total_of_Current_Assets: لأن ملفات Excel لمسح FDI تحمل المتداولة وغير المتداولة بالعكس.", "Both"),
    ("Liabilities", "CURR_LIAB_Q5_TOTAL (database) / Total_of_Long-Term_Liabilities (Excel)", "Current liabilities", "المطلوبات المتداولة",
     "Obligations due within the year. Feeds Total liabilities. A database quarter reads CURR_LIAB_Q5_TOTAL. An Excel quarter reads Total_of_Long-Term_Liabilities: the FDI Excel files carry current and non-current swapped.",
     "الالتزامات المستحقة خلال السنة. يغذي إجمالي المطلوبات. يُقرأ ربع قاعدة البيانات من CURR_LIAB_Q5_TOTAL، وربع Excel من Total_of_Long-Term_Liabilities: لأن ملفات Excel لمسح FDI تحمل المتداولة وغير المتداولة بالعكس.", "Both"),
    ("Liabilities", "LNG_LIAB_Q6_TOTAL (database) / Total_of_Current_Liabilities (Excel)", "Non-current liabilities", "المطلوبات غير المتداولة",
     "Long-term liabilities. Feeds Total liabilities. A database quarter reads LNG_LIAB_Q6_TOTAL. An Excel quarter reads Total_of_Current_Liabilities: the FDI Excel files carry current and non-current swapped.",
     "المطلوبات طويلة الأجل. يغذي إجمالي المطلوبات. يُقرأ ربع قاعدة البيانات من LNG_LIAB_Q6_TOTAL، وربع Excel من Total_of_Current_Liabilities: لأن ملفات Excel لمسح FDI تحمل المتداولة وغير المتداولة بالعكس.", "Both"),
    ("Equity", "Total_Equity", "Equity in form", "حقوق الملكية في الاستمارة",
     "Total equity as reported in the form: the figure Calculated equity (Total assets − Total liabilities) is checked against.",
     "إجمالي حقوق الملكية كما ورد في الاستمارة: الرقم الذي تُقارن به حقوق الملكية المحتسبة (إجمالي الأصول − إجمالي المطلوبات).", "Both"),
    ("Equity", "EQ_Q7_7_1", "7.1 Head Office", "7.1 حساب المركز الرئيسي/ الشركة الأم",
     "Equity item 7.1. Together with 7.2 and 7.3 it should add up to Total_Equity (the 7.1 + 7.2 + 7.3 check).",
     "بند حقوق الملكية 7.1. يجب أن يساوي مع البندين 7.2 و7.3 إجمالي حقوق الملكية (فحص 7.1 + 7.2 + 7.3).", "Both"),
    ("Equity", "7.2_Paid-up _Capital_Stock", "7.2 Paid-up capital", "7.2 رأس المال المدفوع",
     "Paid-up capital. See 7.1.", "رأس المال المدفوع. انظر 7.1.", "Both"),
    ("Equity", "7.3_Other_Equity (or EQ_Q7_7_3_VAL)", "7.3 Other equity", "7.3 حقوق الملكية الأخرى",
     "Other equity. See 7.1.", "حقوق الملكية الأخرى. انظر 7.1.", "Both"),
    ("Previous period",
     "CURR_AS_Q3_TOTAL_PREV, NCURR_AS_Q4_TOTAL_PREV, CURR_LIAB_Q5_TOTAL_PREV, LNG_LIAB_Q6_TOTAL_PREV, "
     "EQ_Q7_TOTAL_PREV, EQ_Q7_7_1_PREV, EQ_Q7_7_2_PREV, EQ_Q7_7_3_VAL_PREV",
     "Prev", "الفترة السابقة",
     "The previous period's figures as the quarter's own form reports them. The calculation page shows them in the Prev column, beside the quarter's own (Current), with the same totals, checks and status; a column the file lacks shows as a dash. EQ_Q7_TOTAL_PREV and EQ_Q7_7_3_VAL_PREV are also shown under Equity in form and 7.3 on the comparison page.",
     "أرقام الفترة السابقة كما وردت في استمارة الربع نفسه. تعرضها صفحة الاحتساب في عمود الفترة السابقة، بجانب أرقام الربع نفسه (الفترة الحالية)، بنفس الإجماليات والفحوصات والحالة؛ ويظهر العمود غير الموجود في الملف كشرطة. ويظهر EQ_Q7_TOTAL_PREV وEQ_Q7_7_3_VAL_PREV أيضاً تحت حقوق الملكية في الاستمارة و7.3 في صفحة المقارنة.", "Both"),
    ("Older column names (still accepted)",
     "Current_Assets, Non_Current_Assets, Current_Liabilities, Non_Current_Liabilities, Equity_In_Form, Equity_7_1, Equity_7_2, Equity_7_3 — and their _End_of_period / _Begining_Of_period forms",
     "—", "—",
     "Read only when the 20-10 name is missing, so files in the earlier layout still work. The _Begining_Of_period forms also switch on the Beginning vs end of period table.",
     "تُقرأ فقط عند غياب اسم 20-10، لتبقى الملفات بالتخطيط السابق صالحة. كما تُفعّل صيغ بداية المدة جدول بداية المدة مقابل نهاية المدة.", "Both"),
]

# Every variable on the FDI survey form, in form order and in the form's own
# wording (database view names). Sections 3-7 are the financial data: each of
# those items also comes as {name}_PREV, the same item for the previous quarter.
FORM_COLUMNS = [
    "Section", "Variable (and its previous-quarter twin)", "Form item (EN)",
    "Form item (AR)", "Description (EN)", "الوصف (AR)", "Used in",
]


def _with_prev(*names: str) -> str:
    return " / ".join(names) + f"  (previous quarter: {names[-1]}_PREV)"


_FDI_INVESTORS_EN = ("foreign direct investors (shareholders with more than 10%, or the parent company of a "
                     "foreign branch company) or non-resident fellow enterprises")
_FDI_INVESTORS_AR = ("مستثمرين أجانب مباشرين (المساهمين بأكثر من 10% أو الشركة الأم لفروع الشركات الأجنبية) "
                     "أو مؤسسات زميلة غير مقيمة")
_PART_OF_EN = "Part of item {n}; shown, with its previous-quarter value, in the form-item breakdown."
_PART_OF_AR = "جزء من البند {n}؛ يظهر مع قيمته للربع السابق في تفصيل بنود الاستمارة."
_THIRTY_EN = ("Form rule: flag a change of more than 30% up or down from the previous quarter — the Comparison "
              "page's ±30% flag.")
_THIRTY_AR = "قاعدة الاستمارة: تنبيه عند تغيّر يزيد على 30% ارتفاعاً أو انخفاضاً عن الربع السابق — وهو تنبيه ±30% في صفحة المقارنة."
_NOT_USED_FORM_EN = "Not in the Excel upload file; not used by the tool."
_NOT_USED_FORM_AR = "غير موجود في ملف Excel المرفوع؛ لا تستخدمه الأداة."

FDI_FORM_ROWS = [
    ("2. Ownership", "OWNER_ALL_TOT", "2.3 Total shares in capital (residents + non-residents)",
     "2.3 مجموع الأسهم في رأس المال (للمقيمين وغير المقيمين)",
     "Total of the shareholdings in the capital, residents plus non-residents. Form rule: OWNER_ALL_TOT = 100%. "
     + _NOT_USED_FORM_EN,
     "مجموع الأسهم في رأس المال للمقيمين وغير المقيمين. قاعدة الاستمارة: OWNER_ALL_TOT = 100%. " + _NOT_USED_FORM_AR, "—"),

    ("3. Current assets", _with_prev("CURR_AS_Q3_TOTAL"), "3 Total of current assets", "3 مجموع الأصول المتداولة",
     f"Total current assets at the end of the quarter; feeds Total assets. {_THIRTY_EN} "
     "Read for a database quarter. An Excel quarter reads this total from the 20-10 Excel file's Total_of _Non-Current_Assets: the FDI Excel files carry current and non-current swapped.",
     f"إجمالي الأصول المتداولة في نهاية الربع؛ يغذي إجمالي الأصول. {_THIRTY_AR} يُقرأ لربع قاعدة البيانات. أما ربع Excel فيُقرأ هذا الإجمالي من Total_of _Non-Current_Assets في ملف Excel 20-10: لأن ملفات Excel لمسح FDI تحمل المتداولة وغير المتداولة بالعكس.",
     "Both"),
    ("3. Current assets", _with_prev("CURR_AS_Q3_A"),
     "A Current assets issued to foreign direct investors or to non-resident fellow enterprises",
     "A أصول متداولة على مستثمرين أجانب مباشرين أو مؤسسات زميلة غير مقيمة",
     f"Current assets issued to {_FDI_INVESTORS_EN}. " + _PART_OF_EN.format(n=3),
     f"أصول متداولة على {_FDI_INVESTORS_AR}. " + _PART_OF_AR.format(n=3), "Both"),
    ("3. Current assets", _with_prev("CURR_AS_Q3_B"),
     "B Current assets issued to other non-residents, and to residents",
     "B أصول متداولة على آخرين غير مقيمين وأصول متداولة على مقيمين",
     "Current assets issued to other non-residents, and current assets issued to residents. " + _PART_OF_EN.format(n=3),
     "أصول متداولة على آخرين غير مقيمين وأصول متداولة على مقيمين. " + _PART_OF_AR.format(n=3), "Both"),

    ("4. Non-current assets", _with_prev("NCURR_AS_Q4_TOTAL"), "4 Total of non-current assets", "4 مجموع الأصول غير المتداولة",
     f"Total non-current assets at the end of the quarter; feeds Total assets. {_THIRTY_EN} "
     "Read for a database quarter. An Excel quarter reads this total from the 20-10 Excel file's Total_of_Current_Assets: the FDI Excel files carry current and non-current swapped.",
     f"إجمالي الأصول غير المتداولة في نهاية الربع؛ يغذي إجمالي الأصول. {_THIRTY_AR} يُقرأ لربع قاعدة البيانات. أما ربع Excel فيُقرأ هذا الإجمالي من Total_of_Current_Assets في ملف Excel 20-10: لأن ملفات Excel لمسح FDI تحمل المتداولة وغير المتداولة بالعكس.",
     "Both"),
    ("4. Non-current assets", _with_prev("NCURR_AS_Q4_A"),
     "A Non-current assets issued to foreign direct investors or to non-resident fellow enterprises",
     "A أصول غير متداولة على مستثمرين أجانب مباشرين أو مؤسسات زميلة غير مقيمة",
     f"Non-current assets issued to {_FDI_INVESTORS_EN}. " + _PART_OF_EN.format(n=4),
     f"أصول غير متداولة على {_FDI_INVESTORS_AR}. " + _PART_OF_AR.format(n=4), "Both"),
    ("4. Non-current assets", _with_prev("NCURR_AS_Q4_B"),
     "B Non-current assets issued to other non-residents, and to residents",
     "B أصول غير متداولة على آخرين غير مقيمين وأصول غير متداولة على مقيمين",
     "Non-current assets issued to other non-residents, and non-current assets issued to residents. " + _PART_OF_EN.format(n=4),
     "أصول غير متداولة على آخرين غير مقيمين وأصول غير متداولة على مقيمين. " + _PART_OF_AR.format(n=4), "Both"),

    ("5. Current liabilities", _with_prev("CURR_LIAB_Q5_TOTAL"), "5 Total of current liabilities", "5 مجموع المطلوبات المتداولة",
     f"Total current liabilities at the end of the quarter; feeds Total liabilities. {_THIRTY_EN} "
     "Read for a database quarter. An Excel quarter reads this total from the 20-10 Excel file's Total_of_Long-Term_Liabilities: the FDI Excel files carry current and non-current swapped.",
     f"إجمالي المطلوبات المتداولة في نهاية الربع؛ يغذي إجمالي المطلوبات. {_THIRTY_AR} يُقرأ لربع قاعدة البيانات. أما ربع Excel فيُقرأ هذا الإجمالي من Total_of_Long-Term_Liabilities في ملف Excel 20-10: لأن ملفات Excel لمسح FDI تحمل المتداولة وغير المتداولة بالعكس.",
     "Both"),
    ("5. Current liabilities", _with_prev("CURR_LIAB_Q5A"),
     "A Current liabilities issued from foreign direct investors or from non-resident fellow enterprises",
     "A مطلوبات متداولة من مستثمرين أجانب مباشرين أو مؤسسات زميلة غير مقيمة",
     f"Current liabilities issued from {_FDI_INVESTORS_EN}. " + _PART_OF_EN.format(n=5),
     f"مطلوبات متداولة من {_FDI_INVESTORS_AR}. " + _PART_OF_AR.format(n=5), "Both"),
    ("5. Current liabilities", _with_prev("CURR_LIAB_Q5B"),
     "B Current liabilities issued from other non-residents, and from residents",
     "B مطلوبات متداولة من آخرين غير مقيمين ومطلوبات متداولة من مقيمين",
     "Current liabilities issued from other non-residents, and current liabilities issued from residents. " + _PART_OF_EN.format(n=5),
     "مطلوبات متداولة من آخرين غير مقيمين ومطلوبات متداولة من مقيمين. " + _PART_OF_AR.format(n=5), "Both"),

    ("6. Long-term liabilities", _with_prev("LNG_LIAB_Q6_TOTAL"), "6 Total of long-term liabilities", "6 مجموع المطلوبات غير المتداولة",
     f"Total long-term liabilities at the end of the quarter; feeds Total liabilities. {_THIRTY_EN} "
     "Read for a database quarter. An Excel quarter reads this total from the 20-10 Excel file's Total_of_Current_Liabilities: the FDI Excel files carry current and non-current swapped.",
     f"إجمالي المطلوبات غير المتداولة في نهاية الربع؛ يغذي إجمالي المطلوبات. {_THIRTY_AR} يُقرأ لربع قاعدة البيانات. أما ربع Excel فيُقرأ هذا الإجمالي من Total_of_Current_Liabilities في ملف Excel 20-10: لأن ملفات Excel لمسح FDI تحمل المتداولة وغير المتداولة بالعكس.",
     "Both"),
    ("6. Long-term liabilities", _with_prev("LNG_LIAB_Q6A"),
     "A Long-term liabilities issued from foreign direct investors or from non-resident fellow enterprises",
     "A مطلوبات غير متداولة من مستثمرين أجانب مباشرين أو مؤسسات زميلة غير مقيمة",
     f"Long-term liabilities issued from {_FDI_INVESTORS_EN}. " + _PART_OF_EN.format(n=6),
     f"مطلوبات غير متداولة من {_FDI_INVESTORS_AR}. " + _PART_OF_AR.format(n=6), "Both"),
    ("6. Long-term liabilities", _with_prev("LNG_LIAB_Q6B"),
     "B Long-term liabilities issued from other non-residents, and from residents",
     "B مطلوبات غير متداولة من آخرين غير مقيمين ومطلوبات غير متداولة من مقيمين",
     "Long-term liabilities issued from other non-residents, and long-term liabilities issued from residents. " + _PART_OF_EN.format(n=6),
     "مطلوبات غير متداولة من آخرين غير مقيمين ومطلوبات غير متداولة من مقيمين. " + _PART_OF_AR.format(n=6), "Both"),

    ("7. Equity", _with_prev("EQ_Q7_TOTAL"), "7 Total equity", "7 مجموع حقوق الملكية",
     f"Total equity as reported: the figure both checks compare against. {_THIRTY_EN} Form rule: "
     "CURR_AS_Q3_TOTAL + NCURR_AS_Q4_TOTAL = CURR_LIAB_Q5_TOTAL + LNG_LIAB_Q6_TOTAL + EQ_Q7_TOTAL — the tool's "
     "asset equation (Calculated equity − Equity in form). The tool also checks 7.1 + 7.2 + 7.3 = 7. "
     "In the 20-10 Excel file: Total_Equity.",
     f"إجمالي حقوق الملكية كما ورد: الرقم الذي يُقارَن به كلا الفحصين. {_THIRTY_AR} قاعدة الاستمارة: "
     "CURR_AS_Q3_TOTAL + NCURR_AS_Q4_TOTAL = CURR_LIAB_Q5_TOTAL + LNG_LIAB_Q6_TOTAL + EQ_Q7_TOTAL — وهي معادلة "
     "الأصول في الأداة (حقوق الملكية المحتسبة − حقوق الملكية في الاستمارة). وتفحص الأداة أيضاً 7.1 + 7.2 + 7.3 = 7. "
     "في ملف Excel 20-10: Total_Equity.", "Both"),
    ("7. Equity", _with_prev("EQ_Q7_7_1"), "7.1 Head office / home office account (for foreign branch companies)",
     "7.1 حساب المركز الرئيسي / الشركة الأم (لفروع الشركات الأجنبية)",
     "Head office / home office account of a foreign branch company. Form rule: if the establishment is a foreign "
     "branch, there must be a value here (the tool does not check this rule). Feeds the 7.1 + 7.2 + 7.3 check.",
     "حساب المركز الرئيسي / الشركة الأم لفرع شركة أجنبية. قاعدة الاستمارة: إذا كانت المنشأة فرعاً أجنبياً فيجب أن "
     "تكون هنا قيمة (لا تفحص الأداة هذه القاعدة). يغذي فحص 7.1 + 7.2 + 7.3.", "Both"),
    ("7. Equity", _with_prev("EQ_Q7_7_2"), "7.2 Paid-up capital stock", "7.2 رأس المال المدفوع",
     "Paid-up capital stock; items D and E below make it up. Feeds the 7.1 + 7.2 + 7.3 check. "
     "In the 20-10 Excel file: 7.2_Paid-up _Capital_Stock.",
     "رأس المال المدفوع؛ ويتكوّن من البندين D وE أدناه. يغذي فحص 7.1 + 7.2 + 7.3. في ملف Excel 20-10: 7.2_Paid-up _Capital_Stock.",
     "Both"),
    ("7. Equity", _with_prev("EQ_Q7_D"), "D Common shares (including additional paid-up capital)",
     "D أسهم عادية (تشمل رأس المال الإضافي المدفوع)",
     "Part of 7.2; shown, with its previous-quarter value, in the form-item breakdown. In the Excel file: EQ_Q7_7_2D (previous quarter: EQ_Q7_7_2D_PREV).",
     "جزء من البند 7.2؛ يظهر مع قيمته للربع السابق في تفصيل بنود الاستمارة. في ملف Excel: EQ_Q7_7_2D (الربع السابق: EQ_Q7_7_2D_PREV).",
     "Both"),
    ("7. Equity", _with_prev("EQ_Q7_E"), "E Preferred shares (if any)", "E أسهم ممتازة (إن وجدت)",
     "Part of 7.2; shown, with its previous-quarter value, in the form-item breakdown. In the Excel file: EQ_Q7_7_2E (previous quarter: EQ_Q7_7_2E_PREV).",
     "جزء من البند 7.2؛ يظهر مع قيمته للربع السابق في تفصيل بنود الاستمارة. في ملف Excel: EQ_Q7_7_2E (الربع السابق: EQ_Q7_7_2E_PREV).",
     "Both"),
    ("7. Equity", _with_prev("7.3_Other_Equity", "EQ_Q7_7_3_VAL"), "7.3 Other equity (specify)", "7.3 حقوق الملكية الأخرى (حدد)",
     "Other equity: the items A, B, … below, each named by the respondent. Feeds the 7.1 + 7.2 + 7.3 check.",
     "حقوق الملكية الأخرى: البنود A وB … أدناه، ويحدد المستجيب اسم كل منها. يغذي فحص 7.1 + 7.2 + 7.3.", "Both"),
    ("7. Equity", _with_prev("EQ_Q7_7_3_A_TEXT"), "7.3 A — item named by the respondent (text)", "7.3 A — البند كما يحدده المستجيب (نص)",
     "What other equity item A is, as written by the respondent. " + _NOT_USED_FORM_EN,
     "ما هو بند حقوق الملكية الأخرى A كما كتبه المستجيب. " + _NOT_USED_FORM_AR, "—"),
    ("7. Equity", _with_prev("EQ_Q7_7_3_A_VAL"), "7.3 A — value", "7.3 A — القيمة",
     "Value of other equity item A; part of 7.3. " + _NOT_USED_FORM_EN,
     "قيمة بند حقوق الملكية الأخرى A؛ جزء من البند 7.3. " + _NOT_USED_FORM_AR, "—"),
    ("7. Equity", _with_prev("EQ_Q7_7_3_B_TEXT"), "7.3 B — item named by the respondent (text)", "7.3 B — البند كما يحدده المستجيب (نص)",
     "What other equity item B is, as written by the respondent. " + _NOT_USED_FORM_EN,
     "ما هو بند حقوق الملكية الأخرى B كما كتبه المستجيب. " + _NOT_USED_FORM_AR, "—"),

    ("Read by the tool, not on this form page",
     "CURR_AS_Q3_C, NCURR_AS_Q4_C (database view and Excel file); CURR_AS_Q3_D / _E, NCURR_AS_Q4_D / _E, "
     "CURR_LIAB_Q5C / Q5D, LNG_LIAB_Q6C / Q6D (older 20-10 Excel file) — each with its _PREV",
     "Item C / D / E", "البند C / D / E",
     "Form items under sections 3-6 that the files carry but this page of the form does not describe. Shown in the "
     "form-item breakdown as \"Item C\", \"Item D\", \"Item E\" until their form wording is added.",
     "بنود تحت الأقسام 3-6 تحملها الملفات ولا تصفها هذه الصفحة من الاستمارة. تظهر في تفصيل بنود الاستمارة باسم "
     "\"البند C\" و\"البند D\" و\"البند E\" إلى أن تُضاف صياغتها من الاستمارة.", "Both"),
]

_FORM_NOTE_EN = ("Every variable on the FDI survey form, in form order and in the form's own wording. Names are the "
                 "database view's; where the 20-10 Excel file uses another name, the description gives it. Each "
                 "financial-data item (sections 3 to 7) also comes as {name}_PREV: the same item for the previous "
                 "quarter, shown beside the quarter's own figure. \"Used in\": — means kept with the record but not used.")
_FORM_NOTE_AR = ("كل متغيرات استمارة مسح الاستثمار الأجنبي المباشر، بترتيب الاستمارة وبصياغتها. الأسماء هي أسماء عرض "
                 "قاعدة البيانات؛ وحيث يستخدم ملف Excel 20-10 اسماً آخر يذكره الوصف. ولكل بند من البيانات المالية "
                 "(الأقسام 3 إلى 7) نسخة {name}_PREV: البند نفسه للربع السابق، وتُعرض بجانب رقم الربع نفسه. "
                 "\"—\" في عمود الاستخدام تعني أنه يُحفظ مع السجل ولا يُستخدم.")


ANNUAL_ISIC_ROWS = [
    ("Frame_ID (or FRAME, ID, ESTABLISHMENTID, ESTABLISHMENTNUMBER)", "Frame ID", "رقم الإطار",
     "Same Frame ID as the QES/FDI quarterly files — used to match this annual record to the establishment.",
     "نفس رقم الإطار المستخدم في ملفات QES/FDI الربعية — يُستخدم لمطابقة هذا السجل السنوي بالمنشأة.", "Comparison"),
    ("{YYYY}_ISIC4 — one column per year, e.g. 2023_ISIC4, 2024_ISIC4, 2025_ISIC4",
     "(year column, e.g. \"2025\")", "(عمود السنة، مثل \"2025\")",
     "The ISIC4 code reported for that year. The tool reads every {YYYY}_ISIC4 column present, sorts them by year, and shows the last 3 on the Comparison page — flagging red the moment the value changes from one year to the next.",
     "رمز ISIC4 المُبلغ عنه لتلك السنة. تقرأ الأداة كل عمود {YYYY}_ISIC4 موجود، وترتبها حسب السنة، وتعرض آخر 3 سنوات في صفحة المقارنة — وتُشير بالأحمر لحظة تغيّر القيمة من سنة لأخرى.", "Comparison"),
]


def _write_note(ws: Worksheet, text_en: str, text_ar: str, row: int) -> int:
    ws.cell(row=row, column=1, value=text_en).font = Font(italic=True, color="6B7280")
    ws.cell(row=row, column=1).alignment = WRAP
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=len(COLUMNS))
    row += 1
    ws.cell(row=row, column=1, value=text_ar).font = Font(italic=True, color="6B7280")
    ws.cell(row=row, column=1).alignment = WRAP
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=len(COLUMNS))
    return row + 2


def _write_sheet(ws: Worksheet, rows: list[tuple], note_en: str, note_ar: str, columns: list[str] = COLUMNS) -> None:
    ws.sheet_view.rightToLeft = False
    for i, width in enumerate(COLUMN_WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width

    r = _write_note(ws, note_en, note_ar, 1)

    header_row = r
    for c, title in enumerate(columns, start=1):
        cell = ws.cell(row=header_row, column=c, value=title)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = WRAP
    ws.freeze_panes = f"A{header_row + 1}"
    r += 1

    current_section = None
    for section, tech, label_en, label_ar, desc_en, desc_ar, used_in in rows:
        if section != current_section:
            cell = ws.cell(row=r, column=1, value=section)
            for c in range(1, len(COLUMNS) + 1):
                ws.cell(row=r, column=c).fill = SECTION_FILL
            cell.font = SECTION_FONT
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=len(COLUMNS))
            current_section = section
            r += 1
        values = ["", tech, label_en, label_ar, desc_en, desc_ar, used_in]
        for c, v in enumerate(values, start=1):
            cell = ws.cell(row=r, column=c, value=v)
            cell.alignment = WRAP
        r += 1


def _write_layout_sheet(ws: Worksheet, survey_type: str) -> None:
    """The exact 20-10 upload layout, column for column, with dummy records."""
    headers, rows = dummy_rows(survey_type, 5)
    ws.cell(row=1, column=1, value=_LAYOUT_NOTE_EN).font = Font(italic=True, color="6B7280")
    ws.cell(row=2, column=1, value=_LAYOUT_NOTE_AR).font = Font(italic=True, color="6B7280")
    for c, title in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=c, value=title)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        ws.column_dimensions[get_column_letter(c)].width = 18
    for r, values in enumerate(rows, start=5):
        for c, v in enumerate(values, start=1):
            ws.cell(row=r, column=c, value=v)
    ws.freeze_panes = "B5"


_PERIOD_NOTE_EN = ("Per-quarter columns carry the quarter in front, e.g. Q3_2026_Total_Revenue — one copy per quarter. "
                    "Files merged from several quarterly extracts may also carry Left_Right_ / Right_ / Right_Right_ prefixes: "
                    "on upload the tool attaches each such column, and any column without a quarter label that sits inside a "
                    "quarter's block, to that quarter. Blocks that share one label (QES: Q2_2026_ / Right_Q2_2026_ / "
                    "Right_Right_Q2_2026_) are placed record by record from their own YEAR / QUARTER values. "
                    "The last sheet shows the exact upload layout with dummy records.")
_PERIOD_NOTE_AR = ("تحمل الأعمدة الربعية الربع في بدايتها، مثل Q3_2026_Total_Revenue — نسخة لكل ربع. "
                    "قد تحمل الملفات المدمجة من عدة مستخرجات ربعية أيضاً البادئات Left_Right_ / Right_ / Right_Right_: "
                    "عند الرفع تنسب الأداة كل عمود منها، وكل عمود بلا تسمية ربع يقع ضمن مجموعة ربع، إلى ذلك الربع. "
                    "أما المجموعات التي تشترك في تسمية واحدة (في QES: Q2_2026_ و Right_Q2_2026_ و Right_Right_Q2_2026_) "
                    "فتُنسب سجلاً سجلاً حسب قيم YEAR / QUARTER الخاصة بها. "
                    "تعرض الورقة الأخيرة تخطيط الرفع بالضبط مع سجلات تجريبية.")

_LAYOUT_NOTE_EN = ("Exact upload layout from \"QES and FDI varibles 20-10.xlsx\", column for column, with 5 dummy records. "
                    "Upload this sheet as it is to try the tool; every figure is made up.")
_LAYOUT_NOTE_AR = ("تخطيط الرفع كما في ملف \"QES and FDI varibles 20-10.xlsx\" عموداً بعمود، مع 5 سجلات تجريبية. "
                    "يمكن رفع هذه الورقة كما هي لتجربة الأداة؛ كل الأرقام وهمية.")

_ANNUAL_NOTE_EN = ("This sheet is not part of the QES/FDI upload file — it's the separate annual AES / FIS "
                    "reference file (Admin panel → AES / FIS upload cards) used only for the ISIC "
                    "classification-stability cross-check on the Comparison page.")
_ANNUAL_NOTE_AR = ("هذه الورقة ليست جزءاً من ملف رفع QES/FDI — بل هي ملف AES / FIS السنوي المرجعي المنفصل "
                    "(لوحة الإدارة ← بطاقتا رفع AES / FIS) المستخدم فقط لمطابقة استقرار تصنيف ISIC4 "
                    "في صفحة المقارنة.")


_DETAIL_DESC_EN = "Optional survey-form line item, shown for reference on the Calculation/Comparison pages — read-only, does not feed any formula above."
_DETAIL_DESC_AR = "بند اختياري من استمارة المسح، يُعرض للمرجعية في صفحتي الاحتساب والمقارنة — للعرض فقط، ولا يدخل في أي معادلة أعلاه."
_FDI_ITEM_DESC_EN = ("Survey-form item, shown with its previous-period value (the _PREV column) for reference. It is part of "
                       "the total above, never added into it.")
_FDI_ITEM_DESC_AR = "بند من استمارة المسح، يُعرض مع قيمته للفترة السابقة (عمود _PREV) للمرجعية. هو جزء من الإجمالي أعلاه، ولا يُضاف إليه."

_DETAIL_NOTE_EN = ("Every column below is OPTIONAL and read-only: if present, it appears in a collapsible "
                    "\"Survey form details\" section on the Calculation/Comparison pages, purely for reference. "
                    "None of these feed the totals on the first sheet — those keep being read from their own "
                    "columns, regardless of whether these columns are supplied.")
_DETAIL_NOTE_AR = ("كل عمود أدناه اختياري وللعرض فقط: إذا وُجد، يظهر في قسم قابل للطي بعنوان \"تفاصيل استمارة المسح\" "
                    "في صفحتي الاحتساب والمقارنة، للمرجعية فقط. لا يدخل أي منها في الإجماليات في الورقة الأولى — "
                    "فتلك تُقرأ من أعمدتها بغض النظر عن توفر هذه الأعمدة.")


def _qes_detail_rows() -> list[tuple]:
    rows = []
    for title_en, title_ar, items in QES_DETAIL_GROUPS:
        for label_en, label_ar, codes in items:
            tech = " + ".join(codes) if len(codes) > 1 else codes[0]
            rows.append((title_en, tech, label_en, label_ar, _DETAIL_DESC_EN, _DETAIL_DESC_AR, "Both"))
    return rows


def _fdi_detail_rows() -> list[tuple]:
    rows = []
    for g in FDI_COMPONENT_GROUPS:
        for label_en, label_ar, codes in g["components"]:
            tech = f"{' / '.join(codes)} (previous period: {' / '.join(c + '_PREV' for c in codes)})"
            rows.append((g["title_en"], tech, label_en, label_ar, _FDI_ITEM_DESC_EN, _FDI_ITEM_DESC_AR, "Both"))
    return rows


def build_workbook(survey_type: str) -> bytes:
    """survey_type: 'QES' or 'FDI'. Returns the .xlsx file bytes."""
    survey_type = survey_type.upper()
    wb = Workbook()
    ws = wb.active
    ws.title = survey_type

    rows = (QES_IDENTIFICATION_ROWS + QES_ROWS) if survey_type == "QES" else (FDI_IDENTIFICATION_ROWS + FDI_ROWS)
    _write_sheet(ws, rows, _PERIOD_NOTE_EN, _PERIOD_NOTE_AR)

    if survey_type == "FDI":
        _write_sheet(wb.create_sheet("FDI form variables"), FDI_FORM_ROWS, _FORM_NOTE_EN, _FORM_NOTE_AR, FORM_COLUMNS)

    ws2 = wb.create_sheet("AES-FIS annual ISIC")
    annual_rows = [("Frame ID & annual ISIC4", *row) for row in ANNUAL_ISIC_ROWS]
    _write_sheet(ws2, annual_rows, _ANNUAL_NOTE_EN, _ANNUAL_NOTE_AR)

    ws3 = wb.create_sheet("Survey form details (optional)")
    detail_rows = _qes_detail_rows() if survey_type == "QES" else _fdi_detail_rows()
    _write_sheet(ws3, detail_rows, _DETAIL_NOTE_EN, _DETAIL_NOTE_AR)

    _write_layout_sheet(wb.create_sheet("Upload layout (dummy data)"), survey_type)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
