# Tests

Automated tests for Asas. They use **dummy and made-up data only**, in temporary folders. They never read or change `data/`, `uploads/`, the network share or the Oracle database.

## Run them

From the project folder:

```
.venv\Scripts\python.exe -m tests          all tests (about 4–5 minutes from the share; most of it is loading the app)
.venv\Scripts\python.exe -m tests -v       the same, listing each test
.venv\Scripts\python.exe -m unittest tests.test_calculations     one file
```

They use Python's own `unittest`, so they need nothing beyond the app's own packages.

## How they stay away from real data

`tests/__init__.py` runs before any app code. It does five things:
- It points both database copies, the uploads folder and the server log at a new temporary folder, which is removed when the run ends.
- It switches off the copy to the share, the start-up hydration and the auto-refresh.
- It makes any database-server connection fail.
- It fixes "today" at 2026-12-01.
- It stops the run at once if any app folder is still a real one.

The app reads its folders from `PR_DATA_DIR`, `PR_LOCAL_DATA_DIR`, `PR_UPLOAD_DIR` and `PR_LOG_DIR` (`app/config.py`). When these are unset, it uses its usual folders.

## Golden files

`tests/golden/*.json` hold the results recorded from the code **before the refactor**. They include:
- the QES / FDI calculations for every dummy Frame ID
- the text of each page
- the access rules for each role
- upload and import messages, logs and feedback

A test fails when its result differs from its golden file. That is how each refactor phase proves it changed nothing.

Re-record them only for an intended change, such as an approved fix. Then review the differences in git before committing:

```
set PR_UPDATE_GOLDEN=1
.venv\Scripts\python.exe -m tests
set PR_UPDATE_GOLDEN=
```

## Files

| File | What it checks |
|---|---|
| `test_isolation.py` | the guard rails above |
| `test_config.py` | `app/config.py`: every setting keeps its value, and each module reads it from there |
| `test_startup.py` | the app factory: importing the app (in a new process) starts no thread and makes no database; a server start and stop run their work in order; middleware, static files and `run.py` as before; the log on the console and in a rotating file |
| `test_clock.py` | the stored time form (`clock.utc_now_iso`); no `utcnow` call left |
| `test_calculations.py` | QES and FDI results for all 40 dummy records; the ±30 % flag, trends, number, header and quarter helpers |
| `test_excel.py` | reading survey sheets (whole file, one quarter), the Account sheet, the auditor list, the Frame ID map, `sample_data/` |
| `test_access.py` | which Frame IDs each role opens; auditor list; controller team; Frame ID map |
| `test_pages.py` | the visible text of the main pages, in English and Arabic |
| `test_admin.py` | every `/admin` route refuses non-admins; sign-in and out; account actions |
| `test_uploads.py` | the two-step Admin uploads and the downloads |
| `test_db_import.py` | the database import with a fake query (no server); the JDBC URL and query checks |
| `test_logs_feedback.py` | log filters and the user / system logs; feedback; disclaimers |
| `test_visibility.py` | Admin → Data visibility: rule checks and precedence, figures worked out from hidden ones, hidden values never in a page's HTML, Preview as, the audit log; Stop importing from the database |
| `test_surveys.py` | the survey registry: its lookups and rules, the same survey lists as before it, LFS registered but not switched on; once it is switched on, reading its records keeps a database import (F11) |
| `test_departments.py` | the Economic Surveys / Social Surveys tabs and pages, who sees which; Guides grouped by department |
| `test_admin_tabs.py` | the Admin page's tabs: which one an address opens (older links too), every card and form on its tab, an action coming back to its tab |
| `test_admin_rules.py` | Admin → Data → a survey → Rules: every registered survey listed, the LFS list = its registry, thresholds = what the checks do, view only, Arabic |
| `test_admin_departments.py` | each survey's uploads and database query on its own tab, under its department; no upload or import for a survey not switched on; the department in the import history and import status |
| `test_log_departments.py` | Action logs by department and survey: what each entry is about, every filter combination on both tabs, General entries, the export matching the page, old entries |
| `test_home_panel.py` | Home's access panel by department: per role, one department only, none, Sample ID labels, long lists, and the newer of the latest upload and import |
| `test_lfs_rules.py` | LFS domain: every draft rule with rows that pass and rows that fail; the placeholder layout (only its columns are read; a private column cannot be added); the household view; the Q1–Q4 comparison (joined, left, missing quarter, head changed) |
| `test_lfs_pages.py` | LFS pages: "No LFS data yet" without `lfs.db`; admins only while LFS is switched off; the household view, filters and summary; the comparison; names / phones / IDs / addresses never in a page or export; access per role once switched on; English and Arabic; the export matching the page; the activity log |
| `support.py`, `asgi_client.py` | shared helpers; a small in-process HTTP client (no server, no network) |

## Smoke run (optional)

```
.venv\Scripts\python.exe -m tests.smoke.run_smoke
```

This starts its **own** server on a free local port, with temporary folders. It then signs in, uploads made-up accounts and the dummy files, and opens the main pages over real HTTP. It never talks to the live server. It replaces the old `smoke_test.py` and `verify_dummy.py`.
