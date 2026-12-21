# Connecting the tool to a database

The tool can load QES, FDI, AES and FIS straight from your database instead of an Excel upload. An admin sets this up on the **Admin** page, in the **Database connection (JDBC)** card (الاتصال بقاعدة البيانات). Only admins can see or change it.

The values in this guide (`db-host`, `SERVICE`, `QES_VIEW` …) are examples. Use the ones your database team gives you.

## What you need first

- **A JDBC URL** from your database team, for Oracle or SQL Server (see below).
- **A read-only database account**: a username and password that can only read the survey views. The tool never writes to the database, but a read-only account keeps it that way.
- **A view or table per dataset** (QES, FDI, AES or FIS) with a Frame ID column.
- **Network access** from the server that runs the tool to the database's host and port (for example `db-host:1521`).
- **The driver** on that server, in the tool's Python environment. Both are listed in `requirements.txt` and installed with `.venv\Scripts\pip install -r requirements.txt`:
  - Oracle: `oracledb`. It works without an Oracle Client. Some older servers need the Oracle Instant Client installed too (see Troubleshooting).
  - SQL Server: `pyodbc`, plus Microsoft's **ODBC Driver 18 (or 17) for SQL Server** on the server.

No Java runtime or driver `.jar` is needed. The tool reads the JDBC URL and opens it with the Python driver.

## 1. Enter the connection

In **Admin → Data → Database connection**, fill in the form:

| Field | What to enter |
|---|---|
| **JDBC URL** | The address of the database. See the formats below. |
| **Database username** | The read-only account. |
| **Database password** | Its password. After you save, the box shows "Saved — leave blank to keep it"; leave it empty to keep the saved one, or type a new one to change it. |
| **Quarter of the query columns** | The quarter the database holds, usually the current one, e.g. `Q3_2026_`. See step 3. |
| **Refresh automatically every (minutes)** | `0` = off: data changes only when you press **Import now**. Any other number re-imports every dataset that has a query on that schedule. See step 4. |

JDBC URL formats the tool accepts:

| Database | Format | Example |
|---|---|---|
| Oracle, service name | `jdbc:oracle:thin:@//host:port/SERVICE` | `jdbc:oracle:thin:@//db-host:1521/SERVICE` |
| Oracle, SID | `jdbc:oracle:thin:@host:port:SID` | `jdbc:oracle:thin:@db-host:1521:ORCL` |
| Oracle, full descriptor | `jdbc:oracle:thin:@(DESCRIPTION=…)` | as your DBA gives it |
| SQL Server | `jdbc:sqlserver://host:port;databaseName=DB` | `jdbc:sqlserver://db-host:1433;databaseName=SURVEYS` |

Notes:

- **Default port:** if you leave out the Oracle port, the tool uses 1521.
- **SQL Server options:** these may follow the address: `integratedSecurity=true` signs in as the server's Windows account, with no username or password, and `encrypt=true` / `trustServerCertificate=true` are passed on to the driver.
- **LDAP:** Oracle LDAP URLs are not supported.

Press **Save & test connection**. The tool saves the form, connects and runs a trivial query (`SELECT 1 FROM DUAL` on Oracle). It then shows either **"Connected to Oracle db-host:1521/SERVICE."** or **"Connection failed: …"** with the database's own error message. **Save connection** saves without testing.

## 2. Write a query for each dataset

Each dataset (QES, FDI, AES, FIS) has its own query box, on its own tab: **Admin → Data → Economic Surveys → QES**, and so on. Enter one **SELECT** query, for example:

```sql
SELECT * FROM QES_VIEW
```

Rules:

- **Read-only:** only `SELECT` (or `WITH … SELECT`) runs, as a single statement with no `;`. Anything else is refused: "Only SELECT queries can run here — the tool never changes your database".
- **Frame ID:** the result needs a Frame ID column. If yours has another name, alias it: `SELECT ESTABLISHMENT_ID AS FRAME_ID, …`.
- **Column names:** the tool reads the same column names as the Excel files (`Total_Revenue`, `LICENSE_NUMBER`, `Auditor_User_Name` …). It also understands the database view's own codes, for example `T_3_TOTAL` as Total revenue and `CURR_AS_Q3_TOTAL` as Current assets. For any other name, alias it to the Excel name: `… COMMENT_T_3 AS Comment_Revenue`.
- **Turning it off:** leave a box empty to keep that dataset on Excel uploads only.

Each box has three buttons:

| Button | What it does |
|---|---|
| **Save** | Saves the query. |
| **Test query** | Runs the query and says what an import *would* load, without loading anything: rows and columns, records and Frame IDs, the quarters found. It also lists the columns read from the database's own names, and the columns the pages need that the query does not return. Add the missing ones to the query. |
| **Import now** | Runs the query and loads its rows, after you confirm, in place of that dataset's previous database records. The Excel upload's records are kept. |

Under each box, **Loaded now** shows where the dataset's records come from now. **Last database import** shows the time and result of the last import: green when it worked, red when it failed.

## 3. Which quarter the data goes to

