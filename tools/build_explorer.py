"""
Builds html-explorer/lineage-explorer.html: one self-contained file with the
spreadsheet reader (SheetJS), the graph library (Cytoscape.js + dagre layout)
and the sample data inlined, so it works offline, from any folder, with no server.

You only need this if you change html-explorer/src/explorer.html.

    cd html-explorer && npm install && cd ..
    python tools/build_explorer.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from generate_sample import DEP_HEADERS, FLAT_HEADERS, RC_HEADERS  # noqa: E402
from sample_data import CUBE_DEPENDENCY, REPORT_CUBE  # noqa: E402

NM = os.path.join(ROOT, "html-explorer", "node_modules")
LIBS = {
    "/*__LIB_XLSX__*/": os.path.join(NM, "xlsx", "dist", "xlsx.full.min.js"),
    "/*__LIB_CYTOSCAPE__*/": os.path.join(NM, "cytoscape", "dist", "cytoscape.min.js"),
    "/*__LIB_CYTOSCAPE_DAGRE__*/": os.path.join(NM, "cytoscape-dagre", "dist", "cytoscape-dagre.min.js"),
}


def main():
    src = open(os.path.join(ROOT, "html-explorer", "src", "explorer.html"), encoding="utf-8").read()
    for marker, path in LIBS.items():
        if not os.path.exists(path):
            sys.exit(f"Missing {path}\nRun: cd html-explorer && npm install")
        code = open(path, encoding="utf-8").read().replace("</script", "<\\/script")
        assert marker in src, marker
        src = src.replace(marker, code)

    flat = [list(r) + ["", "", "", ""] for r in REPORT_CUBE] + [[""] + list(r) for r in CUBE_DEPENDENCY]
    sample = {
        "ReportCube": [RC_HEADERS] + [list(r) for r in REPORT_CUBE],
        "CubeDependency": [DEP_HEADERS] + [list(r) for r in CUBE_DEPENDENCY],
        "Flat (single sheet)": [FLAT_HEADERS] + flat,
    }
    src = src.replace("/*__SAMPLE__*/null", json.dumps(sample, ensure_ascii=False).replace("</", "<\\/"))

    out = os.path.join(ROOT, "html-explorer", "lineage-explorer.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(src)
    print(f"Built {out} ({os.path.getsize(out) / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
