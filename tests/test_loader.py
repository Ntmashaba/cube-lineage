"""
Tests the Excel loader without a database:
  - both workbook layouts give the same lineage as the reference data
  - messy exports (wrong stored used range, title rows, merged cells, hundreds of
    repeated rows, grouped rows needing fill-down) are read in full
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
from sample_data import CUBE_DEPENDENCY, REPORT_CUBE  # noqa: E402

XLSX = os.path.join(ROOT, "data", "cube_lineage_sample.xlsx")
CONFIG = json.load(open(os.path.join(ROOT, "loader", "loader_config.json"), encoding="utf-8"))


def lineage_of(report_rows, dep_rows):
    cubes, links, deps = ref.build(report_rows, dep_rows)
    return ref.summarise(cubes, links, deps)


def test_layouts_match_reference():
    expected = lineage_of(REPORT_CUBE, CUBE_DEPENDENCY)
    for layout in ("two-sheet", "flat"):
        cfg = dict(CONFIG, layout=layout)
        rc, dep = loader.read_workbook(XLSX, cfg)
        assert lineage_of(rc, dep) == expected, layout
        print(f"  layout {layout}: {len(rc)} report rows, {len(dep)} dependency rows - matches reference")


def test_messy_exports():
    messy, grouped, n_rows = make_messy_workbooks()
    expected = lineage_of(REPORT_CUBE, [])
    cfg = json.loads(json.dumps(CONFIG))
    cfg["two_sheet"]["report_sheet"] = "Lineage export"
    cfg["two_sheet"]["dependency_sheet"] = "Lineage export"
    cfg["two_sheet"]["dependency_columns"] = {"database": "Database", "source_database": "Database"}
    rc, _ = loader.read_workbook(messy, cfg)
    assert len(rc) == n_rows, (len(rc), n_rows)
    assert lineage_of(rc, []) == expected
    print(f"  messy export: all {n_rows} rows read (wrong used range, title rows, merged cells) - matches reference")

    cfg["two_sheet"]["report_sheet"] = cfg["two_sheet"]["dependency_sheet"] = "Grouped"
    rc, _ = loader.read_workbook(grouped, cfg)
    assert lineage_of(rc, []) != expected, "without fill-down the grouped export should lose links"
    cfg["two_sheet"]["report_fill_down"] = True
    rc, _ = loader.read_workbook(grouped, cfg)
    assert lineage_of(rc, []) == expected
    print("  grouped export: fill-down restores every report link")


def test_missing_column_message():
    cfg = json.loads(json.dumps(CONFIG))
    cfg["two_sheet"]["report_columns"]["report"] = "Report Name"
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
                self.description = [("LoadID",), ("Cubes",)]

        def executemany(self, sql, rows):
            n_params = sql.count("?")
            assert all(len(r) == n_params for r in rows), "row width must match the INSERT"
            calls.append(("executemany", sql.split("(")[0].strip(), len(rows)))

        def fetchone(self):
            return (1, 18)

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
    assert kinds == ["connect", "execute", "executemany", "executemany", "execute", "commit", "close"], kinds
    assert calls[0][2] is False, "must not autocommit"
    assert "Trusted_Connection=yes" in calls[0][1] and "TrustServerCertificate=yes" in calls[0][1]
    assert calls[2][2] == len(REPORT_CUBE) and calls[3][2] == len(CUBE_DEPENDENCY)
    print("  SQL call order, row widths and single transaction verified")


if __name__ == "__main__":
    test_layouts_match_reference()
    test_messy_exports()
    test_missing_column_message()
    test_sql_calls_with_fake_pyodbc()
    print("Loader tests: ALL PASS")
