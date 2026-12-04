"""
Tests the Excel loader without a database:
  - the sample workbook (two sheets) gives the same lineage as the reference
  - messy exports (wrong stored used range, title rows, merged cells, different
    column order, hundreds of repeated rows, grouped rows needing fill-down) are read in full
  - the SQL calls go out in the right order, inside one transaction
    (pyodbc is replaced by a fake that records what it is asked to do)

    python tests/test_loader.py
"""
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "loader"))
sys.path.insert(0, HERE)
import lineage_reference as ref  # noqa: E402
import load_excel_to_sql as loader  # noqa: E402
from messy_fixtures import make_messy_workbooks  # noqa: E402
from sample_data import ROWS  # noqa: E402

XLSX = os.path.join(ROOT, "data", "cube_lineage_sample.xlsx")
CONFIG = json.load(open(os.path.join(ROOT, "loader", "loader_config.json"), encoding="utf-8"))
COLS = {"report": "Report", "cube": "Cube", "source_type": "Source Type", "server": "Server", "database": "Database"}


def lineage_of(rows):
    nodes, links, deps, labels = ref.build(rows)
    return ref.summarise(nodes, links, deps), links, labels


def test_sample_matches_reference():
    rows = loader.read_workbook(XLSX, CONFIG)
    assert lineage_of([r[1:] for r in rows]) == lineage_of(ROWS)
    print(f"  sample workbook: {len(rows)} rows from 2 sheets - matches reference")


def test_messy_exports():
    messy, grouped, messy_rows, grouped_rows = make_messy_workbooks()
    cfg = {"sheets": [{"sheet": "Lineage export", "columns": COLS}]}
    rows = loader.read_workbook(messy, cfg)
    assert len(rows) == len(messy_rows), (len(rows), len(messy_rows))
    assert lineage_of([r[1:] for r in rows]) == lineage_of(messy_rows)
    print(f"  messy export: all {len(messy_rows)} rows read (wrong used range, title row, merged cells) - matches reference")

    cfg = {"sheets": [{"sheet": "Grouped", "columns": COLS}]}
    rows = loader.read_workbook(grouped, cfg)
    assert lineage_of([r[1:] for r in rows]) != lineage_of(grouped_rows), "without fill-down links should be lost"
    cfg["sheets"][0]["fill_down_report"] = True
    rows = loader.read_workbook(grouped, cfg)
    assert lineage_of([r[1:] for r in rows]) == lineage_of(grouped_rows)
    print("  grouped export: fill-down restores every report link")


def test_missing_column_message():
    cfg = json.loads(json.dumps(CONFIG))
    cfg["sheets"][0]["columns"]["report"] = "Report Name"
    try:
        loader.read_workbook(XLSX, cfg)
    except loader.LoaderError as e:
        assert "Report Name" in str(e) and "header row" in str(e)
        print("  clear error for a missing column")
        return
    raise AssertionError("expected LoaderError")


def test_sql_calls_with_fake_pyodbc():
    calls = []

    class FakeCursor:
        description = None
        fast_executemany = False

        def execute(self, sql, *a):
            calls.append(("execute", sql))
            if sql.startswith("EXEC"):
                self.description = [("LoadID",), ("Nodes",)]

        def executemany(self, sql, rows):
            n_params = sql.count("?")
            assert all(len(r) == n_params for r in rows), "row width must match the INSERT"
            calls.append(("executemany", len(rows)))

        def fetchone(self):
            return (1, 20)

        def nextset(self):
            return False

    class FakeConn:
        def cursor(self):
            return FakeCursor()

        def commit(self):
            calls.append(("commit",))

        def rollback(self):
            calls.append(("rollback",))

        def close(self):
            calls.append(("close",))

    fake = types.ModuleType("pyodbc")
    fake.Error = Exception
    fake.connect = lambda cs, autocommit: (calls.append(("connect", cs, autocommit)) or FakeConn())
    sys.modules["pyodbc"] = fake

    rc = loader.main(["--excel", XLSX, "--server", "localhost", "--trust-server-certificate"])
    assert rc == 0
    kinds = [c[0] for c in calls]
    assert kinds == ["connect", "execute", "executemany", "execute", "commit", "close"], kinds
    assert calls[0][2] is False, "must not autocommit"
    assert "Trusted_Connection=yes" in calls[0][1] and "TrustServerCertificate=yes" in calls[0][1]
    assert calls[2][1] == len(ROWS)
    print("  SQL call order, row width and single transaction verified")


if __name__ == "__main__":
    test_sample_matches_reference()
    test_messy_exports()
    test_missing_column_message()
    test_sql_calls_with_fake_pyodbc()
    print("Loader tests: ALL PASS")