- **Columns without a prefix:** a QES or FDI view usually returns plain column names (`LIC_NO`, `MAIN_REVENUE` …). The tool files them under the quarter picked in **Quarter of the query columns**, whatever YEAR / QUARTER the rows carry: `LIC_NO` becomes `Q3_2026_LIC_NO`.
- **Columns with a prefix:** a query whose columns already carry one (`Q2_2026_Total_Revenue` …) is read the way an Excel file is.
- **Each row's own YEAR / QUARTER:** pick this in the list to file every row by its own YEAR and QUARTER columns instead.
- **FDI quarters:** FDI is collected in Q1, Q2 and Q3 only. A Q4 setting is read as Q3 of that year for FDI.
- **AES and FIS** are annual and keep their columns as they are.

**How the database and Excel work together:** the database supplies only the current quarter; the earlier quarters always come from the Excel upload. For a quarter both hold, the database's figures count. The Excel file still fills in what the query does not return, such as the usernames that decide who can open a Frame ID. An import replaces only the previous import's records. While a dataset has a query, an Excel upload replaces only the Excel records.

## 4. Automatic refresh

With **Refresh automatically every (minutes)** above 0, every dataset that has a query is re-imported on that schedule. The setting takes effect within 30 seconds, with no restart.

- **Unchanged data:** an import that finds the same data rewrites nothing. It appears in the log as one "No changes" line per run of such imports ("checked 12 times since …").
- **Failures:** a failed automatic import is logged when its error first appears, not again every time it repeats.

## 5. Check that it works

- **Admin → Data → the survey's tab:** the **Last database import** line under its query, e.g. "QES: 630 records imported (12 updated, 0 new, 0 removed) from Oracle db-host:1521/SERVICE".
- **Import history** (the button at the top of the card): every Frame ID each import brought in new, changed or no longer returned, with old → new values and the time in UAE time.
- **Admin → Logs → System logs:** every import, filtered by survey and by result: Data came in, No changes or Failed.
- **The survey pages:** search a Frame ID and look at the current quarter.

## 6. Stopping imports for a while

To pause importing a dataset, press **Stop importing** under its query. **Stop all imports** at the top of the queries pauses every dataset. While a dataset is stopped:
- **Nothing new comes in:** neither **Import now** nor the automatic refresh imports it. Import now is greyed out and is refused if sent.
- **Its query and the data it imported last stay.** The pages keep showing that data.
- **Test query still works.** It reads the query without importing anything.
- **Its pill reads "Stopped"** instead of "Importing".

**Resume importing** (or **Resume all imports**) turns importing back on, and the next import or automatic refresh brings the latest data. Each stop and resume is in the activity log, as `QES_DB_IMPORT_STOPPED` and `QES_DB_IMPORT_RESUMED`.

## 7. Turning a dataset back to Excel only

To remove the database records as well, rather than pause the import, clear that dataset's query and press **Save**. The tool stops importing it and removes its database records ("query cleared — this dataset is updated by Excel upload only. Its 630 database records were removed."). The Excel upload then holds every quarter. Pasting the query back and pressing **Import now** brings the database records back.

Before you clear a query, keep a copy of it somewhere safe, so you can paste it back later.

## Troubleshooting

| Message | What to do |
|---|---|
| "Supported JDBC URLs: jdbc:oracle:thin:@//host:1521/SERVICE and jdbc:sqlserver://…" | The URL is in another format. Use one of the formats in step 1. |
| "Add the service name (…:1521/SERVICE) or SID (…:1521:SID) to the URL." | The Oracle URL has no service name or SID. |
| "The Oracle driver is not installed: run .venv\Scripts\pip install oracledb" (or the same for `pyodbc`) | Install the driver on the server, then restart the tool. |
| "No SQL Server ODBC driver is installed on this machine." | Install Microsoft's ODBC Driver 18 for SQL Server on the server. |
| "Connection failed: DPY-6005: cannot connect…", or a timeout after about 15 seconds | The server cannot reach the database. Check the host and port, and ask IT whether the network or firewall allows the connection. |
| "Connection failed: ORA-01017: invalid username/password" | Check the username and password. Retype the password, since a blank box keeps the old one. |
| An error with DPY-3010, DPY-3015 or DPY-4011 | The tool already retries with the installed Oracle Client. If it still fails, install the Oracle Instant Client on the server. |
| "Only SELECT queries can run here…" / "Enter a single SELECT statement (no ';')" | Remove anything that is not a single SELECT, and the trailing `;`. |
| "The query returned N rows, but none has a Frame ID" | Add or alias a Frame ID column: `… AS FRAME_ID`. |
| Test query says "not in the query, so empty on the pages: …" | Add those columns to the query, aliased to the Excel name if needed. |

## Security

- **Saved only on the server:** the connection details (URL, username, password) and the queries are saved in the tool's own settings, `data/main.db`. That folder is not in git, and AI tools are blocked from reading it.
- **The password stays hidden:** pages and logs never show it. The connection is described only by its host and service, e.g. "Oracle db-host:1521/SERVICE".
- **The database is never changed:** only SELECT queries run, nothing is committed, and every connection is rolled back before it closes. Use a read-only account all the same.
- **Every step is logged** in Admin → Logs:

  | Step | Logged as |
  |---|---|
  | Saving the connection | `DB_CONNECTION_SAVED` |
  | Testing it | `DB_CONNECTION_TESTED` / `DB_CONNECTION_TEST_FAILED` |
  | Saving a query | `QES_DB_QUERY_SAVED`, and the same for the other datasets |
  | An import | `…_DB_IMPORTED` / `…_DB_IMPORT_FAILED`, under System logs |
  | Clearing a query, which removes its records | `…_DB_RECORDS_REMOVED` |
