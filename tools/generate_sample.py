"""
Regenerates every sample artefact from tools/sample_data.py:

  data/cube_lineage_sample.xlsx      dummy workbook: README + "Reports" + "Cubes" sheets
  data/csv/*.csv                     the same rows as CSV (for SSMS "Import Flat File")
  sql/04_seed_sample_data.sql        loads the dummy rows into staging and runs the load
  sql/05_verify_sample.sql           checks the SQL results against expected numbers

Run from the repo root:   python tools/generate_sample.py
"""
import csv
import os
import sys

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.table import Table, TableStyleInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from sample_data import CUBE_ROWS, HEADERS, REPORT_ROWS, ROWS  # noqa: E402
import lineage_reference as ref  # noqa: E402

SHEETS = [("Reports", REPORT_ROWS, "tblReports"), ("Cubes", CUBE_ROWS, "tblCubes")]

README_LINES = [
    ("Cube lineage - sample workbook", True),
    ("", False),
    ("All data in this workbook is made up. It exists to exercise every kind of link.", False),
    ("", False),
    ("Columns (same on both sheets)", True),
    ("Report | Cube | Source Type | Server | Database", False),
    ("Read a row as: <Cube> reads from <Database> on <Server>, which is a <Source Type>.", False),
    ("If Report is filled in, <Report> also uses <Cube>.", False),
    ("If Source Type is Analysis Services, Database is the name of another cube (matched by name).", False),
    ("A report with no Cube reads the database directly.", False),
    ("No Database: the source is the Source Type itself, grouped (all such 'File' rows -> one 'File' source).", False),
    ("Except: a Cube with an Analysis Services Source Type and no Database just means the report uses the cube.", False),
    ("", False),
    ("Sheet Reports", True),
    ("Rows that name a report: some carry the cube's source too, some only the cube.", False),
    ("Sheet Cubes", True),
    ("Technical rows with no report: which cube reads from which database or cube.", False),
    ("The two sheets can also be one sheet: the explorer and the loader treat them the same.", False),
    ("", False),
    ("Scenarios included", True),
    ("Report row with cube and its source: Daily Sales Dashboard / Sales / SalesDW", False),
    ("Report row with just a cube: Board Pack / ExecutiveSummary", False),
    ("Report reading a SQL database directly (no cube): Ops Daily Extract", False),
    ("Report named like a cube: report 'Sales' uses cube 'Sales' (kept apart)", False),
    ("Cube used only by other cubes: ForecastAdjustments, Logistics", False),
    ("Cube referenced but never described on its own rows: Logistics", False),
    ("SQL database with a cube's name: SQL database 'Inventory' feeds cube 'Inventory' (kept apart)", False),
    ("Blank Source Type where Database names a cube: Sales_Staging_OLD reads 'Sales'", False),
    ("Chain: SalesDW > Sales > SalesPerformance > Profitability > ExecutiveSummary", False),
    ("Diamond: Sales feeds both SalesPerformance and StockCover", False),
    ("Circular reference: DemandForecast and ForecastAdjustments read from each other", False),
    ("Unused cube (no reports, nothing reads it): Sales_Staging_OLD", False),
    ("Dirty input: repeated rows, a case-only duplicate, stray spaces in ' Monthly P&L '", False),
    ("No Database, grouped by Source Type: Finance Pack reads 'File' (FS-01, FS-02); Budget reads 'File'", False),
    ("No server and no database: Ops Daily Extract reads 'SharePoint list'", False),
    ("Cube type with no Database: Regional Sales Review / SalesPerformance just uses the cube", False),
    ("Nothing to link (no Cube, no Report): last row of the Reports sheet, skipped and reported", False),
]

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")


def add_table_sheet(wb, title, rows, table_name):
    ws = wb.create_sheet(title)
    ws.append(HEADERS)
    for r in rows:
        ws.append([v if v != "" else None for v in r])
    for i, h in enumerate(HEADERS, start=1):
        cell = ws.cell(row=1, column=i)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        width = max(len(h), *(len(str(r[i - 1])) for r in rows)) + 4
        ws.column_dimensions[cell.column_letter].width = min(width, 45)
    tab = Table(displayName=table_name, ref=f"A1:E{len(rows) + 1}")
    tab.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(tab)
    ws.freeze_panes = "A2"


def build_workbook(path):
    wb = Workbook()
    readme = wb.active
    readme.title = "README"
    for i, (text, bold) in enumerate(README_LINES, start=1):
        readme.cell(row=i, column=1, value=text).font = Font(bold=bold, size=14 if i == 1 else 11)
    readme.column_dimensions["A"].width = 100
    for title, rows, tname in SHEETS:
        add_table_sheet(wb, title, rows, tname)
    wb.save(path)


