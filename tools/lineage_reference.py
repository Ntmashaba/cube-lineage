"""
Reference implementation of the lineage rules, in plain Python.

The SQL views and the HTML explorer implement the same rules; the tests compare
all of them against this module, and tools/generate_sample.py uses it to write
the expected results into sql/05_verify_sample.sql.

Definitions (for a given cube C):
  Upstream   - cubes C reads from, directly or through other cubes ("refers to")
  Downstream - cubes that read from C, directly or indirectly ("referenced by")
  DirectReports   - reports that use C itself
  ImpactedReports - reports that use C or any downstream cube of C
  InCycle    - C can reach itself by following "reads from" links
"""
from collections import defaultdict, deque


_WS = str.maketrans({"\t": " ", "\n": " ", "\r": " ", "\u00a0": " "})


def clean(v):
    """Same rule as lineage.fn_Clean in SQL and clean() in the HTML explorer:
    tabs / line breaks / non-breaking spaces become spaces, then trim."""
    if v is None:
        return ""
    return str(v).translate(_WS).strip(" ")


def cube_key(server, database, cube):
    """Names are matched case-insensitively (SSAS object names are case-insensitive)."""
    return (clean(server).lower(), clean(database).lower(), clean(cube).lower())


def build(report_rows, dep_rows):
    """report_rows: (report, server, db, cube); dep_rows: (server, db, cube, src_server, src_db, src_cube)."""
    cubes = set()
    report_links = set()
    deps = set()
    for r, s, d, c in report_rows:
        r = clean(r).lower()
        k = cube_key(s, d, c)
        if not r or not k[2]:
            continue
        cubes.add(k)
        report_links.add((r, k))
    for s, d, c, ss, sd, sc in dep_rows:
        k, src = cube_key(s, d, c), cube_key(ss, sd, sc)
        if not k[2] or not src[2] or k == src:
            continue
        cubes.add(k)
        cubes.add(src)
        deps.add((k, src))
    return cubes, report_links, deps


def closure(start, edges):
    """All nodes reachable from start, with shortest depth. Start itself is only included if on a cycle."""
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


def summarise(cubes, report_links, deps):
    reads_from = defaultdict(set)
    read_by = defaultdict(set)
    for c, src in deps:
        reads_from[c].add(src)
        read_by[src].add(c)
    reports_of = defaultdict(set)
    for r, c in report_links:
        reports_of[c].add(r)

    out = {}
    for c in sorted(cubes):
        up = closure(c, reads_from)
        down = closure(c, read_by)
        in_cycle = c in up
        up.pop(c, None)
        down.pop(c, None)
        impacted = set(reports_of[c])
        for d in down:
            impacted |= reports_of[d]
        out[c] = dict(
            DirectUpstream=len(reads_from[c] - {c}),
            TotalUpstream=len(up),
            DirectDownstream=len(read_by[c] - {c}),
            TotalDownstream=len(down),
            DirectReports=len(reports_of[c]),
            ImpactedReports=len(impacted),
            InCycle=int(in_cycle),
            upstream=up,
            downstream=down,
        )
    return out


def report_summary(report_links, deps):
    """For each report: direct cubes and all cubes it depends on (direct + their upstream)."""
    reads_from = defaultdict(set)
    for c, src in deps:
        reads_from[c].add(src)
    direct = defaultdict(set)
    for r, c in report_links:
        direct[r].add(c)
    out = {}
    for r in sorted(direct):
        allc = set(direct[r])
        for c in direct[r]:
            allc |= set(closure(c, reads_from))
        out[r] = dict(DirectCubes=len(direct[r]), TotalCubes=len(allc))
    return out
