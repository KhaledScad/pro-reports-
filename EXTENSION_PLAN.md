# Extension Plan: adding surveys and admin tools without editing working code

**Date:** 2026-12-14
**Builds on:** `CODE_REVIEW_REPORT.md` (approved, including Phases 6a and 6b) and `ARCHITECTURE_REVIEW.md` (approved plan, Phase 0 done).
**Code examined:** `G:\proactive_reporting_app`, commit `ba33fec` (live). Code only: no data, uploads, databases, Excel files or logs were opened.
**Status:** plan only. No file was changed except this one, and nothing was committed. **Security (Phase 1) is postponed** by the owner. It stays in the plan, and nothing here depends on it.

---

## 1. Summary

- **One permanent way to grow the tool.** A new survey becomes a new folder holding its definition: columns, ID type, department, quarters, calculations or validation rules, and the fields Data visibility can hide. A new admin tool becomes one route file plus one template. Neither needs edits to the code that already works.
- **A "toy survey" proves it.** An automated test adds a made-up survey with dummy data. With no change to any existing file, it must show up in the survey pages, the Home counts, the Admin Data page, Data visibility, the logs and the exports.
- **The Admin page becomes four pages behind a navigation bar:**
  - **Info:** disclaimers and feedback.
  - **Data:** each department, then each survey: uploads, database import, history.
  - **Users:** accounts, Data visibility, teams, assignments.
  - **Logs:** the activity log, with room for the future Audit Trail.
- **The menus build themselves.** The Admin navigation bar and each page's sub-menu are generated from a list of admin sections, and the Data page's survey tabs come from the survey registry. A new survey or tool appears in the right place on its own.
- **Nothing that works today is lost.**
  - Every current URL, page, export and permission keeps working.
  - Old Admin links (`/admin?section=…`, `/admin#logs`) forward to the new pages.
  - After any action, the admin returns to the same page and tab.
- **Every step is tested before it ships.** Each phase ends with the full test suite: 187 tests on dummy data. The results must stay identical. The one exception is the Admin layout itself, which you approve from screenshots in English and Arabic, light and dark.
- **The work fits the approved plan.** The Admin restructure merges two approved phases (5: split the routes; 9: split the Admin page) so the work is done once. The survey plug-in model is Phases 6a and 6b, as approved.
- **A small LFS fix can be done first.** LFS data imported from the database would be dropped once LFS is switched on (F11). The fix is small, can be made on its own, and changes nothing for QES or FDI.

---

## 2. Survey plug-in design

### 2.1 How it works

Each survey lives in **its own package** under `app/surveys/<code>/`. When the app starts, it discovers every package there, checks each definition, and registers it. **No list of surveys is written anywhere else.**

```
app/surveys/
├── __init__.py          discovery + checks (names no survey)
├── qes/                 Quarter Economic Survey   (moved from calculations_qes.py, survey_layouts.py, …)
├── fdi/                 Foreign Direct Investment Survey
├── aes/                 annual ISIC reference (role "reference")
├── fis/                 annual ISIC reference (role "reference")
└── lfs/                 Labour Force Survey      (moved from app/domain/lfs + lfs_service.py)
```

The approved target structure put the definitions under `app/domain/<code>/`. This plan gathers them as plug-in packages under `app/surveys/`. That is the same idea, with one folder per survey that discovery can find.

**Generic page kinds** are written once and shared by every survey that uses them:
- **`calculation`**: the QES and FDI pages, with Calculations and Comparison.
- **`validation`**: the LFS pages, with Validation and Comparison of a household across Q1–Q4.

A survey picks its page kind. A truly new kind of page would itself be a plug-in under `app/page_kinds/`, added once, and is rare.

### 2.2 The survey definition (final contract)

