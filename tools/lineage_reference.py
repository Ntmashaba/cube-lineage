"""
Reference implementation of the lineage rules, in plain Python.

The SQL (load procedure + views) and the HTML explorer implement the same rules;
the tests compare both against this module, and tools/generate_sample.py uses it
to write the expected answers into sql/05_verify_sample.sql.

Identity of a source ("cube" in the code): Type + Server + Database + Cube,
compared case-insensitively after cleaning. Cube may be blank (whole-database
sources); Cube and Database may not both be blank.

Blank Type: if every typed mention of the same Server + Database + Cube uses one
single type, the blank is filled with that type; otherwise it stays blank.

Definitions (for a given source C):
  Upstream   - sources C reads from, directly or through other sources
  Downstream - sources that read from C, directly or indirectly
  DirectReports   - reports that use C itself
  ImpactedReports - reports that use C or any downstream source of C
  InCycle    - C can reach itself by following "reads from" links
"""
from collections import defaultdict, deque

_WS = str.maketrans({"\t": " ", "\n": " ", "\r": " ", " ": " "})


def clean(v):
    """Same rule as lineage.fn_Clean (SQL), the loader and clean() in the HTML:
    tabs / line breaks / non-breaking spaces become spaces, then trim."""
    if v is None:
        return ""
    return str(v).translate(_WS).strip(" ")


def _sdc(s, d, c):
    return (clean(s).lower(), clean(d).lower(), clean(c).lower())


def _valid(d, c):
    return clean(d) != "" or clean(c) != ""


def key_function(report_rows, dep_rows):
    """Returns key(type, server, db, cube) -> (type, server, db, cube), lower-case, with blank types resolved."""
    types = defaultdict(set)
    for r, t, s, d, c in report_rows:
        if clean(r) and _valid(d, c) and clean(t):
            types[_sdc(s, d, c)].add(clean(t).lower())
    for t, s, d, c, st, ss, sd, sc in dep_rows:
        if _valid(d, c) and _valid(sd, sc):
            if clean(t):
                types[_sdc(s, d, c)].add(clean(t).lower())
            if clean(st):
                types[_sdc(ss, sd, sc)].add(clean(st).lower())

    def key(t, s, d, c):
        sdc = _sdc(s, d, c)
        t = clean(t).lower()
        if not t and len(types.get(sdc, ())) == 1:
            t = next(iter(types[sdc]))
        return (t,) + sdc
    return key


def build(report_rows, dep_rows):
    """report_rows: (report, type, server, db, cube)
       dep_rows:    (type, server, db, cube, src_type, src_server, src_db, src_cube)
       Returns (cubes, report_links, deps); a cube key is (type, server, db, cube), all lower-case."""
    key = key_function(report_rows, dep_rows)
    valid = _valid

    cubes, report_links, deps = set(), set(), set()
    for r, t, s, d, c in report_rows:
        if not clean(r) or not valid(d, c):
            continue
        k = key(t, s, d, c)
        cubes.add(k)
        report_links.add((clean(r).lower(), k))
    for t, s, d, c, st, ss, sd, sc in dep_rows:
        if not valid(d, c) or not valid(sd, sc):
            continue
        k, src = key(t, s, d, c), key(st, ss, sd, sc)
        cubes.update((k, src))
        if k != src:                      # something reading from itself is ignored
            deps.add((k, src))
    return cubes, report_links, deps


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


def summarise(cubes, report_links, deps):
    reads_from, read_by, reports_of = defaultdict(set), defaultdict(set), defaultdict(set)
    for c, src in deps:
        reads_from[c].add(src)
        read_by[src].add(c)
    for r, c in report_links:
        reports_of[c].add(r)

    out = {}
    for c in sorted(cubes):
        up, down = closure(c, reads_from), closure(c, read_by)
        in_cycle = c in up
        up.pop(c, None)
        down.pop(c, None)
        impacted = set(reports_of[c])
        for d in down:
            impacted |= reports_of[d]
        out[c] = dict(
            DirectUpstream=len(reads_from[c]), TotalUpstream=len(up),
            DirectDownstream=len(read_by[c]), TotalDownstream=len(down),
            DirectReports=len(reports_of[c]), ImpactedReports=len(impacted),
            InCycle=int(in_cycle), upstream=up, downstream=down,
        )
    return out


def report_summary(report_links, deps):
    reads_from, direct = defaultdict(set), defaultdict(set)
    for c, src in deps:
        reads_from[c].add(src)
    for r, c in report_links:
        direct[r].add(c)
    out = {}
    for r in sorted(direct):
        allc = set(direct[r])
        for c in direct[r]:
            allc |= set(closure(c, reads_from))
        out[r] = dict(DirectCubes=len(direct[r]), TotalCubes=len(allc))
    return out
