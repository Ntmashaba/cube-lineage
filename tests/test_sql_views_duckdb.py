"""
Runs the real view definitions from sql/03_views.sql on an in-memory DuckDB
database (after an automatic T-SQL -> DuckDB translation with sqlglot) and
checks every number against the Python reference implementation.

This proves the *lineage logic* (recursive walk, cycle handling, counts) is
right. It cannot prove T-SQL syntax on a real SQL Server - for that, run
sql/04_seed_sample_data.sql then sql/05_verify_sample.sql on your server.

    pip install duckdb sqlglot openpyxl
    python tests/test_sql_views_duckdb.py
"""
import os
import re
import sys

import duckdb
import sqlglot

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import lineage_reference as ref  # noqa: E402
from sample_data import CUBE_DEPENDENCY, REPORT_CUBE  # noqa: E402


def tsql_views_as_duckdb():
    txt = open(os.path.join(ROOT, "sql", "03_views.sql"), encoding="utf-8").read()
    out = []
    for batch in re.split(r"^\s*GO\s*$", txt, flags=re.M):
        if "CREATE OR ALTER VIEW" not in batch:
            continue
        batch = batch[batch.index("CREATE OR ALTER VIEW"):]
        sql = sqlglot.transpile(batch, read="tsql", write="duckdb")[0]
        sql = sql.replace("WITH Walk AS", "WITH RECURSIVE Walk AS")
        sql = re.sub(r"AS BIT\)", "AS INTEGER)", sql)
        sql = re.sub(r"TEXT\((\d+|MAX)\)", "TEXT", sql)
        # T-SQL CROSS APPLY comes out as a LATERAL join without ON, which DuckDB wants spelled CROSS JOIN
        sql = sql.replace("INNER JOIN LATERAL", "CROSS JOIN LATERAL")
        out.append(sql)
    return out


def main():
    cubes, links, deps = ref.build(REPORT_CUBE, CUBE_DEPENDENCY)
    expected = ref.summarise(cubes, links, deps)
    expected_reports = ref.report_summary(links, deps)

    con = duckdb.connect()
    con.execute("CREATE SCHEMA lineage")
    con.execute("CREATE TABLE lineage.Cube (CubeID INT, ObjectType TEXT, ServerName TEXT, DatabaseName TEXT, CubeName TEXT)")
    con.execute("CREATE TABLE lineage.Report (ReportID INT, ReportName TEXT)")
    con.execute("CREATE TABLE lineage.ReportCube (ReportID INT, CubeID INT)")
    con.execute("CREATE TABLE lineage.CubeDependency (CubeID INT, SourceCubeID INT)")

    cube_id = {k: i for i, k in enumerate(sorted(cubes), start=1)}
    report_id = {r: i for i, r in enumerate(sorted({r for r, _ in links}), start=1)}
    con.executemany("INSERT INTO lineage.Cube VALUES (?,?,?,?,?)", [(i, *k) for k, i in cube_id.items()])
    con.executemany("INSERT INTO lineage.Report VALUES (?,?)", [(i, r) for r, i in report_id.items()])
    con.executemany("INSERT INTO lineage.ReportCube VALUES (?,?)", [(report_id[r], cube_id[c]) for r, c in links])
    con.executemany("INSERT INTO lineage.CubeDependency VALUES (?,?)", [(cube_id[c], cube_id[s]) for c, s in deps])

    for v in tsql_views_as_duckdb():
        con.execute(v)

    cols = ["DirectUpstream", "TotalUpstream", "DirectDownstream", "TotalDownstream",
            "DirectReports", "ImpactedReports", "InCycle"]
    rows = con.execute(f"SELECT ObjectType, ServerName, DatabaseName, CubeName, {', '.join(cols)} FROM lineage.vCubeSummary").fetchall()
    failures = 0
    assert len(rows) == len(expected), (len(rows), len(expected))
    for r in rows:
        k = tuple(r[:4])
        got = dict(zip(cols, [int(x) for x in r[4:]]))
        want = {c: expected[k][c] for c in cols}
        if got != want:
            failures += 1
            print("FAIL cube", k, "got", got, "want", want)

    # Depth/IsDirect sanity: every direct dependency appears with Depth 1
    direct = con.execute("SELECT COUNT(*) FROM lineage.vCubeLineage WHERE Direction='Reads from' AND Depth=1").fetchone()[0]
    if direct != len(deps):
        failures += 1
        print("FAIL direct link count", direct, len(deps))

    rep = con.execute("""SELECT r.ReportName, SUM(CASE WHEN d.IsDirect=1 THEN 1 ELSE 0 END), COUNT(*)
                         FROM lineage.vReportDependency d JOIN lineage.Report r ON r.ReportID=d.ReportID
                         GROUP BY r.ReportName""").fetchall()
    for name, dc, tc in rep:
        want = expected_reports[name]
        if (int(dc), int(tc)) != (want["DirectCubes"], want["TotalCubes"]):
            failures += 1
            print("FAIL report", name, dc, tc, want)

    cyc = {tuple(r) for r in con.execute(
        "SELECT c.ObjectType, c.ServerName, c.DatabaseName, c.CubeName FROM lineage.vCubeCycle y JOIN lineage.Cube c ON c.CubeID=y.CubeID").fetchall()}
    if cyc != {k for k, v in expected.items() if v["InCycle"]}:
        failures += 1
        print("FAIL cycles", cyc)

    print(f"{len(rows)} cubes, {len(rep)} reports checked - {'ALL PASS' if not failures else str(failures) + ' FAILURES'}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
