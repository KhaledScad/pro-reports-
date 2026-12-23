# Asas — How it works

Architecture, data extraction and access rules of the QES / FDI calculation and comparison tool. Last updated 2026-12-18.

*Asas (أساس) was called Proactive Reporting until 2026-12-18. Its folders and data paths (`G:\proactive_reporting_app`, `%LOCALAPPDATA%\ProactiveReporting`), its git repositories and the `PR_*` settings keep the old name; page addresses, database files and the sign-in cookie are unchanged too.*

---

## 1. Overview

A web application that SCAD auditors, enumerators, supervisors and admins open in the browser. For each establishment (Frame ID) it:

- **calculates** the survey figures for each quarter: QES Total production, Intermediate consumption, Added value, Profit and compensation checks; the FDI asset equation and equity checks;
- **compares** quarters side by side, with red/green trends, validation flags and charts;
- **restricts** each user to the Frame IDs assigned to them.

Survey data comes from two sources:

| Source | What it holds | How it gets in |
|---|---|---|
| **Excel upload** | Earlier quarters (and any columns the database does not return) | Admin → upload a workbook, once per data refresh |
| **Database (Oracle / SQL Server)** | The current quarter, live | Admin → Database connection: one SELECT query per survey, re-run automatically every N minutes |

```mermaid
flowchart LR
    XL[Excel workbook] -->|Admin upload| UP[Upload + quarter placement]
    ORA[(Oracle SCPROD)] -->|SELECT query, every N min| IMP[Database import]
    UP -->|Excel part| DB[(qes.db / fdi.db)]
    IMP -->|Database part| DB
    DB --> RD[Read + merge per Frame ID]
    RD --> AC{Access check}
    AC --> PG[Calculation / Comparison pages]
    DB -. sync every 60 s .-> SH[(Durable copy on G: share)]
```

---

## 2. Components

| Layer | Technology | Where |
|---|---|---|
| Web server | Python **FastAPI** served by **uvicorn** (`python run.py`, port 8000; host and port in `app/config.py`) | `run.py`, `app/main.py`, `app/app.py` |
| Pages | Server-rendered **Jinja2** templates, English / Arabic | `app/templates/`, `app/i18n.py` |
| Charts | Plain SVG drawn in the browser, no external library | `app/static/charts.js` |
| Storage | **SQLite** files | `data/*.db` |
| Excel reading | **openpyxl** | `app/excel_utils.py` |
| Database drivers | **python-oracledb** (Oracle), **pyodbc** (SQL Server). Only loaded when a connection is used | `app/db_import.py` |
| Calculations | Pure Python | `app/calculations_qes.py`, `app/calculations_fdi.py`, `app/calc_common.py` |
| Access control | Pure Python | `app/auth.py` |

The code lives in the shared folder `G:\proactive_reporting_app` and runs on one server machine. **Python code and templates are loaded when the server starts:** after any code change, restart the app.

### Main modules

