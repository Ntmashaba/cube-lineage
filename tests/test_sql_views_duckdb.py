"""
Runs the real view definitions from sql/03_views.sql on an in-memory DuckDB
database (after an automatic T-SQL -> DuckDB translation with sqlglot) and
checks every number against the Python reference implementation.

This proves the *lineage logic* in the views (recursive walk, cycle handling,
counts, report sources by type) is right. It cannot prove T-SQL syntax or the
load procedure on a real SQL Server - for that, run sql/04_seed_sample_data.sql
then sql/05_verify_sample.sql on your server.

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
from sample_data import ROWS  # noqa: E402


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
    nodes, links, deps, labels = ref.build(ROWS)
    expected = ref.summarise(nodes, links, deps)
    expected_reports = ref.report_summary(links, deps)
    sql_sources = ref.report_sources(links, deps, labels, types=["SQL Server database"])

    con = duckdb.connect()
    con.execute("CREATE SCHEMA lineage")
    con.execute("CREATE TABLE lineage.Node (NodeID INT, NodeKind TEXT, ObjectType TEXT, ServerName TEXT, Name TEXT)")
    con.execute("CREATE TABLE lineage.Report (ReportID INT, ReportName TEXT)")
    con.execute("CREATE TABLE lineage.ReportNode (ReportID INT, NodeID INT)")
    con.execute("CREATE TABLE lineage.NodeDependency (NodeID INT, SourceNodeID INT)")

    node_id = {k: i for i, k in enumerate(sorted(nodes), start=1)}
    key_of = {i: k for k, i in node_id.items()}
    report_id = {r: i for i, r in enumerate(sorted({r for r, _ in links}), start=1)}
    con.executemany("INSERT INTO lineage.Node VALUES (?,?,?,?,?)",
                    [(i, {"cube": "Cube", "group": "Group"}.get(k[0], "Source"), labels[k], k[2], k[3] or labels[k])
                     for k, i in node_id.items()])
    con.executemany("INSERT INTO lineage.Report VALUES (?,?)", [(i, r) for r, i in report_id.items()])
    con.executemany("INSERT INTO lineage.ReportNode VALUES (?,?)", [(report_id[r], node_id[n]) for r, n in links])
    con.executemany("INSERT INTO lineage.NodeDependency VALUES (?,?)", [(node_id[c], node_id[s]) for c, s in deps])

    for v in tsql_views_as_duckdb():
        con.execute(v)

    cols = ["DirectUpstream", "TotalUpstream", "DirectDownstream", "TotalDownstream",
            "DirectReports", "ImpactedReports", "InCycle"]
    rows = con.execute(f"SELECT NodeID, {', '.join(cols)} FROM lineage.vNodeSummary").fetchall()
    failures = 0
    assert len(rows) == len(expected), (len(rows), len(expected))
    for r in rows:
        k = key_of[r[0]]
        got = dict(zip(cols, [int(x) for x in r[1:]]))
        want = {c: expected[k][c] for c in cols}
        if got != want:
            failures += 1
            print("FAIL node", k, "got", got, "want", want)

    direct = con.execute("SELECT COUNT(*) FROM lineage.vNodeLineage WHERE Direction='Reads from' AND Depth=1").fetchone()[0]
    if direct != len(deps):
        failures += 1
        print("FAIL direct link count", direct, len(deps))

    rep = con.execute("""SELECT ReportName, SUM(CASE WHEN Depth=0 THEN 1 ELSE 0 END), COUNT(*),
                                SUM(CASE WHEN ObjectType='SQL Server database' THEN 1 ELSE 0 END)
                         FROM lineage.vReportSource GROUP BY ReportName""").fetchall()
    for name, dc, tc, sq in rep:
        want = expected_reports[name]
        if (int(dc), int(tc), int(sq)) != (want["DirectCubes"], want["TotalCubes"], len(sql_sources[name])):
            failures += 1
            print("FAIL report", name, dc, tc, sq, want, len(sql_sources[name]))

    cyc = {key_of[r[0]] for r in con.execute("SELECT NodeID FROM lineage.vNodeCycle").fetchall()}
    if cyc != {k for k, v in expected.items() if v["InCycle"]}:
        failures += 1
        print("FAIL cycles", cyc)

    print(f"{len(rows)} nodes, {len(rep)} reports checked - {'ALL PASS' if not failures else str(failures) + ' FAILURES'}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
