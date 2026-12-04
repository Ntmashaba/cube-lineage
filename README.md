# Cube Lineage – proof of concept

Shows, for every source (an Analysis Services cube, a SQL Server database, or any other
**Source Type** in your data):

- what it **reads from** (upstream), directly and through other sources
- what **reads from it** (downstream), directly and indirectly
- which **reports** use it, and which reports would be affected if it changed

…and for every report, which sources it depends on, including everything upstream.
Every view can be filtered by Source Type.

There are two ways to view it, and both start from the same Excel layout:

| | **HTML explorer** | **SQL Server + Power BI** |
|---|---|---|
| Setup | None. Open the file and pick the workbook | Run 5 SQL scripts, load, build the report |
| Interactive graph (click a cube, see both sides) | ✅ Built for this | ⚠️ Tables and cards; network visuals are weak |
| Sharing & security | Send the file + workbook | ✅ Workspace permissions, row-level security |
| Scheduled refresh / single source of truth | ❌ Manual (re-open the workbook) | ✅ |
| Combine with other data (usage logs, owners…) | ❌ | ✅ |

**Recommendation:** keep SQL as the source of truth and use Power BI for the governed
numbers (counts, unused cubes, impact lists). Use the HTML explorer for the
"click around and see the picture" experience. The explorer accepts any workbook
with the same columns, so an export of the SQL views works too.

---

## Repo layout

```
cube-lineage-poc/
├── data/
│   ├── cube_lineage_sample.xlsx    dummy data covering every link scenario (see README sheet)
│   └── csv/                        same rows as CSV (for SSMS "Import Flat File")
├── html-explorer/
│   ├── lineage-explorer.html       ← the standalone app (works offline, no server)
│   ├── src/explorer.html           source (libraries are inlined at build time)
│   └── package.json                pinned library versions for rebuilding
├── sql/
│   ├── 00_create_database.sql      optional: creates database CubeLineage
│   ├── 01_schema.sql               schema, staging + core tables, cleaning function
│   ├── 02_load_procedure.sql       lineage.usp_LoadFromStaging (clean, dedupe, full refresh)
│   ├── 03_views.sql                lineage views (recursive walk, cycles, summary)
│   ├── 04_seed_sample_data.sql     loads the dummy data without Python
│   └── 05_verify_sample.sql        checks SQL's answers – every row should say PASS
├── loader/
│   ├── load_excel_to_sql.py        Excel → staging → load procedure, in one transaction
│   ├── loader_config.json          which sheet/column holds what
│   └── requirements.txt
├── powerbi/
│   ├── POWERBI_GUIDE.md            step-by-step report build
│   ├── measures.dax
│   └── power_query.m
├── tools/                          sample data, reference logic, generators, HTML build
└── tests/                          automated tests (see "What has been tested")
```

## Versions

| Component | Use | Notes |
|---|---|---|
| SQL Server | **2022 or 2025** (Developer edition is free for dev/test) | Minimum **2017**: the scripts use `STRING_AGG … WITHIN GROUP` and `CREATE OR ALTER`. Azure SQL Database also works (skip `00_create_database.sql`). |
| SSMS | 21 or 22 | Any recent version runs the scripts. |
| ODBC driver (for the loader) | **ODBC Driver 18 for SQL Server** | 17 works too: `--driver "ODBC Driver 17 for SQL Server"` |
| Python (for the loader) | 3.9+ | Tested on 3.13 |
| Power BI Desktop | Current Microsoft Store release | Use the *Report Server* build instead if you publish to Power BI Report Server |
| Browser (HTML explorer) | Current Edge or Chrome | Tested in Chrome. Firefox should work but wasn't tested |
| Node.js | 18+ | Only to rebuild the HTML after editing it |

---

## Quick start A: HTML explorer (1 minute)

1. Put `lineage-explorer.html` and your workbook in the same folder (or anywhere).
2. Double-click `lineage-explorer.html`. It opens in your browser.
3. Click **Choose Excel file** (or drag the workbook onto the page) → pick
   `data/cube_lineage_sample.xlsx`. You can also click **Try the sample data**.
4. Check the column mapping (it guesses from the headers). Under each card it shows
   **rows read · usable · distinct links · distinct sources**. Check that "rows read"
   matches your sheet before you build. Then click **Build lineage**.

**Real-world exports are handled:**

- **Repeated rows:** every distinct link is counted once, whichever columns repeat.
- **A wrong "used range" stored in the file:** some tools write e.g. `A1:E2` into an
  export with 500 rows. Earlier versions trusted it and read only the first data row.
  The range is now measured from the cells actually there.
