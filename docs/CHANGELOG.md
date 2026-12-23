# Asas — Change log

Changes on branch `quarters-licence-search-access`, compared with `main` (`9857180`, "Expand activity logging and add admin log export"). Last updated 2026-12-18.

**Before you deploy:** restart the app on the server and read [Upgrade notes](#upgrade-notes). The server loads the Python code and the page templates only when it starts.

---

## 1. Surveys and quarters

- **Current quarters.** QES data covers Q4 2025, Q1 2026, Q2 2026 and Q3 2026. The "current quarter" used for access and the dashboard is the newest quarter in each survey's data (Q3 2026 today).
- **FDI has three quarters a year: Q1, Q2 and Q3 (no Q4).** Its four most recent quarters are Q3 2025, Q1 2026, Q2 2026 and Q3 2026, and the quarter before Q1 is the previous year's Q3.
  - The Admin page offers no Q4 for FDI, and a single-quarter FDI upload as Q4 is refused.
  - A database import whose quarter setting is Q4 files FDI's rows under Q3 of that year.
  - From January to March, when the latest ended quarter is Q4 for QES, FDI's default stays on Q3.
  - Comparisons and trends already follow the quarters in the data, so FDI's Q3 2025 → Q1 2026 counts as consecutive.
- **Newest quarter first.** Quarter pickers, results and every comparison table list the newest quarter at the top. Green/red trends, "Base period" and the inventory check still compare each quarter with the one before it in time. Charts still run oldest → newest, left to right.
- **Merged multi-quarter Excel files.** When several quarterly extracts are merged into one sheet, the later quarters' columns get `Left_` / `Right_` prefixes (`Right_Q2_2026_Total_Revenue`, `Right_Licence_Number`, …). Each record's blocks are now placed in the quarter that block's own YEAR / QUARTER values name. This happens at upload, and also when reading data stored by older versions, so no re-upload is needed.
  - **QES 27-10 file** ("qes test 1.xlsx", sheet "27-10 without Q3": Q4 2025, Q1 2026 and Q2 2026; Q3 2026 comes from the database). Its quirks are now read correctly:
    - The Q4 block is named `Q4_2025_2_2026_…` (e.g. `Q4_2025_2_2026_Total_Revenue`). It is read as `Q4_2025_…`.
    - Q4's comments and closing inventory are named `Q2_2026_Comment_Revenue`, `_Comment_Expense`, `_Comment_Inventory` and `Q2_2026_Total_Finished_Goods_End_of_period`, inside the Q4 block. They are Q4 2025's, as the comments' own wording shows. Q2 2026's own are `Right_Q2_2026_…`, inside the Q2 block. Before this fix, Q2 2026 showed Q4's comments and closing inventory, and Q4 2025 showed none.
    - The plain `Total_Employees` column after the Q4 block is Q4 2025's. It equals `Q4_2025_2_2026_TOTAL_EMPLOYEES` in all 32 records that fill it. Before this fix it had no quarter, so it could stand in for Q3 2026 on a Frame ID without a database row.
    - The upload message lists each of these placements. The data already uploaded is placed the same way when it is read, so there is no need to upload it again. FDI data comes out exactly as before.
- **Upload one quarter on its own (QES / FDI).** Each upload card has a **Quarter** list. "Every quarter in the file" works as before. Pick a quarter, e.g. "Quarter 2 - 2026 only", and the file replaces only that quarter:
  - Every column in it is read as that quarter: plain names (`Total_Revenue`), its own label (`Q2_2026_…`, `Q4_2025_2_2026_…`) or merged copies (`Right_Licence_Number`).
  - A sheet with several quarters gives only the one picked (e.g. Q2 from "27-10 without Q3"). If it has no columns for that quarter, the upload is refused and names the quarters it holds.
  - The other quarters stay as they were. Uploading the same quarter again replaces only that quarter's upload. The card lists each quarter uploaded on its own, with its file, record count and time, and a **Remove** button.
  - An upload of every quarter replaces everything from Excel, including the quarters uploaded on their own; the message says so.
  - On the pages, a quarter's own upload replaces that quarter of the whole file. A Frame ID's quarters from the different uploads show together, combined by Frame ID (old or new) and licence number. The licence numbers in the whole file stay, so a quarter file with an empty licence cell never unlinks an establishment.
  - Checked on a copy of the data: uploading Q2 2026 from "27-10 without Q3" over the "28-10 with Q3" file restores the missing Q2 figures, and no other quarter of any Frame ID changes. A plain-named Q3 file under the new Frame IDs joins the old-ID rows, so an old and a new Frame ID open one page with all four quarters.
- **A Frame ID listed twice in one file.** Each quarter now comes whole from the row that fills more of it. Before, the second row's values replaced the first's, blanks included. In the 28-10 file this restores a quarter for 12 Frame IDs. Nothing else changes; FDI is identical.
- **Long layout.** Data with one row per Frame ID per quarter, with YEAR and QUARTER columns (the usual shape of a database view), is turned into the same one-record-per-Frame-ID layout as the Excel files.

## 2. FISQ renamed to FDI

- The Foreign Investment survey is now **FDI — Foreign Direct Investment Survey** (مسح الاستثمار الأجنبي المباشر) throughout the app.
- Pages are `/survey/fdi` and `/compare/fdi`. Old `/survey/fisq`, `/compare/fisq` and `?tab=fisq` links redirect to the new pages.
- On the first start of the new version, the stored FISQ data (`data/fisq.db`) is copied to `data/fdi.db`. The old file is left in place.
- Renamed files: `calculations_fdi.py`, `survey_fdi.html`, `compare_fdi.html`, `sample_data/FDI_*.xlsx`, `Proactive_Reporting_QES_FDI_Variables.xlsx`.

## 3. Search and the Record card

- **Search by Frame ID or License Number.** Both boxes are searchable dropdowns: click to open the list, or type part of a number or the establishment name. Picking one clears the other.
- **Shared licence numbers.** A search shows every Frame ID that shares a licence number with the one searched. For each quarter, the figures come from the one Frame ID that reported the most of them, so two submissions are never mixed within a quarter.
  - **A Frame ID's own imported figures come first (2026-11-06).** When the Frame ID searched has figures of its own in the database quarter, those are shown. Before, another Frame ID linked by licence, for example through an earlier licence, could supply the quarter by reporting more figures, so the page showed numbers different from what was imported for that Frame ID. A Frame ID without its own imported figures still takes the quarter from the linked Frame ID that reported the most.
  - **Any quarter's licence counts.** One establishment can carry two licence numbers across quarters (e.g. one licence in Q4 2025 and Q2 2026, another in Q1 2026). Frame IDs are linked when they share any of them, not only the newest one. Values without a digit or shorter than 5 characters ("0", "-") never link Frame IDs.
  - **The Record card shows the current licence (2026-11-06).** The License Number is the newest quarter's real licence number across the quarters shown, with "Earlier licence number: …" under it when the Frame ID has had another. Before, the card listed them together ("A · B"), and took the first from the searched Frame ID alone, so it could miss a newer licence that came with another Frame ID's quarter. The search lists show the current licence too, and a search by any of them still finds the Frame ID. The same rule now applies to every "newest" field on the card and in the search lists: a quarter's own value comes before a file-wide column that has no quarter.
  - **This is how the database's Q3 figures reach current Frame IDs.** The QES view files establishments under their other Frame IDs. On today's data, 615 of the 630 current QES Frame IDs and 181 of the 191 current FDI Frame IDs take their Q3 2026 figures from the database. The QES 27-10 file uses the view's own Frame IDs for 609 of its 636; with it, 577 of the 593 current QES Frame IDs take Q3 2026 from the database, and 16 have no view row.
  - **Database rows without a licence number link by name.** 42 rows of the QES view have an empty `LIC_NO`. Such a database Frame ID now joins the Frame ID that has had the very same establishment name, ignoring case, spaces, punctuation and أ/ا, ة/ه, ى/ي. This links 33 more current QES Frame IDs to their Q3 row. A name links only a database Frame ID with an Excel one, and only when one of them has no licence number; Frame IDs with different licence numbers are never linked by name.
  - **The database's quarter always comes from the database row.** When a search's Frame IDs include a database row for Q3 2026, Q3 is taken from it even while its figures are still empty, so its status, ISIC and names show. Before, 20 FDI Frame IDs whose database rows are *In Progress* or *Email Sent* showed the Excel row's Q3 instead.
  - **Users see their establishment's other Frame IDs.** Someone who may open a Frame ID now also sees the quarters of the Frame IDs that share its licence, even when those aren't assigned to them (before, they only saw their own, so the database's figures never reached them). They still cannot open those other Frame IDs on their own, apart from the establishment's imported Frame ID (below).
- **Search by the imported Frame ID (2026-11-06).** The database import's Frame IDs are the new ones, and they can now be searched:
  - **Search lists.** The Frame ID and License Number lists, and the "(N Frame IDs available to you)" count, offer the current distribution (the survey's auditor list, once uploaded) and every Frame ID the import holds. Before, they left the imported ones out, so a Frame ID on an admin's Home page could be missing from the search list. Licence grouping still uses every Frame ID, and someone allowed to open an older Frame ID can still type it in.
  - **Users and controllers.** Someone assigned to an establishment on the Excel upload can now also search and open its imported Frame ID, found through the licence number, the Frame ID map or, without a licence, the name. Before, they got "not found", as the import names no usernames. This only covers Frame IDs that only the import has, of an establishment already theirs. Their Home page is unchanged.
  - **Record card.** Searching an imported Frame ID shows the people the import leaves empty, such as the supervisor, from the establishment's Excel Frame ID. Before, those showed "-".
- **A Frame ID stored as a decimal (2026-11-06).** Excel can hand a Frame ID over as `1206003918.0`, which then did not match the import's `1206003918` and showed as a second Frame ID. It is now read as `1206003918`, at upload and in the data already stored, so there is no need to upload again.
- **Old and new Frame IDs (Admin → Frame ID map).** The QES file from 28-10 files most establishments under their old Frame IDs, as the database view does. An admin can upload each survey's old → new list: a `NEW_FRAME_ID` and an `OLD FRAME_ID` column, one row per establishment. With the list in place:
  - **The file's own new Frame IDs, with no list needed.** A row that gives a new Frame ID in a second Frame ID column shows under it. QES 28-10 has the old ID in `FRAME_ID` and the new one in `Q2_2026_FRAME_ID` for the 334 establishments with Q3 2026 data. Home then lists 352 new Frame IDs, the current distribution, and old ID, new ID and licence searches open the same page. The upload message counts these rows. Where both give one, the admin's list wins. FDI's `Right_FRAMEID` only repeats `FRAMEID`, so FDI is unaffected.
  - Records filed under an old Frame ID show under the new one everywhere: Home, the search lists, the auditor list and the Record card, which shows the new Frame ID followed by "(old Frame ID …)".
  - A search by the old Frame ID, the new one or the licence number opens the same page. Each search-list entry carries its old Frame ID, so typing it finds the entry.
  - When the file has an establishment under both its old and its new Frame ID, the two stay apart and show together. Each quarter comes from the one that reported more, so neither overwrites the other.
  - When the database import is back, its rows under old Frame IDs join the new ones the same way.
  - The Admin card shows how many of the list's old Frame IDs are in the data, those that aren't, old Frame IDs listed with two new ones (the first row counts), and old Frame IDs kept apart because the file also has their new one. Uploading again replaces the list; removing it shows the Frame IDs the data uses.
  - Supervisors and admins still open every Frame ID. Normal users open the Frame IDs the auditor list gives them, by new Frame ID.
- **Remembered search.** Coming back to a survey page from the menu, Home or the other survey reopens the last Frame ID searched. QES and FDI share Frame IDs.
- **Record card.** Shows the licence number, taken from whichever quarter's block holds it, and the supervisor's name from the account list.
- **Auditor, enumerator and supervisor on the Record card.** These are the people assigned to the Frame ID searched, in the current quarter. Before, when a search combined several Frame IDs with the same licence (most often for an admin, who can open every Frame ID), the card could show another Frame ID's auditor. Each person's name and username now come from the same quarter, so an earlier quarter's auditor or enumerator never replaces the current one. An earlier quarter's name shows only when the Frame ID has nobody in that role in the current quarter.

## 4. Access and roles

- **Who sees what.**
  - **ADMIN:** every Frame ID.
  - **SUPERVISOR authorization:** every Frame ID too, like an admin. The admin pages (uploads, users, logs, database) stay ADMIN-only.
  - **Admin and supervisor Home page:** lists every Frame ID the database import loaded for the current quarter (e.g. all 630 QES rows), under "All Frame IDs". Without a database import, it lists the current distribution (the auditor list, or the Frame IDs the Excel file assigns). Users and controllers still see only their own assigned Frame IDs.
  - **Everyone else:** only the Frame IDs they are assigned to in the current quarter, in any assignment column: auditor, enumerator or supervisor, by username or by name. A Frame ID handed to someone else since an earlier quarter is no longer theirs; its earlier quarters still show to the new owner.
  - To let every signed-in user open every Frame ID, set `ALL_USERS_SEE_ALL_RECORDS = True` in `app/auth.py`. It is currently **off**.
- **Exact username matching.** Similar usernames (one contained in the other) no longer see each other's records.
- **Auditor list for the current project.** An admin can upload each survey's auditor list (Admin → Auditor assignments): one row per auditor with their Frame IDs separated by commas (`Concat_Frame ID`, `Auditor Name`, `Auditor_User_Name`). While a survey has a list:
  - a normal user (USER) opens exactly the Frame IDs listed under their username or name, with their full history, whoever the data names in this or an earlier quarter;
  - a normal user not in the list opens none in that survey (this includes enumerators, since the list holds auditors);
  - admins and supervisors still see every Frame ID; a controller also gets the listed Frame IDs of their team.
  - Without a list, the data's current-quarter assignment columns decide, as before.
- **Home page lists the current quarter's Frame IDs only.** Earlier quarters' Frame IDs are never listed.
  - **Admin and supervisor:** "All Frame IDs in Quarter 3 - 2026" lists every Frame ID the database import holds for the current quarter. A QES import of 630 records lists 630 Frame IDs, not the 352 of the Excel distribution. Without a database import, it lists the current distribution, or the auditor list once one is uploaded.
  - **User and controller:** "Frame IDs assigned in Quarter 3 - 2026" lists their own share of the current distribution, or of the auditor list once one is uploaded.
  - The count is of distinct Frame IDs. Rows that share a Frame ID, or old Frame IDs the Frame ID map turns into one new ID, count once.
- **New CONTROLLER role.** An admin places employees under a controller (Admin → Controller teams). The controller then sees exactly the Frame IDs assigned to those employees.
- **Blank usernames, filled-in names.** When a quarter leaves someone's username blank but has their full name, the app recognises them by learning which username goes with that name from other quarters, in either survey.
  - Safeguards: a name must have appeared next to the same username at least twice and never next to another username, and a name the two surveys disagree on is ignored.
  - Example: one auditor whose Q3 2026 usernames were blank went from 0 to 37 QES and 5 FDI Frame IDs. No other account gained or lost access.
- **Immediate effect.** A role change, suspension or removal applies on the user's next click, not their next sign-in.

## 5. Admin page

- **Users**
  - Suspend / reactivate an account (a suspended user cannot sign in), or remove it for good.
  - **Download users (.xlsx):** every account with Username, Authorization, Name, Job and Location. Passwords are never exported.
- **Controller teams:** choose which employees each CONTROLLER oversees.
- **Auditor assignments — current project:** upload, download (same layout, to edit and re-upload) or remove each survey's auditor list. The card shows the list's size, file and time, and what doesn't line up: Frame IDs in the list but not in the data, data Frame IDs nobody in the list has, auditors without an account, and Frame IDs listed under more than one auditor.
- **Disclaimers** (Admin, top card; 2026-11-14) — they replace the Maintenance notice. The admin adds as many as needed; each one has:
  - **One message box for the English and the Arabic** (up to 1000 characters), e.g. the English on one line and the Arabic on the next. Every line shows in its own direction (English left to right, Arabic right to left), and blank lines are kept.
  - **Shown to:** any of Admins, Supervisors, Controllers and Users (at least one; a new disclaimer starts with all four).
  - **Shown on:** All pages (every page after sign-in), the Home page, the survey pages (QES and FDI: calculation and comparison), QES pages only or FDI pages only.
  - **Show this disclaimer** (on / off), a preview that follows the message box, **Save** and **Delete**. The card lists each disclaimer with its pages, roles and when and by whom it was last saved.
  - Disclaimers show at the top of the page, one under the other, and never block it. The messages are stored as plain text (HTML tags and invisible control characters removed) and escaped on every page. Kept in `main.db` (`disclaimers` table). Logged: `DISCLAIMER_ADDED`, `_SAVED`, `_DELETED`.
- **Maintenance notice removed** (2026-11-14). The Maintenance notice card, its banner (on the sign-in page and every page) and its optional translation helper (`translate.py`, the `TRANSLATOR_*` environment variables) are gone; a disclaimer on All pages for every role does the same job. The notice's old settings stay in `main.db`, unused.
- **Saving no longer fails when the shared folder refuses a copy** (2026-11-14). After every change the app copies its databases to `data/` on the share; when the share refused one ("attempt to write a readonly database", a lock), the request reported an error although the change was saved on the server — for example "The notice could not be saved" on the old Maintenance notice. Now that database is copied on a later sync (every 60 seconds) and the request succeeds; the server console notes it once (`[sync] main.db could not be copied … yet`).
- **Feedback** (Admin, right below Disclaimers; 2026-11-11). Every note sent from the Feedback page (§9), newest first, 10 per page, with "N notes" in all. Each row shows the reference number, name, area, date and time, the first answer on one line and a paperclip with the number of attachments. Click a row (or Enter / Space) to open the whole note in place: reference number with **Copy reference**, the sender's name, user ID and role, the time, every question of the form with its answer (line breaks kept; "-" when left empty) and the attachments, each with its size, **View** (opens in a new tab) and **Download**. One note is open at a time. The page address then ends in `#feedback=FB-000123`: that link opens the same note, even when it is on another page or hidden by the filter ("Feedback not found" when it doesn't exist). Filter by area (All / QES / FDI / QES and FDI / Other) and search by reference number, name, user ID or answer text; **Refresh** reloads the list and keeps the open note open. Admins only: the list and the attachments answer anyone else with 403. **Turn the page off / on** in this card: while it is off, users, supervisors and controllers see no Feedback tab, the page tells them it is not available, and sending is refused; admins keep the tab and the form (with a note that it is off), to check it. Notes already sent stay. It starts on; switching it is logged (`FEEDBACK_PAGE_ON` / `_OFF`).
- **Action logs**
  - The table shows the **last 30 days** — one month (2026-11-14; it was 7 days). Every entry is still kept: nothing is deleted, older ones are reached with **From** or the download. Change `LOG_DAYS_SHOWN` in `app/app.py`.
  - New **Name** column next to Username. It shows "-" when the username has no account, e.g. a failed sign-in.
  - Times are shown in **UAE time**.
  - **Download full log (.xlsx)** still contains the whole history, with the same Name column and UAE time.
  - **Filters (2026-11-14):** **Authorization** (every role the log holds, e.g. ADMIN, SUPERVISOR, USER), **Username or name contains** (part of a username, or of the account's name; capitals don't matter), and **From** / **To** in UAE time (To includes its minute). Without a From time the table shows the last 30 days; with one it goes back as far as asked. At most 2,000 rows are shown, newest first ("Showing the newest 2000 of N"). While a filter is set, the button reads **Download these entries (.xlsx)** and gives only the matching entries (from any time when no From is set); **Clear filter** goes back to the last 30 days.
  - **User logs and System logs (2026-11-16).** The card has two tabs:
    - **User logs:** everything people do (sign-ins, page views, uploads, downloads, refused access), with the filters above. Database imports are no longer mixed in.
    - **System logs (database imports):** every database import, from **Import now** or the automatic refresh, with its survey, **Result**, details and who ran it (SYSTEM for the automatic refresh). Filter by **Survey**, **Result** — **Data came in** (new, updated or removed Frame IDs), **No changes**, or **Failed** — and From / To. An import that changed no value ("0 updated, 0 new, 0 removed") counts as No changes. A link opens Import history for the values that changed. The download button gives the system logs, or only the filtered ones.
    - **Automatic imports that find no changes are now logged.** Before, they left no trace. Each run of them is one line, updated at every check: "… (auto-refresh) — checked 12 times since 09:00:00 16 Nov 2026". An import that brings data or fails starts a new line, so the log doesn't fill up when the refresh runs every few minutes.
- **Database connection (JDBC).** Survey data can be loaded straight from a database instead of an Excel upload. Step by step: [docs/database-connection.md](database-connection.md).
  - Supports **Oracle** (`jdbc:oracle:thin:…`, via python-oracledb) and **SQL Server** (`jdbc:sqlserver://…`, via pyodbc and the installed ODBC driver). No Java runtime is needed.
  - One SELECT query per dataset (QES, FDI, AES, FIS), with **Test**, **Preview** and **Import**.
  - **Quarter of the query columns** (set with the connection; starts at the latest ended quarter, Q3 2026 today). A QES / FDI query whose columns have no quarter prefix — a database view returns `LIC_NO`, `MAIN_REVENUE`, … — is read as that quarter: every column except the Frame ID gets its prefix (`Q3_2026_LIC_NO`, …), like the newest block of the Excel file. "Each row's own YEAR / QUARTER" keeps the one-row-per-quarter reading. Queries whose columns already carry prefixes, and the annual AES / FIS, are read as before.
  - **Excel for the earlier quarters, the database for the current one.** Each dataset keeps two parts: the Excel upload's records and the database import's. An import replaces only the previous import's records. While the dataset has a query, an Excel upload replaces only the Excel file's records. For a quarter both hold, the database's values count; the Excel file's still fill the columns the query does not return, such as the usernames and supervisors that decide who opens a Frame ID. The Admin page shows how many records came from the database, and "Loaded now" lists both parts.
  - Access follows the current quarter's assignment columns as before. If the current quarter comes only from a query without username / supervisor columns, auditors and enumerators are still matched by name (names learned from the Excel quarters), but supervisors are not: keep the current quarter's assignment columns in the Excel upload, or add them to the query.
  - **An Excel upload without the current quarter.** When the Excel file names nobody in the current quarter, the assignments of its newest quarter that does decide who opens a Frame ID and what the Home page lists. For QES 27-10, that is Q2 2026. Before this fix, that file left the QES Home page empty and gave auditors and enumerators no QES Frame IDs. Now the Home page lists 593, and each auditor opens the Frame IDs that Q2 2026 assigns to them. If Q3 2026's distribution differs from Q2's, upload the QES auditor list (Admin → Auditor assignments): it overrides the file.
  - The QES pages also read the database view's names: `T_3_TOTAL` (Total_Revenue), `T_4_TOTA` (Total_Expenses), `T_4_COST_OF_SALES` (Operations_Cost), `EMPLYEE_COMPENSATION` (Employee_Salary), `T_4_RAW_MATERIAL`, `T_4_BANKING_CHARGES`, `INTERMEDIATE_CONSUMPTION` (IC), `T_5_TOTAL_BEGINNING` / `T_5_TOTAL_END` (inventory at the beginning / end of the period), `COMMENT_T_3` / `COMMENT_T_4` / `COMMENT_T_5` (the revenue / expense / inventory comments). The FDI pages read `CURR_AS_Q3_TOTAL`, `NCURR_AS_Q4_TOTAL`, `CURR_LIAB_Q5_TOTAL`, `LNG_LIAB_Q6_TOTAL`, `EQ_Q7_TOTAL`, `EQ_Q7_7_2`, and show the form items A–C (Q3, Q4) and A–B (Q5, Q6). Search by License Number now also finds `LIC_NO`. An import also stores these columns under the Excel names, and the database's columns take the Excel file's spelling (Oracle returns `COMMENT_REVENUE` for `… AS Comment_Revenue`), so the two parts line up.
  - **Test query** lists which columns are read from the database's own names and which columns the pages read but the query does not return; **Import now** lists the missing ones too. It also says when a Frame ID is on more than one row.
  - Optional auto-refresh every N minutes. A refresh whose data has not changed rewrites nothing; Admin → Action logs → System logs shows it as "No changes" (one line per run of such refreshes).
  - **Each view column was checked against the Excel file's values** for the same establishments (590 licence-linked pairs, 2026-10-27). Two were wrong and are fixed: Total_Revenue is `T_3_TOTAL` (the table 3 total; 458 of 462 match), not `MAIN_REVENUE` (main revenue only; 222 of 462). Operations_Cost is `T_4_COST_OF_SALES` (257 of 259), not `T_4_COST_OF_OPERATIONAL`. The others match for 97–100% of establishments: `T_4_TOTA`, `EMPLYEE_COMPENSATION`, `T_4_RAW_MATERIAL`, `T_4_BANKING_CHARGES`, `T_5_TOTAL_BEGINNING`, `T_5_TOTAL_END`, `INTERMEDIATE_CONSUMPTION`, `TOTAL_EMPLOYEES`.
  - Every import, manual or automatic, reports how many records changed since the last import: e.g. "QES: 630 records imported (12 updated, 0 new, 0 removed)", shown on the Admin page. The activity log entry also lists the updated / new / removed Frame IDs (up to 30 of each).
  - **The current quarter comes from the database only — when the database really holds it.** The database supplies only the current (newest) quarter; earlier quarters always come from the Excel upload, and a database row for an earlier quarter is ignored. When the database holds the current quarter, the Excel upload's figures for it are no longer used; a Frame ID the database doesn't return shows no figures for that quarter. The Excel quarter's assignment columns and licence number are still used, so access and Frame ID grouping are unchanged.
  - **The QES database view is QES Q3 2026.** The quarter setting (Q3 2026) decides where a query's rows go, whatever YEAR / QUARTER the rows carry. The QES view `VW_QESIB_Q1_DATA_26` holds the Q3 2026 data, so its rows are QES Q3 2026; QES Q4 2025, Q1 2026 and Q2 2026 come from the Excel upload. (A version earlier on 2026-10-27 filed rows by their own YEAR / QUARTER; that is undone. After the restart, the first import re-files the stored QES rows under Q3 2026; no value changes.)
  - **Database import history (Admin only).** Admin → Database connection → **Import history** (`/admin/import-history`) lists every Frame ID each import brought in new, changed or no longer returned, with the time in UAE time (e.g. 12:56:45 27 Oct 2026), the quarter, who ran it (a user, or "auto-refresh"), and the values that changed, old → new; a new Frame ID lists the values that came in. Filter by survey, Frame ID, name or license number (2026-11-06); each row shows the establishment's name and license number, taken from the data loaded now, so a Frame ID no longer in the data is found by its Frame ID only. **Download (.xlsx)** gives one row per changed value, with the same filters. Imports that find nothing new add nothing. Kept in its own file, `data/history.db`. Admins only: anyone else is sent to the Home page and the attempt is logged.
  - **"Updated" counts value changes.** An import's "N updated" now counts the Frame IDs whose values changed, compared by column name, so re-filing the same data under another quarter counts as no change.
  - **Clearing a query turns that dataset's import off.** Saving an empty query now also removes the dataset's database records ("Its 630 database records were removed."). The dataset is then updated by Excel upload only, in whichever order the query is cleared and the file uploaded. Before this change, records from an earlier import stayed and kept replacing the file's values for their quarter. Pasting the query back and choosing **Import now** brings them back.
  - Queries are read-only: only SELECT / WITH statements run, and nothing is committed.
  - Credentials are stored in the app's local database (`data/`), never in the code or in git.

## 6. QES checks

- **"Gross output" is now labelled "Total production"** (إجمالي الإنتاج).
- **Compensation more than Total production.** When a quarter's total compensation is above zero and more than its Total production, compensation is shown **in red**:
  - **Calculation page:** the compensation figure is red, with "More than total production" under it, and a red warning box sits under the quarter's formulas.
  - **Comparison page:** Total compensation is red in the Employee comparison table, and the quarter is listed in a red warning at the top.
  - The warning reads "Flag — Total compensation is more than Total production".
- **No compensation check against Expenditure.** Total compensation is no longer compared with Expenditure (the "Compensation is part of expenditure" flag is gone); Total production is the only comparison.
- **QES formulas checked against the file's own figures (2026-10-28).** Every row of the four quarter files was compared with the file's `TOTAL_PRODUCTION` and `IC` columns:
  - **Intermediate consumption = Operations cost + Banking charges** for Trade, Construction, Transport and every other activity (Industry: + Raw material, unchanged). It was Operations cost + Expenses, which never equals the file's IC. Pages mostly show the file's IC, so this changes the figures only where the file has no IC.
  - **Operations cost worked out from IC.** The file's `Operations_Cost` is empty for every Trade row and nearly every Construction row. When IC is given, Operations cost = IC − Banking charges (− Raw material for Industry), as the file's own figures add up wherever both are filled in. The formula line says so. Before, such rows showed 0 for Operations cost, and Total expenses under the "Banking charges" label.
  - **Trade's inventory is its goods for resale** (`T_5_OPENING_INVENTORY_TRADE`, `T_5_CLSOING_INVENTORY_TRADE`), not finished goods. Total production now equals the file's `TOTAL_PRODUCTION` for all 297 Trade rows that have one (209 before). The "+ Income repair & maintenance" term is gone from the Trade line: the file has no such column, and its Total production adds up without it.
  - Industry is unchanged. Its rows that differ from the file's Total production are Q4 2025 rows whose closing inventory is empty in the file.
- **QES calculations as specified (2026-10-28).** The Calculation page's formula box and the Guide show exactly these:
  - Per activity (Trade, Industry, Construction, Transport & storage): Total production and Intermediate consumption. Any other activity is calculated like Construction and Transport.
  - Shared: Value added = Total production − Intermediate consumption; Average compensation = Total compensation ÷ Employees ÷ 3; IC % = Intermediate consumption ÷ Total production × 100 (a new line in the formula box).
  - The Profit line is gone from the formula box, and Profit % / Value added % from the Guide.
  - Arabic terms: الإنتاج الإجمالي (was إجمالي الإنتاج), المصاريف التشغيلية (was تكلفة التشغيل), المواد الأولية (was المواد الخام), everywhere in the app, the variable reference and the Arabic reference doc. English: "Value added" (was "Added value").
- **QES formulas in English and Arabic.** Every word of the Calculation page's formula lines is now translated (Revenue, Inventory start / end, Expenses, Employees, and the activity in each quarter's heading: Trade / التجارة, Industry / الصناعة, Construction / الإنشاءات, Transport & storage / النقل والتخزين, Other activities / أنشطة أخرى). The Guide shows the QES formulas as a table with one row per activity (Total production, Intermediate consumption, Profit), followed by the shared formulas.
- **Negative Total production.** On the Calculation page's results panel, a quarter whose Total production is below zero shows it **in red** with "Total production is negative" under it, and a red warning under the quarter's formulas ("Flag — Total production is negative, so this quarter needs review"). Revenue and Profit in the panel are plain black, with no green or red.
- **QES Comparison page, in this order:**
  1. ISIC classification stability, now with an **Activity type** column. A change from the quarter before is red, and a quarter with no ISIC code shows "No data".
  2. Inventory continuity.
  3. Employee comparison.
  4. Financial comparison.
  5. Trend charts.
  - "Survey form details" and "ISIC cross-check — AES" are gone from this page. The form items still show under Survey form details on the Calculation page.
- **Value added bar on the Comparison page.** The "Value added Q4 2025 → Q3 2026: … (…%)" bar now sits after the Financial comparison table, right above the Trend charts (it was at the top, under the Record card).
- **Financial comparison table (QES Comparison page)** now has only Period, Frame ID, Total production, Intermediate consumption and Value added, newest quarter first. The Frame ID column is always there (before, only when the licence had several Frame IDs). Revenue, Expenditure, Profit and the three percentages are gone from it.
- **Employee comparison table (QES Comparison page)** now has only Period, Employees, Total compensation and Average compensation, newest quarter first. Expenditure, Total production, Revenue, the employee change (count and %) and the compensation check column are gone from it. Total compensation is still red when it is more than Total production, and the red warning at the top of the page still lists those quarters.
- **Intermediate consumption from the file.** When the file provides IC, that value is used instead of the calculated one.
  - **Only a column named IC counts (2026-11-06).** The lookup also accepted any column whose name ended in "IC", so in a quarter without a real `IC` column an unrelated figure could be read as Intermediate consumption, which changed Value added and IC %. Such a quarter now uses the formula, and the import message lists `IC` as not in the query.
- **Two-column results panel.** On the Calculations page, each quarter's results are in a panel titled "Mechanism for calculating production and added value" (آلية احتساب الإنتاج والقيمة المضافة). It is open by default and remembers if you fold it.
  - **Left (main):** Total production, Intermediate consumption, Added value, Employees, Average compensation, IC %, Status.
  - **Right (supporting):** Net purchases (Trade) or Raw material (Industry), Total compensation, Revenue, Expenses, Profit, and the quarter's comments in one Comment field.
  - In Arabic the columns swap sides.
  - Business type, Profit % and AV % are no longer in this panel.

## 7. FDI checks

- Column names follow the 20-10 variable list (`app/survey_layouts.py`); older names are still accepted.
- **Equity items check:** 7.1 + 7.2 + 7.3 is compared with Total equity in the form, on the Calculation page.
- Asset equation: Total assets − Total liabilities = Calculated equity, compared with the equity in the form, at the beginning and end of each quarter.
- **Not balanced flag (2026-11-03).** When a quarter is not balanced (the equation difference or the 7.1 + 7.2 + 7.3 difference is not zero), its Status reads **Not balanced** (it was "Needs review") and a red box "Flag — This quarter is not balanced" sits under the quarter's formulas on the Calculation page. The Prev column's status uses the same words. The Guide shows the flag under FDI checks.
- **FDI totals read as the file has them (2026-11-04).** The 2026-11-03 change that read every Excel quarter's current and non-current figures crossed over is undone, at the user's request. Every quarter again reads Current assets from `Total_of_Current_Assets`, Non-current assets from `Total_of _Non-Current_Assets`, Current liabilities from `Total_of_Current_Liabilities` and Non-current liabilities from `Total_of_Long-Term_Liabilities`, as they are in the file (a database quarter's `CURR_AS_Q3_TOTAL` … come in under those names). The Admin page's note about the swap is gone.
- **Result panel: Current and Prev side by side.** A quarter's form also reports the previous period's figures (the `_PREV` columns). Each quarter now shows two columns:
  - **Current:** the quarter's own figures.
  - **Prev:** the previous period's figures as that quarter's form reports them.
  - Each column has Total assets, Total liabilities, Total equity, 7.1 Head Office, 7.2 Paid-up capital, 7.3 Other equity and Status.
  - Prev goes through the same checks as Current: the asset equation and 7.1 + 7.2 + 7.3. "How it is calculated" shows the working for both.
  - Prev reads `CURR_AS_Q3_TOTAL_PREV`, `NCURR_AS_Q4_TOTAL_PREV`, `CURR_LIAB_Q5_TOTAL_PREV`, `LNG_LIAB_Q6_TOTAL_PREV`, `EQ_Q7_TOTAL_PREV`, `EQ_Q7_7_1_PREV`, `EQ_Q7_7_2_PREV` and `EQ_Q7_7_3_VAL_PREV`.
  - A column the data lacks shows as a dash, and Prev then has no status. A quarter with no `_PREV` columns, such as an Excel-only quarter, says so.
  - The "7. Equity" block is gone. Its 7.2 items D and E are now under Survey form details on the Calculation page.
- **FDI Comparison page (2026-11-02): only three sections:**
  1. ISIC classification stability.
  2. Asset equation comparison. The "Total equity Q… → Q…" bar follows it, as the Value added bar does on QES.
  3. Trend charts.
  - **Database figures only (2026-11-03).** Asset equation comparison now shows the five figures exactly as reported in the database: Current assets, Non-current assets, Current liabilities, Non-current liabilities and Total equity. The calculated Total assets, Total liabilities, Calculated equity and Difference are gone from this page (the Calculation page still shows them). The bar under the table (now Total equity, not Calculated equity) and the trend charts use the same reported figures.
  - **Growth rate flag (2026-11-03).** In Asset equation comparison, each figure is compared with the previous selected quarter. When its growth rate is −30% or less, or +30% or more, the cell gets a red outline with the rate under the figure (e.g. "⚑ +45%"). A note under the table explains it, and the Guide lists it under FDI checks and in the colour legend. The oldest selected quarter, and a figure whose previous value is 0, have no rate.
  - Removed from this page: "ISIC cross-check — FIS", "Large quarter-over-quarter movement (>30%)" and "Survey form details" (2026-10-30), then "Beginning vs end of period", "Equity details (7.1 + 7.2 + 7.3)" and "Validation" (2026-11-02).
  - The Calculation page still shows Beginning vs end of period, the 7.1 + 7.2 + 7.3 check and Survey form details.
  - The file's own Total assets / Total liabilities (older files only), shown next to the calculated totals in Validation, no longer show on any page.
  - With the AES table also gone from QES, the annual AES / FIS ISIC uploads (Admin) no longer show on any page. Uploading them still works.

## 8. Guide and documentation

- The in-app **Guide** is rewritten in English and Arabic: getting started, searching, what the colours mean, step-by-step QES and FDI walkthroughs, every check, and a glossary.
- **Guide brought up to date (2026-11-03):**
  - New opening paragraph: what the tool is for (audit survey data faster and more accurately by automating the calculations and the comparison with earlier quarters). The Home page's "Tool purpose" card (الغرض من الأداة) now says the same.
  - The enumerator and the Controller are no longer mentioned (Record card, who can open which Frame IDs). The Home page's Access control card no longer says "(a Controller: their team's)" either.
  - Getting started says admins and supervisors see all of the current quarter's Frame IDs on Home.
  - QES checks add Total production 0 or negative, and Average compensation below 1,000, each with its flag.
  - Total compensation is red when it is more than Total production only (not Expenditure), in the Employee comparison and the glossary.
  - The QES Comparison example shows the real Financial comparison columns (Frame ID, Total production, Intermediate consumption, Value added).
  - The QES and FDI walkthroughs mention Survey form details on the Calculation page.
- Updated: the admin variable reference download, `Proactive_Reporting_QES_FDI_Variables.xlsx`, and `docs/Calculations_and_Comparisons_Reference.md` / `_AR.md`.
- **New guides (2026-11-20):**
  - [`docs/database-connection.md`](database-connection.md): how an admin connects the tool to Oracle or SQL Server (JDBC URL formats, the read-only account, one SELECT query per dataset, the quarter setting, Test query / Import now, auto-refresh, switching back to Excel), how to check an import, and what each error message means.
  - [`docs/appearances.md`](appearances.md): the seven appearances, every color they use, and the side drawings (Al Ain's Jebel Hafeet and Al Jahili Fort among them).
- **AI tools see the variables, never the data (2026-11-05).** `.claude/settings.json` stops Claude Code from opening the survey data in this project: `data/` (every database, accounts, settings and the database connection details), `uploads/`, any `.db` file, this computer's working copies (`%LOCALAPPDATA%\ProactiveReporting`), the `*.local.md` notes with record examples, the server logs, and `sqlite3`. It can still read the code and the variable definitions: `survey_layouts.py`, `variable_reference.py`, `Proactive_Reporting_QES_FDI_Variables.xlsx` and the dummy files in `sample_data/`. None of the blocked files are in git.

---

## 9. Feedback page (2026-11-11)

- A new **Feedback** tab, after Guide and before Admin, for every signed-in user (users, supervisors, controllers and admins), in English and Arabic (right to left) and in both themes.
- **Name** is filled in from the account and cannot be changed; the server takes the name, user ID and role from the signed-in account, never from the form.
- The questions, **all optional**, in this order: an **Area** dropdown (QES, FDI, QES and FDI — one note about both —, or Other) right above *What do you think that we need to improve?* (a text box), *How is the user experience?* (a text box), *Attachments*, and after it *Suggestions related to this tool, or any other suggestion* (a text box). Each text box takes up to 2000 characters and shows a counter. **Submit** works as soon as anything is filled in — only an area, only one answer, only a file — and stays off for a blank form ("Please answer at least one question").
- **Attachments:** drag files in or click to browse; up to 5 files of 8 MB each, PNG, JPG, GIF, WEBP, PDF or TXT. The list shows each file's name and size (a thumbnail for images) with **Remove**. A file that breaks a rule is marked in red with the reason, and the form can be sent once it is removed. The server checks again, including each file's real type from its content, not just its extension.
- On success the page shows "Thank you. Your reference number is FB-000123." and clears the form; on an error it says why and keeps what was entered. At most 5 notes per user per hour.
- **Reference numbers** (`FB-` and six digits) come from the row's own database id when it is saved, so two notes sent at once never share one; the column is unique.
- Stored in a new file, `data/feedback.db` (`feedback`, `feedback_files`). Attachments are kept in `uploads/feedback/` under generated names — not a folder the app serves — and open only through the app, for an admin or the person who sent them. Text answers are stored without HTML tags or control characters, line breaks kept, and escaped on every page. Logged: `FEEDBACK_SUBMITTED` (with the reference number), `FEEDBACK_VIEW`, `FEEDBACK_FILE_VIEW` / `_DOWNLOAD`.

## 10. Appearances (2026-11-20)

- The **Dark mode / Light mode** button in the header is now an **Appearance** list (المظهر), on every page including sign-in. It changes colors only, never the data, and applies at once.
- Seven appearances:

  | Appearance | What you see | Page | Panels | Text | Actions |
  |---|---|---|---|---|---|
  | **System** (حسب الجهاز) | Light or Night, whichever the computer uses; changes with it | — | — | — | — |
  | **Light** (فاتح) | Pearl page, white panels, blue actions | `#f5f5f7` | `#ffffff` | `#1d1d1f` | `#0066cc` |
  | **Night** (ليلي) | Near-black page, charcoal panels, pale blue actions | `#161617` | `#212124` | `#f5f5f7` | `#70b7ff` |
  | **Space** (الفضاء) | Deep blue sky, stars that twinkle, a ringed planet and the moon | `#080f20` | `#101d32` | `#edf4ff` | `#91d5f9` |
  | **Abu Dhabi** (أبوظبي) | Pearl daylight, gold actions; Sheikh Zayed Grand Mosque and the skyline | `#f4f2ed` | `#fffefa` | `#263b42` | `#80651f` |
  | **Liwa Oasis** (واحة ليوا) | Ivory and sand, olive actions; dunes with a camel, a palm, a crescent and a star | `#f8f5ed` | `#fffdfa` | `#293b35` | `#626c36` |
  | **Al Ain** (العين) | Warm sand, the terracotta of mud brick; Jebel Hafeet (جبل حفيت) with its winding road and oasis palms, and Al Jahili Fort (قلعة الجاهلي) with its round four-tier tower | `#f6f3ec` | `#fffdf8` | `#2f3a2c` | `#9a4f2c` |

- **The data stays clear.** The drawings sit only in the side margins, left and right of the page column, and fade out before it; tables, figures and forms are always on plain panels. Screens narrower than 1460 px have no such margins, so they show the colors without drawings. The Space stars stop twinkling when the tab is hidden or the computer asks for reduced motion.
- **Remembered per browser** (`pr-appearance`), and kept in step across open tabs. The first visit uses System; an earlier Dark mode / Light mode choice becomes Night / Light.
- Night and Space are dark appearances (their buttons have dark text on light blue); the others are light. Charts follow the dark or light base, and the links take each appearance's action color.
- Code: `app/templates/base.html` (the list and its script), `app/static/style.css` (one block of colors per appearance, and `.scenery`), the drawings in `app/static/scenery/*.svg`. The Guide's Getting started text names the list. Every color and drawing is described in [docs/appearances.md](appearances.md).

## 11. Automated tests (2026-12-01)

- **The refactor plan** is in `ARCHITECTURE_REVIEW.md`. This is its Phase 0.
- **`tests/` folder:** 53 tests, run with `.venv\Scripts\python.exe -m tests`.
- **What they pin, so that later phases can prove they changed nothing:**
  - the calculations for all 40 dummy records
  - the access rules for each role
  - the main pages in English and Arabic
  - uploads, downloads, the database import (with a fake query), logs, feedback and disclaimers
- **Dummy and made-up data only**, in temporary folders. The copy to the share and any database connection are switched off.
- **New settings:** the app reads three optional environment variables, `PR_DATA_DIR`, `PR_LOCAL_DATA_DIR` and `PR_UPLOAD_DIR`, so the tests can use temporary folders. Unset, nothing changes.
- **`smoke_test.py` and `verify_dummy.py` are now `tests/smoke/run_smoke.py`.** It starts its own server with temporary folders instead of using the live one.

## 12. Data visibility (2026-12-07)

**What it does:** a new Admin card, **Data visibility**, chooses who must not see which project data. The admin's guide is `docs/data-visibility.md`.

**A rule** sets each of these:
- **Project:** QES or FDI. New projects appear in the list once they are added to the app.
- **What to hide:**
  - the entire project
  - pages and reports: Home card, Calculations, Comparison, Trend charts, Survey-form details, ISIC check
  - fields: figures and identifying details
  - specific records, by Frame ID, licence number, region, stratum, ISIC4 or quarter
- **From whom:** roles, specific users, or everyone. Admins are included only when the rule says so.
- **How:** **Remove completely** or **Mask** (●●●●).
- **Status:** on or off, optional From / Until dates (UAE days), and a reason.

**How the rules are applied**
- **On the server:** a hidden value is taken out, or replaced by a masked value, before the page is built. It never reaches the browser, the search lists, the charts or the totals.
- **Worked-out figures follow:** for example, hiding Revenue hides Total production, Value added and Profit.
- **When rules overlap:** a rule naming the user wins over role and everyone rules. Between equals, removing wins over masking.
- **The note:** "Some data is restricted for your role" shows where data is hidden. It never says what.

**Admin tools**
- **Preview this rule** (before saving) and **Preview as** (with the saved rules) show the pages as a role or user would see them.
- **The rules list:** filter by project, role or user; edit, duplicate, turn on or off, delete (with confirmation).
- **The audit log** shows each change with the admin, the time and the rule before and after. It is visible to admins only. Changes are also in User logs (`VISIBILITY_RULE_*`).

**Storage:** new tables `visibility_rules` and `visibility_rules_audit` in `main.db`, created automatically at start-up. No existing data changes.

**No change for anyone until a rule is added.** In the Phase 0 tests, every survey page, calculation, access rule, upload and import gives exactly the same result as before. Only the Admin page gains the new card and buttons.

**15 new tests** cover the rules, the masked and removed pages, the preview, the audit and Stop importing, with dummy data only. That makes 68 tests in all.

## 13. Stop importing from the database (2026-12-07)

- **The new option:** Admin → Database connection → **Stop importing** on a dataset, or **Stop all imports**.
- **While a dataset is stopped:**
  - neither Import now nor the auto-refresh imports it
  - its query and the data imported last stay
  - Test query still works
- **Resume importing** turns it back on.
- **Logging:** stops and resumes are logged (`QES_DB_IMPORT_STOPPED` / `…_RESUMED`).
- **The difference from clearing the query:** clearing the query removes the database records; stopping keeps them.
- **Where to read more:** `docs/database-connection.md` §6.

## 14. Survey departments: Economic and Social (2026-12-07 / 08; the real LFS details still to come)

The tool is being widened from the economic surveys (QES, FDI) to the social ones, starting with the Labour Force Survey (LFS). Economic surveys know their units by **Frame ID**, social surveys by **Sample ID**.

- **Survey registry (2026-12-07).** One list of every survey, `app/domain/surveys.py`: its code, English and Arabic name, department (Economic or Social), ID field (Frame ID or Sample ID), the quarters it is collected in, its key columns (the licence number) and whether it has pages of its own (QES, FDI) or is ISIC reference data (AES, FIS). The survey lists the app used to keep in several files now come from it. Nothing a user sees has changed: every test result is identical.
- **LFS registered, not switched on yet (2026-12-07).** The Labour Force Survey (مسح القوى العاملة) is in the registry as the first Social survey, known by **Sample ID** (رقم العينة), stored in `lfs.db` once it is switched on. Until then (`enabled=False`) it has no upload or import slot, no survey page and no database file; only admins will see it, on the Social Surveys page, as "setup in progress". Its quarters and key columns are marked *pending* until the LFS details arrive, and the registry refuses to switch on a survey with a pending detail. The Frame ID map, the column-name alignment of database imports and the annual ISIC cross-check now follow the registry and apply to establishment surveys only, so never to LFS. QES and FDI are unchanged.
- **Department tabs and pages (2026-12-07).** The menu is now **Home · Economic Surveys · Social Surveys · Guides · Feedback** (· Admin). The QES and FDI tabs are replaced by **Economic Surveys** (`/surveys/economic`), which lists each economic survey the user can open, with its Calculations and Comparison buttons and how many Frame IDs they have in the current quarter — the same Frame IDs Home lists. **Social Surveys** (`/surveys/social`) does the same for social surveys, counted in Sample IDs. A survey the user has no IDs in, or whose pages Data visibility hides, is not listed; a tab with no survey left is hidden. Admins see both tabs and every survey, including LFS as "LFS: setup in progress" (EN/AR); nobody else sees LFS. Opening a department page is logged as `DEPARTMENT_VIEW`. The **Guide** tab is now **Guides / الأدلة**: its survey guides are grouped under Economic Surveys (QES, FDI) and Social Surveys ("LFS guide coming soon"), and "Getting started" explains the new menu in English and Arabic. A survey page's own link to its guide still reads "Guide".
- **Admin uploads and imports by department (2026-12-07).** On the Admin page, the survey upload cards and the database queries are grouped into **Economic Surveys** (QES, FDI, and AES / FIS as ISIC reference data) and **Social Surveys** (LFS). Each group opens and closes; the browser remembers which are closed, and every group is open where it can't (a private window, blocked storage). The groups come from the survey registry, so a new survey appears in its department by itself. LFS shows as "setup in progress" in both places, with no upload and no query: an upload or import sent for it anyway is refused with a message in English or Arabic, and Stop all imports leaves it out. The **Frame ID map** card sits in Economic Surveys: it applies to establishment surveys only, never to LFS. The Accounts upload, the Auditor assignments card (until the LFS details arrive) and the database connection settings stay outside the groups. Each import status line now starts with its department and survey ("Economic Surveys · QES — Last database import …"). The **Import history** page and its download have a new **Department** column, added last so the existing columns keep their positions, and the survey filter is grouped by department. The upload and import steps themselves are unchanged.
- **Log filters by department and survey (2026-12-07).** Admin → Action logs has two new filters on both tabs, User logs and System logs: **Department** (All / Economic Surveys / Social Surveys / General) and **Survey** (All, plus the surveys of the chosen department). The User logs table has a new **Survey** column, and the .xlsx download follows the same filter and has a Survey column, added last. Nothing new is stored: each entry's survey is worked out as the log is read, from its action and details (`app/domain/log_scope.py`), so older entries are read the same way. `FISQ_…` entries count as FDI, under its new code, on the page and in the System logs' FDI filter; this is display only, and no stored entry is rewritten. A department page view counts under its department, with no survey. Switching a Data visibility rule on or off is now logged with its project and new state (`#3: QES · on`), so it counts under that survey; older on/off entries name no project and stay General. Entries about no survey — signing in, feedback, accounts, settings — are General. A test builds one entry of each kind for every survey in the registry, LFS included, so a survey added without log support fails it. Storing survey and department as columns is noted for refactor Phase 8. The Survey filter used to apply only to System logs; it now applies to User logs as well.
- **Home access panel by department (2026-12-08).** Home's "Your access" card is grouped into **Economic Surveys** and **Social Surveys**, with the same surveys the menu's tabs show. Each survey lists the IDs the user can open this quarter: Frame IDs, or **Sample IDs** for a social survey, by the same rule as before and as the survey pages. The count comes first; a list longer than 12 IDs adds a search box and a **Show all** list. Each survey also shows when its data last came in, in UAE time: the newer of its latest Excel upload and its latest database import. An import run that found nothing new counts; a failed run does not. A department with no survey for the user says why its tab is hidden, in English and Arabic. A survey the user has no IDs in is no longer listed with "No Frame IDs…"; it is left out, as on the department pages. Admins see every survey, and LFS as "setup in progress", known by Sample IDs. The survey names under each card are now in the page's language.
- **LFS Validation and Comparison pages, on placeholders (2026-12-08).** Two LFS pages, built now against placeholder columns and draft rules so the real ones can be swapped in one place each: the columns and code lists in `app/domain/lfs/layout.py`, the rules and their thresholds in `app/domain/lfs/rules.py`. LFS stays switched off: no upload or import, and only admins open the pages, which show "No LFS data yet" on the live server. **Validation** (`/survey/lfs`): a summary by rule, the list of rule hits (Sample ID, person line, relationship, quarter, rule, description, the values involved, auditor, enumerator), filters by quarter, rule, severity and auditor / enumerator, and an `.xlsx` download with the same filters and access (English or Arabic, right to left). Searching a Sample ID opens its **household**: the household head first and highlighted, the family grouped under them with their relationship, domestic workers in their own section, and a marker on every person a rule hits. **Comparison** (`/compare/lfs`): a household across Q1–Q4 of a year — the head per quarter (flagged when it changes), one row per person line with age, sex and relationship per quarter (changed values highlighted; joined / left marked; a quarter without a record reads "No record", never zero), domestic workers apart, and a summary (quarters present out of 4, members joined and left, fields changed, cross-quarter rule hits). Names, phone numbers, Emirates IDs and addresses are never read, so they never reach a page or an export. Access is by Sample ID for each role, as for Frame IDs. Every view and download is logged (`LFS_VALIDATION_VIEW`, `LFS_VALIDATION_EXPORTED`, `LFS_COMPARISON_VIEW`; a refused Sample ID as `RECORD_ACCESS_DENIED` "LFS / …"), which the log reads as Social / LFS. All 13 rules are marked **DRAFT – to be confirmed by Data Review**. Dummy households: `app/dummy_data.py` (`LFS_HOUSEHOLDS`) and `sample_data/lfs/LFS_dummy_households.xlsx`.
- **LFS database imports kept (2026-12-14, review finding F11).** Reading a survey's records places, replaces and keeps quarters by their `Q#_YYYY_` column names. That is for establishment data (QES, FDI) only: LFS person rows give the quarter as a value (Quarter, Year), so they are now read as stored. Before this fix, every row of an LFS database import would have been dropped as soon as LFS was switched on. LFS is still switched off, and nothing changes for QES or FDI: every test result is identical.

## 15. Code clean-up (refactor, branch `refactor/extension-plan`)

The approved refactor (`ARCHITECTURE_REVIEW.md`, `EXTENSION_PLAN.md`), one phase at a time. None of it changes what users see; every test result stays identical.

- **Unused code removed (2026-12-14, Phase 2).** The files `app/session_middleware.py`, `app/static/barchart.js`, `app/static/no-copy.js`, `templates/dashboard_auditor.html`, `templates/dashboard_team.html` and `templates/survey_generic.html` (a page no survey could reach); the functions `records_by_frame`, `distinct_frame_ids`, `role_mode` and both `available_periods`; three unused imports. The Calculations page now refuses a survey without calculations the way the Comparison page always did (no such survey exists today).
- **Settings, start-up and the server log (2026-12-23, Phase 3).** Every setting is in `app/config.py`: the folders, host and port, how often the background jobs run, how much the Admin pages show, the feedback limits, the review thresholds. `app/main.py` builds the app, and the work of a server start (the databases, the warm-up, the auto-refresh) and stop (the last copy to the share) runs only when the server starts and stops: importing the code no longer touches a database. `python run.py` is the one way to start it. The server's messages go to the console and to `logs/asas.log` (a new file every 1 MB, the last 5 kept); a failed copy to the share or auto-refresh is written there instead of being dropped. Stored times come from one helper (`app/clock.py`), in the same form as before.

## 16. New name: Asas (أساس) (2026-12-18)

- **What users see:** the tool is now called **Asas** in English and **أساس** in Arabic: in the header, every page's tab title, the sign-in page, Home ("Asas Workspace" / "مساحة عمل أساس", "The Asas tool helps…") and the Guide. The sheet-choice step of an upload now shows the name in the page's language too.
- **Files:** the variables workbook at the root is now `Asas_QES_FDI_Variables.xlsx` (its contents are unchanged), and the documentation titles use the new name.
- **Unchanged on purpose:** the folders and data paths (`G:\proactive_reporting_app`, `%LOCALAPPDATA%\ProactiveReporting`), the git repositories and the `PR_*` settings keep the old name, so no data moves and nothing needs reconfiguring. So do every page address (URL) and download name, the database files, the sign-in cookie (users stay signed in) and each browser's saved appearance (`pr-appearance`). Older entries in this log keep the names they had at the time.

## 17. Admin tabs, quick version (2026-12-21)

- **What admins see:** the Admin page is now in tabs instead of one long page.
  - **Info:** Disclaimers, Feedback.
  - **Data:** Database connection; then **Economic Surveys** (QES, FDI, and AES / FIS marked "ISIC reference") and **Social Surveys** (LFS, still "setup in progress"). Each survey's tab has its Excel upload, its database import with a link to its own Import history, and for QES and FDI its Frame ID map.
  - **Users:** Users, Data visibility, Controller teams, Auditor assignments, Account sheet.
  - **Logs:** Action logs.
- **The address keeps the tab** (`/admin?tab=data&survey=qes`): refresh, Back and copied links open the same one, and changing the language stays on it. After an upload, import, save or removal, the admin comes back to the tab it was started from, with its message in view.
- **Older links still work:** `/admin#logs`, `/admin?section=visibility`, `/admin#feedback=FB-000123` and the rest open the right tab.
- **Two display problems fixed:** in Controller teams, the names under "In this team" were white on light grey (dark on dark in Night) and can be read again; the "Importing" / "Stopped" label of a query is a small label beside its title again, not a bar across the whole box.
- **Not changed:** every card, form and download is still there; the actions' addresses, the permissions and the data are the same. Phase 5A of `EXTENSION_PLAN.md` turns the tabs into full pages later.

## 18. Admin: each survey's Rules, view only (2026-12-23)

- **What admins see:** inside each survey's tab under Data, two small tabs: **Files and imports** (the cards as before) and **Rules** (`/admin?tab=data&survey=qes&part=rules`).
- **Rules** lists every rule and check applied to that survey: its name, what it checks, its threshold, its severity and whether it is on.
  - **QES:** 8 checks (compensation more than Total production, Total production 0 or negative, average compensation under 1,000, the Value added status, inventory continuity, ISIC stability, the Value added bar).
  - **FDI:** 5 checks (asset equation, equity items 7.1 + 7.2 + 7.3, the ±30 % growth rate, ISIC stability, the Total equity bar).
  - **LFS:** its 13 validation rules, all drafts, with their Error / Warning severity.
  - **AES and FIS:** no rules of their own; the tab says what their data was for.
  - QES and FDI checks have no severity in the code; the tab shows how the page marks them: **Flag**, **Shown in red** or **Note**.
- **Nothing can be changed there**, and no result changes. Phase 6c of `EXTENSION_PLAN.md` makes the rules editable, with a second admin's approval.

## Upgrade notes

1. **Restart the app** on the server after pulling these changes. Until then it runs the old Python code. Templates read from the shared folder may not match that code, so FDI pages can fail and new admin buttons won't work.
2. **FDI data:** the first start copies `fisq.db` to `fdi.db`. Upload FDI files only after that restart; anything uploaded to an old-version server in the meantime goes to `fisq.db` and won't show under FDI.
3. **Database connection (optional):** `requirements.txt` now lists `oracledb` and `pyodbc`. They are only needed to use Admin → Database connection; the app starts without them. Install with `pip install -r requirements.txt`.
4. `data/` (databases, accounts, settings, logs, feedback) and `uploads/` (including feedback attachments) are not in git. The first start of this version creates `data/feedback.db`.
5. **QES query: add the revenue, cost, inventory and comment columns** when the QES database import comes back (it is paused; see [QES database import paused](#qes-database-import-paused-from-2026-10-28), which has the whole query). In Admin → Database connection, add `T_3_TOTAL, T_4_COST_OF_SALES, T_5_TOTAL_BEGINNING, T_5_TOTAL_END, COMMENT_T_3, COMMENT_T_4, COMMENT_T_5` to the QES query, then Save and Import now. Without them, Q3 2026 has no Total revenue, Operations cost or inventory (Total production and Profit use them) and no comments, because Q3 comes from the database only. Test query lists any of them still missing.

6. **Survey departments and LFS pages (2026-12-08):** no database change and nothing to upload. After the restart the menu shows **Economic Surveys** and **Social Surveys** in place of the QES / FDI tabs; Admin's uploads and imports are grouped by department; Action logs have Department and Survey filters. LFS stays switched off: no LFS upload or import, and its **Validation** and **Comparison** pages open for admins only (Social Surveys → LFS), showing "No LFS data yet" — they are built on placeholder columns and draft rules until the real LFS columns arrive.
7. **Integration of 2026-12-18:** no database change and nothing to upload. After the restart, Home's access panel is grouped by department (step 6, section 14); unused code is gone (section 15); and LFS database imports will be kept once LFS is switched on (F11; nothing changes while it is off). The code that ran before is tagged `backup/live-before-final` (`ba33fec`), and a bundle of every branch and tag is in `G:\backups\proactive_2026-12-18.bundle`.
8. **New name, Asas (أساس) (2026-12-18):** nothing to do. After the restart every page shows the new name (section 16); addresses, bookmarks, sign-ins, saved appearances and data stay as they were.
9. **Admin tabs (2026-12-21):** nothing to do. After the restart the Admin page opens on **Info**; uploads and database queries are under **Data** (section 17). Older entries in this log that say "Admin → Database connection → QES query" now mean Admin → Data → QES.
10. **Rules tab (2026-12-23):** nothing to do. After the restart each survey's tab under Admin → Data has **Files and imports** and **Rules** (section 18).
11. **Phase 3 (2026-12-23):** nothing to do; start the app with `python run.py` as before. After the restart a `logs` folder appears in the app folder, holding `asas.log`, the server's own messages (section 15; not in git).

## QES database import paused (from 2026-10-28)

Until the QES database comes back, QES is updated by Excel upload only. The file holds all four quarters, Q3 2026 included, in the 27-10 layout plus a Q3 2026 block: Q1 2026, Q4 2025, Q3 2026 and Q2 2026 blocks. FDI keeps its database import.

1. **Restart the app**, so that clearing the query also removes the database records.
2. **Admin → Database connection → QES query:** clear the box and **Save**. The message ends "Its 630 database records were removed." Auto-refresh then skips QES.
3. **Upload the four-quarter QES file.** It replaces all QES records. The upload message lists how its columns were placed.
4. **Upload the QES Frame ID map** (old → new, Admin → Frame ID map) so the file's old Frame IDs show as the new ones. Then upload the **QES auditor list** (Admin → Auditor assignments; `Concat_Frame ID`, `Concat_Establishment Name`, `Auditor Name`, `Auditor_User_Name`, by new Frame ID). Home lists the new Frame IDs, and each auditor opens the ones listed for them.

**To bring the database back:** paste the query below into the QES box, check that "Quarter of the query columns" names the quarter the view holds, and choose **Import now**. From then on, the next QES file needs only the earlier quarters, as before.

```sql
SELECT FRAME_ID, ESTABLISHMENT_NAME, YEAR, QUARTER, STRATUM, REGION_ID, ADDRESS,
       ACTIVITY_TYPE, ACTIVITY_TYPE_EN, ACTIVITY_TYPE_AR, ISIC4, ISIC4_DESC_EN, ISIC4_DESC_AR,
       ENUMERATOR_NAME_AR, ENUMERATOR_NAME_EN, AUDITOR_NAME_AR, AUDITOR_NAME_EN, LIC_NO,
       MAIN_REVENUE, TOTAL_PRODUCTION, TOTAL_EMPLOYEES, INTERMEDIATE_CONSUMPTION, VALUE_ADDED,
       EMPLYEE_COMPENSATION, STATUS_COMMENTS, STATUS_DESC_EN, TRADE_MARGIN,
       T_4_TOTA, T_4_COST_OF_OPERATIONAL, T_4_COST_OF_CONTRACT, T_4_RAW_MATERIAL, T_4_OTHERS,
       T_4_DEPRECIATION, T_4_BANKING_CHARGES, T_4_WAGES_SALARIES,
       T_3_TOTAL, T_4_COST_OF_SALES, T_5_TOTAL_BEGINNING, T_5_TOTAL_END,
       COMMENT_T_3, COMMENT_T_4, COMMENT_T_5
  FROM AES17.VW_QESIB_Q1_DATA_26
```

## Open data issues (as of 2026-10-23)

These come from the source files, not the app:

- **One auditor account** is not in the Q3 2026 QES or FDI data at all, so it has no Q3 Frame IDs.
- **30 QES Q3 2026 rows** have an auditor name but no auditor username, and those names never appear with a username in any quarter. Only admins see them until `Auditor_User_Name` is filled in.
- **FDI Q2 2026:** in 147 rows the auditor name does not match the auditor username.
- **FDI quarters:** resolved. FDI's oldest quarter is correctly **Q3 2025**, since FDI has no Q4 (Q1, Q2 and Q3 only).
- **15 current QES and 10 current FDI Frame IDs have no match in the database view** (as of 2026-10-27): no view row shares a licence number with them or, for a row without one, their exact name, so they show no Q3 2026 figures. Some are in the view under a branch or a different licence, and one licence number has a doubled prefix (`cncn-…`). The Frame IDs are not listed here, to keep record data out of git.
- **9 accounts assigned in Q3 2026 are suspended** (see Admin → Users). They cannot sign in until reactivated.
