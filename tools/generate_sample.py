"""
Regenerates every sample artefact from tools/sample_data.py:

  data/cube_lineage_sample.xlsx      the dummy workbook (3 data sheets + README)
  data/csv/*.csv                     the same rows as CSV (for SSMS "Import Flat File")
  sql/04_seed_sample_data.sql        loads the dummy rows into staging and runs the load
  sql/05_verify_sample.sql           checks the SQL results against expected numbers

Run from the repo root:   python tools/generate_sample.py
"""
import csv
import os
import sys

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.table import Table, TableStyleInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from sample_data import CUBE_DEPENDENCY, REPORT_CUBE  # noqa: E402
import lineage_reference as ref  # noqa: E402

RC_HEADERS = ["Report", "Source Type", "Server", "Database", "Cube"]
DEP_HEADERS = ["Type", "Server", "Database", "Cube", "Source Type", "Source Server", "Source Database", "Source Cube"]
FLAT_HEADERS = ["Report", "Type", "Server", "Database", "Cube",
                "Source Type", "Source Server", "Source Database", "Source Cube"]

README_LINES = [
    ("Cube lineage - sample workbook", True),
    ("", False),
    ("All data in this workbook is made up. It exists to exercise every kind of link.", False),
    ("", False),
    ("Sheet ReportCube", True),
    ("One row per report-to-source link: the report uses that source.", False),
    ("A source is identified by Source Type + Server + Database + Cube together (names alone are not unique).", False),
    ("For a source that is a whole database (e.g. a SQL Server database) leave Cube blank.", False),
    ("", False),
    ("Sheet CubeDependency", True),
    ("One row per cube-to-source link, read as:  <Cube> reads from <Source>.", False),
    ("Type / Source Type say what each side is (Analysis Services, SQL Server database, ...).", False),
    ("", False),
    ("Sheet Flat (single sheet)", True),
    ("The same links in one sheet, as many real-world trackers keep them.", False),
    ("Rows with a Report fill the report link; rows with a Source Database/Cube fill the cube link.", False),
    ("The HTML explorer and the Python loader both accept this layout.", False),
    ("", False),
    ("Scenarios included", True),
    ("Report using several cubes: Daily Sales Dashboard, Executive KPI Scorecard", False),
    ("Cube used by several reports: SalesPerformance, ExecutiveSummary, GeneralLedger", False),
    ("Database name equals cube name: SSAS-PROD-01 / Sales / Sales", False),
    ("Same cube name on two servers: Sales on SSAS-PROD-01 and on SSAS-PROD-02", False),
    ("Five-level chain: SalesDW > Sales > SalesPerformance > Profitability > ExecutiveSummary", False),
    ("Non-cube sources: SQL Server databases SalesDW, FinanceDW, InventoryDB (Cube blank)", False),
    ("Report reading a SQL database directly: Ops Daily Extract", False),
    ("Blank Type/Source Type: filled in from other rows when the source name is unambiguous", False),
    ("Diamond (shared source): Sales feeds both SalesPerformance and StockCover", False),
    ("Cross-server link: Profitability (SSAS-FIN-01) reads SalesPerformance (SSAS-PROD-02)", False),
    ("Circular reference: DemandForecast and ForecastAdjustments read from each other", False),
    ("Unused cube (no reports, nothing reads it): Sales_Staging_OLD", False),
    ("Cube with no report of its own, only cube consumers: ForecastAdjustments", False),
    ("Dirty input: repeated rows, a case-only duplicate and stray spaces in ' Monthly P&L '", False),
]

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")


def add_table_sheet(wb, title, headers, rows, table_name):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for r in rows:
        ws.append(list(r))
    for i, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=i)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        width = max(len(str(h)), *(len(str(r[i - 1])) for r in rows)) + 4
        ws.column_dimensions[cell.column_letter].width = min(width, 45)
    last_col = ws.cell(row=1, column=len(headers)).column_letter
    tab = Table(displayName=table_name, ref=f"A1:{last_col}{len(rows) + 1}")
    tab.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(tab)
    ws.freeze_panes = "A2"
    return ws


def build_workbook(path):
    wb = Workbook()
    readme = wb.active
    readme.title = "README"
    for i, (text, bold) in enumerate(README_LINES, start=1):
        c = readme.cell(row=i, column=1, value=text)
        c.font = Font(bold=bold, size=14 if i == 1 else 11)
        c.alignment = Alignment(wrap_text=False)
    readme.column_dimensions["A"].width = 100

    add_table_sheet(wb, "ReportCube", RC_HEADERS, REPORT_CUBE, "tblReportCube")
    add_table_sheet(wb, "CubeDependency", DEP_HEADERS, CUBE_DEPENDENCY, "tblCubeDependency")

    flat = [(r, t, s, d, c, "", "", "", "") for r, t, s, d, c in REPORT_CUBE]
    flat += [("",) + tuple(row) for row in CUBE_DEPENDENCY]
    add_table_sheet(wb, "Flat (single sheet)", FLAT_HEADERS, flat, "tblFlat")
    wb.save(path)


