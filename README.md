# Cube Lineage

Takes the lineage tracker (rows of **Report · Cube · Source Type · Server · Database**)
and shows, for every cube and every other source (SQL Server databases, …):

- what it **reads from** (upstream), directly and through other cubes
- what **reads from it** (downstream), directly and indirectly
- which **reports** use it, and which reports would be affected if it changed

…and for every report, everything it depends on. Any of this can be narrowed to
particular **Source Types**: for example, only the SQL Server databases each report
ultimately reads, even when it reaches them through two or three cubes.

There are two ways to view it, and both start from the same Excel rows:

| | **HTML explorer** | **SQL Server + Power BI** |
|---|---|---|
| Setup | None. Open the file and pick the workbook | Run 5 SQL scripts, load, build the report |
| Interactive graph (click a cube, see both sides) | ✅ Built for this | ⚠️ Tables and cards; network visuals are weak |
| Sharing & security | Send the file + workbook | ✅ Workspace permissions, row-level security |
| Scheduled refresh / single source of truth | ❌ Manual (re-open the workbook) | ✅ |
| Combine with other data (usage logs, owners…) | ❌ | ✅ |

**Recommendation:** keep SQL as the source of truth and use Power BI for the governed
numbers. Use the HTML explorer for the "click around and see the picture" experience.

---

## How rows are read

```
Report       | Cube        | Source Type         | Server   | Database
-------------+-------------+---------------------+----------+-----------
Board Pack   | ExecSummary | Analysis Services   | SSAS-01  | Finance       Board Pack uses ExecSummary; ExecSummary reads the cube Finance
             | Finance     | SQL Server database | SQL-01   | FinanceDW     Finance reads the SQL database FinanceDW
             | Finance     | Analysis Services   | SSAS-01  | Sales         Finance reads the cube Sales
Ops Extract  |             | SQL Server database | SQL-01   | SalesDW       a report with no cube reads the database directly
Budget       | Budget      | Analysis Services   | SSAS-01  |               cube type, no database: just "Budget uses the cube Budget"
Finance Pack |             | File                | FS-01    |               no database: Finance Pack reads the grouped source "File"
```

- **Cube + Database:** the cube reads from that database. **Report + Cube:** the report uses the cube.
- **Rows with and without a report work together.** Technical rows (no report) and report rows can
  sit on separate sheets or the same sheet; they're combined.
- **A Source Type that is a cube** (Analysis Services, SSAS, Tabular, OLAP, *cube*): the Database
  value is the **name of a cube**, and it's matched to that cube **by name**. A row doesn't say which
  server the cube itself is on. The explorer lets you change which types count as cubes;
  in SQL it's the table `lineage.CubeTypePattern`.
- **A blank Source Type** whose Database matches a cube name is treated as that cube.
- **Every other source** is identified by Source Type + Server + Database, so a SQL database called
  *Inventory* is never confused with the cube *Inventory*.
- **No Database on the row:** the source is the **Source Type itself**, grouped. Every *File* row
  with no database points at one *File* source, every *SharePoint list* row at one *SharePoint list*
  source, and so on, with the servers listed as details. So a report that reads a file is never lost.
  The one exception: a row with a Cube whose Source Type is a cube type and no Database just says the
  report uses that cube.
- **Only rows with nothing to link are skipped:** no Cube, and no Report with a Source Type or
  Database. The Overview's data notes list them by sheet and row number.
- **Reports and cubes are separate:** a report called *Sales* is not the cube *Sales*.
- **Names are compared ignoring case and surrounding spaces.** Repeated rows count once.

## Repo layout

