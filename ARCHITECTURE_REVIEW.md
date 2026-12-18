# Architecture Review: Proactive Reporting

**Date:** 2026-12-01
**Scope:** all tracked source code (`app/`, root scripts, templates, static files, docs), on branch `quarters-licence-search-access`.
**Method:** static reading of the code only. No data files, uploads, SQLite databases or the Oracle database were opened.
**Status:** plan approved on 2026-12-01. **Phases 0 and 2 are done**, and the later review finding F11; all three are on the live branch since 2026-12-18. The progress, the decisions and the working rules are in [section 6](#6-progress-decisions-and-working-rules). Since 2026-12-14 the order and the added phases (F11, 5A, 6a, 6b) are in `EXTENSION_PLAN.md` §8, which tracks the progress.

---

## 0. Summary

- The app works and is well documented, but almost all of it lives in two files: `app/app.py` (1,884 lines, 40 routes) and `app/database.py` (1,336 lines).
- **The most urgent problems are security:**
  - User passwords are stored and compared as plain text.
  - Sign-in has no attempt limit.
  - `run.py` serves plain HTTP on every network interface.
- **The biggest structural problems:**
  - Business rules sit inside routes and inside the storage layer.
  - `database.py` and `auth.py` import each other.
  - Importing `app.app` starts the database sync. This is why test scripts must stub it.
- **There are no automated tests.** The two test scripts need a running server. So the plan starts by building a safety net (Phase 0) before anything moves.
- **The plan has 11 small phases.** Every phase except Phase 1 (security) keeps behaviour the same. Each phase can be undone with `git revert`.

---

## 1. Current architecture

### 1.1 Structure (lines of code)

```
proactive_reporting_app/
├── run.py                          6   uvicorn entry point (0.0.0.0:8000)
├── requirements.txt                    8 deps, unpinned (>=)
├── smoke_test.py                  86   HTTP script against a running server
├── verify_dummy.py                47   HTTP script, same helpers copied
├── make_sample_data.py            81   writes sample_data/*.xlsx
├── generate_variables_workbook.py 257  writes the variables .xlsx at the root
├── Proactive_Reporting_QES_FDI_Variables.xlsx   generated output, committed
├── sample_data/                        dummy Excel files
├── docs/                               ARCHITECTURE, CHANGELOG, calc reference (EN/AR), guides
└── app/
    ├── app.py                   1884   FastAPI app: middleware, Jinja setup, 40 routes,
    │                                   establishment matching, comparison logic, startup hooks
    ├── database.py              1336   SQLite + local/durable sync + schema + users, logs,
    │                                   settings, feedback, records, record-merge rules
    ├── i18n.py                   762   EN/AR text dictionary
    ├── excel_utils.py            603   Excel reading, quarter layout, sheet parsers
    ├── variable_reference.py     520   variables workbook (admin download)
    ├── db_import.py              514   JDBC URL parsing, Oracle/SQL Server connect, import,
    │                                   change history, auto-refresh thread
    ├── auth.py                   364   sign-in, session user, row-level access rules
    ├── calculations_fdi.py       324   FDI asset equation
    ├── calculations_qes.py       318   QES value added, profit and so on
    ├── survey_layouts.py         266   expected Excel column lists
    ├── calc_common.py            261   header normalising, column lookup, periods
    ├── feedback.py               177   feedback validation and attachments
    ├── dummy_data.py             134   dummy rows (used at runtime by variable_reference)
    ├── logs_export.py             84   xlsx exports (logs, users, assignments, history)
    ├── session_middleware.py      77   (unused; see L1)
    ├── disclaimers.py             69
    ├── tempstore.py               32   upload stash in uploads/
    ├── sanitize.py                29
    ├── templates/  18 files            admin.html 630, guide.html 425, _feedback_admin.html 355 …
    └── static/                         style.css 548, charts.js 426, barchart.js, no-copy.js, scenery/
```

### 1.2 Entry points and background work

| What | Where | Notes |
|---|---|---|
| Web server | `run.py`, which runs `uvicorn app.app:app` | Binds `0.0.0.0:8000`, no reload. Its docstring says 127.0.0.1. |
| Second entry point | `app/app.py:1882` (`__main__`) | Binds `127.0.0.1:8000` with `reload=True`, so the two entry points use different settings. |
| Import-time start-up | `app/app.py:35`, which calls `db.init_db()` | Hydrates the local DBs, creates tables, syncs, and starts the sync thread **at import**. |
| Thread `db-durable-sync` | `database.py:166` | Every 60 s it copies changed local DBs to `data/`. |
| Thread `db-auto-refresh` | `db_import.py:494` | Checks every 30 s and re-imports from Oracle/SQL Server every N minutes. |
| Thread `warm-up` | `app.py:300` | Compiles the templates and loads records after a restart. |
| Shutdown hook | `app.py:56` | A final `sync_now()`. |
| CLI tools | the root `*.py` scripts | Sample data, the variables workbook, smoke checks. |

### 1.3 Internal dependencies

```
app.py ──► auth, database, db_import, excel_utils, feedback, disclaimers, i18n, tempstore,
           variable_reference, logs_export, calc_common, calculations_qes, calculations_fdi, sanitize
auth ─────► database, calc_common
database ─► auth*, calc_common*, calculations_qes*, excel_utils*      (* deferred imports inside functions)
db_import ► database, excel_utils, auth, calculations_qes, calculations_fdi, calc_common, survey_layouts
logs_export ► database (only for uae_time / uae_clock)
variable_reference ► calculations_qes, calculations_fdi, dummy_data
```

`database ⇄ auth` is a **circular import**, held together by imports deferred into functions (`database.py:1123`). The storage layer also depends on business modules such as `calculations_qes.LICENSE_NUMBER`.

### 1.4 Data flow

**Write paths**

```
Admin Excel upload ─► tempstore (uploads/) ─► excel_utils (sheet → rows → quarter-placed records)
                   ─► database.replace_records / replace_quarter_records ─► records table (JSON blob per row)
Oracle / SQL Server ─► db_import.fetch_rows ─► excel_utils.records_from_rows ─► to_excel_names
                   ─► history_entries (diff) ─► database.replace_records (database part) + import_history
Every request      ─► database.add_log (59 call sites in app.py)
```

**Read path (every survey or compare page)**

```
database.all_records(type)               cached until the .db file changes
  ├ _normalize_stored_columns            old uploads → quarter labels
  ├ _quarter_uploads_first               a quarter's own upload replaces that quarter
  ├ _apply_frame_map                     old → new Frame IDs
  ├ _align_database_names                database spellings → Excel spellings
  └ _database_quarters_only              database owns the current quarter
auth.visible_records(user)               who may open which Frame IDs
app.openable_records / frame_choices / establishment_group / licence_row   (licence grouping)
calculations_qes / calculations_fdi      per-quarter figures
app.compare_view                         headline, inventory, employees, ISIC, ±30% flags, chart
Jinja template                           HTML
```

**Storage:** each database has a local working copy in `%LOCALAPPDATA%` and a durable copy in `data/` on the share. The durable copy is a whole-file copy made with the SQLite backup API.

### 1.5 External dependencies

`fastapi`, `uvicorn[standard]`, `jinja2`, `python-multipart`, `itsdangerous` (needed by Starlette's session middleware), `openpyxl`, `oracledb`, `pyodbc`. All are unpinned (`>=`).

### 1.6 What already works well (keep it)

- SQL is parameterised everywhere. The few f-string WHERE clauses are built from constants only.
- **The local + durable copy design** fixes a real SMB locking problem, and it is documented.
- **Feedback attachments** are checked by content, not by extension. Stored names come from a strict pattern, and `nosniff` is set.
- **Account handling:**
  - Suspended and removed accounts are signed out on their next click.
  - The last active admin can't be removed or demoted.
- **Logging and caching:**
  - Every view, upload, import and refusal is logged with the user, role and IP.
  - `Cache-Control: no-store` is set on pages, and static files are versioned.
- The `.claude/settings.json` deny rules keep AI tools away from data files.
- The docs are rich: architecture, changelog, the calculation reference in EN/AR, and the guides.

---

## 2. Issues by priority

### High

| # | Issue | Where | Why it matters |
|---|---|---|---|
| H1 | **Passwords are stored as plain text and compared with `==`.** The bootstrap admin, the Account-sheet upload and the Admin form all save the raw password. | `auth.py:67-71`, `database.py:298`, `:414-416`, `:499-519` | Anyone who can read `main.db` (local copy, share copy, backups) gets every password. `==` is also not a constant-time comparison. |
| H2 | **Sign-in has no attempt limit, and the server runs on plain HTTP on all interfaces.** | `app.py:541-552`, `run.py:6` | Passwords can be guessed without limit. Passwords and session cookies cross the network in clear text. |
| H3 | **Importing the app has side effects.** `app.py` calls `db.init_db()` at import, which hydrates and syncs the DBs and starts a thread. `database.py` creates folders at import. | `app.py:35-39`, `database.py:41,44,382-383` | Any test or tool that imports the app can push stale local DBs over `data/`. The current test scripts must stub four functions to stay safe. |
| H4 | **No automated tests.** `smoke_test.py` and `verify_dummy.py` need a running server on port 8000, and they copy the same helpers (`post_form`, `post_file`, `upload_two_step`). | root scripts | Refactoring without tests risks silent changes to calculations and access rules. |
| H5 | **`app.py` is a god module:** routes, the Jinja setup, middleware, startup hooks, establishment matching (about 330 lines), comparison logic and upload processing. | `app.py` (`compare_view` 161 lines at `:1717`, `upload_confirm` 87 lines at `:1258`, `survey_search` 74 lines at `:1638`) | It is hard to read, review and test. One change touches a 1,900-line file that other sessions edit at the same time. |
| H6 | **`database.py` mixes five concerns:**<br>• file sync<br>• schema and migrations (`init_db`, 179 lines)<br>• repositories for 9 tables<br>• **business rules** for merging records<br>• display formatting (`uae_time`)<br>It is also in an import cycle with `auth.py`. | `database.py:205`, `:1109-1260`, `:1123` | The layering is inverted: the storage layer knows survey rules. A rule can't be tested without SQLite. |
| H7 | **The durable sync is a last-writer-wins whole-file copy, with no single-instance guard.** | `database.py:135-163` | If two machines run the server at the same time (for example two VDI sessions), each overwrites the other's `data/*.db`, and data is lost silently. *This depends on how the app is run; see Decisions.* |

### Medium

| # | Issue | Where | Why it matters |
|---|---|---|---|
| M1 | **The admin check is copy-pasted into 18 routes**, while a helper (`admin_only`) exists and is used in only 5. | `app.py:748, 897, 941, 963, 984, 1004, 1064, 1081, 1100, 1123, 1218, 1240, 1264, 1351, 1367, 1383, 1549, 1590` vs `:1404` | A new admin route that forgets the check is open to every user. |
| M2 | **No CSRF protection** on the POSTs that change state: users, suspend, remove, uploads, DB connection, queries, disclaimers. | all `@app.post` routes | It relies only on the cookie's default `SameSite=Lax`. |
| M3 | **Open redirect:** `/lang/{lang}?next=` redirects to any URL. | `app.py:184-186` | A phishing link can bounce users from the real site to a fake one. |
| M4 | **Secrets at rest:**<br>• The Oracle/SQL Server password is stored as plain text in `settings` and copied to the share every minute.<br>• The bootstrap admin password is written to `data/bootstrap_admin_credentials.txt` and printed. | `app.py:1568-1570`, `database.py:300-311` | The credentials outlive their use and spread with the copies. |
| M5 | **Error handling:**<br>• 10 broad `except Exception` blocks.<br>• Raw exception text goes unquoted into redirect URLs (`/admin?error={exc}`).<br>• Both background loops swallow every error with `pass`.<br>• `print()` is used instead of `logging`. | `app.py:1233, 1342`, `database.py:172-173`, `db_import.py:511-512` | Failures in auto-refresh or sync are invisible. Error text can break the URL or leak internals. |
| M6 | **Record origin is a string prefix.** `source_file` starting with `"Database: "` or `"Quarter Q#_YYYY: "` decides the merge behaviour. `auth.py` checks `startswith("Database")` with its own literal. | `database.py:985-1012`, `auth.py:336` | Renaming a file label or the constant changes data merging. It is easy to break and impossible to index. |
| M7 | **`settings` is a grab-bag:** credentials, queries, import status JSON, hashes, `loaded_at`, upload metadata JSON and feature toggles all share one key-value table. | `database.py:240`, `db_import.py:365`, `:475` | There is no schema, no validation, and secrets sit next to UI toggles. |
| M8 | **Module-level caches have no locks**, yet are shared by the request thread pool and the background threads.<br>`all_records()` hands out shared mutable objects, protected only by the comment "callers must not modify". | `database.py:1072`, `auth.py:199, 290, 317`, `app.py:432` | Races are rare but possible during an auto-refresh. One accidental mutation corrupts every later page until the next restart. |
| M9 | **Duplicated logic and constants:**<br>• the roles tuple, twice<br>• the xlsx header styles, twice<br>• the xlsx `StreamingResponse` block, 5 times<br>• 4 near-identical `*_redirect` helpers<br>• `calc_qes`/`calc_fdi` wrappers that are identical<br>• the quarter regex in 10 places across 6 files<br>• the quarter sort key in 4 places<br>• the UTC timestamp expression, 13 times | `app.py:113`/`disclaimers.py:15`; `logs_export.py:14`/`variable_reference.py:28`; `app.py:1014…1392`; `:1162, 1196, 1399, 1419` | Changes have to be made in several places, and the copies drift (see M10). |
| M10 | **The ±30 % rule exists twice with different boundaries.** `growth_flag` flags at `>= 30` using `GROWTH_FLAG_PCT`, while `compare_view` flags at `> 30` with a hard-coded 30. | `app.py:91-100` vs `app.py:1840` | A change of exactly 30 % is flagged in one table and not in the other. |
| M11 | **Business logic sits in routes:** `compare_view` works out the headline, inventory continuity, employee change, ISIC stability, ±30 % flags and chart series inline. | `app.py:1761-1867` | It can't be unit-tested, and the rules are hidden in an HTTP handler. |
| M12 | **Survey knowledge is spread over about 8 files:**<br>• `SURVEY_TYPES` in database.py<br>• `SURVEY_LABELS`, `CALCULATED_TYPES`, `CHART_VARIABLES` and `FDI_FLAG_METRICS` in app.py<br>• `SURVEY_QUARTERS` and `READ_COLUMNS` in db_import.py<br>• `LICENSE_NUMBER` in calculations_qes.py (also used by FDI, database and auth) | — | Adding a survey or a field means hunting through files. |
| M13 | **Log volume:** every page view writes a row to `main.db`, which is copied whole to the share after each change. There is no retention. | 59 `add_log` calls | The per-minute sync gets slower as the log grows. `history.db` was already split out for this reason. |
| M14 | **The annual ISIC lookup falls back to substring matching:** Frame ID `1234` can match `91234`. | `database.py:1331-1332` | A wrong establishment's ISIC history can appear without any warning. |

### Low

| # | Issue | Where |
|---|---|---|
| L1 | **Dead code** (no references found): see the table below. | — |
| L2 | **Inconsistent naming:**<br>• *licence* / *license* mixed (`licence_group`, `license` params, `LICENSE_NUMBER`)<br>• `db` means the SQLite module while "DB" means Oracle in `db_import`/`db_url`<br>• `logs_export` also builds the users, assignments and history workbooks<br>• `excel_utils` holds the account-sheet parsing<br>• `calc_common` vs `calculations_*`<br>• `require_login` returns `None` but is annotated `-> dict` and adds nothing over `auth.current_user` | various |
| L3 | **Two entry points with different host and reload settings.** `run.py`'s docstring contradicts its code. | `run.py`, `app.py:1882` |
| L4 | **Unpinned dependencies** (`>=`) and no lock file, so the share's `.venv` can't be rebuilt reliably. | `requirements.txt` |
| L5 | **Root clutter:** a generated `.xlsx`, tool scripts, two smoke scripts and empty `run_launch.*.log` files sit next to `run.py`. | root |
| L6 | **Templates:**<br>• inline `style=` attributes (admin.html 82, guide.html 50)<br>• inline `<script>` blocks (admin.html 3, _feedback_admin.html, the compare pages)<br>• `admin.html` is a single 630-line page<br>• Admin success and error messages are English-only literals in Python, while the UI is bilingual | `app/templates/`, `app.py:906-995` |
| L7 | **EN/AR labels are also hard-coded outside `i18n.py`.** | `app.py:141-147`, `calculations_fdi.py:238`, `variable_reference.py` |
| L8 | **Deprecated APIs:** `@app.on_event` (3 times; FastAPI now uses a lifespan handler) and `datetime.utcnow()` (12 times). | `app.py:56, 300, 314` |
| L9 | **Repeated reads on every request:** `current_user` (`get_user`), `render` (`get_settings` + `list_disclaimers`), `account_name` and `with_account_names` (`list_users` scans). | `auth.py:55, 81`, `app.py:167, 804` |
| L10 | **The SELECT-only guard is a regex.** `SELECT … FOR UPDATE` or functions with side effects pass it. The rollback helps, but a read-only DB account is the real control. The thick-mode fallback connect has no timeout. | `db_import.py:270-279`, `:234-235` |

**Dead-code inventory (L1)**

| Item | Evidence |
|---|---|
| `app/session_middleware.py` (77 lines) | The app imports Starlette's `SessionMiddleware`. Nothing imports this file. |
| `app/static/barchart.js` | Referenced by no template, only in `docs/ARCHITECTURE.md`. |
| `app/static/no-copy.js` | Referenced by no template. **Confirm** that the copy-blocking is meant to be off. |
| `templates/dashboard_auditor.html`, `dashboard_team.html` | Never rendered or included. |
| `templates/survey_generic.html` + the `raw_fields` branch | Reached only for survey types outside `CALCULATED_TYPES`, but `CALCULATED_TYPES == SURVEY_TYPES` (`app.py:1687-1705`). |
| `database.records_by_frame`, `database.distinct_frame_ids` | Defined, never called. |
| `auth.role_mode` | Defined, never called; only its docstring mentions it. |
| `calculations_qes.available_periods`, `calculations_fdi.available_periods` | Defined, never called. |
| Unused imports | `app.py:27` `plain_text`; `calculations_qes.py:47` `fmt`, `period_label`. |
| `CALCULATED_TYPES` | It equals `SURVEY_TYPES`. |

---

## 3. Target architecture

### 3.1 Principles

1. **Four layers with a single dependency direction:**
   - **web** (HTTP) → **services** (use cases) → **domain** (pure rules), plus **data** (SQLite) and **integrations** (Excel, external SQL).
   - **domain** imports nothing from the app.
   - **data** imports only `config`.
   - Nothing imports **web**.
   - A small test can enforce these rules.
2. **No work at import time.** `create_app()` builds the app. Startup and shutdown happen in FastAPI's lifespan handler.
3. **One place for each fact:**
   - one survey registry (types, quarters collected, labels, key columns)
   - one quarter module (format, order, labels)
   - one config module (paths, limits, intervals, thresholds, feature flags)
4. **Same stack, same storage:**
   - FastAPI + Jinja + SQLite stay.
   - The local + durable copy design stays.
   - The URL paths, DB file names and stored JSON format stay. Phase 8 is the only schema change.
5. **Plain modules and functions, not class hierarchies.** The app is about 10k lines, and the structure should stay that light.

### 3.2 Proposed structure

```
proactive_reporting_app/
├── run.py                         the only entry point; host/port from config
├── requirements.txt               direct dependencies, pinned (==)
├── app/
│   ├── main.py                    create_app(): middleware, routers, static, lifespan
│   ├── app.py                     thin alias: `app = create_app()` (keeps `app.app:app` working)
│   ├── config.py                  every path / limit / interval / threshold / flag, env-overridable
│   ├── web/                       HTTP only: read the request → call a service → render
│   │   ├── deps.py                current_user, require_user, require_admin, lang (FastAPI Depends)
│   │   ├── security.py            CSRF token, safe_next(), sign-in throttle
│   │   ├── rendering.py           Jinja env, filters (fmt, pct, uae_time …), render()
│   │   ├── responses.py           xlsx_response(), admin_redirect(section, message | error)
│   │   └── routes/
│   │       ├── auth.py            /login  /logout  /lang
│   │       ├── home.py            /  /dashboard  /guide
│   │       ├── surveys.py         /survey/{type}
│   │       ├── compare.py         /compare/{type}
│   │       ├── feedback.py        /feedback, /feedback/files
│   │       └── admin/             one file per Admin card
│   │           page.py  users.py  uploads.py  assignments.py  frame_map.py
│   │           database.py  disclaimers.py  feedback.py  logs.py  import_history.py
│   ├── services/                  use cases: no Request objects, no SQL
│   │   ├── accounts.py            sign-in, password hashing, suspend, teams
│   │   ├── access.py              who opens which Frame IDs (today's auth.py rules)
│   │   ├── records.py             all_records(): load + merge rules + cache (locked)
│   │   ├── establishments.py      frame choices, licence grouping, merged rows
│   │   ├── survey_page.py         the survey page's data
│   │   ├── comparison.py          headline, inventory, employees, ISIC, ±30 % flags, chart
│   │   ├── uploads.py             the four upload kinds (accounts, auditor list, map, survey)
│   │   ├── db_import.py           import, change history, auto-refresh scheduler
│   │   ├── activity_log.py        writing, repeated-check folding, user/system filters
│   │   ├── disclaimers.py
│   │   └── feedback.py
│   ├── domain/                    pure Python, no I/O; fully unit-tested
│   │   ├── surveys.py             registry: QES, FDI, AES, FIS; quarters collected; labels
│   │   ├── quarters.py            Q#_YYYY parse / order / label, fit_quarter, latest_quarter
│   │   ├── columns.py             header normalising and lookups (today's calc_common)
│   │   ├── record_merge.py        Excel vs database quarters, Frame ID map, name alignment
│   │   ├── assignment_columns.py  auditor / enumerator / supervisor / licence columns
│   │   ├── qes/   variables.py  calculations.py  layout.py
│   │   └── fdi/   variables.py  calculations.py  layout.py
│   ├── data/                      SQLite only
│   │   ├── connection.py          get_conn(); paths from config
│   │   ├── schema.py              CREATE TABLE + numbered migrations (schema_version table)
│   │   ├── durable_sync.py        local ↔ share copies, single-instance lock
│   │   └── repos/   users.py  logs.py  settings.py  records.py  assignments.py
│   │                frame_map.py  history.py  feedback.py  disclaimers.py
│   ├── integrations/
│   │   ├── excel/       reader.py  quarter_layout.py  sheets.py  workbooks.py
│   │   └── sql_source/  jdbc_url.py  connect.py  query.py
│   ├── i18n/            __init__.py  en.json  ar.json
│   ├── templates/       base.html  pages/  partials/  admin/ (one partial per card)
│   └── static/          css/  js/  img/  scenery/
├── tools/               generate_variables_workbook.py  make_sample_data.py
├── tests/               conftest.py  unit/  integration/  smoke/
├── sample_data/
└── docs/
```

### 3.3 Where today's code goes

| Today | Target |
|---|---|
| `app.py`: routes | `web/routes/*` |
| `app.py`: `render`, filters, globals, `no_store_pages` | `web/rendering.py`, `main.py` |
| `app.py`: `merged_row`, `frame_choices`, `same_establishment`, `licence_group`, `licence_row`, `openable_records`, `establishment_group`, `history_frame_ids` | `services/establishments.py` |
| `app.py`: body of `compare_view`, `growth_flag`, `trend_cls`, `CHART_VARIABLES`, `FDI_FLAG_METRICS` | `services/comparison.py` (thresholds → `config.py`) |
| `app.py`: `upload_confirm` branches, `assignment_summary`, `frame_map_summary` | `services/uploads.py` |
| `app.py`: `log_filter`, `filtered_logs`, `_uae_box` | `services/activity_log.py` |
| `auth.py`: login and session | `services/accounts.py`, `web/deps.py` |
| `auth.py`: access rules | `services/access.py` |
| `database.py`: paths, `get_conn` | `data/connection.py` |
| `database.py`: `init_db` | `data/schema.py` |
| `database.py`: hydrate, `sync_now`, sync thread | `data/durable_sync.py` |
| `database.py`: users, logs, settings, … | `data/repos/*` |
| `database.py`: `_database_quarters_only`, `_quarter_uploads_first`, `_apply_frame_map`, `_align_database_names`, `_normalize_stored_columns` | `domain/record_merge.py`, called by `services/records.py` |
| `database.py`: `uae_time`, `uae_clock` | `web/rendering.py` filters |
| `calc_common.py` | `domain/columns.py` + `domain/quarters.py` |
| `calculations_qes.py` / `calculations_fdi.py` | `domain/qes/*` / `domain/fdi/*` |
| `survey_layouts.py` | `domain/qes/layout.py`, `domain/fdi/layout.py` |
| `excel_utils.py` | `integrations/excel/*` |
| `db_import.py`: URL, connect, fetch | `integrations/sql_source/*` |
| `db_import.py`: import, history, scheduler | `services/db_import.py` |
| `logs_export.py`, `variable_reference.py` | `integrations/excel/workbooks.py` |
| `tempstore.py`, `sanitize.py`, `disclaimers.py`, `feedback.py` | same files, under `services/` or `web/` |
| `dummy_data.py` | `domain/sample_rows.py` (still used at runtime by the variables workbook) |
| `smoke_test.py`, `verify_dummy.py` | `tests/smoke/` (one shared helper module) |

---

## 4. Refactor plan

**Rules for every phase:**
- Do one small commit per step.
- Run the tests before and after each step.
- Never open or copy real data files; tests use `dummy_data` and `sample_data/` in temporary folders.
- Keep the URLs unchanged.
- Restart the live server after each merged phase.
- To roll back, `git revert` the commit.
- Phases 2 to 7 **only move or remove code**, and their tests must give identical results.

### Phase 0: safety net (no behaviour change) · size M
1. Make the two data folders configurable through environment variables (`PR_DATA_DIR`, `PR_LOCAL_DATA_DIR`). The defaults stay exactly as today. This is the only app change in this phase.
2. Add `pytest` and `tests/conftest.py`. It sets up temporary data folders, stubs the sync, and loads the dummy rows.
3. **Characterisation tests** that pin down today's results:
   - `calc_qes`/`calc_fdi` output for every dummy row, saved as golden JSON.
   - The access rules: which Frame IDs an ADMIN, SUPERVISOR, CONTROLLER and USER see.
   - Survey and compare pages through FastAPI's `TestClient`, checking status codes and the key figures in the HTML.
   - Parsing of `sample_data/*.xlsx`.
   - `db_import.import_dataset` with a fake `fetch_rows`.
   - A test that every `/admin*` route refuses a non-admin.
4. Merge the two smoke scripts into `tests/smoke/` with one shared helper module.

**Done when:** the tests pass twice in a row on today's code without touching `data/`.

### Phase 1: security fixes (behaviour changes, one commit each) · size M
1. **Password hashing:**
   - Use PBKDF2-SHA256 from the standard library (`hashlib`), with a salt per user, compared with `hmac.compare_digest`.
   - No forced reset: a plain stored value is accepted once and re-saved as a hash at the next successful sign-in.
   - The Account-sheet upload and the Admin form hash before saving.
2. **Sign-in throttle:** after 5 failures for a username + IP within 15 minutes, make the user wait. Log it.
3. **`/lang?next=`:** accept only relative, same-site paths.
4. **CSRF:** add a per-session token to every POST form, through a `base.html` macro, and check it in a middleware.
5. **Error messages:** quote every message put into a redirect. Show a short message and log the details.
6. **Bootstrap admin:** don't keep the password file after the first admin sign-in.
7. **DB password:** keep it out of `main.db`, using an environment variable or a value protected with Windows DPAPI.
8. **HTTPS:** decide with infrastructure (a reverse proxy or uvicorn TLS). Then set the session cookie to `https_only`.

**Done when:** the tests pass, and an existing account signs in with its current password.

### Phase 2: remove dead code (no behaviour change) · size S
Delete the items in the L1 table, one commit per item. The only exception is `no-copy.js` if you want it kept.

**Done when:** grep shows no references, the tests pass and the server starts.

### Phase 3: config, app factory, logging (no behaviour change) · size M
1. **`config.py`** collects:
   - paths, host and port
   - intervals: sync 60 s, auto-refresh tick 30 s, DB timeout 15 s
   - limits: `LOGS_SHOWN`, `LOG_DAYS_SHOWN`, `IMPORT_HISTORY_SHOWN`, the feedback limits
   - thresholds: ±30 %, the minimum average compensation
   - `ALL_USERS_SEE_ALL_RECORDS`
2. **`create_app()`** goes in `app/main.py`:
   - `init_db`, the threads and the shutdown sync move into the lifespan handler.
   - `app/app.py` keeps `app = create_app()`, so `run.py` and the live server work unchanged.
3. **One entry point:** `run.py` reads the host and port from config. Drop the `__main__` block in `app.py`.
4. **Logging:** use the `logging` module (console + rotating file) instead of `print`. The background loops log their exceptions instead of `pass`.
5. **Timestamps:** one `utc_now_iso()` helper replaces the 13 repeated expressions and the deprecated `utcnow()`.

### Phase 4: remove duplication in the web layer (no behaviour change) · size S
1. **One `require_admin` dependency** replaces the 18 copied checks and `admin_only`. The Phase 0 test confirms every admin route still refuses non-admins.
2. **Shared helpers:**
   - `xlsx_response()` replaces the five `StreamingResponse` blocks.
   - `admin_redirect(section, …)` replaces the four redirect helpers.
3. **One copy of each:**
   - one `ROLES` constant
   - one quarter module (format and sort)
   - one workbook style module
4. **One ±30 % rule.** You decide `>` or `>=` (see Decisions). This is the only visible change in the phase.

### Phase 5: split `app.py` into routers (no behaviour change) · size M
1. Move the routes verbatim into `web/routes/*`, one area per commit.
2. `app.py` becomes wiring.

**Done when:** a test that lists `app.routes` (method, path, name) gives the same list before and after.

### Phase 6: move business logic out of routes (no behaviour change) · size M
1. Create `services/establishments.py`, `services/comparison.py` and `services/uploads.py` as in table 3.3.
2. `compare_view` shrinks to about 30 lines.
3. Add unit tests for each moved function. The Phase 0 page tests must stay identical.

### Phase 7: split `database.py` and break the import cycle (no behaviour change) · size L
1. **Split the storage code:**
   - `data/connection.py` and `data/schema.py`: `init_db` is split per database, with a `schema_version` table.
   - `data/durable_sync.py`.
   - `data/repos/*`.
2. **Move the record-merge rules** to `domain/record_merge.py`, called by `services/records.py`. That module owns the cache, behind a lock, and hands out read-only data.
3. **Move the column constants** (assignment columns, `LICENSE_NUMBER`) into `domain/`, so that `data` and `access` no longer import each other.
4. **Move `uae_time` and `uae_clock`** into the rendering filters.

**Done when:** a dump of `all_records()` for the dummy data is byte-identical before and after.

### Phase 8: data model clean-up (schema change: back up `data/` first) · size M
1. **`records` table:** add `part` (`excel` / `quarter` / `database`) and `quarter` columns, back-filled from today's `source_file` prefixes. The code stops parsing the prefixes.
2. **`settings` table:** move the import status, hashes and upload metadata into their own small tables. Keep secrets out (see Phase 1).
3. **`logs` table:**
   - Add indexes on `time` and `action`.
   - Agree on retention, or move page-view entries out of `main.db`, so the per-minute copy stays small.
   - Store survey and department as columns, and stop parsing text in `log_scope.py`. *(Added 2026-12-08: the Action logs' Department and Survey filters work them out from each entry's action and details.)*
4. **Single-instance lock** on the share: a second server refuses to start, or warns.

**Done when:** a migration test passes on a dummy DB, and an old DB opens and migrates. To roll back, restore the backup.

### Phase 9: front-end tidy (no behaviour change) · size M
1. **Scripts:** move the inline scripts to `static/js/` (`admin.js`, `feedback-admin.js`, `compare.js`).
2. **Styles:** turn the inline `style=` attributes into CSS classes.
3. **Admin page:** split `admin.html` into one partial per card.
4. **Text:**
   - Route Admin messages through `i18n`.
   - Optionally move `i18n.py` to `en.json` and `ar.json`.

**Done when:** Edge headless screenshots match before and after, in Light/Night and EN/AR.

### Phase 10: operations · size S
1. Pin the dependencies (`requirements.txt` with `==`).
2. **Continuous integration:** run `pytest` and `ruff` on every push, on the organisation's GitHub, and add the layering test.
3. Update `docs/ARCHITECTURE.md` to the new layout.

---

## 5. Decisions needed before starting

1. **Approve the plan and its order.** Phase 1 is the only one that changes behaviour, besides the ±30 % boundary in Phase 4. It can also run first, before Phase 0, if you want the security fixes sooner.
2. **The ±30 % boundary:** should exactly 30 % be flagged (`>=`, as `growth_flag` does) or not (`>`, as the flags table does)?
3. **Sign-in throttle policy:** is 5 failures per 15 minutes acceptable?
4. **HTTPS:** can the server get a certificate or sit behind a reverse proxy? This is an infrastructure decision.
5. **Single instance (H7):** is the server ever started from two machines at once? If so, Phase 8's lock moves up to Phase 1.
6. **Dead files:** OK to delete `barchart.js` and `no-copy.js`? `no-copy.js` blocks copying from results and is currently not loaded.
7. **Phase 8 schema change:** OK to add columns to the survey databases, after a backup of `data/` that you make yourself?

---

## 6. Progress, decisions and working rules

### 6.1 Decisions (2026-12-01)

| # | Question | Decision |
|---|---|---|
| 1 | Plan and order | **Approved, in this order.** |
| 2 | ±30 % boundary | Use **one shared function**, so both tables always match. **Still open:** is exactly 30 % flagged or not? The answer is needed by Phase 4. |
| 3 | Sign-in throttle | **Yes:** wait after 5 failed sign-ins in 15 minutes. |
| 4 | HTTPS | **Add support, off by default (configurable).** The owner confirms a certificate with IT. |
| 5 | Two machines at once | **Still open** (yes / no / possibly). If yes or possibly, add a lock file so a second instance refuses to start, and move it up to Phase 1. |
| 6 | Dead code | **Yes**, delete `barchart.js`, `no-copy.js` and the rest of the L1 list. |
| 7 | Phase 8 column changes | **Yes.** The owner has backed up `data/`. Phase 8 still needs the owner's go-ahead before it starts. |

### 6.2 Working rules for every phase (set by the owner)

**Data protection**
- **Never** open, read, print, copy or summarise real data: `data/`, `uploads/`, database files, the network share, Oracle, `.env` or credentials.
- **Never** delete, overwrite, move or migrate real data files. Never run the sync or connect to the share or Oracle.
- Tests use temporary folders and fake or dummy data only, and never point at real paths.
- Don't change URLs, database file names or the stored data format. The exception is Phase 8, after the owner's approval.
- Never commit data files, databases or secrets to git.
- If a step needs real data or a real connection, **stop and ask**.

**Quality**
- Change no features or behaviour. Only change structure, cleanliness and the approved security fixes.
- Make small, focused changes, with a commit after each logical step and a clear message.
- Keep naming consistent, remove duplication, and keep functions short and readable. Comment only where the logic is not obvious.
- After each phase:
  1. Run all the tests and confirm the results are identical.
  2. Summarise what changed.
  3. **Stop and wait for the owner.**

### 6.3 Progress

| Phase | Status | Commits |
|---|---|---|
| 0: safety net | **Done 2026-12-01** | `6c0ed16`, `381486d`, `17b81ac`, `93539b7`, `7d18216` |
| 1: security fixes | **Postponed** by the owner (2026-12-14); stays in the plan | — |
| 2: remove dead code | **Done 2026-12-14** (CALCULATED_TYPES kept: it now guards the Calculations page as it guards the Comparison page) | see `EXTENSION_PLAN.md` §8 |
| 3 – 10 | Not started: order and progress in `EXTENSION_PLAN.md` §8 | — |

**Phase 0: what was done**
- **Folder settings:** the app reads three optional environment variables, `PR_DATA_DIR`, `PR_LOCAL_DATA_DIR` and `PR_UPLOAD_DIR`. When they are unset, the folders are exactly as before. This is the only app change.
- **`tests/`:** 53 tests, using the standard library's `unittest`, so nothing new was installed. Run them with `.venv\Scripts\python.exe -m tests`. Details are in [tests/README.md](tests/README.md).
- **Isolation (`tests/__init__.py`):** temporary folders, no copy to the share, a blocked database connection, a fixed date (2026-12-01), and a hard stop if any app folder is a real one.
- **Golden files (`tests/golden/`, 88 files):** today's results, which every later phase must reproduce. They cover:
  - calculations for all 40 dummy records
  - the access rules for each role
  - 44 pages in English and Arabic
  - the refusal of every `/admin` route for non-admins
  - sign-in and account actions
  - uploads and downloads
  - the database import with a fake query
  - logs, feedback and disclaimers
- **Smoke run:** `tests/smoke/run_smoke.py` replaces `smoke_test.py` and `verify_dummy.py`. It starts its own server with temporary folders.

**Phase 0: results**

| Run | Result |
|---|---|
| Recording run | 53 tests OK |
| Normal run 1 | 53 tests OK, identical to the golden files |
| Normal run 2 | 53 tests OK, identical |
| Smoke run on its own server | 17 of 17 checks passed |

**Behaviour pinned as it is today (to change only on purpose):**
- **±30 % flag:** the Asset equation table flags exactly ±30 % (`>=`), while the flags table does not (`>`). Phase 4 makes this one shared function (decision 2).
- **Auditor list matching:** with an auditor list, a username is also matched by the full names the data pairs with it. In the dummy data, auditor1 is paired with "Fatima Auditor", so auditor1 also gets Fatima's listed Frame ID.

*These findings come from reading the code, not from running it against real data. Line numbers refer to the working tree on 2026-12-01.*
