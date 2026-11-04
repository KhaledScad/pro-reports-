# Proactive Reporting — Calculation & Comparison Reference

This document describes every calculated field in the Proactive Reporting app: the formula, which uploaded spreadsheet column(s) feed it, and how the Comparison pages use it. It reflects the code exactly as implemented in `app/calculations_qes.py`, `app/calculations_fdi.py`, `app/calc_common.py`, and `app/app.py`.

---

## 0. How a column is matched to a variable

Uploaded sheets can use either a plain column name (`Total_Revenue`) or a period-prefixed "wide" column (`Q1_2026_Total_Revenue`), one per quarter. For a given period, the app looks for an exact `{period}_{suffix}` match first, then a fuzzy period-prefixed match, then finally a bare (no-period) match — so a single plain value can serve as a fallback across quarters if it isn't provided per-quarter. Another quarter's prefixed column never stands in for a missing one (a quarter without an `IC` column computes IC; it does not borrow the next quarter's), an exact name wins over a longer one that merely ends with it, and `Current_…` never matches `Non-Current_…`.

**Merged files (the 20-10 layout, `app/survey_layouts.py`).** The QES/FDI extracts arrive merged from several quarterly tables, which leaves `Left_Right_` / `Right_` / `Right_Right_` prefixes behind. On upload (`excel_utils.QuarterLayout`, via `normalize_quarter_columns()`), blocks that share one label — QES's `Q2_2026_…` / `Right_Q2_2026_…` / `Right_Right_Q2_2026_…` — are placed record by record in the quarter their own `YEAR` / `QUARTER` values give. They hold each establishment's latest records in turn: mostly Q2 2026 / Q1 2026 / Q4 2025, but e.g. only Q4 2025, in the first block, for an establishment with nothing newer. A block with no `YEAR` / `QUARTER` for a record takes a quarter that record has no figures for, so every record shows the same quarters. A block whose label is its own (`Q3_2026_`) is taken as labelled; its `YEAR` / `QUARTER` cells read 2026 / Q2 throughout the 20-10 file. Any column without a quarter label that sits inside a block — FDI's `CURR_AS_Q3_D`, `Right_CURR_AS_Q3_D`, a block's `Licence_Number`, the Q1 2026 `Total_of _Non-Current_Assets` — goes with that block. Columns before the first block (`FRAME_ID`, `ESTABLISHMENT_NAME`) stay plain. Data stored before this placement existed is placed the same way when it is read (`database.all_records()`), so it needs no re-upload. The admin's upload message says how the blocks were placed and how many records differ from the usual quarters.

Column names are compared after normalizing: lower-cased, with spaces/underscores/dashes/dots/slashes/parentheses stripped, and Arabic letter variants folded together (`إ/أ/آ → ا`, `ة → ه`, `ى → ي`). Numeric values are cleaned the same way everywhere: thousands commas are stripped, a value wrapped in parentheses is read as negative (`(500)` → `-500`), and any other non-numeric character is discarded.

**One licence number, several Frame IDs.** An establishment can appear under more than one Frame ID with the same licence number — e.g. an old Frame ID holding Q4 2025–Q1 2026 and a new one holding Q2–Q3 2026. (A Frame ID's licence numbers are every non-empty `Licence_Number` / `LICENSE_NUMBER` / `LIC_NO` it has in any quarter — one establishment can carry two, e.g. IN-0000001 in Q2 and CN-0000002 in Q1; values without a digit or shorter than 5 characters are ignored — `app.frame_licences()`.) The Calculation and Comparison pages therefore search by licence: whichever Frame ID is entered (or the License Number), every Frame ID that shares any of its licence numbers is combined into one record (`app.licence_group()` / `establishment_group()` / `licence_row()`). This is how a database view that files the current quarter under an older Frame ID reaches the current one. A user who may open the Frame ID entered sees the other Frame IDs' quarters too, even when those Frame IDs are not assigned to them; they still cannot open those Frame IDs on their own. Each quarter is taken whole from the Frame ID that reported the most figures for it — non-zero figures first, then non-empty ones, counting the columns listed in `FIGURES` in `calculations_qes.py` / `calculations_fdi.py`; on a tie the Frame ID entered wins — so two submissions are never mixed within one quarter. The Frame ID entered supplies the columns that belong to no quarter (`FRAME_ID`, `ESTABLISHMENT_NAME`). The Record card lists every Frame ID with the licence and the quarters each one supplied, and shows the auditor, enumerator and supervisor of the Frame ID entered — from its own newest quarter that names them, the current quarter whenever it does — never those of the Frame ID that supplied a quarter (`calc_common.assignment_meta()`); each quarter's result, and the first table on the Comparison page, names its Frame ID plus any other Frame ID that also reported figures for that quarter. Frame IDs without a licence number are never combined, and a Frame ID the user may not open never brings anything in. The search lists themselves offer only the current distribution (`auth.current_frames()`): the survey's auditor list when it has one, else the Frame IDs the uploaded file assigns in the current quarter — the Home page lists the same set.

**Loading data from a database.** Besides Excel uploads, the Admin page's *Database connection (JDBC)* card loads QES, FDI, AES and FIS straight from a database (`app/db_import.py`). The admin enters a JDBC URL — `jdbc:oracle:thin:@//host:1521/SERVICE` (also `@host:port:SID` or a `(DESCRIPTION=…)` descriptor) or `jdbc:sqlserver://host:1433;databaseName=DB` — plus a username, password and one SELECT per dataset. The URL is opened with Python's own driver for that database (python-oracledb in thin mode, falling back to the installed Oracle Client for servers thin mode cannot reach; pyodbc with the installed SQL Server ODBC driver), so the server needs no Java. Only single SELECT / WITH statements run, nothing is committed, and every connection is rolled back before it closes. A query's rows go through the same steps as a sheet (`excel_utils.records_from_rows`): either the Excel file's wide columns, or one row per Frame ID per quarter with YEAR and QUARTER columns, whose other columns then get that quarter's `Q#_YYYY_` prefix (`long_rows_to_wide`). An import replaces the dataset like an upload does. With auto-refresh set to N minutes, every dataset that has a query is re-imported on that schedule, and an import that finds the same data as the last one rewrites nothing. The connection, the queries and each dataset's last-import status are kept in the `settings` table of `main.db`; the password is never sent back to the page.

**Auditor assignments (who sees which Frame IDs).** An admin can upload each survey's auditor list for the current project on the Admin page (*Auditor assignments*): one row per auditor, their Frame IDs comma-separated in `Concat_Frame ID`, with `Auditor Name` and `Auditor_User_Name` (`excel_utils.parse_assignment_sheet`, stored in `main.db`'s `assignments` table). While a survey has a list, a normal user (USER) opens exactly the Frame IDs listed under their username or name, with their full history, whoever the data's assignment columns name in this or an earlier quarter; a user not in the list opens none (`auth.listed_frames`, `auth.visible_records`). ADMIN and SUPERVISOR accounts still open every Frame ID; a CONTROLLER keeps their team's current-quarter Frame IDs from the data and also gets the Frame IDs the list gives their team. Without a list, the data's assignment columns for the current quarter decide, as before. The Admin page shows how the list lines up with the data and the accounts, lets the admin download it in the same layout, and remove it.

---

## 1. QES — Quarter Economic Survey

### 1.1 Business-activity classification

Every record is classified per quarter, before any formula is applied. The classifier checks the two-digit ISIC4 code first, then falls back to keyword matching across the activity-type and ISIC4-description columns (English and Arabic):

| Activity | ISIC4 range | Keywords — EN | Keywords — AR |
|---|---|---|---|
| Trade | 45–47 | trade | تجار، تجارة، بيع |
| Industry | 10–33 | industry, manufactur, industrial | صناع، تصنيع |
| Construction | 41–43 | construction | تشييد، انشاء، إنشاء، مقاول |
| Transport | 49–53 | transport, storage | نقل، تخزين |
| Other | *(none of the above)* | — | — |

`Other` is a fallback and, unlike before, is now treated the same as `Construction`/`Transport` (no cost of goods) — not the same as `Industry`.

### 1.2 Total Production & Intermediate Consumption, by activity

Total production is the figure the app called "Gross output" before 2026-10-21; its internal key is still `gross_output`.

Trade and Industry both have a **cost of goods** (per SCAD's QES + FDI validation rules), so their Total Production is computed from inventory movement rather than being plain Revenue. The same uploaded `RAW_Material` column is reused for two different real-world concepts depending on the activity: for Trade it is the *net purchases for resale* and comes off total production; for Industry it is the raw material *used in production* and counts in intermediate consumption instead, together with operations cost and bank charges. Construction, Transport, and every other activity (services, real estate, ...) have no cost-of-goods concept in the survey, so Total Production is simply Revenue.

| Activity | Total Production | Intermediate Consumption (IC) |
|---|---|---|
| **Trade** | Revenue + Inventory(end) − Inventory(begin) − Raw material *(net purchases for resale — this is the "gross profit margin")* | IC as reported in the file, else Operations cost + Bank charges (`Banking_Charges`). Inventory is the goods for resale (`T_5_OPENING_INVENTORY_TRADE` / `T_5_CLSOING_INVENTORY_TRADE`); with it, Total production equals the file's own `TOTAL_PRODUCTION` for every Trade row |
| **Industry** | Revenue + Inventory(end) − Inventory(begin) | IC as reported in the file, else Operations cost + Bank charges (`Banking_Charges`) + Raw material *(in the 20-10 data the file's IC always equals this sum)* |
| **Construction / Transport / Other** | Revenue | IC as reported in the file, else Operations cost + Bank charges |

**Operations cost from IC.** Wherever the file gives both, its IC equals Operations cost + Bank charges (+ Raw material for Industry). When `Operations_Cost` is empty but IC is given (every Trade and nearly every Construction row in the 2026-10-28 files), Operations cost is worked out as IC − Bank charges (− Raw material for Industry), and the page says so under the formula.

"IC as reported in the file" means: if the uploaded `IC` column has a non-zero value for that record/period, it is used as-is instead of being computed from its components.

### 1.3 Shared formulas (every activity)

Profit/Loss is also activity-dependent. For Trade, the reported Total Expenses figure already includes the net-purchases line item as one of its components — so when Profit is computed from the gross margin (which has already netted out those purchases via Total Production above), they are backed out of Total Expenses first, to avoid subtracting them twice. Industry's Total Production no longer nets out raw material, so its Profit is simply Total Production − Expenses (the same figure as before the 20-10 change).

| Field | Formula |
|---|---|
| Value Added | Total Production − Intermediate Consumption |
| Profit — Trade | Total Production − (Expenses − Raw material) |
| Profit — Industry | Total Production − Expenses |
| Profit — Construction / Transport / Other | Revenue − Expenses |
| Total Compensation | Employee compensation as reported (`Employee_Salary`) — the quarterly total |
| Average Compensation | Total compensation ÷ Employees ÷ 3 *(converts the quarterly compensation figure to a monthly one)* |
| Profit % | Profit ÷ \|Revenue\| × 100 |
| Value Added % | Value Added ÷ \|Total Production\| × 100 |
| Intermediate Consumption % | Intermediate Consumption ÷ \|Total Production\| × 100 |
| Validation status | "Positive value added" / "Negative value added" / "Zero value added" |
| Compensation check | Flagged when Total compensation is more than zero and more than Total production (`compensation_exceeds_production` in `calc_qes_period()`) — paying more than the quarter produced is unusual. Shown as a red notice under that quarter on the Calculations page, and on the Comparison page as a notice at the top plus a red Total compensation figure in the Employee comparison table. Compensation is not compared with Expenditure |
| Total production check | Flagged when Total production is 0 (`total_production_zero`). Shown on the Calculations page as a red notice under that quarter, and the Total production figure turns red |
| Average compensation check | Flagged when Average compensation is less than 1,000 a month per employee (`avg_compensation_low`; the threshold is `AVG_COMPENSATION_MIN`). An average of 0 — no compensation or no employees reported — is flagged too. Shown on the Calculations page like the Total production check |
| Raw material / Net purchases | The same file column (`RAW_Material`): the Calculations page labels it *Raw material* for Industry and *Net purchases* for Trade, and shows it only for those two activities |

### 1.4 QES source columns

| Column(s) matched | Feeds |
|---|---|
| `Total_Revenue` | Revenue |
| `Total_Expenses` | Expenses |
| `Operations_Cost` | Operations cost |
| `Employee_Salary` | Employee compensation |
| `RAW_Material` | Raw material |
| `Total_Finished_Goods_Begining_Of_period`, `Finished_Goods_Begining_Of_period`, `Finished_Goods_Beginning_Of_period`, `Inventory_Start` | Inventory, start of period |
| `Total_Finished_Goods_End_of_period`, `Finished_Goods_End_of_period`, `Inventory_End` | Inventory, end of period |
| `IC` | Intermediate consumption, as reported directly (used in place of the computed value when present) |
| `TOTAL_EMPLOYEES` | Employee count |
| `ACTIVITY_TYPE_EN`, `ACTIVITY_TYPE_AR`, `ISIC4`, `ISIC4_DESC_EN`, `ISIC4_DESC_AR` | Business-activity classification |
| `Comment_Revenue`, `Comment_Expense`, `Comment_Inventory` | Auditor free-text comments, carried through unchanged |
| `Licence_Number` | Groups the Frame IDs a search combines (any quarter's value; the Record card shows the newest first; see §0, *One licence number, several Frame IDs*); License Number search, the Record card, and each quarter's row in the ISIC classification stability table |
| `Banking_Charges` | Bank charges — part of Industry's intermediate consumption; also listed in the expense details |

### 1.5 Comparison page — `/compare/qes`

Default period selection is the current quarter plus the previous three (the last four periods found in the record), or whichever quarters the user explicitly checks.

1. **ISIC classification stability** — the licence number and `ISIC4` value of each compared quarter; flags red if it changed since the base (first-selected) period.
2. **Inventory continuity check** — for every period after the first, verifies that this period's start-of-period inventory equals the previous period's end-of-period inventory (within 0.01). Flags "Mismatch" otherwise.
3. **Employee comparison** — Period, Employees, Total compensation, Average compensation, newest quarter first. Total compensation is red when it is more than Total production, and those quarters are listed in a red notice at the top of the page.
4. **Financial comparison** — Period, Frame ID, Total production, Intermediate consumption, Value added (newest quarter first). Each figure (after the first period) is colored green if it rose versus the prior selected period, red if it fell.
5. **Trend charts** — see §3 below.

---

## 2. FDI — Foreign Direct Investment Survey (asset equation)

### 2.1 Formulas

| Field | Formula |
|---|---|
| Total Assets | Current assets + Non-current assets |
| Total Liabilities | Current liabilities + Non-current liabilities |
| Calculated Equity | Total Assets − Total Liabilities |
| Equation Difference | Calculated Equity − Equity in form *(`Total_Equity`, the figure as reported)*; \|difference\| < 0.01 ⇒ "Balanced" |
| Equity items check | (7.1 + 7.2 Paid-up capital + 7.3 Other equity) − Equity in form; \|difference\| < 0.01 ⇒ "Correct", else "Flag / review" |
| Overall status | "Balanced" only if **both** the equation difference and the equity items check are within 0.01; otherwise "Not balanced", with a red "Flag — This quarter is not balanced" notice under that quarter's formulas on the Calculation page |

### 2.2 FDI source columns

20-10 names first; the older names after them are read only when a 20-10 name is missing, so files in the earlier layout still work.

| Column(s) matched | Feeds |
|---|---|
| `CURR_AS_Q3_TOTAL` (Current assets), `NCURR_AS_Q4_TOTAL` (Non-current assets) — a database quarter. An Excel quarter (no such columns) reads them **swapped**, because the FDI Excel files carry current and non-current the wrong way round (2026-11-03): Current assets from `Total_of _Non-Current_Assets`, Non-current assets from `Total_of_Current_Assets` (older names likewise: `Non_Current_Assets` / `Current_Assets`) | Total assets components |
| `CURR_LIAB_Q5_TOTAL` (Current liabilities), `LNG_LIAB_Q6_TOTAL` (Non-current liabilities) — a database quarter. An Excel quarter reads them **swapped**, for the same reason: Current liabilities from `Total_of_Long-Term_Liabilities`, Non-current liabilities from `Total_of_Current_Liabilities` (older names likewise). The `…_PREV` columns are not swapped | Total liabilities components |
| `Total_Equity` (older: `Equity_In_Form`, `Equity_Form`, `Form_Equity`) | Reported equity — the benchmark both checks compare against |
| `EQ_Q7_7_1` (older: `Equity_7_1`), `7.2_Paid-up _Capital_Stock`, `7.3_Other_Equity` (older: `Equity_7_2`, `Equity_7_3`; also `EQ_Q7_7_3_VAL`) | The 7.1 + 7.2 + 7.3 equity items check |
| `CURR_AS_Q3_D/E`, `NCURR_AS_Q4_D/E`, `CURR_LIAB_Q5C/D`, `LNG_LIAB_Q6C/D`, `EQ_Q7_7_2D/E` (database view: `EQ_Q7_D/E`), each with its `_PREV` | Form items (Survey form details), shown with their previous-period value — display only, never added into the totals. Items A and B of sections 3–6 and 7.2's D and E carry the FDI form's own wording as their labels (`FORM_ITEM_LABELS`); the others show as "Item C", "Item D", … |
| `CURR_AS_Q3_TOTAL_PREV`, `NCURR_AS_Q4_TOTAL_PREV`, `CURR_LIAB_Q5_TOTAL_PREV`, `LNG_LIAB_Q6_TOTAL_PREV`, `EQ_Q7_TOTAL_PREV`, `EQ_Q7_7_1_PREV`, `EQ_Q7_7_2_PREV`, `EQ_Q7_7_3_VAL_PREV` | The previous period's figures as the quarter's own form reports them. They fill the **Prev** column of the calculation page's result panel, beside **Current** (the quarter's own figures). Both columns show Total assets, Total liabilities, Total equity, 7.1 Head Office, 7.2 Paid-up capital, 7.3 Other equity and Status. Prev goes through the same formulas and checks as §2.1. A column the data lacks shows as a dash, never 0; Prev then has no status. A form with no 7.1 at all counts it as 0, as Current does. `EQ_Q7_TOTAL_PREV` and `EQ_Q7_7_3_VAL_PREV` are also shown on the comparison page (§2.3) |
| `Total_Assets`, `Total_Liabilities` | As reported in older files — shown alongside the calculated totals, not used in the calculation |
| `…_Begining_Of_period` / `…_End_of_period` forms of the totals | Beginning vs end of period table — only in files that carry opening balances (the 20-10 layout doesn't) |
| `ESTABLISHMENT_NAME`, `LICENSE_NUMBER`, `STRATUM`, `VISIT_STATUS_EN/AR`, `ISIC4`, `AUDITOR_NAME`, `ENUMERATOR_NAME` | Record card; `LICENSE_NUMBER` also groups the Frame IDs a search combines (§0) |

### 2.3 Comparison page — `/compare/fdi`

Same default period selection as QES (current quarter + previous three, or the periods explicitly checked).

1. **ISIC classification stability** — same as QES §1.5.1, using the FDI record's own `ISIC4` value.
2. **Asset equation comparison** — Period, Current assets, Non-current assets, Current liabilities, Non-current liabilities, Total equity: the figures as reported (`CURR_AS_Q3_TOTAL`, `NCURR_AS_Q4_TOTAL`, `CURR_LIAB_Q5_TOTAL`, `LNG_LIAB_Q6_TOTAL` for a database quarter; an Excel quarter reads the Excel columns with current and non-current swapped, §2.2; and `Total_Equity` / `EQ_Q7_TOTAL`). Nothing on this table is calculated: Total assets, Total liabilities, Calculated equity and Difference are only on the Calculation page (2026-11-03). Same green/red trend coloring as QES. Each figure is also flagged when its growth rate since the previous selected quarter — (this − previous) ÷ |previous| × 100 — is −30% or less, or +30% or more: a red outline, with the rate under the figure (`growth_flag()` in `app.py`). The oldest selected quarter, and a figure whose previous value is 0, have no rate. Followed by the "Total equity first → last selected quarter" bar.
3. **Trend charts** — see §3 below. FDI has no percentage fields, so its charts only ever split by value scale, never by a percentage group.

Nothing else is on this page (2026-11-02). The Calculation page still shows Beginning vs end of period (`calc_fdi_period_movement()`), the 7.1 + 7.2 + 7.3 check and Survey form details. The FIS ISIC cross-check, the separate large quarter-over-quarter movement (>30%) table (its ±30% check is now the growth-rate flag in item 2), Equity details and Validation (file totals vs. calculated) are no longer shown.

### 2.4 Annual ISIC cross-check — QES ↔ AES, FDI ↔ FIS

**Not shown any more.** Neither comparison page has this table now; the uploads and storage below are unchanged.

Independent of the quarterly QES/FDI data, the admin can upload two small **annual** reference files — one from the AES filing, one from the FIS filing — each containing just a Frame ID column plus one `{YYYY}_ISIC4` wide column per year (e.g. `2023_ISIC4`, `2024_ISIC4`, `2025_ISIC4`). These are *not* full survey types: no calculation engine, no `/survey` or `/compare` page of their own, no dashboard "access" card — they exist solely to feed this cross-check.

`/compare/qes` shows the establishment's last 3 years from the **AES** file only; `/compare/fdi` shows the last 3 years from the **FIS** file only — each survey checks against its own matching annual filing, not both. The tool flags red if the ISIC4 value changed from one year to the next (green if unchanged). When the licence number has several Frame IDs (§0), all of them are read, each year from the first Frame ID that has a value for it. If nothing has been uploaded for that Frame ID in the relevant file, the table shows "No annual data has been uploaded for this Frame ID yet." instead.

Storage: `database.py`'s `ANNUAL_ISIC_SOURCES = ["AES", "FIS"]`, each with its own SQLite file (`aes.db` / `fis.db`), the same generic `records` table schema as QES/FDI, uploaded via the same `/admin/upload/{kind}/preview` → `/confirm` flow (`kind` = `aes` or `fis`). Extraction: `calc_common.annual_isic_series()`.

---

## 3. Trend charts — how variables get grouped

Both comparison pages let you pick up to **8 variables at once** to plot as a bar chart and a line ("pulse") chart across the selected quarters. To keep the bar chart readable, the app automatically splits the selected variables into separate bar charts:

- Any variable whose name ends in `_pct` (Profit %, Value Added %, IC %) is always plotted in its own **percentages** chart — percentages are a different unit from currency or headcount and should never share an axis with them.
- Among the remaining ("amount") variables, each one's peak value across the shown quarters is compared to the largest peak in the selection. Anything under **12%** of that largest peak is moved into its own **small-scale values** chart, so (for example) Employees in the tens doesn't get flattened to an invisible sliver next to Revenue in the hundreds of thousands.
- If everything selected is within that same order of magnitude, they stay together in a single chart — the split only happens when it's actually needed.

The line/pulse chart is not split this way — it always shows every selected variable together.

---

## 4. Full variable list available for charting

**QES (14 variables):** Revenue, Expenditure, Total production, Intermediate consumption, Value added, Profit, Employees, Total compensation, Average compensation, Inventory start, Inventory end, Profit %, Value Added %, IC %.

**FDI (5 variables):** Current assets, Non-current assets, Current liabilities, Non-current liabilities, Total equity — the figures as reported in the database, none calculated.