```
├── data/
│   ├── cube_lineage_sample.xlsx    dummy data: "Reports" and "Cubes" sheets (see its README sheet)
│   └── csv/                        same rows as CSV
├── html-explorer/
│   ├── lineage-explorer.html       ← the standalone app (works offline, no server)
│   ├── src/explorer.html           source (libraries are inlined at build time)
│   └── package.json                pinned library versions for rebuilding
├── sql/
│   ├── 00_create_database.sql      optional: creates database CubeLineage
│   ├── 01_schema.sql               schema, staging + model tables, cube-type patterns
│   ├── 02_load_procedure.sql       lineage.usp_LoadFromStaging (clean, dedupe, resolve, full refresh)
│   ├── 03_views.sql                lineage views (recursive walk, cycles, report sources, summary)
│   ├── 04_seed_sample_data.sql     loads the dummy data without Python
│   └── 05_verify_sample.sql        checks SQL's answers – every row should say PASS
├── loader/                         Excel → SQL loader (Python) and its config
├── powerbi/                        step-by-step report guide, DAX measures, Power Query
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

## Quick start A: HTML explorer

1. Double-click `html-explorer/lineage-explorer.html`. It opens in your browser.
2. Click **Choose Excel file** (or drag the workbook onto the page). **Try the sample data** loads the built-in example.
3. You get one card per sheet. Tick the sheets that hold lineage rows and check the
   columns it guessed. Each card shows **rows read · usable · distinct**, and how many rows have
   a report vs. are technical rows. Check that "rows read" matches your sheet.
4. Under **Which Source Types are cubes?**, check the ticks (it pre-ticks anything like
   *Analysis Services*). Then click **Build lineage**.

The column choices are remembered for that workbook layout. Everything runs in the browser;
nothing is uploaded. A browser won't open a file by itself, so you pick it each time.

**Narrowing by Source Type.** The *Show source types* boxes (on the left, and on the Overview)
limit the whole analysis to those types: list, counts, graph and tables. The lineage is still
followed **through** the hidden types:

- Only *SQL Server database* → each report shows the databases it ultimately reads. In the graph
  the cubes in between are hidden and the links become dashed ("through hidden types").
- Only *Analysis Services* → the cube-to-cube picture, without the databases.
- **Overview → Report → sources** lists every report with every source it depends on, the depth
  and the path (e.g. *Profitability › SalesPerformance › Sales*). Export it with **Export CSV**.

**Two layouts** (the *Layout* box in the toolbar):

- **Flow (left → right):** data flows from the databases on the left, through the cubes, to the reports on the right.
- **Levels (top → down):** reports on the top row. Every other box sits one level below the highest
  thing that reads from it: *Level 1* is read only by reports (or by nothing, e.g. an unused cube),
  *Level 2* is read by something on level 1, and so on, so the sources everything is built on end up
  at the bottom. Every arrow points **up**, and each level depends only on the levels below it.
  Cubes that read from each other share a level inside a dashed **Circular reference** box.
  Long levels wrap onto extra lines.

**See the impact of a change:** click a box. Everything that would be affected if it changed
(what reads from it, all the way up to the reports) turns **red**; what it's built on turns
**blue**; the rest fades. The details panel says it in words: *"If Sales changes, it affects
7 cubes/sources that read from it and 9 reports."*

**Read an arrow:** click any arrow and the panel explains it in plain words, e.g. *"Sales reads
from SalesDW. Data is read from SalesDW into Sales, in the direction of the arrow. If SalesDW
changes, Sales is affected, and through it 7 more cubes/sources and 9 reports."* It also shows the
path when the arrow passes through hidden types, and **which workbook rows** created the link
(e.g. *"Cubes" row 2; "Reports" rows 2, 4, 5*), so you can check it at the source.

**Other controls:** **Whole map** shows everything (the starting view for up to 150 items).
**Double-click** a box (or click a name in the details) to centre on it. **Reads from / Read by /
Reports / Levels** control what's drawn around the selected item. **Expand on canvas** adds a box's
neighbours without re-centring. Orange marks a circular reference, a dashed border an unused cube.
**PNG** saves the picture.

**Save and share a snapshot.** **Save snapshot** downloads one HTML file containing the explorer
*and* the data, with a name, notes and the date. Open it in any browser and it shows that data
straight away, as it was on that date, with the same layout and type filter, and no Excel file is
needed. Send it to someone, or keep a dated copy per review. A snapshot can be saved again
(e.g. with a different filter). To see newer data, open the workbook again.

**Reopen the last workbook.** The explorer also keeps the last workbook you loaded in this browser
(as long as it fits in browser storage), and offers **Reopen …** on the start screen. That copy is
only in your browser; use a snapshot to share.

**Messy exports are handled:** repeated rows; a wrong "used range" stored in the file (some
tools record e.g. `A1:E2` for 500 rows, which made the first version read one row); title rows
above the header (the header row is detected, and you can change it); merged cells; and a report
or cube name shown only on the first row of each group (tick *Fill an empty Report / Cube from
the row above*, only on sheets where every row belongs to a report).

## Quick start B: SQL Server

Run the scripts in order in SSMS (each is safe to re-run), inside the `CubeLineage` database:

```
00_create_database.sql      (optional)
01_schema.sql
02_load_procedure.sql
03_views.sql
04_seed_sample_data.sql     loads the dummy data
05_verify_sample.sql        every row must say PASS
```

Or from a command prompt (Windows authentication):

```bat
sqlcmd -S localhost -E -b -i sql\00_create_database.sql
for %f in (sql\01_schema.sql sql\02_load_procedure.sql sql\03_views.sql sql\04_seed_sample_data.sql sql\05_verify_sample.sql) do sqlcmd -S localhost -d CubeLineage -E -b -i %f
```

If you ran an earlier version, run 01–05 again: `01_schema.sql` removes the old tables and views
and creates the new ones, so reload your data afterwards.

Then try:

```sql
SELECT * FROM lineage.vNodeSummary ORDER BY ImpactedReports DESC;          -- every cube / source with counts
SELECT ReportName, Name, ServerName, Depth                                  -- SQL databases each report depends on
FROM lineage.vReportSource WHERE ObjectType = N'SQL Server database' ORDER BY ReportName, Depth;
SELECT * FROM lineage.vNodeCycle;                                            -- circular references
```

### Loading a real workbook

```bash
pip install -r loader/requirements.txt
python loader/load_excel_to_sql.py --excel path/to/yours.xlsx --dry-run          # check only
python loader/load_excel_to_sql.py --excel path/to/yours.xlsx --server localhost --database CubeLineage
#   add --trust-server-certificate for a local/dev server with a self-signed certificate
#   add --user etl_user for SQL authentication (password from SQL_PASSWORD or a prompt)
```

`loader/loader_config.json` lists the sheets to load and their column names (`""` for a column a
sheet doesn't have). The loader uses the same rules as the HTML: it finds the header row itself,
ignores a wrong stored used range, un-merges merged cells, and has `fill_down_report` /
`fill_down_cube` for grouped exports.

No Python? Save the sheets as CSV, import them with SSMS **Import Flat File** into
`lineage.stg_Lineage` (columns SheetName, ReportName, CubeName, SourceType, ServerName,
DatabaseName), then run `EXEC lineage.usp_LoadFromStaging;`.

## Quick start C: Power BI

Follow [`powerbi/POWERBI_GUIDE.md`](powerbi/POWERBI_GUIDE.md).

---

## Data model

```
Report 1──* ReportNode *──1 Node 1──* NodeDependency *──1 Node
                                    (NodeID reads from SourceNodeID)
