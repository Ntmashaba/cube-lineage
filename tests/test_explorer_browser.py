"""
End-to-end test of html-explorer/lineage-explorer.html in a real Chrome/Chromium,
opened straight from disk (file://) exactly as a user would.

Checks: loading through the file picker, sheet/column detection, the "which
Source Types are cubes" choice, every node's numbers and every report's
dependencies against the Python reference, the Source Type filter (e.g. only the
SQL databases each report ultimately reads, through the cubes), messy and grouped
exports, the built-in sample, clicking around, the overview, and no console errors.

    pip install playwright openpyxl && python -m playwright install chromium
    python tests/test_explorer_browser.py [--chrome /path/to/chrome] [--shots out_dir]
"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import lineage_reference as ref  # noqa: E402
from messy_fixtures import make_messy_workbooks  # noqa: E402
from sample_data import REPORT_ROWS, ROWS  # noqa: E402

HTML = os.path.join(ROOT, "html-explorer", "lineage-explorer.html")
XLSX = os.path.join(ROOT, "data", "cube_lineage_sample.xlsx")
COLS = ["DirectUpstream", "TotalUpstream", "DirectDownstream", "TotalDownstream",
        "DirectReports", "ImpactedReports", "InCycle"]
SEP = "␟"
SQL = "sql server database"


def expected(rows=ROWS, patterns=ref.CUBE_TYPE_PATTERNS):
    nodes, links, deps, labels = ref.build(rows, patterns)
    s = ref.summarise(nodes, links, deps)
    return {SEP.join(k): {c: v[c] for c in COLS} for k, v in s.items()}


def expected_sources(rows=ROWS, types=None):
    nodes, links, deps, labels = ref.build(rows)
    rs = ref.report_sources(links, deps, labels, types)
    return {r: sorted([SEP.join(k), d] for k, d in v.items()) for r, v in rs.items()}


def check_summary(page, label, want):
    got = page.evaluate("window.__lineage.summary()")
    assert set(got) == set(want), f"{label}: node keys differ\n{sorted(set(got) ^ set(want))}"
    bad = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
    assert not bad, f"{label}: numbers differ {bad}"
    print(f"  {label}: all {len(want)} nodes match the reference numbers")


def check_sources(page, label, want):
    got = {r: sorted(v) for r, v in page.evaluate("window.__lineage.reportSources()").items()}
    bad = {r: (got.get(r), want[r]) for r in want if got.get(r) != want[r]}
    assert not bad and set(got) == set(want), f"{label}: report sources differ {bad}"
    print(f"  {label}: every report's dependencies match the reference")


def open_and_build(browser, path, errors, viewport=(1500, 900), before_build=None):
    page = browser.new_page(viewport={"width": viewport[0], "height": viewport[1]})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type in ("error", "warning") else None)
    page.goto("file://" + HTML)
    if path == "sample":
        page.click("#btnSample")
    else:
        page.set_input_files("#fileInput", path)
    page.wait_for_selector("#mapping:not(.hidden)")
    if before_build:
        before_build(page)
    page.click("#btnBuild")
    page.wait_for_selector("#explorer:not(.hidden)")
    page.wait_for_timeout(300)
    return page


def only_types(page, keys, box="#typeChips"):
    """Show exactly these source types (lower-case type keys)."""
    page.click("#btnAllTypes" if box == "#typeChips" else "#btnAllTypes2")
    for t in page.eval_on_selector_all(f"{box} input", "els => els.map(e => e.dataset.type)"):
        if t not in keys:
            page.uncheck(f'{box} input[data-type="{t}"]')


def cy_count(page, sel):
    return page.evaluate(f"window.__lineage.state.cy.elements('{sel}').length")


def test_levels_links_snapshots(browser, errors, shot):
    import tempfile
    ctx = browser.new_context(viewport={"width": 1500, "height": 900}, accept_downloads=True)
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type in ("error", "warning") else None)
    page.goto("file://" + HTML)
    page.set_input_files("#fileInput", XLSX)
    page.wait_for_selector("#mapping:not(.hidden)")
    page.click("#btnBuild")
    page.wait_for_selector("#explorer:not(.hidden)")

    # Levels: every arrow points up (source lower than what reads it), except inside a circular reference
    page.select_option("#optLayout", "levels")
    page.wait_for_timeout(300)
    bad = page.evaluate("""() => { const cy = window.__lineage.state.cy, out = [];
        cy.edges().forEach(e => { const s = e.source(), t = e.target();
          const same = s.parent().nonempty() && s.parent().id() === t.parent().id();
          if (!same && !(s.position('y') > t.position('y'))) out.push(e.id()); }); return out; }""")
    assert not bad, f"arrows not pointing up: {bad}"
    ys = page.evaluate("window.__lineage.levels()")
    by_name = {}
    for nid_, y in ys.items():
        by_name[nid_.split(SEP)[-1]] = y
    reports_y = max(y for k, y in ys.items() if k.startswith("r:"))
    cubes_y = min(y for k, y in ys.items() if k.startswith("c:"))
    assert reports_y < cubes_y, (reports_y, cubes_y)
    assert by_name["sales_staging_old"] == by_name["executivesummary"], "unused cube should sit on level 1"
    assert by_name["salesdw"] > by_name["sales"] > by_name["salesperformance"] > by_name["profitability"] > by_name["executivesummary"]
    groups = page.evaluate("window.__lineage.state.cy.nodes('.cyclegroup').map(g => g.children().length)")
    assert groups == [2], groups
    assert by_name["demandforecast"] == by_name["forecastadjustments"]
    print("  levels layout: reports on top, base sources at the bottom, every arrow points up, cycle boxed")
    shot(page, "8_levels.png")

    # Click a box: red = affected by a change, blue = what it's built on
    page.evaluate("""() => window.__lineage.state.cy.nodes('.cube').filter(n => n.data('label').startsWith('Sales\\n'))[0].emit('tap')""")
    n_imp = page.evaluate("window.__lineage.state.cy.nodes('.impact').length")
    n_feed = page.evaluate("window.__lineage.state.cy.nodes('.feeds').length")
    assert n_imp >= 9 and n_feed == 1, (n_imp, n_feed)
    assert "if sales changes" in page.inner_text("#details").lower()
    print(f"  clicking Sales highlights {n_imp} affected items (red) and its 1 source (blue)")
    shot(page, "9_impact.png")

    # Click an arrow: SalesDW -> Sales
    page.evaluate("""() => { const cy = window.__lineage.state.cy;
        cy.edges().filter(e => e.source().data('label').startsWith('SalesDW') && e.target().data('label').startsWith('Sales\\n'))[0].emit('tap'); }""")
    txt = page.inner_text("#details").lower()
    assert "sales reads from salesdw" in txt and "if salesdw changes" in txt and "“cubes” row 2" in txt and "“reports” rows 2, 4, 5" in txt, txt
    print("  clicking an arrow explains it: direction, impact and the workbook rows behind it")
    shot(page, "10_arrow.png")
    page.evaluate("""() => { const cy = window.__lineage.state.cy;
        cy.edges().filter(e => e.target().data('label') === 'Board Pack')[0].emit('tap'); }""")
    txt = page.inner_text("#details").lower()
    assert "board pack uses executivesummary" in txt and "“reports” row 16" in txt, txt
    # an arrow through hidden types
    only_types(page, [SQL])
    page.evaluate("""() => { const cy = window.__lineage.state.cy;
        cy.edges().filter(e => e.target().data('label') === 'Board Pack' && e.source().data('label').startsWith('HRDB'))[0].emit('tap'); }""")
    txt = page.inner_text("#details").lower()
    assert "through hidden types" in txt and "board pack uses executivesummary" in txt and "if hrdb changes" in txt, txt
    print("  dashed arrows explain the hidden path (HRDB → Headcount → ExecutiveSummary → Board Pack)")
    shot(page, "11_arrow_hidden.png")

    # Save a snapshot, open it, save a snapshot of the snapshot
    tmp = tempfile.mkdtemp()
    want = expected()
    for gen in (1, 2):
        page.click("#btnSave")
        page.fill("#snapTitle", f"December review {gen}")
        page.fill("#snapNote", "Prepared for the data team")
        with page.expect_download() as dl:
            page.click("#btnSaveGo")
        path = os.path.join(tmp, f"snap{gen}.html")
        dl.value.save_as(path)
        snap = ctx.new_page()
        snap.on("pageerror", lambda e: errors.append(f"pageerror(snapshot): {e}"))
        snap.goto("file://" + path)
        snap.wait_for_selector("#explorer:not(.hidden)")
        check_summary(snap, f"snapshot {gen} opens with no workbook", want)
        bar = snap.inner_text("#snapBar")
        assert f"December review {gen}" in bar and "cube_lineage_sample.xlsx" in bar, bar
        assert snap.evaluate("document.title").startswith(f"Lineage snapshot – December review {gen}")
        assert snap.eval_on_selector("#optLayout", "e => e.value") == "levels"
        assert snap.evaluate("[...window.__lineage.state.shownTypes]") == [SQL], "view state restored"
        if gen == 1:
            shot(snap, "12_snapshot.png")
        page = snap
    print("  snapshot saved, reopened with no workbook (view and filters restored), and re-saved from a snapshot")

    # Reopen the last workbook from browser storage
    fresh = ctx.new_page()
    fresh.goto("file://" + HTML)
    assert "cube_lineage_sample.xlsx" in fresh.inner_text("#reopenBox")
    fresh.click("#btnReopen")
    fresh.wait_for_selector("#explorer:not(.hidden)")
    check_summary(fresh, "reopen last workbook from this browser", want)
    ctx.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", default=None)
    ap.add_argument("--shots", default=None)
    a = ap.parse_args()
    shots = a.shots
    if shots:
        os.makedirs(shots, exist_ok=True)
    shot = (lambda page, name, full=False: page.screenshot(path=os.path.join(shots, name), full_page=full)) if shots else (lambda *x, **y: None)
    errors = []

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=a.chrome) if a.chrome else p.chromium.launch()

        # 1. Sample workbook through the real file input: both sheets and all columns detected
        def check_mapping(page):
            cards = page.eval_on_selector_all("#sheetCards .card", "els => els.map(e => [e.dataset.sheet, e.querySelector('[data-f=__use]').checked])")
            assert dict(cards) == {"README": False, "Reports": True, "Cubes": True}, cards
            for sheet in ("Reports", "Cubes"):
                card = f'#sheetCards .card[data-sheet="{sheet}"]'
                vals = {f: page.eval_on_selector(f'{card} select[data-f="{f}"]', "e => e.value")
                        for f in ("report", "cube", "source_type", "server", "database")}
                assert vals == {"report": "Report", "cube": "Cube", "source_type": "Source Type", "server": "Server", "database": "Database"}, vals
            ticked = page.eval_on_selector_all("#cubeTypes input", "els => els.filter(e => e.checked).map(e => e.dataset.t)")
            assert ticked == ["analysis services"], ticked
            shot(page, "1_mapping.png", True)
        page = open_and_build(browser, XLSX, errors, before_build=check_mapping)
        print("  sheets, columns and cube types detected correctly")
        check_summary(page, "sample workbook", expected())
        check_sources(page, "sample workbook", expected_sources())
        assert page.evaluate("!!window.cytoscapeDagre")
        shot(page, "2_whole_map.png")

        # 2. Rows with no Database are grouped under their Source Type, nothing is lost
        page.click('#viewSwitch button[data-view="overview"]')
        notes = page.inner_text("#dataNotes")
        skipped_row = len(REPORT_ROWS) + 1
        assert "grouped under their Source Type: File (3 rows), SharePoint list (1 row)" in notes, notes
        assert f"1 row skipped" in notes and f"“Reports” row {skipped_row}" in notes, notes
        page.click('#viewSwitch button[data-view="explorer"]')
        page.click("#tabReport")
        page.fill("#search", "finance pack")
        page.click("#list .item[data-key]")
        txt = page.inner_text("#details").lower()
        assert "file" in txt and "fs-01, fs-02" in txt, txt
        page.fill("#search", "")
        page.click("#tabCube")
        page.click("#btnAll")
        print("  rows with no Database kept, grouped as 'File' / 'SharePoint list'; the skipped row is listed")

        # 3. Source Type filter: only SQL Server databases -> what each report ultimately reads
        only_types(page, [SQL])
        check_sources(page, "filter = SQL Server database only", expected_sources(types=[SQL]))
        n_nodes = cy_count(page, "node.cube")
        assert n_nodes == 5, n_nodes
        assert cy_count(page, "edge.indirect") > 0
        print(f"  whole map with only SQL databases: {n_nodes} databases, reports linked by dashed 'through cubes' edges")
        shot(page, "3_sql_only_map.png")
        page.click("#tabReport")
        page.fill("#search", "board pack")
        page.click("#list .item[data-key]")
        txt = page.inner_text("#details").lower()
        assert "depends on (shown types) (5)" in txt and "counting only" in txt, txt
        assert cy_count(page, "node.cube") == 5
        print("  Board Pack with SQL only: its 5 SQL databases, reached through the cubes")
        shot(page, "4_board_pack_sql.png")
        page.click('#viewSwitch button[data-view="overview"]')
        page.click('[data-ov="rsrc"]')
        n_rows = page.eval_on_selector_all("#ovTable tr", "els => els.length") - 1
        want_rows = sum(len(v) for v in expected_sources(types=[SQL]).values())
        assert n_rows == want_rows, (n_rows, want_rows)
        print(f"  overview 'Report → sources' with SQL only: {n_rows} rows, as expected")
        shot(page, "5_report_sources.png", True)
        page.click("#btnAllTypes2")                       # the filter can be changed from the overview too
        assert page.eval_on_selector_all("#ovTable tr", "els => els.length") - 1 == sum(len(v) for v in expected_sources().values())
        page.click('#viewSwitch button[data-view="explorer"]')

        # 4. Only cubes
        only_types(page, ["analysis services"])
        check_sources(page, "filter = cubes only", expected_sources(types=["Analysis Services"]))
        page.click("#btnAllTypes")

        # 4. Cube details, double-tap, cycles
        page.click("#tabCube")
        page.fill("#search", "profitab")
        page.click("#list .item[data-key]")
        txt = page.inner_text("#details").lower()
        assert "reads from (3)" in txt and "read by (1)" in txt and "used in reports (2)" in txt, txt
        page.evaluate("""() => { const cy = window.__lineage.state.cy;
            const n = cy.nodes().filter(x => x.data('label').startsWith('SalesPerformance'))[0]; n.emit('tap'); n.emit('tap'); }""")
        page.wait_for_timeout(150)
        assert page.evaluate("window.__lineage.state.focus.key").endswith("salesperformance")
        page.fill("#search", "")
        page.select_option("#listFilter", "cycle")
        assert page.eval_on_selector_all("#list .item[data-key]", "els => els.length") == 2
        page.click("#list .item[data-key]")
        assert "circular reference" in page.inner_text("#details").lower()
        assert cy_count(page, "edge.cycle") == 2
        print("  details, double-tap re-centre and circular references work")
        page.close()

        # 5. If no type counted as a cube, Analysis Services rows become separate sources
        def untick_cube_types(page):
            page.uncheck('#cubeTypes input[data-t="analysis services"]')
        page = open_and_build(browser, XLSX, errors, before_build=untick_cube_types)
        check_summary(page, "no Source Type treated as a cube", expected(patterns=[]))
        page.close()

        # 6. Messy single-sheet export and grouped export
        messy, grouped, messy_rows, grouped_rows = make_messy_workbooks()
        def check_messy(page):
            assert page.eval_on_selector('input[data-f="__header"]', "e => e.value") == "3"
            stats = page.inner_text("#sheetCards .rowstats")
            assert f"{len(messy_rows)} rows read" in stats, stats
            shot(page, "6_messy_mapping.png")
        page = open_and_build(browser, messy, errors, before_build=check_messy)
        check_summary(page, f"messy export ({len(messy_rows)} rows, wrong used range, merged cells)", expected(messy_rows))
        page.close()
        def tick_fill(page):
            page.check('input[data-f="__fillReport"]')
        page = open_and_build(browser, grouped, errors, before_build=tick_fill)
        check_summary(page, "grouped export with fill-down", expected(grouped_rows))
        page.close()

        # 7. Levels layout, impact highlight, arrow details, snapshots, reopen
        test_levels_links_snapshots(browser, errors, shot)

        # 8. Built-in sample, and a phone-sized screen
        page = open_and_build(browser, "sample", errors, viewport=(400, 850))
        check_summary(page, "built-in sample on a phone-sized screen", expected())
        shot(page, "7_phone.png", True)
        browser.close()

    if errors:
        print("Browser errors/warnings:\n  " + "\n  ".join(errors))
        sys.exit(1)
    print("Explorer browser tests: ALL PASS (no console errors)")


if __name__ == "__main__":
    main()