| Module | Responsibility |
|---|---|
| `app/app.py` | Every page and admin action (routes), search, licence grouping, dashboard |
| `app/main.py` | The app factory, `create_app()`: the middleware, the static files and the **lifespan**: when the server starts, the log, the databases (`database.init_db`), the warm-up in the background and the database import's auto-refresh; when it stops, the last copy to the share. Importing the app starts none of it and touches no database |
| `app/config.py` | Every setting in one place: the folders (`PR_DATA_DIR`, `PR_LOCAL_DATA_DIR`, `PR_UPLOAD_DIR`, `PR_LOG_DIR`), host and port, how often the background jobs run, how much the Admin pages show, the feedback limits, the review thresholds and `ALL_USERS_SEE_ALL_RECORDS`. Values only; each module imports them under its old name |
| `app/clock.py` | Stored times: `utc_now_iso()` writes now as `2026-12-23T10:15:00Z` (UTC), `utc_now()`, `iso_z()` |
| `app/auth.py` | Sign-in, sessions, who can open which Frame ID |
| `app/database.py` | SQLite storage, local / durable copies, the Excel and database parts of each survey |
| `app/domain/surveys.py` | The survey registry: every survey's code, English / Arabic name, department (Economic / Social), ID field (Frame ID / Sample ID), quarters collected, key columns, and whether it has pages (QES, FDI) or is ISIC reference data (AES, FIS). Every list of surveys comes from it, enabled surveys only: LFS (Social, Sample ID) is registered with `enabled=False` and its pending details, so it has no slot, page or database file yet. Also says what applies to establishment surveys only (Frame ID map, column-name alignment, annual ISIC check). Pure Python: imports nothing from the app |
| `app/domain/log_scope.py` | Which survey, and so which department, an activity-log entry is about, worked out when the log is read from its action and details (`QES_…`, `FISQ_…` = FDI, `QES / F101`, `#3: QES · …`, a survey's admin address…); a department page view is that department's; everything else is General. Nothing is stored for it. Feeds the Action logs' Department and Survey filters and Survey column |
| `app/excel_utils.py` | Reading workbooks, finding the header row, placing quarter blocks |
| `app/db_import.py` | Database connection, queries, import, change counts, auto-refresh |
| `app/calculations_qes.py`, `calculations_fdi.py` | The survey formulas and checks |
| `app/survey_layouts.py` | The exact QES / FDI column lists (20-10 variable list) |
| `app/variable_reference.py`, `logs_export.py` | Admin Excel downloads: variable reference, activity log, users |
| `app/admin_tabs.py` | Which tab of the Admin page opens (Info, Data, Users, Logs; inside Data the connection or a survey, and inside a survey its files and imports or its rules): from the address (`/admin?tab=data&survey=qes&part=rules`), an older link's `section` or filter, or the page an action was started from |
| `app/rules_catalogue.py` | Admin → Data → a survey → **Rules**, view only: every rule and check applied to each survey, with what it checks, its threshold, its severity and whether it is on. Thresholds are read where the code that applies them reads them (`AVG_COMPENSATION_MIN` and `GROWTH_FLAG_PCT` in `config.py`, the LFS rule registry); QES / FDI severities are how the page marks a check (Flag, shown in red, note). Phase 6c makes them editable |
| `app/disclaimers.py` | Admin → Disclaimers: the roles and placements, which disclaimers a user sees on a page, the rules for saving one |
| `app/feedback.py` | The Feedback form's questions (`QUESTIONS`, shared by the form and Admin → Feedback), limits, attachment checks (real type from the content) and storage |
| `app/sanitize.py` | Plain text from form input: no HTML tags or control characters (the notice, feedback answers) |
| `app/visibility.py` | Admin → Data visibility: the rules (project, page, field or records hidden from roles, users or everyone, removed or masked), their precedence, the figures worked out from a hidden one, and the masking of each value before a page is drawn |
| `app/restricted.py` | `RESTRICTED`: the value that stands in for a hidden one (shows as ●●●●; any sum with it stays hidden) |
| `app/domain/lfs/` | LFS (Labour Force Survey), built against **placeholders** until the real columns arrive. `layout.py`: the one mapping of every LFS column the pages use (internal name → Excel header EN / AR → database column → label), the relationship / sex / nationality code lists, and the privacy guard: only these columns are ever read from a record, so names, phone numbers, Emirates IDs and addresses never get further. `household.py`: person rows grouped by household (Sample ID) and quarter, and the household view (head first, family, domestic workers, others). `rules.py`: the ONE registry of the draft validation rules (ID, EN/AR description, fields, condition, severity, quarters) with every threshold a named constant. `comparison.py`: a household across Q1–Q4 of a year (head per quarter, roster, joined / left, changed values). Pure Python |
| `app/lfs_service.py` | The LFS pages' data: reads `lfs.db` (only if it exists: `database.records_if_any`), who opens which Sample ID, the Validation filters, the rows each page shows and the `.xlsx` export |

### Pages

| Page | Route | Who |
|---|---|---|
| Sign in / out | `/login`, `/logout` | everyone |
| Home | `/dashboard` | signed-in users: their access panel, by department, with the same surveys as the menu's tabs (`app.department_entries`): each survey's current-quarter IDs they can open — Frame IDs, or Sample IDs for a social survey (supervisors and admins: every ID of the database import) —, its count first and, past `HOME_IDS_INLINE`, a search and "Show all"; when its data last came in (`app.latest_update`: the newer of the latest Excel upload and the latest database import, UAE time); and, for a department with none, why its tab is hidden |
| Calculation | `/survey/qes`, `/survey/fdi` | Frame IDs the user can open |
| Comparison | `/compare/qes`, `/compare/fdi` | Frame IDs the user can open |
| Economic Surveys, Social Surveys | `/surveys/economic`, `/surveys/social` | signed-in users: the department's surveys they have IDs in (Data visibility allowing), with the count; the menu's tab shows only with one. Admins: every survey, and those still being set up (LFS) |
| LFS Validation, LFS Comparison | `/survey/lfs` (download: `/survey/lfs/export.xlsx`), `/compare/lfs` | **admins only until LFS is switched on**; then the Sample IDs the user can open (admins and supervisors: all; others: those whose auditor / enumerator / supervisor username names them in the current quarter; a controller: their team's). Without `lfs.db` they show "No LFS data yet" |
| Guides | `/guide` | everyone |
| Feedback | `/feedback` (form, multipart POST); `/feedback/files/<stored name>` (an attachment) | every signed-in user; an attachment opens only for an admin or the person who sent it |
| Admin | `/admin` and `/admin/...` | **ADMIN only**: disclaimers (`/admin/disclaimers`), feedback list (`/admin/feedback/entries` JSON, 403 for anyone else), uploads, users, controller teams, database connection (with Stop importing, `/admin/database/importing`) — in tabs: **Info** (disclaimers, feedback), **Data** (the database connection, then per department one tab per survey with its upload, database import, import history link and Frame ID map, built from the survey registry, `app.admin_departments`; a survey not switched on yet shows as "setup in progress", with no upload or import slot), **Users** (users, data visibility, controller teams, auditor assignments, Account sheet) and **Logs**. The open tab is in the address (`app/admin_tabs.py`); every card is on the page and the tabs not open are hidden. Also here:, data visibility (`/admin/visibility`, Preview as), activity log, exports |

Old FISQ links (`/survey/fisq`, `/compare/fisq`) redirect to FDI.

---

## 3. Storage

### Databases (`data/` folder, not in git)

AI tools are kept out of the data: `.claude/settings.json` denies Claude Code any read of `data/`, `uploads/`, `.db` files, the local working copies, `*.local.md` and the server logs. They work from the code and the variable definitions only (`survey_layouts.py`, `variable_reference.py`, the variables workbook, `sample_data/`).

| File | Contents |
|---|---|
| `main.db` | `users` (accounts, roles, suspended flag), `logs` (activity log), `settings` (database connection, queries, import status, `feedback_page` — the Feedback page on/off; the old maintenance-notice keys `maintenance_*` are no longer used), `disclaimers` (Admin → Disclaimers: `message` — English and Arabic in one text —, `roles` — comma-separated ADMIN / SUPERVISOR / CONTROLLER / USER —, `placement` — all / home / surveys / qes / fdi —, `active`, `updated_at` (UTC), `updated_by`), `controller_members` (controller teams), `visibility_rules` (Admin → Data visibility: `project_id`, `scope_type` — project / page / field / records —, `scope_target` and `target_ids` as JSON, `target_type` — role / user / everyone —, `hide_method` — remove / mask —, `include_admins`, `is_active`, `start_date` / `end_date` (UAE days), `reason`, `created_by`, `created_at`, `updated_at`), `visibility_rules_audit` (every rule change: `action`, admin, `time`, `old_value` / `new_value` as JSON). `settings` also holds `import_stopped_<dataset>` (Stop importing) and an admin's unsaved rule while they preview it. A `translation_cache` table left by the removed maintenance notice is unused |
| `feedback.db` | `feedback`: one row per Feedback-page note — `ref` (FB-000123, unique, from the row id), `created_at` (UTC), `user_id`, `user_name`, `role` (all from the signed-in account), `area` (QES / FDI / BOTH / OTHER or empty), `improve_text`, `ux_text`, `suggestion_text`. `feedback_files`: one row per attachment — `original_name`, `stored_name` (random; the file is `uploads/feedback/<stored_name>`), `content_type`, `size` |
| `qes.db`, `fdi.db` (`lfs.db` once LFS is switched on; the LFS pages read it only if it exists and never create it) | One `records` table each: `frame_id`, `source_file`, `uploaded_at`, `data` (all columns of one row as JSON). **`frame_id` holds the unit key**, which the survey registry's ID field names: the Frame ID of an economic survey's establishment, the Sample ID of a social survey's unit. The column keeps its name so the stored data stays as it is; pages, exports and logs label it from the registry |
| `history.db` | `import_history`: one row per Frame ID per database import that changed it — `time` (UTC), `survey`, `frame_id`, `change_type` (new / updated / removed), `quarter`, `fields` (JSON `[column, old, new]` list), `username`. Its own file, because `main.db` changes every minute and is copied whole to the share each time |
| `aes.db`, `fis.db` | Annual ISIC codes (`{YYYY}_ISIC4`), uploaded on the Admin page. No page shows them since the ISIC cross-check tables were removed from the comparison pages |

### Two copies of every database

SQLite cannot write reliably over a network share, so every database exists twice:

1. a **local working copy** on the server machine (`%LOCALAPPDATA%\ProactiveReporting\data`), which every read and write goes through;
2. a **durable copy** in `G:\proactive_reporting_app\data`. It's copied to the local disk at startup when the local copy is missing, and synced back every 60 seconds and at shutdown.

If the server machine is reset, the next start restores the local copy from the durable one, so at most the last minute of activity is at risk.

A copy the share refuses at the moment (a lock, "attempt to write a readonly database") is skipped and retried on the next sync, and the other databases are still copied; the change that caused it has already succeeded on the local copy. The server log (the console and `logs/asas.log`) notes such a skip once per database, and again when it is copied.

### The Excel part and the database part

Each survey's `records` table holds independent parts, told apart by `source_file`:

| Part | `source_file` | Replaced by |
|---|---|---|
| Excel part | the workbook name, e.g. `qes test 1.xlsx` | an Excel upload of every quarter (while a query is saved, the whole Excel side: this part and the quarter uploads) |
| A quarter uploaded on its own (QES / FDI) | starts with `Quarter Q#_YYYY: `, e.g. `Quarter Q2_2026: qes q2.xlsx` | the next upload of that quarter on its own (only this part), or an upload of every quarter; Admin can remove it |
| Database part | starts with `Database: `, e.g. `Database: Oracle host:1530/SERVICE` | a database import (only this part) |

---

## 4. Data extraction

### 4.1 Excel upload (Admin → upload)

1. **Choose file and sheet.** The admin uploads a workbook and picks one sheet (or all sheets).
2. **Find the header row.** The first row containing a Frame ID-like heading (`FRAME_ID`, `FRAMEID`, `رقم الإطار`, …) is the header, so title rows above the table are ignored.
3. **One record per row**, keyed by its Frame ID; rows without a Frame ID are skipped.
4. **Place each quarter's columns** (`QuarterLayout`). A file merged from several quarterly extracts has one block of `Q#_YYYY_` columns per extract. Repeated blocks arrive as `Right_Q2_2026_…` / `Right_Right_Q2_2026_…`, and loose columns such as `Right_Licence_Number` sit inside them. Each block is placed in the quarter its **own YEAR / QUARTER values** name, record by record. Every column ends up under a plain prefix such as `Q3_2026_Total_Revenue`. The upload message lists how blocks were placed.
   - **Relabelled files (QES 27-10, Q4 2025 – Q2 2026 without Q3).** What is left of an older label after the quarter's is dropped: `Q4_2025_2_2026_Total_Revenue` → `Q4_2025_Total_Revenue`. A run of columns labelled for another quarter that sits inside a block belongs to that block: `Q2_2026_Comment_Revenue` … `Q2_2026_Total_Finished_Goods_End_of_period` between `Q4_2025_` columns are Q4 2025's (their comments read "Oct to Dec-2025"), and the Q2 block's own copies, `Right_Q2_2026_Comment_Revenue` …, are Q2 2026's. A plain column between two blocks goes with the block before it (`Total_Employees`, after the Q4 block). Where two columns land on one name (`Q4_2025_TOTAL_EMPLOYEES` and `Q4_2025_2_2026_TOTAL_EMPLOYEES`), the first filled value counts. FDI and the 20-10 layouts are placed exactly as before.
5. **Store.** The records replace the survey's Excel part.

**One quarter on its own** (QES / FDI: pick a quarter under *Quarter* on the upload card; `excel_utils.rows_for_quarter`). Every column but the Frame ID is read as that quarter, whatever it is called: plain names (`Total_Revenue`), the file's own label (`Q2_2026_…`, `Q4_2025_2_2026_…`) or merged copies (`Right_Licence_Number`). A sheet with several quarters' blocks gives only the chosen quarter's, after the placement of step 4; if it has none, the upload is refused and names the quarters it holds. The upload message notes rows whose own YEAR / QUARTER name another quarter; the quarter picked counts. The records replace only that quarter's previous one-quarter upload.

**Reading them.** For a quarter with its own upload, the whole-file upload's columns for it are dropped (`database._quarter_uploads_first`), except the Frame ID and licence columns, which only tie Frame IDs together. The other quarters still come from the whole file, and a Frame ID's records from the different uploads merge into one row. When one upload lists a Frame ID twice, `app.merged_row` takes each quarter whole from the row that fills more of it, so an emptier second row never blanks out the first. A Frame ID's licence numbers are collected from every one of its records (`frame_choices`), so an upload with an empty licence cell never unlinks it.

### 4.2 Database import (Admin → Database connection)

**Connection.** The admin enters the JDBC URL from the database team, a username and a password:

| URL | Driver used |
|---|---|
| `jdbc:oracle:thin:@//host:port/SERVICE` (or `@host:port:SID`, `@(DESCRIPTION=…)`) | python-oracledb, thin mode; falls back to the installed Oracle Client |
| `jdbc:sqlserver://host:1433;databaseName=DB` | pyodbc with the installed SQL Server ODBC driver |

No Java runtime is needed. The password is kept in `main.db` (local to the server, never in git); a blank password on save keeps the stored one.

**Queries.** One `SELECT` per dataset (QES, FDI; optionally AES, FIS):

- **Read-only:** only `SELECT` / `WITH` statements run, nothing is committed, and every connection is rolled back and closed. Each query has a 15-second time limit.
- **Test query / Preview** run the query without loading it, and list any columns the pages need that the query does not return.

**Steps of an import:**

1. **Fetch** all rows of the query.
2. **Assign the quarter.** If the columns have no `Q#_YYYY_` prefix (the usual case), every column except the Frame ID gets the prefix of the quarter chosen in **"Quarter of the query columns"**. The default is the latest ended quarter: Q3_2026 from October to December 2026. **FDI is collected in Q1, Q2 and Q3 only (no Q4)**, so for FDI a Q4 quarter becomes Q3 of the same year: from January to March, FDI's default stays on the previous Q3, and a Q4 setting files FDI rows under Q3 (`db_import.fit_quarter`). With *"Each row's own YEAR / QUARTER"*, each row goes to the quarter its YEAR and QUARTER columns name instead.
   > The query's own YEAR / QUARTER values are **ignored** unless that option is chosen. The QES view `VW_QESIB_Q1_DATA_26` holds QES Q3 2026 (its rows say 2026 / Q1), so it is read with the setting Q3_2026.
3. **Match column names** to the Excel names (`to_excel_names`), e.g. `T_3_TOTAL` → `Total_Revenue`, `LIC_NO` → `Licence_Number`, `CURR_AS_Q3_TOTAL` → `Total_of_Current_Assets`. The database value then replaces the Excel value for the same field, instead of standing beside it.
4. **Detect changes.** If the data is identical to the last import, nothing is rewritten: *"no changes since the last import (630 records, 0 updated)"*. Otherwise the new rows are compared with the stored ones per Frame ID, value by value under each column's plain name (`history_entries`): **updated** (some value changed), **new** and **removed**.
5. **Store.** The rows replace the survey's database part; the Excel part is untouched.
6. **Report.** The status line on the Admin page shows, e.g., *"QES: 630 records imported (12 updated, 0 new, 0 removed)"*. Imports that changed something are recorded in the activity log with the changed Frame IDs (up to 30 of each kind), and in the **import history** (`history.db`) with every changed value, old → new. Unchanged automatic runs are not logged.

**Turning a dataset's import off.** Clearing its query and saving removes the dataset's database records too (`admin_database_query`), and auto-refresh skips it. The Excel upload then holds every quarter, and the next upload replaces all of the dataset's records. Pasting the query back and choosing **Import now** brings the database part back.

**Auto-refresh.** With *auto-refresh minutes* above 0, every dataset that has a query is re-imported on that interval. The setting is checked every 30 seconds, so changes take effect without a restart. Each run sends the full queries to the database, so choose the interval with the database's load in mind.

### 4.3 How a page reads the data

1. **Load.** `all_records` reads a survey's records once and keeps them in memory until the file changes (after an upload or an import that changed something). Steps 2 and 3 are for establishment data, which keeps each quarter in `Q#_YYYY_` column names. A social survey's person rows (LFS) give the quarter as a value, so they are read as stored, the database import's rows too (`surveys.quarters_in_column_names`).
2. **Order.** Database-part records come after Excel-part records.
   - **Old → new Frame IDs** (`_apply_frame_map`). The new Frame ID comes from Admin → Frame ID map (table `frame_map` in `main.db`), or else from the record's own row: a second Frame ID column naming another one (`row_new_frame_id`; QES 28-10's `Q2_2026_FRAME_ID`). A record filed under an old Frame ID takes the new one, including its own Frame ID column; the old one is kept for search and the Record card. Every later step, and access, sees only the new Frame ID. If the same part already has a record under the new Frame ID (the file holds both), the old record keeps its Frame ID and joins the new one's licence group (step 5), so the two are never merged row over row. A typed old Frame ID, or one remembered from an earlier session, opens the new one (`search_frame`).
3. **The database quarter comes from the database only.** For the quarter the database part holds (Q3 2026 now), the Excel upload's columns are dropped, so its figures come **only** from the database. A Frame ID the database doesn't return shows no figures for that quarter. Two kinds of Excel columns for that quarter are kept, because they are not figures:
   - the **assignment** columns (auditor, enumerator and supervisor usernames and names), because the queries return no usernames and access follows them;
   - the **licence number**, which groups Frame IDs.

   Earlier quarters (Q4 2025 – Q2 2026) come only from Excel. Without a database import, Excel supplies every quarter.
4. **Merge per Frame ID.** A Frame ID's records are merged in that order.
5. **Licence group.** A page for one Frame ID also includes every other Frame ID the Frame ID map ties to it, and every one that shares **any licence number** with it, from any quarter (one establishment can carry two). The user must be allowed to open the Frame ID they searched; the other Frame IDs then come along even when they aren't assigned to the user, which is how a database view that files the current quarter under an older Frame ID reaches the current one. Each quarter is taken whole from the Frame ID that reported the most figures for it, except that the Frame ID searched keeps its own figures in the database quarter when it has any, and the page notes where each quarter came from.
   - **Database rows without a licence number** (the QES view leaves `LIC_NO` empty for some establishments) join the Frame ID that has had the very same establishment name (`same_establishment`; compared ignoring case, spaces, punctuation and أ/ا, ة/ه, ى/ي). A name links only a database-only Frame ID with a Frame ID from the Excel upload, and only when one of the two has no licence number; two Frame IDs whose licence numbers differ are never linked by name.
   - **The database quarter always comes from a database Frame ID** in the group, even when its figures are still empty (e.g. an FDI row with status *In Progress*), so its status, ISIC and names show instead of the Excel row's.
6. **Calculate** each quarter with the survey's formulas (see `docs/Calculations_and_Comparisons_Reference.md`).

---

## 5. Access control

### Roles (account *Authorization*)

| Role | Opens | Home page lists | Admin pages |
|---|---|---|---|
| **ADMIN** | every Frame ID | every Frame ID the database import holds for the current quarter (all 630 of a QES import); without an import, all assigned in the current quarter | yes |
| **SUPERVISOR** | every Frame ID | same as ADMIN | no |
| **CONTROLLER** | Frame IDs assigned to the employees an admin placed in their team | their team's, per employee | no |
| **USER** | only Frame IDs assigned to them in the current quarter | their own | no |

The admin and supervisor list comes from `auth.all_current_frames`, and everyone else's from `auth.current_frames` (the auditor list, or the current quarter's assignment columns). The search lists (`app.search_choices`) offer `auth.current_frames` and the database import's Frame IDs (`auth.database_frames`), limited to what the user may open: `app.openable_records`, which adds to `auth.visible_records` the Frame IDs only the import has that are one of the user's establishments.

