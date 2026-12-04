"""
End-to-end test of html-explorer/lineage-explorer.html in a real Chrome/Chromium,
opened straight from disk (file://) exactly as a user would.

Checks: file picker load, column auto-detection, the numbers for every cube
against the Python reference, the single-sheet layout, the built-in sample,
clicking around the graph, the overview, and that the page logs no errors.

    pip install playwright openpyxl && python -m playwright install chromium
    python tests/test_explorer_browser.py [--chrome /path/to/chrome] [--shots out_dir]
"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import lineage_reference as ref  # noqa: E402
from sample_data import CUBE_DEPENDENCY, REPORT_CUBE  # noqa: E402

HTML = os.path.join(ROOT, "html-explorer", "lineage-explorer.html")
XLSX = os.path.join(ROOT, "data", "cube_lineage_sample.xlsx")
COLS = ["DirectUpstream", "TotalUpstream", "DirectDownstream", "TotalDownstream",
        "DirectReports", "ImpactedReports", "InCycle"]


def expected():
    cubes, links, deps = ref.build(REPORT_CUBE, CUBE_DEPENDENCY)
    s = ref.summarise(cubes, links, deps)
    return {"␟".join(k): {c: v[c] for c in COLS} for k, v in s.items()}


def check_summary(page, label):
    got = page.evaluate("window.__lineage.summary()")
    want = expected()
    assert set(got) == set(want), f"{label}: cube keys differ\n{sorted(got)}\n{sorted(want)}"
    bad = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
    assert not bad, f"{label}: numbers differ {bad}"
    print(f"  {label}: all {len(want)} cubes match the reference numbers")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", default=None)
    ap.add_argument("--shots", default=None)
    a = ap.parse_args()
    shots = a.shots
    if shots:
        os.makedirs(shots, exist_ok=True)

    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=a.chrome) if a.chrome else p.chromium.launch()
        page = browser.new_page(viewport={"width": 1500, "height": 900})
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type in ("error", "warning") else None)
        page.goto("file://" + HTML)
        if shots:
            page.screenshot(path=os.path.join(shots, "1_landing.png"))

        # 1. Load the workbook through the real file input
        page.set_input_files("#fileInput", XLSX)
        page.wait_for_selector("#mapping:not(.hidden)")
        sel = lambda kind, f: page.eval_on_selector(f'select[data-kind="{kind}"][data-f="{f}"]', "e => e.value")
        assert sel("report", "__sheet") == "ReportCube", sel("report", "__sheet")
        assert sel("dep", "__sheet") == "CubeDependency", sel("dep", "__sheet")
        assert sel("report", "report") == "Report" and sel("dep", "source_cube") == "Source Cube"
        print("  columns auto-detected correctly")
        if shots:
            page.screenshot(path=os.path.join(shots, "2_mapping.png"))
        page.click("#btnBuild")
        page.wait_for_selector("#explorer:not(.hidden)")
        page.wait_for_timeout(400)
        check_summary(page, "two-sheet workbook")
        assert page.evaluate("!!window.cytoscapeDagre"), "dagre layout not loaded"
        n = page.evaluate("window.__lineage.state.cy.nodes().length")
        assert n > 5, n
        print(f"  graph rendered with dagre layout ({n} nodes for the first focus)")
        if shots:
            page.screenshot(path=os.path.join(shots, "3_graph_cube.png"))

        # 2. Focus a specific cube from the list (Profitability) and check the details panel
        page.fill("#search", "profitab")
        page.click("#list .item[data-key]")
        txt = page.inner_text("#details").lower()   # headings are upper-cased by CSS
        assert "profitability" in txt and "reads from (3)" in txt and "read by (1)" in txt and "used in reports (2)" in txt, txt
        print("  details panel shows the right direct links for Profitability")
        if shots:
            page.screenshot(path=os.path.join(shots, "4_profitability.png"))

        # 3. Double-tap a node to re-centre on it
        page.evaluate("""() => { const cy = window.__lineage.state.cy;
            const n = cy.nodes().filter(x => x.data('label').startsWith('SalesPerformance'))[0];
            n.emit('tap'); n.emit('tap'); }""")
        page.wait_for_timeout(200)
        f = page.evaluate("window.__lineage.state.focus")
        assert f["type"] == "cube" and f["key"].endswith("salesperformance"), f
        print("  double-tap re-centres the graph")

        # 4. Report focus with upstream on, then 'Expand'
        page.click("#tabReport")
        page.fill("#search", "board")
        page.click("#list .item[data-key]")
        page.wait_for_timeout(200)
        cubes_on_canvas = page.evaluate("window.__lineage.state.cy.nodes('.cube').length")
        assert cubes_on_canvas == 11, cubes_on_canvas  # Board Pack depends on 11 cubes in total
        print("  report focus shows all 11 cubes Board Pack depends on")
        if shots:
            page.screenshot(path=os.path.join(shots, "5_report_board_pack.png"))
        page.select_option("#optDepth", "1")
        assert page.evaluate("window.__lineage.state.cy.nodes('.cube').length") == 4  # ExecutiveSummary + its 3 sources
        page.select_option("#optDepth", "999")
        page.click("#btnExpand")
        page.click("#tabCube")
        page.fill("#search", "")

        # 5. Cycle cube
        page.select_option("#listFilter", "cycle")
        items = page.eval_on_selector_all("#list .item[data-key]", "els => els.length")
        assert items == 2, items
        page.click("#list .item[data-key]")
        assert "circular reference" in page.inner_text("#details").lower()
        assert page.evaluate("window.__lineage.state.cy.edges('.cycle').length") == 2
        print("  circular reference flagged in list, details and graph")
        if shots:
            page.screenshot(path=os.path.join(shots, "6_cycle.png"))
        page.select_option("#listFilter", "all")

        # 6. Overview + sorting
        page.click('#viewSwitch button[data-view="overview"]')
        notes = page.inner_text("#dataNotes")
        assert "duplicate" in notes and "Circular reference" in notes and "Sales" in notes, notes
        page.click('#ovTable th[data-col="Reports (impacted)"]')
        first = page.inner_text("#ovTable tr:nth-child(2) td:first-child")
        assert first == "Sales", first
        print("  overview: data notes present, sorting works (Sales has most impacted reports)")
        if shots:
            page.screenshot(path=os.path.join(shots, "7_overview.png"), full_page=True)

        # 7. Same data as one flat sheet
        page.click("#btnMapping")
        page.select_option('select[data-kind="report"][data-f="__sheet"]', "Flat (single sheet)")
        page.select_option('select[data-kind="dep"][data-f="__sheet"]', "Flat (single sheet)")
        page.click("#btnBuild")
        page.wait_for_selector("#explorer:not(.hidden)")
        check_summary(page, "single-sheet layout")

        # 8. Built-in sample button on a fresh page
        page2 = browser.new_page(viewport={"width": 1200, "height": 800})
        page2.on("pageerror", lambda e: errors.append(f"pageerror(sample): {e}"))
        page2.goto("file://" + HTML)
        page2.click("#btnSample")
        page2.click("#btnBuild")
        page2.wait_for_selector("#explorer:not(.hidden)")
        check_summary(page2, "built-in sample")

        # 9. Small screen still renders
        page3 = browser.new_page(viewport={"width": 400, "height": 850})
        page3.goto("file://" + HTML)
        page3.click("#btnSample")
        page3.click("#btnBuild")
        page3.wait_for_selector("#explorer:not(.hidden)")
        if shots:
            page3.screenshot(path=os.path.join(shots, "8_phone.png"), full_page=True)
        browser.close()

    if errors:
        print("Browser errors/warnings:\n  " + "\n  ".join(errors))
        sys.exit(1)
    print("Explorer browser tests: ALL PASS (no console errors)")


if __name__ == "__main__":
    main()
