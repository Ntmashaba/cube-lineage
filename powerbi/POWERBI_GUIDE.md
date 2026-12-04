# Building the Power BI report

About 30–45 minutes the first time. All the hard logic (recursion, cycles, counts)
already lives in the SQL views, so the Power BI side is plain modelling and visuals.

> **Why no .pbix in the repo?** A .pbix can only be created and checked in Power BI
> Desktop, which doesn't run where this project was built. Rather than ship a file
> nobody had opened, this guide gives exact steps, and `measures.dax` /
> `power_query.m` hold everything you'd otherwise type. After you build it once,
> **File > Save as > Power BI project (.pbip)** and commit that folder to the repo:
> it's text-based and diffs cleanly in git.

## Before you start

- SQL scripts 01–04 have run and `05_verify_sample.sql` shows all PASS.
- Power BI Desktop: the current release from the Microsoft Store (it updates itself).
  **Exception:** if you'll publish to **Power BI Report Server** (on-prem), install
  the *Power BI Desktop optimised for Report Server* build that matches your server's
  release, or the server won't open the file.
- Publishing to the Power BI service with scheduled refresh from an on-prem SQL Server
  needs an **on-premises data gateway**.

## 1. Get the data (Import mode)

**Home > Get data > SQL Server**, enter your server and database `CubeLineage`, then
choose **Import**. In the navigator, tick these views and click **Transform data**:

| View | Rename query to |
|---|---|
| `lineage.vCubeSummary` | **Cube** |
| `lineage.vCube` | **Related Cube** |
| `lineage.vCubeLineage` | **Cube Lineage** |
| `lineage.vReport` | **Report** |
| `lineage.vReportCube` | **Report Cube** |
| `lineage.vReportDependency` | **Report Dependency** |

In **Related Cube**, rename the columns so they can't be confused with the Cube table:
`CubeID → Related CubeID`, `ObjectType → Related Type`, `ServerName → Related Server`,
`DatabaseName → Related Database`, `CubeName → Related Cube`, `ObjectName → Related Name`,
`CubeLabel → Related Cube Label`.

"Cube" in the table names means any source: an Analysis Services cube, a SQL Server
database, and so on. `ObjectType` holds the Source Type, and `ObjectName` is the cube name,
or the database name for whole-database sources.

(Or paste the queries from `power_query.m`, which does the same with parameters.)

**Close & Apply.**

*Why two cube tables?* A link joins a cube to *another* cube. Power BI can't
filter one table through two active relationships, so the "other end" gets its own
copy. This is the standard role-playing-dimension pattern.

## 2. Relationships (Model view)

Delete anything Power BI auto-detected, then create these. All are
**one-to-many, single cross-filter direction**:

| From (one side) | To (many side) |
|---|---|
| Cube[CubeID] | Cube Lineage[CubeID] |
| Related Cube[Related CubeID] | Cube Lineage[RelatedCubeID] |
| Cube[CubeID] | Report Cube[CubeID] |
| Report[ReportID] | Report Cube[ReportID] |
| Report[ReportID] | Report Dependency[ReportID] |
| Related Cube[Related CubeID] | Report Dependency[CubeID] |

Hide the ID columns and the three link tables' columns from report view
(right-click > Hide in report view) so users only see names.

## 3. Measures

Create each measure from `measures.dax` on the **Cube** table
(**Modeling > New measure**, paste one line/block at a time).

## 4. Page 1: "Cube explorer"

1. **Slicers**: `Cube[ObjectType]` (tiles or a list, multi-select) to narrow by source type, then
   `Cube[CubeLabel]`. On the second slicer: Format > Slicer settings > *Style = Dropdown*,
   *Single select = On*, and turn on search (visual header … > Search).
2. **Card** (new card visual) with `Selected Cube Title`, and a second card with `Cycle Warning`.
3. **Six cards** (or one multi-card): `Reads From (Direct)`, `Reads From (Total)`,
   `Read By (Direct)`, `Read By (Total)`, `Reports (Direct)`, `Reports (Impacted)`.
4. **Table "Reads from"**: `Related Cube[Related Name]`, `Related Cube[Related Type]`,
   `Related Cube[Related Server]`, `Lineage Depth`.
   Filters on this visual: `Cube Lineage[Direction]` is **Reads from**.
   Optional: `Lineage Depth` is 1 for direct links only.
5. **Table "Read by"**: same as above with `Cube Lineage[Direction]` = **Read by**.
6. **Table "Used in reports"**: `Report[ReportName]`.
   Filters on this visual: `Report Links` **is not blank**.

Depth 1 = direct, 2 = through one other cube, and so on.

## 5. Page 2: "Report explorer"

1. **Slicer**: `Report[ReportName]`, dropdown, single select, search on.
2. **Card**: `Selected Report Title`.
3. **Table**: `Related Cube[Related Name]`, `Related Cube[Related Type]`, `Related Cube[Related Server]`,
   `Related Cube[Related Database]`, `Report Dependency Depth`. Add a slicer on
   `Related Cube[Related Type]` to show, say, only the SQL databases a report ultimately depends on.
   Filter: `Report Dependency Depth` is not blank.
   Depth 0 = the report uses the cube directly; 1+ = upstream cube.

## 6. Page 3: "All cubes"

A **table** of the `Cube` table: CubeLabel, ObjectType, ServerName, DatabaseName, DirectUpstream,
TotalUpstream, DirectDownstream, TotalDownstream, DirectReports, ImpactedReports,
InCycle, Status, ReadsFrom, ReadBy, Reports. Add slicers on `ObjectType`, `Status` (to find
*Unused* sources) and `InCycle`.

Optional drill-through: on page 1, add `Cube[CubeLabel]` to the
**Drill through** well. Users can then right-click a cube on page 3 and choose
*Drill through > Cube explorer*.

## 7. Check it against the numbers

With the sample data loaded, page 1 for **Sales [Analysis Services · SSAS-PROD-01 / Sales]**
should show reads from 1/1, read by 3/7, reports 1/8. **Profitability** should show
3/8, 1/1, 2/3, and **SalesDW [SQL Server database · SQL-PROD-01]** 0/0, 2/9, 1/9.
These are the same numbers that `05_verify_sample.sql` checks.

## 8. Refresh

Data flow: Excel → `loader/load_excel_to_sql.py` → SQL tables → views → Power BI.
After a load, click **Refresh** in Desktop, or schedule refresh in the service
(this needs the gateway for an on-prem server).

## Showing it as a picture

Power BI's built-in visuals don't draw networks. The decomposition tree handles
one-directional trees but not cubes that share sources. If your tenant allows
AppSource custom visuals, a force-directed or network visual can plot
`Cube Lineage` (CubeLabel → Related Cube Label), but it gets cluttered quickly.
For the interactive picture, use `html-explorer/lineage-explorer.html`, which is
built for this.