A **suspended** account cannot sign in, and is signed out on its next click. Role changes apply on the user's next click.

### How a Frame ID is matched to a user

- **Current quarter:** the newest quarter in that survey's data (Q3 2026 now). A Frame ID belongs to whoever is assigned to it **in that quarter**. Once it's yours, all its quarters (its history) come with it.
  - **A file without the current quarter** (`auth.assignment_period`). When the Excel upload names nobody in the current quarter — QES 27-10 holds Q4 2025 – Q2 2026 only, and Q3 2026 comes from the database view, which has auditor names but no usernames — the file's newest quarter that names someone decides instead (QES: Q2 2026). FDI's file has its Q3 2026 assignments, so FDI is unchanged. An auditor list (Admin → Auditor assignments) still overrides both.
- **Assignment columns:** any of `Auditor_User_Name`, `ENUMERATOR_User_name`, `AUD_Supervisor_USER_Name`, `ENU_Supervisor_User_Name` (usernames), or `AUDITOR_NAME_*`, `ENUMERATOR_NAME_*` (full names).
- **Matched on:** the account's username and account name, exactly. Similar usernames never match each other.
- **Blank usernames:** when a quarter leaves the username blank but fills in the full name, the app recognises the person from the name. It learns which username goes with which full name from records where both appear. A name counts only if it was seen with the same username at least twice and never with a different one.
- **Supervisor columns hold usernames only.** If a data source has no supervisor username columns, supervisors assigned in the data cannot be matched (SUPERVISOR accounts still see everything).