```

A **Node** is a cube (`NodeKind = 'Cube'`, identified by name), another source
(`NodeKind = 'Source'`, identified by ObjectType + ServerName + Name), or a grouped source type for
rows with no Database (`NodeKind = 'Group'`, Name = ObjectType = the Source Type). `ObjectType` is the Source
Type; cubes carry the cube label used in your data (e.g. *Analysis Services*).

| View | What it gives |
|---|---|
| `vNodeSummary` | one row per node with all the counts below, plus status and lists |
| `vNodeLineage` | node → related node, `Reads from` / `Read by`, with Depth (1 = direct) |
| `vReportSource` | report → every node it depends on (Depth 0 = direct), with the node's type |
| `vNodeCycle` | nodes on a circular reference |

| Count | Meaning |
|---|---|
| DirectUpstream / TotalUpstream | what it reads from: direct / all levels |
| DirectDownstream / TotalDownstream | what reads from it: direct / all levels |
| DirectReports | reports that use it directly |
| ImpactedReports | reports that use it **or anything downstream of it** |
| Status | *Used by reports*, *Feeds other cubes only*, or *Unused* |

Circular references are detected, not fatal: the walk never visits a node twice on one path.
Each load is a full refresh in one transaction; IDs stay stable for names that still exist, and
`lineage.LoadLog` keeps one row per load.

### Sample data scenarios

Report rows with a cube and its source, or with only a cube · a report reading a SQL database
directly · a report named like a cube · cubes used only by other cubes · a cube that only appears
as a source · a SQL database named like a cube · a blank Source Type pointing at a cube · a chain
of four cubes over a SQL database · a diamond (shared source) · a circular reference · an unused
cube · File and SharePoint sources with no database (grouped by Source Type) · a cube-type row with
no database · a row with nothing to link · repeated rows, a case-only duplicate and stray spaces. Details are in the workbook's README
sheet and `tools/sample_data.py`. `tests/messy_fixtures.py` also builds export-style workbooks
(1,440 rows on one sheet, wrong used range, title row, merged cells, grouped rows).

---

## What has been tested

| Part | How | Result |
|---|---|---|
| HTML explorer | `tests/test_explorer_browser.py`: real Chrome, opened from `file://`, loads the sample through the file picker; checks sheet/column/cube-type detection, every node's numbers and every report's dependencies against the reference, the Source Type filter (SQL only, cubes only), the messy and grouped exports, changing which types are cubes, the Levels layout (every arrow points up, unused cube on level 1, cycle boxed), impact highlighting, arrow details (wording, impact, workbook rows, hidden paths), saving a snapshot and opening it with no workbook (twice over), reopening the last workbook, cycles, phone width, no console errors | Pass |
| SQL views | `tests/test_sql_views_duckdb.py`: the actual view text from `03_views.sql`, auto-translated to DuckDB and run on the sample model; every count, report source and cycle compared with the reference | Pass |
| Load procedure logic | `tests/test_load_logic_duckdb.py`: the procedure's statements repeated one-for-one in DuckDB on the sample staging rows; nodes, report links and dependencies compared with the reference | Pass |
| Loader | `tests/test_loader.py`: both sample sheets and the messy exports read correctly, clear error for a wrong column, SQL calls in one transaction (database replaced by a fake) | Pass |
| T-SQL on a real SQL Server | **Not run.** No SQL Server was available where this was built | **Run 04 + 05 first; 05 tells you if anything differs** |
| Power BI | Guide only (see why in the guide) | Follow the guide; section 7 lists numbers to check |