- **Title rows above the header:** the header row is detected and can be changed.
- **Merged cells:** the value is copied into every cell of the merge.
- **Report name only on the first row of each group:** tick *Fill empty cells from the
  row above*. The row stats warn you when rows have no report.
- **Sources that aren't cubes** (SQL Server databases…): map the **Source Type**
  column and leave Cube blank on those rows; the database becomes the source.
  A blank type is filled in from other rows naming the same source, when there's only one candidate.

A browser won't let a page read files from disk by itself, so you always pick the
file once. The column choices are remembered for that workbook layout, so next time
it's pick file → Build. Everything runs in the browser; nothing is uploaded.

**Using it**

- **Whole map** shows everything (the starting view for up to 150 sources + reports).
- The type checkboxes on the left (e.g. *Analysis Services*, *SQL Server database*)
  show or hide each Source Type everywhere: list, graph and overview. Each type gets its own colour.
- Pick a source or report on the left (search covers name, type, server and database).
- Toolbar: **Reads from** / **Read by** show each side; **Reports** chooses which
  reports appear; **Levels** limits how far it walks (1 = direct only).
- Click a box: details on the right (direct/total counts and lists).
  **Double-click** a box, or click a name in the details list, to centre on it.
- **Expand on canvas** adds the selected item's direct neighbours without
  re-centring, so you can build up a picture step by step.
- Orange = circular reference; dashed border = unused (no reports, nothing reads it).
- **Overview**: every cube with all counts, sortable, filterable, **Export CSV**,
  plus data notes (duplicates removed, cycles, same cube name on several servers).
- **PNG** downloads the current picture.

## Quick start B: SQL Server

In SSMS, run the scripts in order (each is safe to re-run):

```
00_create_database.sql      (optional)
01_schema.sql               ┐
02_load_procedure.sql       ├ run these inside the CubeLineage database
03_views.sql                ┘
04_seed_sample_data.sql     loads the dummy data
05_verify_sample.sql        every row must say PASS
```

Or from a command prompt (Windows authentication):

```bat
sqlcmd -S localhost -E -b -i sql\00_create_database.sql
for %f in (sql\01_schema.sql sql\02_load_procedure.sql sql\03_views.sql sql\04_seed_sample_data.sql sql\05_verify_sample.sql) do sqlcmd -S localhost -d CubeLineage -E -b -i %f
```

Already ran the first version? Just run 01–05 again. `01_schema.sql` spots the old tables
(no Source Type) and recreates them, so reload your data afterwards.

Then try:

```sql
SELECT * FROM lineage.vCubeSummary ORDER BY ImpactedReports DESC;
SELECT * FROM lineage.vCubeLineage WHERE CubeID = 1 ORDER BY Direction, Depth;
SELECT * FROM lineage.vCubeCycle;
```

### Loading a real workbook

```bash
pip install -r loader/requirements.txt
python loader/load_excel_to_sql.py --excel path/to/yours.xlsx --dry-run          # check only
python loader/load_excel_to_sql.py --excel path/to/yours.xlsx --server localhost --database CubeLineage
#   add --trust-server-certificate for a local/dev server with a self-signed certificate
#   add --user etl_user for SQL authentication (password from SQL_PASSWORD or a prompt)
```

Point `loader/loader_config.json` at your sheet and column names. It supports:

- **two-sheet**: one sheet of report→source rows (Report, Source Type, Server, Database, Cube),
  one of cube→source rows (Type, Server, Database, Cube, Source Type, Source Server,
  Source Database, Source Cube). This is the sample layout.
- **flat**: one sheet with all of those columns. A row with a Report is a report link;
  a row with a Source Database/Cube is a cube link; a row can be both.

The loader uses the same rules as the HTML: it finds the header row itself, ignores a wrong
stored used range, un-merges merged cells, and has `*_fill_down` options for grouped exports.
Any column you don't have can be `""` in the config.

No Python? Save the two sheets as CSV, then use SSMS **Import Flat File** into
`lineage.stg_ReportCube` / `lineage.stg_CubeDependency` and run
`EXEC lineage.usp_LoadFromStaging;`.

## Quick start C: Power BI

Follow [`powerbi/POWERBI_GUIDE.md`](powerbi/POWERBI_GUIDE.md).

---

## Data model and rules

```
Report 1──* ReportCube *──1 Cube 1──* CubeDependency *──1 Cube
                                     (CubeID reads from SourceCubeID)
```

"Cube" in the table names means any source.