### Sign-in and sessions

Sessions are signed cookies (`SessionMiddleware`). The signing key comes from the `SESSION_SECRET_KEY` environment variable, or `data/session_secret.txt`, generated once. Every sign-in, page view, upload, import, download and refused access is written to the activity log with the user, role and IP address.

**Known limitation:** account passwords are stored and compared as plain text in `main.db`. Hashing them (e.g. bcrypt) is recommended before wider use.

---

## 6. Operations

| Task | How |
|---|---|
| Start the app | `python run.py` on the server machine (port 8000) |
| Apply a code change | Restart the app; Python and templates load at start-up |
| Read the server log | `logs\asas.log` in the app folder, and the console: start and stop, a copy the share refused, a failed auto-refresh. A new file every 1 MB, the last 5 kept (`app/config.py`; `PR_LOG_DIR` moves it; not in git). The first-run admin password is shown on the console only |
| Python packages | `pip install -r requirements.txt`. `oracledb` / `pyodbc` are only needed for the database connection |
| Load earlier quarters | Admin → Data → the survey's tab: upload the Excel workbook (replaces the Excel part only) |
| Load the current quarter | Admin → Data → the survey's tab: query, Test query, Import now; Admin → Data → Database connection: the connection and auto-refresh minutes. Step by step, with troubleshooting: `docs/database-connection.md` |
| Check what changed | Admin → Data → the survey's tab: its status line, and **Import history** for that survey; Admin → Data → Database connection → **Import history** for all (per Frame ID, with its department and survey, old → new values, UAE time; search by Frame ID, name or license number; admin only); Admin → Action logs → **System logs** (every import, `QES_DB_IMPORTED` / `FDI_DB_IMPORTED` / `…_DB_IMPORT_FAILED`, filtered by survey and result: data came in, no changes, failed; automatic no-change imports are one line per run of them, `database.add_repeated_log`) |
| Read the activity log | Admin → Logs → **User logs**: what people do, the last 30 days by default (every entry is kept, none deleted); filter by authorization, username or name, and From / To in UAE time to look at any period. The database imports are under **System logs** (`database.IMPORT_LOG`). Both tabs also filter by **Department** (Economic / Social / General) and **Survey**, and show each entry's survey, worked out as the log is read (`domain.log_scope`); the .xlsx download follows the same filter and has a Survey column, last |
| Exports | Admin → activity log (all of it, or only the entries the filter matches), users, variable reference (.xlsx) |
| Disclaimers | Admin → Info → Disclaimers: add one, write the English and Arabic in its message box, tick the roles, pick the pages, Save; switch it off or Delete it there |
| Read feedback | Admin → Info → Feedback; a note's link is `/admin#feedback=FB-000123`. **Turn the page off / on** there: off, only admins see the Feedback tab |
| Appearances (colors and side drawings) | Header → Appearance list; every color and drawing in `docs/appearances.md` |
| Hide data from some people | Admin → Users → **Data visibility**: add a rule (project; what — the whole project, pages, fields or records; from whom — roles, users or everyone; remove or mask; on/off and dates; reason). **Preview this rule** shows the pages as a role or user would see them, before saving. Every change is in the card's audit log and the activity log (`VISIBILITY_RULE_*`). Details: `docs/data-visibility.md` |
| Stop importing from the database | Admin → Data → the survey's tab: **Stop importing** (or Database connection: **Stop all imports**). Neither Import now nor the auto-refresh loads it until **Resume importing**; its query and the data imported last stay. Logged as `QES_DB_IMPORT_STOPPED` / `…_RESUMED` |
| Run the tests | `.venv\Scripts\python.exe -m tests`. They use dummy data in temporary folders and never touch `data/`, `uploads/`, the share or Oracle. See `tests/README.md` |
| Change history | `docs/CHANGELOG.md` |