```bash
pip install openpyxl duckdb sqlglot playwright && python -m playwright install chromium
python tests/test_sql_views_duckdb.py
python tests/test_load_logic_duckdb.py
python tests/test_loader.py
python tests/test_explorer_browser.py          # add --shots out/ to save screenshots
```

## Changing things

- **Sample data:** edit `tools/sample_data.py`, then `python tools/generate_sample.py`. This
  regenerates the workbook, CSVs, seed script and the expected numbers in `05_verify_sample.sql`.
- **HTML explorer:** edit `html-explorer/src/explorer.html`, then
  `cd html-explorer && npm install && cd .. && python tools/build_explorer.py`.
- **Which Source Types are cubes (SQL):** add LIKE patterns to `lineage.CubeTypePattern`.

## Known limits

- Cubes are matched **by name only**, because a row doesn't say which server a cube lives on.
  If two different cubes share a name on different servers, they become one; the explorer's data
  notes list cubes that are referenced on more than one server so you can spot this.
- The recursive view walks every path. That's fine for hundreds of cubes with realistic depth;
  with thousands of densely linked cubes, have the load procedure write `vNodeLineage` into a table.
- The HTML explorer bundles SheetJS 0.18.5, the last version on npm. It has published advisories
  about reading crafted malicious files. That's fine for your own workbooks; to update it, download
  0.20.x from cdn.sheetjs.com and swap the path in `tools/build_explorer.py`.
- One link per row: if a cell holds several databases (e.g. "A; B"), split it into rows first.