- **A source is Type + Server + Database + Cube.** Names alone aren't unique (the sample
  has `Sales` on two servers), and a database can share its cube's name. Cube is
  blank for whole-database sources such as SQL Server databases (`lineage.Cube.CubeName = ''`,
  `ObjectName` in the views falls back to the database name).
- **Blank Source Type:** filled in when every other mention of the same server/database/cube
  uses one type; otherwise kept blank and shown as *(no type)*.
- **Matching ignores case and surrounding spaces** (tabs, line breaks and
  non-breaking spaces count as spaces). SSAS names are case-insensitive, and the
  same rule is used in SQL (`lineage.fn_Clean`), the loader and the HTML.
- **Duplicates are removed**, a cube "reading from itself" is ignored, and blank
  rows are skipped.
- **Circular references are detected, not fatal.** The walk never visits a cube
  twice on one path, and cubes on a loop are flagged (`InCycle`, `vCubeCycle`).
- **Depth:** 1 = direct link, 2 = through one other cube, and so on. For reports,
  0 = used directly.
- **Counts per cube** (`vCubeSummary`, the HTML and Power BI all agree):

| Column | Meaning |
|---|---|
| DirectUpstream / TotalUpstream | cubes it reads from: direct / all levels |
| DirectDownstream / TotalDownstream | cubes that read from it: direct / all levels |
| DirectReports | reports that use this cube |
| ImpactedReports | reports that use it **or any cube downstream of it** |
| Status | *Used by reports*, *Feeds other cubes only*, or *Unused* |

- **Load = full refresh.** Each load replaces all links in one transaction; cube
  and report IDs stay stable for names that still exist, and names that disappear
  are removed. `lineage.LoadLog` keeps one row per load.

### Sample data scenarios

Multiple sources per report · sources shared by reports · database name = cube name ·
same cube name on two servers · SQL Server databases as sources (Cube blank) · a report
reading a SQL database directly · a 5-level chain · a diamond (shared source) ·
cross-server links · a circular reference · an unused cube · a cube used only by
other cubes · blank types filled from other rows · dirty rows (repeats, case-only
duplicate, stray spaces). Details are in the workbook's README sheet and `tools/sample_data.py`.
`tests/messy_fixtures.py` also builds two export-style workbooks (690 rows, wrong used
range, title rows, merged cells, grouped rows).

---

## What has been tested

| Part | How | Result |
|---|---|---|
| HTML explorer | `tests/test_explorer_browser.py`: real Chrome, opened from `file://`, loads the sample workbook through the file picker, checks column auto-detection, every source's numbers against the reference, both layouts, the messy and grouped exports, type filter, built-in sample, clicking/double-clicking, report focus, cycles, overview sorting, phone width, no console errors | Pass |
| SQL lineage logic | `tests/test_sql_views_duckdb.py`: the actual view text from `03_views.sql`, auto-translated to DuckDB and run against the sample model; every count, depth, report dependency and cycle compared with the reference | Pass |
| Loader | `tests/test_loader.py`: both layouts and both messy exports read correctly, clear error for a wrong column, SQL calls in one transaction (database replaced by a fake) | Pass |
| T-SQL on a real SQL Server | **Not run.** No SQL Server was available where this was built, so the load procedure (including blank-type filling) hasn't been run anywhere | **Run 04 + 05 first; 05 tells you if anything differs** |
| Power BI | Guide only (see why in the guide) | Follow the guide; section 7 lists numbers to check |

Run the automated tests:

```bash
pip install openpyxl duckdb sqlglot playwright && python -m playwright install chromium
python tests/test_sql_views_duckdb.py
python tests/test_loader.py
python tests/test_explorer_browser.py          # add --shots out/ to save screenshots
```

## Changing things

- **Sample data:** edit `tools/sample_data.py`, then `python tools/generate_sample.py`.
  This regenerates the workbook, CSVs, seed script and the expected numbers in `05_verify_sample.sql`.
- **HTML explorer:** edit `html-explorer/src/explorer.html`, then
  `cd html-explorer && npm install && cd .. && python tools/build_explorer.py`.

## Known limits

- The recursive view walks every path. That's fine for hundreds of cubes with
  realistic depth. If you ever have thousands of densely linked cubes, have the load
  procedure write `vCubeLineage` into a table instead of computing it on each read.
- The HTML explorer bundles SheetJS 0.18.5, the last version on npm. It has
  published advisories about reading crafted malicious files. That's fine for your
  own workbooks; to update it, download 0.20.x from cdn.sheetjs.com and swap the
  path in `tools/build_explorer.py`.
- If a cell holds several sources (e.g. "A; B"), split it into one row per link
  first. Both the loader and the explorer expect one link per row.