| Field | Meaning | QES / FDI | LFS |
|---|---|---|---|
| `code`, `label_en`, `label_ar`, `old_codes`, `order` | identity, names, earlier codes (FISQ), position in lists | QES · FDI (FISQ) | LFS |
| `department` | Economic / Social (a department is one data entry in `domain/departments.py`) | economic | social |
| `role` | `survey` (own pages) or `reference` (data used by another survey) | survey | survey |
| `enabled`, `admin_pages` | switched on; or pages open to admins only while being set up | True | False, True |
| `unit_key` | the ID field: **Frame ID** or **Sample ID** (label, plural, header names EN/AR) | Frame ID | Sample ID |
| `quarters` | quarters collected (1–4) | 1–4 · 1–3 | 1–4 (pending) |
| `quarter_format` | `column_prefix` (`Q3_2026_Total_Revenue`) or `value` (Quarter / Year columns) | column_prefix | value |
| `layout` | every column: internal name → Excel header EN / AR → database column → label EN / AR | survey_layouts | lfs/layout.py |
| `private_columns` | header words never read (names, phones, IDs, addresses); only `layout` columns are ever read | (new, empty list) | today's whitelist |
| `assignment_columns` | auditor / enumerator / supervisor columns, usernames and names (access, filters) | today's economic columns | lfs layout |
| `merge_rules` | record merging when reading: `quarter_uploads`, `database_quarters_only`, `frame_map`, `align_names` | all four | none |
| `upload` | readers offered: whole file, single quarter; the reader function | wide reader | long reader |
| `import_columns` | what a database query must return (today's `READ_COLUMNS`) | as today | pending |
| `page_kind` | `calculation` or `validation` | calculation | validation |
| `calculate` / `rules` | the survey's figures per quarter, or its validation rule registry | calc_qes / calc_fdi | rules.RULES |
| `record_card` | identity fields shown on the record card | establishment fields | household view |
| `comparison_sections` | the comparison tables, as partials, in order | QES: ISIC, inventory, employees, financial; FDI: ISIC, asset equation, ±30 % flags | heads, roster, domestic workers, cross-quarter hits |
| `chart` | variables, defaults, headline key | as today | none |
| `flag_metrics` | figures checked by the shared ±30 % movement rule | none · 5 FDI totals | none |
| `annual_isic` | the reference survey its ISIC is checked against | AES · FIS | none |
| `visibility` | Data visibility: fields, derived figures, calculated keys, groups, record filters, source columns | today's `visibility.py` tables | layout columns (new) |
| `export_columns` | columns of the survey's own exports (variables workbook, hit lists) | variables catalogue | hit list |
| `texts` | its own EN/AR texts (labels, notes); registered at start-up, a clash is refused | — | — |
| `dummy` | dummy rows for tests, samples and the variables workbook | dummy_data.py | LFS households |
| `guide` | optional guide partial for the Guides page | guide sections | "coming soon" |

**Checks at start-up.** Every definition is checked when the app starts (decision D7, as changed by the owner). **In the tests, a broken definition fails the run. On the live server it never stops the app:** that survey is skipped, the reason is logged, and the Admin Data page shows a warning; every other survey keeps working. The checks:
- codes unique and not clashing with earlier codes;
- department and ID field known;
- every rule, chart variable, visibility field and section refers to a column or key that exists;
- private columns never mapped;
- an enabled survey has no pending detail.

### 2.3 Every place that hard-codes a survey today, and what replaces it

| # | Today (file:line) | What is hard-coded | After |
|---|---|---|---|
| 1 | `app.py:123` | `REPORTED_FIGURES` for QES / FDI | `definition.figures` |
| 2 | `app.py:126-147` | `CHART_VARIABLES`, `CHART_DEFAULT_VARIABLES` | `definition.chart` |
| 3 | `app.py:151-157` | `FDI_FLAG_METRICS` | `definition.flag_metrics` + the shared ±30 % rule |
| 4 | `app.py:2264-2266`, `:2350-2351` | `calc_qes if survey_type == "QES" else calc_fdi` | `definition.calculate` |
| 5 | `app.py:2279-2290`, `:2446-2450` | FDI movement map, QES/FDI detail groups | `definition.comparison_sections` / detail providers |
| 6 | `app.py:2362`, `:2483` | headline key `added_value` / `equity_in_form` | `definition.chart.headline` |
| 7 | `app.py:2370-2390` | QES inventory and employee tables | QES sections `inventory`, `employees` |
| 8 | `app.py:2420-2445` | FDI asset movement and ±30 % flags (literal 30) | FDI sections + shared `movement_flag` |
| 9 | `app.py:2294`, `:2499` | template names `survey_{code}.html`, `compare_{code}.html` | one frame per page kind; sections from the definition |
| 10 | `app.py` annual ISIC (`isic_source == "AES"` → `aes_isic_rows` / `fis_isic_rows`) | two variables, two template blocks | one `isic_reference_rows` + one partial, from `definition.annual_isic` |
| 11 | `app.py:761-768` | Guides tab: `"fdi" if tab == "fdi" else "qes"` | guide tabs from the registry; `definition.guide` |
| 12 | `app.py:2085-2203` | LFS-only routes before the generic ones | generic routes dispatch on `page_kind` |
| 13 | `app.py:637-688` | Home / department counts use the Frame ID access rule for every survey | one access engine driven by `unit_key`, `assignment_columns`, `quarter_format` (6b) |
| 14 | `app.py:1717` | Data visibility rules only for switched-on surveys | every registered survey |
| 15 | `templates/survey_qes.html`, `survey_fdi.html`, `compare_qes.html`, `compare_fdi.html` | four near-copies (F14) | `templates/surveys/calculation.html`, `comparison.html` + partials |
| 16 | `templates/survey_lfs.html`, `compare_lfs.html`, `_lfs_*.html` | LFS pages | `templates/surveys/validation.html`, `household_comparison.html` + LFS partials |
| 17 | `templates/guide.html` | QES / FDI guide blocks and tab names | Guides page loops the registry; each survey's guide partial |
| 18 | `visibility.py:48-126`, `:596-630` | `FIELDS`, `DERIVED`, `CALC_KEYS`, `_GROUP_FIELDS`, `_GROUP_TITLES`, `_COLUMNS`, `_COLUMN_PREFIXES` | `definition.visibility` |
| 19 | `db_import.py:57-78` | `READ_COLUMNS`, `_EXCEL_NAMES` for QES / FDI | `definition.import_columns`, `definition.layout` |
| 20 | `disclaimers.py:18`, `:43` | placements `qes`, `fdi`; `fisq` → `fdi` | placements from the registry (stored values unchanged); old codes via `surveys.resolve` |
| 21 | `feedback.py:28` | areas `QES`, `FDI`, `BOTH`, `OTHER` | page surveys from the registry + `BOTH` (several) + `OTHER`; stored values unchanged |
| 22 | `i18n.py:6`, `:89-90`, `:301-302`, `:643-644` | subtitle "QES / FDI …", survey-specific labels | survey names from the definition; per-survey texts from `definition.texts` |
| 23 | `variable_reference.py:496-513`, `generate_variables_workbook.py` | QES / FDI workbooks, two catalogues | one builder looping surveys with `export_columns` / variables |
| 24 | `survey_layouts.py`, `calculations_qes.py`, `calculations_fdi.py` | per-survey code at the top level | moved into `app/surveys/qes|fdi/` |
| 25 | `dummy_data.py`, `make_sample_data.py` | QES / FDI / LFS dummy rows | each package's `dummy.py`; the sample script loops the registry |
| 26 | `auth.py:28-40` | economic assignment column names | `definition.assignment_columns` (QES/FDI keep today's lists) |
| 27 | `calc_common.record_meta`, `assignment_meta` | establishment card fields | `app/surveys/_economic/` shared module, used through `definition.record_card` |
| 28 | `database.py:1239-1255`, `:1273` (+ `calculations_qes.LICENSE_NUMBER`) | merge steps chosen by `SURVEY_TYPES`; licence columns from QES | `definition.merge_rules`; licence columns in `_economic` |
| 29 | `lfs_service.py:37` and the LFS service | LFS-only service | `app/surveys/lfs/` + the `validation` page kind |
| 30 | `templates/admin.html` (upload cards, database queries) | built from the registry already, but on one page | Data page sections, by department → survey (Part C) |

**Already registry-driven, so no change is needed:** `log_scope.py` (log department and survey), the upload kinds (`UPLOAD_KINDS`), the database file names, `admin_departments()`, `nav_departments()` and the department pages.

### 2.4 "Add a new survey" checklist

**Create (new files only):**
1. `app/surveys/<code>/__init__.py`: `DEFINITION = SurveyDefinition(...)`. Start with `enabled=False`, and `admin_pages=True` if admins should see its pages while it is set up.
2. `app/surveys/<code>/layout.py`: columns (internal → Excel EN/AR → database column → label) and private columns.
3. `app/surveys/<code>/calculations.py` (page kind `calculation`) **or** `rules.py` (page kind `validation`), with thresholds as named constants.
4. `app/surveys/<code>/texts.py`: its own EN/AR labels and notes.
5. `app/surveys/<code>/dummy.py`: dummy rows covering every rule and edge case.
6. `app/surveys/<code>/variables.py` (optional): the variables workbook rows.
7. `app/templates/surveys/<code>/…` (optional): only for comparison sections that the shared partials don't cover.
8. `tests/surveys/test_<code>.py`:
   - the definition passes its checks;
   - each calculation or rule with rows that pass and rows that fail;
   - its pages in English and Arabic (golden files, recorded after your approval);
   - access per role;
   - its exports;
   - a Data visibility rule hiding one of its fields.

**To switch it on:** set `enabled=True` in its own `__init__.py` once its real columns are confirmed. That is a one-line change, in the new survey's own file. Then restart the server.

**These must NOT need any change.** If one does, the platform is missing a hook. That hook is added once, as its own reviewed commit, and never as a survey-specific branch.
- `app/web/**` (routes, including Admin)
- `app/services/**`
- `app/domain/surveys.py` (registry)
- `app/domain/departments.py` (unless the department itself is new)
- `app/visibility.py` / `services/visibility.py`
- `db_import`, `disclaimers.py`, `feedback.py`, `i18n.py`
- `templates/base.html`, `templates/surveys/*.html` frames, `templates/admin/**`
- `static/style.css`
- `auth` / access, `database` / records
- the logs and the existing exports
- every other survey's package and tests

### 2.5 The "toy survey" test

`tests/test_toy_survey.py` registers `tests/toy_survey/` for the duration of the test. That is a made-up survey "TOY" in the Social department, keyed by Sample ID, with 3 dummy households in 2 quarters and one calculation or rule. It loads its dummy rows into a temporary database. It then checks, **with no change to any existing file**:

| Area | What must happen |
|---|---|
| Survey pages | `/survey/toy` and `/compare/toy` open for an admin, in English and Arabic; a search for a dummy ID shows its record |
| Access | a user named in its assignment column opens only their IDs; a supervisor opens all |
| Home and departments | Home and Social Surveys list TOY with the right ID count (this check is switched on in 6b) |
| Admin Data page | Data › Social shows a **TOY** sub-tab with its upload card and database query slot |
| Upload | the dummy workbook uploads through the generic two-step upload |
| Data visibility | TOY appears in the rule builder; a rule hiding one field removes it from the page **and** the export |
| Logs | its page views are logged as `TOY_…`; the Logs page's Department / Survey filters offer and match TOY |
| Exports | the logs export shows survey TOY; its own export (if it declares `export_columns`) matches the page |
| Guides, disclaimers, feedback | TOY appears in the Guides tabs ("coming soon"), disclaimer placements and feedback areas |

A second test **removes** a mandatory field from the toy definition. It checks two things: the test run treats this as a failure with a clear message, and the app in live mode still starts. In live mode, the broken survey is skipped and the reason logged, the Admin Data page shows the warning, and every other survey's pages still work (decision D7).

---

## 3. Admin section registry design

### 3.1 The contract

```python
@dataclass(frozen=True)
class AdminPage:            # the four pages of the navigation bar
    id: str                 # "info" | "data" | "users" | "logs"
    title_key: str          # i18n key (EN/AR)
    icon: str               # name of an inline SVG icon
    order: int

@dataclass(frozen=True)
class AdminSection:
    id: str                 # URL part and anchor, e.g. "disclaimers"
    page: str               # which AdminPage it belongs to
    title_key: str          # i18n key (EN/AR)
    icon: str
    order: int              # position in the page's sub-menu
    role: str = "ADMIN"     # required role (every section is ADMIN today)
    template: str           # its partial, e.g. "admin/sections/disclaimers.html"
    context: Callable       # (request, user, selection) -> dict for the partial
    scope: str = "page"     # "page" | "shared" (once on the Data page) | "survey" (in each survey tab it applies to)
    applies_to: Callable = lambda definition: True   # e.g. Frame ID map: establishment surveys only
    legacy: tuple[str, ...] = ()   # old ?section= values and #anchors that now land here
    enabled: bool = True    # False = reserved (the Audit trail)
    texts: dict = {}        # its own EN/AR texts, registered at start-up (a clash is refused)
```

**Where things live:**
- `app/web/admin/pages.py`: the four `AdminPage` entries.
- `app/web/admin/sections/<id>.py`: one module per section, holding `SECTION = AdminSection(...)` and `router = APIRouter()` with its actions.
- `app/templates/admin/sections/<id>.html`: one partial per section.
- `app/web/admin/__init__.py`: discovers the section modules. It builds **one parent router, `/admin`, with `dependencies=[Depends(require_admin)]`**, so every admin route is checked on the server even if its module forgets. It includes every section router and serves the page routes:
  - `GET /admin` (legacy forwarding, then the default page)
  - `GET /admin/{page}` and `GET /admin/{page}/{section}`
  - `GET /admin/data/{department}` and `GET /admin/data/{department}/{survey}`

**Shared helpers (Phase 4).** Section modules use these and never copy them:
- `require_admin`: logs `ADMIN_ACCESS_DENIED`; redirects, or returns 401/403 JSON for scripts.
- `admin_redirect(section_id, survey=None, message=…, error=…, anchor=…)`: builds the URL of the section's own page and tab from the registry, with the text quoted.
- `xlsx_response(content, filename)`
- `workbooks.build(...)`

**Navigation.**
- `templates/admin/_layout.html` renders the bar from `AdminPage` and the active page's sub-menu from `AdminSection`, in `order`.
- On the Data page, the sub-menu has a level for departments, then surveys, from the survey registry. It includes surveys still being set up (marked) and the reference surveys.
- No menu link is written by hand.

**Old links.**
- **Query parameters:** `GET /admin` forwards `?section=users`, `?log_tab=…`, `?vis_edit=…` and `?message=` / `?error=` to the new page with a 303, keeping the remaining parameters.
- **Anchors (`#logs`, `#feedback`):** the browser never sends these to the server. Browsers keep the anchor across a redirect, so `/admin#logs` lands on the default page with `#logs`. There, a small script in the Admin layout looks the anchor up in a map generated from every section's `legacy` list and moves to the right page. Without JavaScript, the default page still opens.

### 3.2 "Add a new admin tool" checklist

**Create (new files only):**
1. `app/web/admin/sections/<id>.py`:
   - `SECTION = AdminSection(id, page, title_key, icon, order, template, context, texts={…})`;
   - its routes on `router`, using `admin_redirect(SECTION.id, …)` after every action and `xlsx_response` for downloads.
   - It writes **no** permission check (the parent router does it), **no** redirect builder and **no** workbook code.
2. `app/templates/admin/sections/<id>.html`: the partial. It uses shared classes only; any new class goes in a new `static/admin/<id>.css`, which the layout links if it exists.
3. Storage, if needed: its own table, added by a numbered migration in `data/schema` (Phase 7 onwards). It never uses the `settings` key-value table.
4. `tests/admin/test_<id>.py`:
   - its page in English and Arabic;
   - each action returns to its own page and tab with the message;
   - its sub-menu entry appears at its `order`.

   Two **automatic** tests already cover every section, with no per-tool work:
   - every `/admin` route refuses a non-admin;
   - every registered section renders and appears in the navigation.

**These must NOT need any change:**
- `app/web/admin/__init__.py` and `pages.py`
- `templates/admin/_layout.html` and `_nav.html`
- every other section's module and partial
- `templates/base.html`, `static/style.css`, `i18n.py`
- the routes test

---

## 4. Admin panel map

### 4.1 Every current Admin card or section and where it goes

| # | Today (anchor or URL) | New place | Note |
|---|---|---|---|
| 1 | Message / error banner at the top of `/admin` | Top of the active section on every page | `admin_redirect` returns to the same page and tab |
| 2 | **Disclaimers** (`#disclaimers`, `#disclaimer-N`; `/admin/disclaimers…`) | **Info › Disclaimers** `/admin/info/disclaimers` | action URLs unchanged |
| 3 | **Feedback** list, search, area filter, open / close the Feedback page (`#feedback`; `/admin/feedback/entries`, `/admin/feedback/page`) | **Info › Feedback** `/admin/info/feedback` | the page on / off toggle stays with Feedback |
| 4 | **Account sheet upload** ("Accounts", upload grid) | **Users › Accounts** | flagged: decision D2 |
| 5 | **QES / FDI Excel uploads**: whole file, single quarter, list of single-quarter uploads with Remove (`#uploads-economic`) | **Data › Economic › QES / FDI › Uploads** | `/admin/upload/…` URLs unchanged |
| 6 | **Variables workbook** download per survey (`/admin/variables/{code}.xlsx`) | **Data › … › survey › Uploads** | flagged: decision D4 |
| 7 | **AES / FIS annual ISIC** uploads and queries | **Data › Economic › AES / FIS** (registry tabs, marked "ISIC reference") | flagged: decision D3 |
| 8 | **Frame ID map** for QES and FDI (`#framemap`) | **Data › Economic › QES / FDI › Frame ID map** | shown only where `applies_to` (establishments), never Social |
| 9 | **LFS "setup in progress"** slots (uploads and database) | **Data › Social › LFS**: setup notice, no upload or query, links to its admin-only pages | unchanged behaviour |
| 10 | **Auditor assignments** per survey (`#assignments`) | **Users › Assignments** (one card per survey from the registry) | flagged: decision D2 |
| 11 | **Database connection**, shared: URL, user, password, refresh minutes, quarter setting, Test (`#database`) | **Data › Connection** `/admin/data/connection` (shown once) | per-survey tabs show a one-line status with a link here |
| 12 | **Stop / resume all imports** | **Data › Connection** | |
| 13 | **Per-dataset query**: status, last load, importing on / off, preview, import now (`#database-{dept}`) | **Data › … › survey › Database import** | `/admin/database/{kind}…` unchanged |
| 14 | **Import history** page `/admin/import-history` (+ `?survey=`, `.xlsx`) | **Data › … › survey › Import history** (latest entries + full view); **Data › All imports** for every survey | old URLs forward with their filters; flagged: decision D5 |
| 15 | **Users** table: add, edit, suspend, remove, export (`#users`) | **Users › Accounts** `/admin/users/accounts` | |
| 16 | **Controller teams** (`#controllers`) | **Users › Teams** | |
| 17 | **Data visibility**: rule builder, list and filters, duplicate, on/off, delete, **Preview as**, audit (`#visibility`, `?vis_edit=`) | **Users › Data visibility** | Preview-as banner's Stop returns here |
| 18 | **Action logs**: User / System tabs, filters, export (`#logs`, `?log_tab=system`, `log_*`) | **Logs › Activity** `/admin/logs/activity` (User / System tabs) | an **Action** filter is added (new, as you asked) |
| 19 | (none) | **Logs › Audit trail**: reserved section, `enabled=False`, not shown until built | space for the planned feature |
| 20 | Upload step 2, choose a sheet (`choose_sheet.html`) | unchanged page; **Cancel** and the result return to the survey's Uploads tab (or Users › Accounts) | |
| 21 | Feedback attachments `/feedback/files/…` | unchanged (opened from Info › Feedback) | |
| 22 | `ADMIN_PANEL_VIEW` log entry | logged for every Admin page, with the page path in its details | same action name |
| 23 | Links into the Admin page from `feedback.html` (`/admin#feedback`), `dashboard.html`, `base.html`, `import_history.html` | point to the new pages; the old forms still forward | |

**Nothing is dropped.** The 11 cards, the history page, the sheet step and every action URL each have a place.

### 4.2 Sketch

```
┌ Asas ─ Home · Economic Surveys · Social Surveys · Guides · Feedback · [Admin] ───────────────┐
│                                                                                               │
│  Admin   ▸ Info    ▸ Data    ▸ Users    ▸ Logs          ← the bar (active page highlighted)   │
│                                                                                               │
│  INFO    [Disclaimers] [Feedback]                        ← sub-menu from the section registry │
│                                                                                               │
│  DATA    [Connection] [Economic Surveys] [Social Surveys] [All imports]                       │
│            Economic ▸ [QES] [FDI] [AES · ISIC ref] [FIS · ISIC ref]   ← surveys from registry │
│              QES:  Uploads · Database import · Import history · Frame ID map                  │
│            Social   ▸ [LFS · setup in progress]                                               │
│              LFS:  setup notice · links to Validation / Comparison (admins only)              │
│                                                                                               │
│  USERS   [Accounts] [Data visibility] [Teams] [Assignments]                                   │
│                                                                                               │
│  LOGS    [Activity: User logs | System logs] [Audit trail — reserved]                         │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```

**URLs keep the selection,** so links, Back and refresh work:
- `/admin/data/economic/qes#database-import`
- `/admin/users/visibility?vis_edit=3`
- `/admin/logs/activity?log_tab=system&log_department=economic`

**The bar:**
- uses the page's language and direction (Arabic is right to left), with CSS logical properties only;
- uses the theme colour variables, so it works in every appearance (Light, Night, …);
- scrolls sideways on small screens, with the active tab kept in view;
- marks the active page for screen readers (`aria-current`).
- The main menu's **Admin** link stays active on every `/admin/…` page.

---

## 5. Updated phase plan

Order of work. Every phase ends with the full test suite and a stop for your review. Golden files stay **identical** unless the table says otherwise. Phase 1 (security) is **postponed**: it stays in the plan, and nothing below needs it.

| Phase | What | Main files | Risk | How to test |
|---|---|---|---|---|
| **0** | Done (tests) | — | — | — |
| **F11** (new, can run first, on its own) | Fix: once LFS is switched on, `all_records` would drop its database rows. The establishment merge steps run only for establishment surveys | `database.py` (`all_records`, ~5 lines), a test | Low | QES / FDI goldens identical; new test: with LFS switched on (existing test switch) and a dummy LFS database part, every row is kept |
| **2** | Remove dead code (F27–F32) | dead files, 6 functions, 3 imports | Low | grep finds no reference; goldens identical; server starts |
| **3** | Config, app factory, lifespan, logging, `utc_now_iso` (F24, F25, F37, F38) | `app.py` → `main.py`, `config.py`, `database.py`, `db_import.py` | Low | goldens identical; a test asserts that importing the app starts no thread and touches no folder |
| **4** | Shared helpers: `require_admin`, `admin_redirect`, `xlsx_response`, `workbooks`, one variables catalogue, `quarters`, `columns`, `roles`, one movement-rule function (**keeps both of today's ±30 % boundaries until decision D9**) | `app.py`, `logs_export.py`, `variable_reference.py`, `generate_variables_workbook.py`, `calc_common.py`, `auth.py`, `excel_utils.py`, `db_import.py`, `visibility.py`, `disclaimers.py`, `lfs_service.py` | Low | goldens identical, including `routes.json`; every `.xlsx` export compared cell by cell |
| **5** | Split the **non-admin** routes into routers, verbatim; LFS routes no longer depend on declaration order | `app.py` → `web/routes/*` | Low | `routes.json` identical; every page golden identical |
| **5A** (= Phase 5's admin part + Phase 9's admin partials + Parts B and C) | Admin section registry; Admin layout and bar; Info / Data / Users / Logs pages; one module + partial per section; legacy forwarding; messages return to the same tab; Logs **Action** filter | `web/admin/**`, `templates/admin/**`, `admin.html` (removed at the end), `import_history.html`, `choose_sheet.html`, `feedback.html`, `base.html`, `style.css`, `i18n.py` | Medium (visible layout change) | Every action URL unchanged (`routes.json`: only additions, listed); table-driven test of every old link → new page; every `/admin` route refuses non-admins. **Golden changes limited to the admin files listed below, approved with screenshots.** |
| **6** | Business logic out of routes (`services/comparison`, `survey_pages`, `establishments`, `uploads`) | routers, new `services/*` | Medium | page goldens identical; unit tests per moved function |
| **6a** | Survey plug-in layer: `SurveyDefinition`, discovery, `app/surveys/<code>/` packages, generic page kinds and frames; all 30 hard-coded places (§2.3) read the definition; **toy survey test** | `app/surveys/**`, `services/survey_pages`, `visibility`, `db_import`, `disclaimers`, `feedback`, templates | Medium | QES, FDI and LFS page goldens identical (EN/AR); toy survey test passes everywhere except Home counts |
| **6b** | LFS readiness: one access engine (Frame ID / Sample ID); Data visibility on LFS pages and export; Home / department counts through the same engine | `services/access.py`, `lfs` package, `services/visibility`, home / department services | Medium | with LFS switched on in tests: Home count = LFS page list for each role; a visibility rule hides an LFS field on page and export; toy survey Home check switched on |
| **7** | Split `database.py` into `data/*` | `database.py` | Medium | `all_records()` dump byte-identical; goldens identical |
| **8** (needs go-ahead) | Data model: `records.part` / `quarter`; `logs` indexes and survey / department columns; **audit table** for the Audit Trail (plugs into Logs › Audit trail) | `data/schema.py` + migrations | High (schema): you back up `data/` first | migration test on a dummy database; an old-format database opens and migrates |
| **6c** (after 8) | Admin-configurable rules and views: thresholds, validation rules, flagged figures and role views, edited as Draft → Preview → Publish, with versions and rollback (§5.1) | `services/rules`, `data/rules`, `web/admin/rules`, `templates/admin/rules/**`, the definitions' rule lists | Medium (results change only on Publish) | version 1 = every golden identical; see §5.1 |
| **9** (reduced) | The rest of the front end: non-admin inline styles and scripts; Admin messages through i18n | `templates/*`, `static/*`, `i18n.py` | Low | screenshots match; goldens identical |
| **10** | Operations: pinned dependencies, CI with tests and a layering test | `requirements.txt`, CI | Low | fresh environment passes the tests |
| **1** (postponed) | Security | — | — | when you decide; the Admin forms are built through one form macro, so CSRF can later be added in one place |

**What must come first:**
- **F11** has no dependencies and can be done first, on its own.
- **2 → 3 → 4** before the Admin work: Phase 4 provides `require_admin`, `admin_redirect` and `xlsx_response`, and Phase 3 the app factory where discovery runs.
- **5 → 5A**: non-admin routers first, then the admin package.
- **6 → 6a → 6b**: the survey services exist before they are made generic, and the definition carries the access columns that 6b needs.
- **5A before 6a.** Its Data page already builds survey tabs from today's registry; in 6a, the `applies_to` checks switch from registry flags to the definition. That is a small change.
- **Step 6 of the departments work** (Home panel per department) is still uncommitted in the departments worktree. It should be reviewed and committed, or set aside, **before Phase 2 starts**, because it changes the same files (see decision D10).

**Golden files expected to change in 5A only** (Admin layout and redirect targets):
- **Admin pages:** `page_admin`, `page_admin_system_logs`, `page_import_history_empty`, `db_import_admin_card`, `logs_card_pages`, `logs_filters`
- **Redirect targets after actions:** `admin_account_actions`, `admin_own_role_change`, `disclaimers_flow`, `feedback_flow`, `upload_*` (7 files), `visibility_admin_steps`, `db_import_stop`
- **Route list:** `routes.json` (additions only)

`page_admin_refused` must stay identical. Every other golden must stay identical.

### 5.1 Phase 6c: Admin-configurable rules and views (approved 2026-12-23: D13–D15)

**Goal.** Admins change the audit rules and the role views from the Admin page, without a code change. The calculations stay in code; admins only pick values and options the code offers.

**What admins can change (safe choices only, no formulas):**
- **Thresholds** each survey's definition declares, e.g. the ±30 % movement rule: a number within fixed bounds (1–100 %) and the boundary, "above" or "at or above" (D9).
- **Validation rules:** each rule on or off, with its parameters (tolerance, minimum, maximum). Rule types come from a fixed catalogue in code: movement, balance check (e.g. the FDI asset equation), range, required value.
- **Flagged figures:** which figures each rule checks, ticked from the survey's own list (`flag_metrics`, `figures`).
- **Role views:** per role (User, Supervisor, Controller) and survey, which sections, columns and charts the calculation and comparison pages show. A view can only hide or reorder: access and Data visibility still decide which data is sent.
- The server checks every value against its allowed list or range and refuses anything else.

**How a change goes live:**
1. **Draft:** one per survey. Saving a draft changes nothing for anyone.
2. **Preview:** the admin opens any page as a user or supervisor (or a named person), with the draft applied for the admin only, under a "Draft preview" banner, plus an impact summary (records flagged now vs with the draft).
3. **Send for approval:** the author sends the draft with a reason. It stays a draft.
4. **Approve and publish (D14):** a **second admin** reviews the changes, can preview them, and approves or rejects with a note. The author can never approve their own draft. Approval creates version N+1, used at once by every page, export and count; it is refused if another version was published since the draft began. With a single admin account nothing can be published, and the Rules page says so.
5. **Rollback:** an older version is proposed again as a new version and needs a second admin's approval too; history is never rewritten.
6. **Logs:** every draft save, preview, send, approval, rejection and rollback goes to Action logs, and to Logs › Audit trail with before and after values (Phase 8's audit table).

**Version 1 = today.** The first start writes today's values from the code into version 1, including both of today's ±30 % boundaries (D9). With version 1 every result stays identical; the only golden change is the new "Rules v1" line on calculation and comparison pages (D15), approved from screenshots. Results change only when a version is approved.

**Screens** (a new Admin section from the 5A registry). The view-only **Rules** tab (Data › survey › Rules: every rule and check, with what it checks, threshold, severity, on/off) is built first, before Phase 3 (owner, 2026-12-23); 6c adds editing to it.

| Screen | Where | What |
|---|---|---|
| Rules overview | Data › survey › Rules | published version, draft status, last change (who, when, reason) |
| Draft editor | Data › survey › Rules › Edit | Thresholds, Validation rules, Flagged figures; Save draft, Discard, changes vs published |
| Role views | Users › Role views | per role and survey: sections, columns, charts shown; its own draft |
| Preview | the survey's own pages, with the draft banner | as a role or person; impact summary; Stop returns to the draft |
| Send for approval | dialog from the draft | list of changes, reason, send |
| Waiting for approval | Data › survey › Rules (a count on the Data tab) | drafts sent by another admin: open, preview, approve or reject with a note |
| Version history | Rules › History; Role views › History | every version (who, when, reason), compare two, Rollback |
| Audit trail | Logs › Audit trail | each change with before / after |
| Rules version on pages (D15) | calculation and comparison pages, their exports | "Rules v3 · 2026-12-23" under the flags; for admins, a link to that version |

**Place in the order:** F11 → 2 → 3 → 4 → 5 → 5A → 6 → 6a → 6b → 7 → 8 → **6c** → 9 → 10. It needs Phase 4's single movement-rule function, 5A's Admin registry, 6a's definitions (today's rules move there), 6b's single access engine (role views), and 8's migrations and audit table. Its version tables are a schema change, so it comes after the `data/` backup that Phase 8 requires. Despite its number, it runs after 8.

**Tests:** version 1 = every golden identical (EN/AR); each setting at its bounds; out-of-range and free-text values refused; a draft never changes another user's page or export; publish, publish clash, rollback; the author cannot approve their own draft; approval and rejection logged; the single-admin case; every page and export shows the version used; every change logged; every new route refuses non-admins.

**Decisions (owner, 2026-12-23):** D13 6c approved, after Phase 8. D14 a second admin must approve before anything is published. D15 pages show the rules version used.

---

## 6. Risks and how each is prevented

| Risk | Prevention |
|---|---|
| An existing URL, bookmark or old link stops working | Every action URL is kept. `routes.json` is checked: nothing removed, additions listed. A table-driven test sends every old `?section=` value and every old `#anchor` to the new page. The legacy map is generated from each section's `legacy` list, and a test fails if an old anchor has no home. Browser carry-over of anchors is checked once in Edge. |
| A new admin route is left open to non-admins | One parent `/admin` router with `require_admin`, so a section module cannot skip it. The existing test (every `/admin` route refuses a non-admin) runs over every registered route automatically. |
| A half-made survey breaks the app | Start-up checks on every definition; `enabled=False` by default; a test imports and checks every package. **Tests:** a broken definition fails the run. **Live server:** that survey alone is skipped, the reason is logged, and the Admin Data page shows a warning; the app and every other survey keep working (D7). The toy-survey test checks both. |
| A refactor quietly changes results | Phases 2–7 require identical goldens. 5A's golden changes are limited to the listed admin files and approved from screenshots. |
| Two places start disagreeing again (duplication creeps back) | One owner per fact: the definition, the section registry, `quarters`, `roles`, the workbooks module. The CI layering test (Phase 10) blocks web code from containing survey codes (`"QES"`, `"FDI"`, `"LFS"` literals) outside `app/surveys/`. |
| A plug-in's EN/AR text clashes with another's | Texts are registered at start-up; a duplicate key refuses to start; each survey's keys are prefixed with its code. |
| Data visibility misses a new survey or an export | Visibility fields are part of the definition (they may be empty). The View is obtained once, in the shared page dependency, for every page **and** export. The toy test hides a field and checks both. |
| Work clashes with another session or worktree | One phase at a time, on one branch. Step 6's open work is settled before Phase 2. No parallel sessions on the same files. |
| The live server runs old code after a merge | Restart after each merged phase (templates are cached). The CHANGELOG upgrade notes say so. |
| Real data is exposed during development | Tests use temporary folders and dummy data only (`tests/__init__.py`). The toy survey lives in `tests/`. No phase reads `data/`, `uploads/` or Oracle. |
| Security stays weak while Phase 1 is postponed | Owner's accepted risk, recorded. Nothing here makes it worse. Admin forms go through one macro so CSRF is a one-place change later. Every admin route is checked on the server. |
| LFS is switched on before it is ready | F11 runs early. 6b is required before `enabled=True`. A start-up check added in 6a refuses to enable a survey while its quarters, key columns or import columns are pending (today the check covers quarters and key columns). |
| Smaller screens or Arabic look wrong | Screenshots of every Admin page in EN / AR × Light / Night × desktop / 768 px wide, reviewed before 5A is committed. |

---

## 7. Decisions I need from you

| # | Question | My recommendation |
|---|---|---|
| D1 | Where does `/admin` (and the main menu's **Admin** link) open? | **Data**, the most used page |
| D2 | The **Account sheet upload** and **Auditor assignments**: Users page (as you listed) or each survey's Data tab? | **Users**: Accounts holds the Account sheet; Assignments has one card per survey, from the registry |
| D3 | **AES / FIS** (annual ISIC reference data): their own sub-tabs in Economic, or inside the QES / FDI tabs? | **Own sub-tabs** (from the registry, marked "ISIC reference"), with no special case |
| D4 | **Variables workbook** download: each survey's Data tab, or Info? | **Data › survey › Uploads** (it describes the upload columns) |
| D5 | **Import history**: each survey's tab only, or also an all-surveys view? | **Both**: per survey, plus **Data › All imports** (keeps today's `/admin/import-history`) |
| D6 | The Logs page gets an **Action** filter (new). OK to add it in 5A? | Yes; it is additive |
| D7 | Surveys as **auto-discovered packages** in `app/surveys/<code>/` (no list to edit), or an explicit list file (a one-line edit per survey)? | **Auto-discovery**, with start-up checks |
| D8 | Do the **F11** fix now, on its own, before Phase 2? | Yes: low risk, and QES / FDI are unchanged |
| D9 | The ±30 % boundary (open since 1 December): is exactly 30 % flagged? | Phase 4 keeps today's two behaviours until you decide |
| D10 | **Step 6** (Home panel per department) is uncommitted in the departments worktree. Review and commit it, or set it aside, before Phase 2? | Review it first, so the refactor starts from one settled codebase |
| D11 | **Screenshot review for 5A**: which views? | Every Admin page and tab, EN / AR × Light / Night, desktop and 768 px wide |
| D12 | Approve this order: **F11 → 2 → 3 → 4 → 5 → 5A → 6 → 6a → 6b → 7 → 8 → 9 → 10**, with Phase 1 postponed | — |

When you approve, I will work **one phase at a time** and stop after each one with the test results.

---

## 8. Decisions and progress

**Approved 2026-12-14.** Decisions:

| # | Decision |
|---|---|
| D1 | `/admin` opens **Data** |
| D2 | Account sheet upload and Auditor assignments on **Users** |
| D3 | AES / FIS get **their own tabs** in Economic |
| D4 | Variables workbook on **each survey's Data tab** |
| D5 | Import history **both** per survey and in **Data › All imports** |
| D6 | **Yes**, add the Action filter on Logs |
| D7 | **Auto-discovery**, changed: a broken definition **fails the tests**, but on the live server it **never stops the app**. That survey is skipped, the reason logged, a warning shown on the Admin Data page; all other surveys keep working |
| D8 | **Yes**, F11 first |
| D9 | **Keep both** of today's ±30 % behaviours until the owner confirms with the audit team |
| D10 | Step 6 is **settled** (owner) |
| D11 | Screenshot review **as recommended**: every Admin page and tab, EN / AR × Light / Night, desktop and 768 px |
| D12 | Order approved: **F11 → 2 → 3 → 4 → 5 → 5A → 6 → 6a → 6b → 7 → 8 → 9 → 10**; Phase 1 (security) stays **postponed** |
| D13 | **2026-12-23:** Phase 6c (§5.1) approved; it runs after Phase 8: … → 7 → 8 → **6c** → 9 → 10 |
| D14 | **2026-12-23:** a **second admin** must approve a rules change before it is published (also a rollback) |
| D15 | **2026-12-23:** pages show the **rules version** they used |

**Working rules** (set by the owner):
- never read real data;
- one phase at a time, with small commits and tests before and after;
- golden files identical, except the approved 5A admin files;
- **before Phase 8, stop and remind the owner to back up `data/`**;
- after each phase, show what changed and the test results, then **wait for "continue"**.

**Where the work happens:**
- branch `refactor/extension-plan`, in the worktree `G:\proactive_reporting_app-refactor`;
- it started from `ba33fec`, the live code;
- **2026-12-18 (owner):** F11 and Phase 2 brought into the live branch now, with step 6 of the departments work. Step 6 was committed (`92330ff`) and merged into the LFS pages (`bd9e10f`); this branch was rebased onto that merge and the live branch fast-forwarded to it. The owner restarts the server. From Phase 3 on, the live folder again changes only when the owner chooses to deploy;
- this plan is committed on the branch. `CODE_REVIEW_REPORT.md` stays out of the repository (`.gitignore`), because it describes security weaknesses.

| Phase | Status | Commits |
|---|---|---|
| F11 | **Done 2026-12-14**: 189 tests OK, golden files identical | `699e97c` (fix + tests), `a47a5ba` (docs); rebased 2026-12-18 (were `7d6bac8`, `0d41f39`) |
| 2 | **Done 2026-12-14**: 189 tests OK, golden files identical, smoke run on its own server; `CALCULATED_TYPES` kept as the Calculations page's guard | `2d3567c`, `bf75980`, `8892e26`, docs `e8d3296`; rebased 2026-12-18 (were `56ba625`, `e397a27`, `e1a4e55`, `1b26365`) |
| Integration | **Done 2026-12-18**: step 6 + F11 + Phase 2 on the live branch. Backups: tags `backup/live-before-departments` (`f77544f`), `backup/live-before-final` (`ba33fec`); bundle `G:\backups\proactive_2026-12-18.bundle` | `92330ff`, `bd9e10f` |
| 3 | **Done 2026-12-23**: `config.py`; `create_app()` in `main.py`, with the start-up and shut-down work in its lifespan (importing the app touches no database); `run.py` the one entry point; logging (console + `logs/asas.log`), the background loops log their failures; `clock.py`. 249 tests OK, golden files identical | `10c8128`, `088ce5f`, `5f7a4a0`, `306d379`, `2fb829f`, docs |
| 4 – 10, 5A, 6a, 6b | Not started | — |
| Admin tabs (quick version) | **Done 2026-12-21**: tabs on today's Admin page; 218 tests OK; admin goldens approved | `204d378` |
| 6c | **Approved 2026-12-23** (D13–D15), not started; runs after Phase 8 (§5.1) | — |