---

## 7. Verification and current state (2026-10-27)

Run on copies of the live databases, without touching the live data.

**Pages and access: all passed**

- **Every Frame ID opens without errors:** 1,268 QES and 392 FDI Frame IDs, both the Calculation and the Comparison page of each (3,320 pages), as an admin.
- **Every user in the Frame ID distribution list** can open every Frame ID listed for them, and each of those pages loads.
- **All 9 SUPERVISOR accounts** can open exactly the same Frame IDs as an admin; nobody else's access changed.

**Where the Q3 2026 figures come from** (each Frame ID's page, admin view), since Q3 is taken from the database only:

| Source of Q3 | QES | FDI |
|---|---|---|
| Database row (same Frame ID, the same licence number or, for a row without one, the same name) | 1,249 | 379 |
| Excel upload | 0 | 0 |
| Nothing: the database has no row for it | 19 | 13 |
| **Total Frame IDs** | **1,268** | **392** |

The current distribution alone: QES 615 of 630 and FDI 181 of 191 take Q3 from the database (§4.3 step 5). Some database rows have no figures yet (e.g. FDI rows *In Progress*); their status, ISIC and names still show. Before the name linking and the database-first rule (2026-10-27), the counts were 1,117 / 305 with figures and 151 / 87 without.

Switching Q3 to database-only changed only the Q3 figures of the 300 QES and 31 FDI Frame IDs that had Q3 in Excel. No earlier quarter changed, and nobody's access changed.

**The database queries.** The QES query reads `AES17.VW_QESIB_Q1_DATA_26`, which holds the QES Q3 2026 data; the FDI query reads `AES17.FIS_2026QRTR_1_SR_DATA_ALL` and sets `3 AS QUARTER`. Both are imported as Q3 2026 (the quarter setting). QES Q4 2025, Q1 2026 and Q2 2026 come from the Excel upload. On 2026-10-27 both queries ran from the dev machine and returned exactly the data last imported (630 and 193 rows). The QES query also needs `T_3_TOTAL, T_4_COST_OF_SALES, T_5_TOTAL_BEGINNING, T_5_TOTAL_END, COMMENT_T_3, COMMENT_T_4, COMMENT_T_5`. Checked against the Excel upload's values for the same establishments, they are `Total_Revenue`, `Operations_Cost`, `Total_Finished_Goods_Begining_Of_period`, `Total_Finished_Goods_End_of_period` and `Comment_Revenue` / `_Expense` / `_Inventory` (see CHANGELOG §5).

**Where each quarter is read from** (every Frame ID, admin view, 2026-10-27): QES Q4 2025, Q1 2026 and Q2 2026 come from the Excel upload for every Frame ID that has them, and Q3 2026 from the database view for every Frame ID that has it; FDI likewise (Q3 2025 – Q2 2026 Excel, Q3 2026 database). No quarter is read from the other source.

**QES database import paused (from 2026-10-28, the user's decision).** Until the QES database comes back, QES is updated by Excel upload only: one file with all four quarters (Q1 2026, Q4 2025, Q3 2026, Q2 2026 blocks, with the 27-10 quirks of §4.1 step 4), Q3 2026 included. FDI keeps its database import. Checked on a copy of the data with a file built in that layout: every quarter of all 636 Frame IDs comes from the file, Q3 included, and access follows the file's Q3 2026 assignments. The query to paste back is in CHANGELOG, "QES database import paused".
