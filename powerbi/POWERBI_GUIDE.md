# Building the Power BI report

This takes about 30–45 minutes the first time. All the hard logic (recursion, cycles, counts, "which
SQL databases does this report ultimately read") already lives in the SQL views, so the
Power BI side is plain modelling and visuals.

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

A **node** is a cube or any other source (a SQL Server database, …). `ObjectType` holds
its Source Type, e.g. *Analysis Services* or *SQL Server database*.

## 1. Get the data (Import mode)

**Home > Get data > SQL Server**, enter your server and database `CubeLineage`, then
choose **Import**. In the navigator, tick these views and click **Transform data**:

| View | Rename query to |
|---|---|
| `lineage.vNodeSummary` | **Node** |
| `lineage.vNode` | **Related Node** |
| `lineage.vNodeLineage` | **Node Lineage** |
| `lineage.vReport` | **Report** |
| `lineage.vReportNode` | **Report Node** |
| `lineage.vReportSource` | **Report Source** (keep only ReportID, NodeID, Depth, IsDirect) |

In **Related Node**, rename the columns so they can't be confused with the Node table:
`NodeID → Related NodeID`, `NodeKind → Related Kind`, `ObjectType → Related Type`,
`ServerName → Related Server`, `Name → Related Name`, `NodeLabel → Related Label`.

(Or paste the queries from `power_query.m`, which does the same with parameters.)

**Close & Apply.**

*Why two node tables?* A link joins a node to *another* node. Power BI can't
filter one table through two active relationships, so the "other end" gets its own
copy. This is the standard role-playing-dimension pattern.

## 2. Relationships (Model view)

Delete anything Power BI auto-detected, then create these. All are
**one-to-many, single cross-filter direction**:

| From (one side) | To (many side) |
|---|---|
| Node[NodeID] | Node Lineage[NodeID] |
| Related Node[Related NodeID] | Node Lineage[RelatedNodeID] |
| Node[NodeID] | Report Node[NodeID] |
| Report[ReportID] | Report Node[ReportID] |
| Report[ReportID] | Report Source[ReportID] |
| Related Node[Related NodeID] | Report Source[NodeID] |

Hide the ID columns and the link tables' columns from report view
(right-click > Hide in report view) so users only see names.

## 3. Measures

Create each measure from `measures.dax` on the **Node** table
(**Modeling > New measure**, paste one line/block at a time).

## 4. Page 1: "Cube & source explorer"

1. **Slicers**: `Node[ObjectType]` (tiles, multi-select) to pick source types, then
   `Node[NodeLabel]`. On the second slicer: Format > Slicer settings > *Style = Dropdown*,
   *Single select = On*, and turn on search (visual header … > Search).
2. **Cards**: `Selected Node Title`, `Cycle Warning`, and the six counts:
   `Reads From (Direct)`, `Reads From (Total)`, `Read By (Direct)`, `Read By (Total)`,
   `Reports (Direct)`, `Reports (Impacted)`.
3. **Table "Reads from"**: `Related Node[Related Name]`, `Related Node[Related Type]`,
   `Related Node[Related Server]`, `Lineage Depth`.
   Visual filter: `Node Lineage[Direction]` is **Reads from**.
   Add a slicer on `Related Node[Related Type]` to see, say, only the SQL databases
   a cube ultimately reads.
4. **Table "Read by"**: same with `Node Lineage[Direction]` = **Read by**.
5. **Table "Used in reports"**: `Report[ReportName]`, visual filter `Report Links` **is not blank**.

Depth 1 = direct, 2 = through one other node, and so on.

## 5. Page 2: "Report sources"

This page answers "which SQL databases (or cubes) does this report depend on?"

1. **Slicer**: `Report[ReportName]`, dropdown, search on (multi-select is fine).
2. **Slicer**: `Related Node[Related Type]` (tiles). Pick *SQL Server database* to see only
   the databases each report ultimately reads, even when it reaches them through cubes.
3. **Table**: `Report[ReportName]`, `Related Node[Related Name]`, `Related Node[Related Type]`,
   `Related Node[Related Server]`, `Report Source Depth`. Visual filter: `Report Sources` is not blank.
   Depth 0 = the report uses it directly; 1+ = further upstream.

## 6. Page 3: "All nodes"

A **table** of the `Node` table: NodeLabel, ObjectType, NodeKind, ServerName, DirectUpstream,
TotalUpstream, DirectDownstream, TotalDownstream, DirectReports, ImpactedReports,
InCycle, Status, ReadsFrom, ReadBy, Reports. Add slicers on `ObjectType`, `Status` (to find
*Unused* cubes) and `InCycle`.

Optional drill-through: on page 1, add `Node[NodeLabel]` to the **Drill through** well.
Users can then right-click a row on page 3 and choose *Drill through*.

## 7. Check it against the numbers

With the sample data loaded, page 1 should show:

| Node | Reads from | Read by | Reports |
|---|---|---|---|
| Sales [Analysis Services] | 1 / 1 | 3 / 7 | 2 / 9 |
| Profitability [Analysis Services] | 3 / 9 | 1 / 1 | 2 / 3 |
| SalesDW [SQL Server database · SQL-PROD-01] | 0 / 0 | 2 / 9 | 1 / 10 |

On page 2, **Board Pack** filtered to *SQL Server database* should list 5 databases:
CRM, FinanceDW, HRDB, Inventory, SalesDW. These are the same numbers that
`05_verify_sample.sql` checks.

## 8. Refresh

Data flow: Excel → `loader/load_excel_to_sql.py` → SQL tables → views → Power BI.
After a load, click **Refresh** in Desktop, or schedule refresh in the service
(this needs the gateway for an on-prem server).

## Showing it as a picture

Power BI's built-in visuals don't draw networks. If your tenant allows AppSource custom
visuals, a force-directed or network visual can plot `Node Lineage`
(NodeLabel → Related Label), but it gets cluttered quickly. For the interactive
picture, use `html-explorer/lineage-explorer.html`, which is built for this.