def write_csv(path, headers, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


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
        "   tables and runs the load procedure. Lets you try the whole model without",
        "   the Python loader. Re-running it simply reloads the same data.",
        "   ============================================================================= */",
        "SET NOCOUNT ON;",
        "",
        "DELETE FROM lineage.stg_ReportCube;",
        "DELETE FROM lineage.stg_CubeDependency;",
        "",
        "INSERT INTO lineage.stg_ReportCube (ReportName, SourceType, CubeServer, CubeDatabase, CubeName)",
        "VALUES",
    ]
    lines.append(",\n".join("    (" + ", ".join(qn(v) for v in r) + ")" for r in REPORT_CUBE) + ";")
    lines += [
        "",
        "INSERT INTO lineage.stg_CubeDependency (CubeType, CubeServer, CubeDatabase, CubeName, SourceType, SourceServer, SourceDatabase, SourceCube)",
        "VALUES",
    ]
    lines.append(",\n".join("    (" + ", ".join(qn(v) for v in r) + ")" for r in CUBE_DEPENDENCY) + ";")
    lines += ["", "EXEC lineage.usp_LoadFromStaging;", "GO", ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def display_names():
    """Key -> (type, server, database, cube) spelled as first mentioned, blank types resolved."""
    key = ref.key_function(REPORT_CUBE, CUBE_DEPENDENCY)
    type_display = {}
    mentions = [(t, s, d, c) for _, t, s, d, c in REPORT_CUBE]
    for t, s, d, c, st, ss, sd, sc in CUBE_DEPENDENCY:
        mentions += [(t, s, d, c), (st, ss, sd, sc)]
    for t, *_ in mentions:
        if ref.clean(t):
            type_display.setdefault(ref.clean(t).lower(), ref.clean(t))
    names = {}
    for t, s, d, c in mentions:
        k = key(t, s, d, c)
        names.setdefault(k, (type_display.get(k[0], ""), ref.clean(s), ref.clean(d), ref.clean(c)))
    return names


def write_verify_sql(path):
    cubes, links, deps = ref.build(REPORT_CUBE, CUBE_DEPENDENCY)
    summary = ref.summarise(cubes, links, deps)
    reports = ref.report_summary(links, deps)
    names = display_names()
    report_names = {}
    for r, *_ in REPORT_CUBE:
        report_names.setdefault(ref.clean(r).lower(), ref.clean(r))

    cube_rows = []
    for k, v in summary.items():
        t, s, d, c = names[k]
        cube_rows.append(
            f"    ({q(t)}, {q(s)}, {q(d)}, {q(c)}, {v['DirectUpstream']}, {v['TotalUpstream']}, "
            f"{v['DirectDownstream']}, {v['TotalDownstream']}, {v['DirectReports']}, "
            f"{v['ImpactedReports']}, {v['InCycle']})"
        )
    rep_rows = [f"    ({q(report_names[r])}, {v['DirectCubes']}, {v['TotalCubes']})" for r, v in reports.items()]

    sql = f"""/* =============================================================================
   05_verify_sample.sql   (generated by tools/generate_sample.py - do not edit)
   Run after 04_seed_sample_data.sql. Compares what SQL Server calculated with the
   expected answers for the sample data. Every row should say PASS.
   ============================================================================= */
SET NOCOUNT ON;

DECLARE @expectedCube TABLE
(
    ObjectType nvarchar(100) COLLATE Latin1_General_100_CI_AS,
    ServerName nvarchar(256) COLLATE Latin1_General_100_CI_AS, DatabaseName nvarchar(256) COLLATE Latin1_General_100_CI_AS,
    CubeName nvarchar(256) COLLATE Latin1_General_100_CI_AS,
    DirectUpstream int, TotalUpstream int, DirectDownstream int, TotalDownstream int,
    DirectReports int, ImpactedReports int, InCycle int
);
INSERT INTO @expectedCube VALUES
{",\n".join(cube_rows)};

DECLARE @expectedReport TABLE (ReportName nvarchar(400) COLLATE Latin1_General_100_CI_AS, DirectCubes int, TotalCubes int);
INSERT INTO @expectedReport VALUES
{",\n".join(rep_rows)};

/* 1. Overall counts */
SELECT  CheckName = N'Row counts',
        Expected  = CONCAT(N'cubes={len(cubes)}, reports={len(reports)}, report links={len(links)}, cube links={len(deps)}'),
        Actual    = CONCAT(N'cubes=', (SELECT COUNT(*) FROM lineage.Cube),
                           N', reports=', (SELECT COUNT(*) FROM lineage.Report),
                           N', report links=', (SELECT COUNT(*) FROM lineage.ReportCube),
                           N', cube links=', (SELECT COUNT(*) FROM lineage.CubeDependency)),
        Result    = CASE WHEN (SELECT COUNT(*) FROM lineage.Cube) = {len(cubes)}
                          AND (SELECT COUNT(*) FROM lineage.Report) = {len(reports)}
                          AND (SELECT COUNT(*) FROM lineage.ReportCube) = {len(links)}
                          AND (SELECT COUNT(*) FROM lineage.CubeDependency) = {len(deps)}
                         THEN N'PASS' ELSE N'FAIL' END;

/* 2. Per-cube counts (vCubeSummary) */
SELECT  e.ObjectType, e.ServerName, e.DatabaseName, e.CubeName,
        Expected = CONCAT(e.DirectUpstream, N'/', e.TotalUpstream, N' up, ', e.DirectDownstream, N'/', e.TotalDownstream,
                          N' down, ', e.DirectReports, N'/', e.ImpactedReports, N' reports, cycle=', e.InCycle),
        Actual   = CONCAT(s.DirectUpstream, N'/', s.TotalUpstream, N' up, ', s.DirectDownstream, N'/', s.TotalDownstream,
                          N' down, ', s.DirectReports, N'/', s.ImpactedReports, N' reports, cycle=', CAST(s.InCycle AS int)),
        Result   = CASE WHEN s.CubeID IS NOT NULL
                         AND s.DirectUpstream = e.DirectUpstream AND s.TotalUpstream = e.TotalUpstream
                         AND s.DirectDownstream = e.DirectDownstream AND s.TotalDownstream = e.TotalDownstream
                         AND s.DirectReports = e.DirectReports AND s.ImpactedReports = e.ImpactedReports
                         AND CAST(s.InCycle AS int) = e.InCycle
                        THEN N'PASS' ELSE N'FAIL' END
FROM @expectedCube AS e
LEFT JOIN lineage.vCubeSummary AS s
  ON s.ObjectType = e.ObjectType AND s.ServerName = e.ServerName
 AND s.DatabaseName = e.DatabaseName AND s.CubeName = e.CubeName
ORDER BY Result, e.ObjectType, e.ServerName, e.DatabaseName, e.CubeName;

/* 3. Per-report counts (vReportDependency) */
SELECT  e.ReportName,
        Expected = CONCAT(e.DirectCubes, N' direct / ', e.TotalCubes, N' total cubes'),
        Actual   = CONCAT(a.DirectCubes, N' direct / ', a.TotalCubes, N' total cubes'),
        Result   = CASE WHEN a.DirectCubes = e.DirectCubes AND a.TotalCubes = e.TotalCubes THEN N'PASS' ELSE N'FAIL' END
FROM @expectedReport AS e
LEFT JOIN
(
    SELECT r.ReportName,
           DirectCubes = SUM(CASE WHEN d.IsDirect = 1 THEN 1 ELSE 0 END),
           TotalCubes  = COUNT(*)
    FROM lineage.vReportDependency AS d
    JOIN lineage.Report AS r ON r.ReportID = d.ReportID
    GROUP BY r.ReportName
) AS a ON a.ReportName = e.ReportName
ORDER BY Result, e.ReportName;
GO
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(sql)


def main():
    os.makedirs(os.path.join(ROOT, "data", "csv"), exist_ok=True)
    build_workbook(os.path.join(ROOT, "data", "cube_lineage_sample.xlsx"))
    write_csv(os.path.join(ROOT, "data", "csv", "ReportCube.csv"), RC_HEADERS, REPORT_CUBE)
    write_csv(os.path.join(ROOT, "data", "csv", "CubeDependency.csv"), DEP_HEADERS, CUBE_DEPENDENCY)
    write_seed_sql(os.path.join(ROOT, "sql", "04_seed_sample_data.sql"))
    write_verify_sql(os.path.join(ROOT, "sql", "05_verify_sample.sql"))
    print("Sample workbook, CSVs, seed and verify scripts regenerated.")


if __name__ == "__main__":
    main()
