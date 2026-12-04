"""
Tests the Excel loader without a database:
  - both workbook layouts give the same lineage as the reference data
  - the SQL calls go out in the right order, inside one transaction
    (pyodbc is replaced by a fake that records what it is asked to do)

    python tests/test_loader.py
"""
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "loader"))
import lineage_reference as ref  # noqa: E402
import load_excel_to_sql as loader  # noqa: E402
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


def test_missing_column_message():
    cfg = json.loads(json.dumps(CONFIG))
    cfg["two_sheet"]["report_columns"]["report"] = "Report Name"
    try:
        loader.read_workbook(XLSX, cfg)
    except loader.LoaderError as e:
        assert "Report Name" in str(e) and "Headers found" in str(e)
        print("  clear error for a missing column")
        return
    raise AssertionError("expected LoaderError")


def test_sql_calls_with_fake_pyodbc():
    calls = []

    class FakeCursor:
        description = None
        fast_executemany = False

        def execute(self, sql, *a):
            calls.append(("execute", sql.split()[0] + " " + sql.split()[1] if len(sql.split()) > 1 else sql))
            if sql.startswith("EXEC"):
                self.description = [("LoadID",), ("Cubes",)]

        def executemany(self, sql, rows):
            calls.append(("executemany", sql.split("(")[0].strip(), len(rows)))

        def fetchone(self):
            return (1, 15)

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
    print("  SQL call order and single transaction verified")


if __name__ == "__main__":
    test_layouts_match_reference()
    test_missing_column_message()
    test_sql_calls_with_fake_pyodbc()
    print("Loader tests: ALL PASS")
