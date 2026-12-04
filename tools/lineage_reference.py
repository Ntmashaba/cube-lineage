"""
Reference implementation of the lineage rules, in plain Python.

The SQL (load procedure + views), the Python loader and the HTML explorer all
implement these rules; the tests compare them against this module, and
tools/generate_sample.py uses it to write the expected answers into
sql/05_verify_sample.sql.

INPUT: rows of   Report | Cube | Source Type | Server | Database
  - Cube + Database ........ the cube reads from that database (its data source)
  - Report + Cube .......... the report uses the cube
  - Report, no Cube ........ the report reads the database directly
  - no Database ............. the source is the Source Type itself, grouped: every
                              "File" source with no database becomes ONE node "File"
                              (same for SharePoint, Excel, ...). The exception: a row
                              with a Cube whose Source Type is a cube type and no
                              Database just says the report uses the cube.
  - rows with no Cube and no Report are skipped (nothing to link)

NODES ("sources"):
  - a cube ................. identified by its name alone (rows don't say where it lives)
  - a cube-type source ..... Source Type looks like a cube (Analysis Services, SSAS,
                             Tabular, OLAP, cube...): the Database value is the NAME of
                             a cube, so it is the same node as that cube
  - a blank Source Type .... treated as a cube when the Database value matches a cube name
  - any other source ....... identified by Source Type + Server + Database
  - a grouped source ....... identified by Source Type alone (kind "group")
  Reports are separate: a report called "Sales" is never the cube "Sales".
  Names are compared case-insensitively after cleaning.

COUNTS (for a node N):
  Upstream / Downstream ... what N reads from / what reads from N (direct, and all levels)
  DirectReports ........... reports that use N itself
  ImpactedReports ......... reports that use N or anything downstream of N
  InCycle ................. N can reach itself through "reads from" links

TYPE FILTER: choosing types (e.g. only "SQL Server database") keeps the lineage
walk going THROUGH hidden types and only reports nodes of the chosen types.
"""
from collections import Counter, defaultdict, deque

CUBE_TYPE_PATTERNS = ["analysis", "ssas", "tabular", "olap", "cube"]
DEFAULT_CUBE_LABEL = "Analysis Services"
_WS = str.maketrans({"\t": " ", "\n": " ", "\r": " ", " ": " "})


def clean(v):
    """Tabs / line breaks / non-breaking spaces become spaces, then trim.
    Same rule as lineage.fn_Clean (SQL), the loader and clean() in the HTML."""
    if v is None:
        return ""
    return str(v).translate(_WS).strip(" ")


def low(v):
    return clean(v).lower()


def is_cube_type(t, patterns=CUBE_TYPE_PATTERNS):
    t = low(t)
    return bool(t) and any(p in t for p in patterns)


def cube_key(name):
    return ("cube", "", "", low(name))


def build(rows, patterns=CUBE_TYPE_PATTERNS):
    """rows: (report, cube, source_type, server, database).
    Returns (nodes, report_links, deps, labels):
      nodes        set of keys (kind, type, server, name) - all lower-case
      report_links set of (report_key, node_key)
      deps         set of (node_key, source_node_key)  - node reads from source
      labels       dict node_key -> display type label"""
    cube_names = {low(c) for _, c, _, _, _ in rows if low(c)}

    # display label for cubes: the most common cube-like Source Type in the data
    counts, first_seen = Counter(), {}
    for _, _, t, _, d in rows:
        if low(d) and is_cube_type(t, patterns):
            counts[low(t)] += 1
            first_seen.setdefault(low(t), clean(t))
    cube_label = (first_seen[sorted(counts, key=lambda k: (-counts[k], k))[0]]
                  if counts else DEFAULT_CUBE_LABEL)
    type_display = {}
    for _, _, t, _, _ in rows:
        if low(t):
            type_display.setdefault(low(t), clean(t))

    def source_key(t, s, d, has_cube):
        if not low(d):
            if not low(t) or (has_cube and is_cube_type(t, patterns)):
                return None
            return ("group", low(t), "", "")          # no database: group under the Source Type
        if is_cube_type(t, patterns) or (not low(t) and low(d) in cube_names):
            return cube_key(d)
        return ("source", low(t), low(s), low(d))

    nodes, links, deps = set(), set(), set()
    for r, c, t, s, d in rows:
        rk, has_cube = low(r), bool(low(c))
        src = source_key(t, s, d, has_cube)
        if has_cube:
            ck = cube_key(c)
            nodes.add(ck)
            if rk:
                links.add((rk, ck))
            if src:
                nodes.add(src)
                if src != ck:                 # a cube reading from itself is ignored
                    deps.add((ck, src))
        elif rk and src:
            nodes.add(src)
            links.add((rk, src))

    labels = {n: (cube_label if n[0] == "cube" else type_display.get(n[1], "")) for n in nodes}
    return nodes, links, deps, labels


def closure(start, edges):
    """All nodes reachable from start with shortest depth. Start itself only appears if on a cycle."""
    seen = {}
    q = deque([(n, 1) for n in edges.get(start, ())])
    while q:
        n, depth = q.popleft()
        if n in seen:
            continue
        seen[n] = depth
        for m in edges.get(n, ()):
            if m not in seen:
                q.append((m, depth + 1))
    return seen


def summarise(nodes, report_links, deps):
    reads_from, read_by, reports_of = defaultdict(set), defaultdict(set), defaultdict(set)
    for c, src in deps:
        reads_from[c].add(src)
        read_by[src].add(c)
    for r, c in report_links:
        reports_of[c].add(r)
    out = {}
    for n in sorted(nodes):
        up, down = closure(n, reads_from), closure(n, read_by)
        in_cycle = n in up
        up.pop(n, None)
        down.pop(n, None)
        impacted = set(reports_of[n])
        for d in down:
            impacted |= reports_of[d]
        out[n] = dict(
            DirectUpstream=len(reads_from[n]), TotalUpstream=len(up),
            DirectDownstream=len(read_by[n]), TotalDownstream=len(down),
            DirectReports=len(reports_of[n]), ImpactedReports=len(impacted),
            InCycle=int(in_cycle), upstream=up, downstream=down,
        )
    return out


def report_sources(report_links, deps, labels, types=None):
    """report -> {node: depth} for every node the report depends on (depth 0 = used directly),
    optionally only nodes whose type label is in `types` (walk still passes through other types)."""
    reads_from = defaultdict(set)
    for c, src in deps:
        reads_from[c].add(src)
    direct = defaultdict(set)
    for r, n in report_links:
        direct[r].add(n)
    wanted = None if types is None else {t.lower() for t in types}
    out = {}
    for r in sorted(direct):
        found = {n: 0 for n in direct[r]}
        for n in direct[r]:
            for u, d in closure(n, reads_from).items():
                if u not in found or found[u] > d:
                    found[u] = d
        if wanted is not None:
            found = {n: d for n, d in found.items() if labels[n].lower() in wanted}
        out[r] = found
    return out


def report_summary(report_links, deps):
    rs = report_sources(report_links, deps, labels=None)
    return {r: dict(DirectCubes=sum(1 for d in v.values() if d == 0), TotalCubes=len(v)) for r, v in rs.items()}
