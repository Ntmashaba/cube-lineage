"""
Checks the LOGIC of lineage.usp_LoadFromStaging (sql/02_load_procedure.sql).

The procedure is procedural T-SQL (temp tables, variables, a transaction), so it
can't be auto-translated. This test repeats its statements one-for-one in DuckDB
(case-insensitive comparisons done with lower(), the way the CI collation does
it) on the sample staging rows, and compares the resulting tables with the
Python reference. Keep it in step with the procedure when either changes.

    python tests/test_load_logic_duckdb.py
"""
import os
import sys

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import lineage_reference as ref  # noqa: E402
from sample_data import ROWS  # noqa: E402

CLEAN = "nullif(trim(regexp_replace({c}, '[\\t\\n\\r\\x{{00A0}}]', ' ', 'g'), ' '), '')"


def c(col):
    return CLEAN.format(c=col)


def main():
    con = duckdb.connect()
    con.execute("CREATE TABLE stg (ReportName TEXT, CubeName TEXT, SourceType TEXT, ServerName TEXT, DatabaseName TEXT)")
    con.executemany("INSERT INTO stg VALUES (?,?,?,?,?)", [[v if v != "" else None for v in r] for r in ROWS])
    con.execute("CREATE TABLE pat (Pattern TEXT)")
    con.executemany("INSERT INTO pat VALUES (?)", [[f"%{p}%"] for p in ref.CUBE_TYPE_PATTERNS])

    # 1. clean rows (DISTINCT under a case-insensitive collation = distinct on lower())
    con.execute(f"""CREATE TABLE r AS
        SELECT min(ReportName) ReportName, min(CubeName) CubeName, min(SourceType) SourceType,
               min(ServerName) ServerName, min(DatabaseName) DatabaseName
        FROM (SELECT {c('ReportName')} ReportName, {c('CubeName')} CubeName, {c('SourceType')} SourceType,
                     {c('ServerName')} ServerName, {c('DatabaseName')} DatabaseName FROM stg) x
        WHERE CubeName IS NOT NULL OR (ReportName IS NOT NULL AND (DatabaseName IS NOT NULL OR SourceType IS NOT NULL))
        GROUP BY lower(ReportName), lower(CubeName), lower(SourceType), lower(ServerName), lower(DatabaseName)""")
    # 2. cube names and label
    con.execute("CREATE TABLE cubename AS SELECT DISTINCT lower(CubeName) n FROM r WHERE CubeName IS NOT NULL")
    label = con.execute(f"""SELECT min(SourceType) FROM (SELECT {c('SourceType')} SourceType, {c('DatabaseName')} DatabaseName FROM stg) x
        WHERE DatabaseName IS NOT NULL AND EXISTS (SELECT 1 FROM pat WHERE lower(x.SourceType) LIKE pat.Pattern)
        GROUP BY lower(SourceType) ORDER BY count(*) DESC, lower(SourceType) LIMIT 1""").fetchone()
    label = label[0] if label else "Analysis Services"
    # 3. resolve sources
    con.execute(f"""CREATE TABLE link AS
        SELECT ReportName, CubeName, SrcKind,
               CASE SrcKind WHEN 'Cube' THEN '{label}' ELSE coalesce(SourceType, '') END SrcType,
               CASE SrcKind WHEN 'Source' THEN coalesce(ServerName, '') ELSE '' END SrcServer,
               CASE SrcKind WHEN 'Group' THEN SourceType ELSE DatabaseName END SrcName
        FROM (SELECT *, CASE
                WHEN DatabaseName IS NULL AND SourceType IS NULL THEN NULL
                WHEN DatabaseName IS NULL AND CubeName IS NOT NULL AND EXISTS (SELECT 1 FROM pat WHERE lower(r.SourceType) LIKE pat.Pattern) THEN NULL
                WHEN DatabaseName IS NULL THEN 'Group'
                WHEN EXISTS (SELECT 1 FROM pat WHERE lower(r.SourceType) LIKE pat.Pattern) THEN 'Cube'
                WHEN SourceType IS NULL AND lower(DatabaseName) IN (SELECT n FROM cubename) THEN 'Cube'
                ELSE 'Source' END SrcKind FROM r) r""")
    # 4. nodes
    con.execute(f"""CREATE TABLE node AS
        SELECT row_number() OVER () NodeID, * FROM (
          SELECT DISTINCT 'Cube' NodeKind, lower('{label}') ObjectType, '' ServerName, lower(CubeName) Name FROM link WHERE CubeName IS NOT NULL
          UNION
          SELECT DISTINCT SrcKind, lower(SrcType), lower(SrcServer), lower(SrcName) FROM link WHERE SrcKind IS NOT NULL)""")
    con.execute("""CREATE TABLE report AS SELECT row_number() OVER () ReportID, rn ReportName FROM
        (SELECT DISTINCT lower(ReportName) rn FROM link WHERE ReportName IS NOT NULL AND (CubeName IS NOT NULL OR SrcKind IS NOT NULL))""")
    con.execute("""CREATE TABLE reportnode AS
        SELECT DISTINCT p.ReportID, k.NodeID FROM link l
          JOIN report p ON p.ReportName = lower(l.ReportName)
          JOIN node k ON k.NodeKind = 'Cube' AND k.Name = lower(l.CubeName) WHERE l.CubeName IS NOT NULL
        UNION
        SELECT p.ReportID, k.NodeID FROM link l
          JOIN report p ON p.ReportName = lower(l.ReportName)
          JOIN node k ON k.NodeKind = l.SrcKind AND k.ObjectType = lower(l.SrcType) AND k.ServerName = lower(l.SrcServer) AND k.Name = lower(l.SrcName)
          WHERE l.CubeName IS NULL AND l.SrcKind IS NOT NULL""")
    con.execute("""CREATE TABLE dep AS
        SELECT DISTINCT cc.NodeID, s.NodeID SourceNodeID FROM link l
          JOIN node cc ON cc.NodeKind = 'Cube' AND cc.Name = lower(l.CubeName)
          JOIN node s ON s.NodeKind = l.SrcKind AND s.ObjectType = lower(l.SrcType) AND s.ServerName = lower(l.SrcServer) AND s.Name = lower(l.SrcName)
          WHERE l.CubeName IS NOT NULL AND cc.NodeID <> s.NodeID""")

    # compare with the reference
    nodes, links, deps, labels = ref.build(ROWS)
    key = {i: (("cube", "", "", n) if k == "Cube" else ("group", t, "", "") if k == "Group" else ("source", t, s, n))
           for i, k, t, s, n in con.execute("SELECT NodeID, NodeKind, ObjectType, ServerName, Name FROM node").fetchall()}
    got_nodes = set(key.values())
    got_links = {(r, key[n]) for r, n in con.execute("SELECT p.ReportName, rn.NodeID FROM reportnode rn JOIN report p USING (ReportID)").fetchall()}
    got_deps = {(key[a], key[b]) for a, b in con.execute("SELECT NodeID, SourceNodeID FROM dep").fetchall()}
    want_label = labels[next(n for n in nodes if n[0] == "cube")]

    ok = True
    for name, got, want in [("nodes", got_nodes, nodes), ("report links", got_links, links), ("dependencies", got_deps, deps)]:
        if got != want:
            ok = False
            print(f"FAIL {name}: extra {got - want}, missing {want - got}")
    if label.lower() != want_label.lower():
        ok = False
        print("FAIL cube label", label, want_label)
    print(f"Load procedure logic: {len(got_nodes)} nodes, {len(got_links)} report links, {len(got_deps)} dependencies - "
          f"{'ALL PASS' if ok else 'FAILURES'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