def q(v):
    return "N'" + str(v).replace("'", "''") + "'"


def qn(v):
    """Seed values: blank Excel cells arrive as NULL."""
    return "NULL" if v is None or str(v) == "" else q(v)


def write_seed_sql(path):
    lines = [
        "/* =============================================================================",
        "   04_seed_sample_data.sql   (generated by tools/generate_sample.py - do not edit)",
        "   Loads the dummy rows from data/cube_lineage_sample.xlsx into the staging",
        "   table and runs the load procedure. Lets you try the whole model without",
        "   the Python loader. Re-running it simply reloads the same data.",
        "   ============================================================================= */",
        "SET NOCOUNT ON;",
        "",
        "DELETE FROM lineage.stg_Lineage;",
        "",
        "INSERT INTO lineage.stg_Lineage (SheetName, ReportName, CubeName, SourceType, ServerName, DatabaseName)",
        "VALUES",
    ]
    values = []
    for sheet, rows, _ in SHEETS:
        values += ["    (" + ", ".join([q(sheet)] + [qn(v) for v in r]) + ")" for r in rows]
    lines.append(",\n".join(values) + ";")
    lines += ["", "EXEC lineage.usp_LoadFromStaging;", "GO", ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def display_names(nodes):
    """node key -> (kind, type label, server, name) spelled as first mentioned."""
    _, _, _, labels = ref.build(ROWS)
    names = {}
    cube_names = {ref.low(c) for _, c, _, _, _ in ROWS if ref.low(c)}
    for _, c, t, s, d in ROWS:
        if ref.low(c):
            names.setdefault(ref.cube_key(c), ref.clean(c))
        if not ref.low(d) and ref.low(t) and not (ref.low(c) and ref.is_cube_type(t)):
            names.setdefault(("group", ref.low(t), "", ""), ref.clean(t))
        if ref.low(d):
            if ref.is_cube_type(t) or (not ref.low(t) and ref.low(d) in cube_names):
                names.setdefault(ref.cube_key(d), ref.clean(d))
            else:
                names.setdefault(("source", ref.low(t), ref.low(s), ref.low(d)), (ref.clean(s), ref.clean(d)))
    out = {}
    for n in nodes:
        v = names[n]
        if n[0] == "cube":
            out[n] = ("Cube", labels[n], "", v)
        elif n[0] == "group":
            out[n] = ("Group", labels[n], "", v)
        else:
            out[n] = ("Source", labels[n], v[0], v[1])
    return out


def write_verify_sql(path):
    nodes, links, deps, labels = ref.build(ROWS)
    summary = ref.summarise(nodes, links, deps)
    reports = ref.report_summary(links, deps)
    sql_sources = ref.report_sources(links, deps, labels, types=["SQL Server database"])
    names = display_names(nodes)
    report_names = {}
    for r, *_ in ROWS:
        if ref.low(r):
            report_names.setdefault(ref.low(r), ref.clean(r))

    node_rows = []
    for n, v in summary.items():
        kind, label, server, name = names[n]
        node_rows.append(
            f"    ({q(kind)}, {q(label)}, {q(server)}, {q(name)}, {v['DirectUpstream']}, {v['TotalUpstream']}, "
            f"{v['DirectDownstream']}, {v['TotalDownstream']}, {v['DirectReports']}, {v['ImpactedReports']}, {v['InCycle']})")
    rep_rows = [f"    ({q(report_names[r])}, {v['DirectCubes']}, {v['TotalCubes']}, {len(sql_sources[r])})"
                for r, v in reports.items()]

    sql = f"""/* =============================================================================
   05_verify_sample.sql   (generated by tools/generate_sample.py - do not edit)
   Run after 04_seed_sample_data.sql. Compares what SQL Server calculated with the
   expected answers for the sample data. Every row should say PASS.
   ============================================================================= */
SET NOCOUNT ON;

DECLARE @expectedNode TABLE
(
    NodeKind nvarchar(10) COLLATE Latin1_General_100_CI_AS, ObjectType nvarchar(100) COLLATE Latin1_General_100_CI_AS,
    ServerName nvarchar(200) COLLATE Latin1_General_100_CI_AS, Name nvarchar(200) COLLATE Latin1_General_100_CI_AS,
    DirectUpstream int, TotalUpstream int, DirectDownstream int, TotalDownstream int,
    DirectReports int, ImpactedReports int, InCycle int
);
INSERT INTO @expectedNode VALUES
{",\n".join(node_rows)};

DECLARE @expectedReport TABLE (ReportName nvarchar(400) COLLATE Latin1_General_100_CI_AS,
                               DirectNodes int, TotalNodes int, SqlSources int);
INSERT INTO @expectedReport VALUES
{",\n".join(rep_rows)};

/* 1. Overall counts */
SELECT  CheckName = N'Row counts',
        Expected  = N'nodes={len(nodes)}, reports={len(reports)}, report links={len(links)}, dependencies={len(deps)}',
        Actual    = CONCAT(N'nodes=', (SELECT COUNT(*) FROM lineage.Node),
                           N', reports=', (SELECT COUNT(*) FROM lineage.Report),
                           N', report links=', (SELECT COUNT(*) FROM lineage.ReportNode),
                           N', dependencies=', (SELECT COUNT(*) FROM lineage.NodeDependency)),
        Result    = CASE WHEN (SELECT COUNT(*) FROM lineage.Node) = {len(nodes)}
                          AND (SELECT COUNT(*) FROM lineage.Report) = {len(reports)}
                          AND (SELECT COUNT(*) FROM lineage.ReportNode) = {len(links)}
                          AND (SELECT COUNT(*) FROM lineage.NodeDependency) = {len(deps)}
                         THEN N'PASS' ELSE N'FAIL' END;

/* 2. Per-node counts (vNodeSummary) */
SELECT  e.NodeKind, e.ObjectType, e.ServerName, e.Name,
        Expected = CONCAT(e.DirectUpstream, N'/', e.TotalUpstream, N' up, ', e.DirectDownstream, N'/', e.TotalDownstream,
                          N' down, ', e.DirectReports, N'/', e.ImpactedReports, N' reports, cycle=', e.InCycle),
        Actual   = CONCAT(s.DirectUpstream, N'/', s.TotalUpstream, N' up, ', s.DirectDownstream, N'/', s.TotalDownstream,
                          N' down, ', s.DirectReports, N'/', s.ImpactedReports, N' reports, cycle=', CAST(s.InCycle AS int)),
        Result   = CASE WHEN s.NodeID IS NOT NULL
                         AND s.DirectUpstream = e.DirectUpstream AND s.TotalUpstream = e.TotalUpstream
                         AND s.DirectDownstream = e.DirectDownstream AND s.TotalDownstream = e.TotalDownstream
                         AND s.DirectReports = e.DirectReports AND s.ImpactedReports = e.ImpactedReports
                         AND CAST(s.InCycle AS int) = e.InCycle
                        THEN N'PASS' ELSE N'FAIL' END
FROM @expectedNode AS e
LEFT JOIN lineage.vNodeSummary AS s
  ON s.NodeKind = e.NodeKind AND s.ObjectType = e.ObjectType AND s.ServerName = e.ServerName AND s.Name = e.Name
ORDER BY Result, e.NodeKind, e.Name;

/* 3. Per-report counts (vReportSource), including "SQL databases this report ultimately reads" */
SELECT  e.ReportName,
        Expected = CONCAT(e.DirectNodes, N' direct / ', e.TotalNodes, N' total / ', e.SqlSources, N' SQL databases'),
        Actual   = CONCAT(a.DirectNodes, N' direct / ', a.TotalNodes, N' total / ', a.SqlSources, N' SQL databases'),
        Result   = CASE WHEN a.DirectNodes = e.DirectNodes AND a.TotalNodes = e.TotalNodes AND a.SqlSources = e.SqlSources
                        THEN N'PASS' ELSE N'FAIL' END
FROM @expectedReport AS e
LEFT JOIN
(
    SELECT s.ReportName,
           DirectNodes = SUM(CASE WHEN s.Depth = 0 THEN 1 ELSE 0 END),
           TotalNodes  = COUNT(*),
           SqlSources  = SUM(CASE WHEN s.ObjectType = N'SQL Server database' THEN 1 ELSE 0 END)
    FROM lineage.vReportSource AS s
    GROUP BY s.ReportName
) AS a ON a.ReportName = e.ReportName
ORDER BY Result, e.ReportName;
GO
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(sql)


def main():
    os.makedirs(os.path.join(ROOT, "data", "csv"), exist_ok=True)
    for old in ("ReportCube.csv", "CubeDependency.csv"):
        p = os.path.join(ROOT, "data", "csv", old)
        if os.path.exists(p):
            os.remove(p)
    build_workbook(os.path.join(ROOT, "data", "cube_lineage_sample.xlsx"))
    for title, rows, _ in SHEETS:
        with open(os.path.join(ROOT, "data", "csv", f"{title}.csv"), "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(HEADERS)
            w.writerows(rows)
    write_seed_sql(os.path.join(ROOT, "sql", "04_seed_sample_data.sql"))
    write_verify_sql(os.path.join(ROOT, "sql", "05_verify_sample.sql"))
    print("Sample workbook, CSVs, seed and verify scripts regenerated.")


if __name__ == "__main__":
    main()
