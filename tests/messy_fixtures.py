"""
Builds two workbooks that mimic exports from reporting tools, used by the tests:

  messy_export.xlsx   ONE sheet holding both kinds of rows (report rows and technical
                      cube rows), with a title row above the header, columns in a
                      different order, report names merged down each group, every row
                      repeated 30 times, and a wrong stored "used range" (A1:E2) - the
                      case that made earlier versions read only the first data row
  grouped_export.xlsx report rows only, with the report name on the first row of each
                      group and blank below (needs "fill down")

make_messy_workbooks() returns (messy_path, grouped_path, messy_rows, grouped_rows),
where *_rows are the logical rows each file holds (for computing expected results).
"""
import os
import re
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
import lineage_reference as ref  # noqa: E402
from sample_data import CUBE_ROWS, REPORT_ROWS  # noqa: E402

MESSY_HEADERS = ["Report", "Source Type", "Server", "Database", "Cube"]   # deliberately not the sample order


def _reorder(r):
    report, cube, typ, server, db = r
    return [report or None, typ or None, server or None, db or None, cube or None]


def make_messy_workbooks():
    from openpyxl import Workbook

    tmp = tempfile.mkdtemp()
    report_rows = sorted([r for r in REPORT_ROWS for _ in range(30)], key=lambda r: ref.low(r[0]))
    cube_rows = [r for r in CUBE_ROWS for _ in range(30)]
    messy_rows = report_rows + cube_rows

    # (a) one sheet, title row, merged report names, wrong <dimension>
    wb = Workbook()
    ws = wb.active
    ws.title = "Lineage export"
    ws["A1"] = "Lineage export - generated 2026-12-01"
    ws.merge_cells("A1:E1")
    ws.append([])
    ws.append(MESSY_HEADERS)
    start = 4
    i = 0
    while i < len(report_rows):
        j = i
        while j < len(report_rows) and ref.low(report_rows[j][0]) == ref.low(report_rows[i][0]):
            j += 1
        for k in range(i, j):
            ws.append(_reorder(report_rows[k]))
        if j - i > 1:
            ws.merge_cells(start_row=start + i, start_column=1, end_row=start + j - 1, end_column=1)
        i = j
    for r in cube_rows:
        ws.append(_reorder(r))
    good = os.path.join(tmp, "good.xlsx")
    wb.save(good)
    messy = os.path.join(tmp, "messy_export.xlsx")
    with zipfile.ZipFile(good) as zin, zipfile.ZipFile(messy, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = re.sub(rb'<dimension ref="[^"]+"/>', b'<dimension ref="A1:E2"/>', data)
            zout.writestr(item, data)

    # (b) grouped report rows: name only on the first row of its group
    wb = Workbook()
    ws = wb.active
    ws.title = "Grouped"
    ws.append(MESSY_HEADERS)
    prev = None
    for r in report_rows:
        row = _reorder(r)
        if ref.low(r[0]) == prev:
            row[0] = None
        prev = ref.low(r[0])
        ws.append(row)
    grouped = os.path.join(tmp, "grouped_export.xlsx")
    wb.save(grouped)
    return messy, grouped, messy_rows, report_rows
