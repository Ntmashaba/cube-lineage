"""
Builds two workbooks that mimic exports from reporting tools, used by the tests:

  messy_export.xlsx   title rows above the header, report names merged down each
                      group, every link repeated 30 times, and a wrong stored
                      "used range" (A1:E2) - the case that made earlier versions
                      read only the first data row
  grouped_export.xlsx report name only on the first row of each group (needs fill-down)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
import lineage_reference as ref  # noqa: E402
from sample_data import REPORT_CUBE  # noqa: E402


def make_messy_workbooks():
    """Two workbooks that mimic exports from reporting tools."""
    import random
    import re
    import tempfile
    import zipfile
    from openpyxl import Workbook

    random.seed(7)
    tmp = tempfile.mkdtemp()
    rows = sorted([r for r in REPORT_CUBE for _ in range(30)], key=lambda r: ref.clean(r[0]).lower())

    # (a) title rows, report names merged down each group, wrong <dimension>
    wb = Workbook()
    ws = wb.active
    ws.title = "Lineage export"
    ws["A1"] = "Report lineage export - generated 2026-12-01"
    ws.merge_cells("A1:E1")
    ws.append([])
    ws.append(["Report", "Source Type", "Server", "Database", "Cube"])
    start = 4
    i = 0
    while i < len(rows):
        j = i
        while j < len(rows) and ref.clean(rows[j][0]).lower() == ref.clean(rows[i][0]).lower():
            j += 1
        for k in range(i, j):
            ws.append(list(rows[k]))
        if j - i > 1:
            ws.merge_cells(start_row=start + i, start_column=1, end_row=start + j - 1, end_column=1)
        i = j
    good = os.path.join(tmp, "good.xlsx")
    wb.save(good)
    messy = os.path.join(tmp, "messy_export.xlsx")
    with zipfile.ZipFile(good) as zin, zipfile.ZipFile(messy, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = re.sub(rb'<dimension ref="[^"]+"/>', b'<dimension ref="A1:E2"/>', data)
            zout.writestr(item, data)

    # (b) grouped: report name only on the first row of its group, other cells blank
    wb = Workbook()
    ws = wb.active
    ws.title = "Grouped"
    ws.append(["Report", "Source Type", "Server", "Database", "Cube"])
    prev = None
    for r in rows:
        name = ref.clean(r[0]).lower()
        ws.append([r[0] if name != prev else None] + list(r[1:]))
        prev = name
    grouped = os.path.join(tmp, "grouped_export.xlsx")
    wb.save(grouped)
    return messy, grouped, len(rows)
