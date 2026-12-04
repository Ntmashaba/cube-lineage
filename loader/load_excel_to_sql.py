"""
Loads the lineage workbook into SQL Server.

Every sheet listed in loader_config.json holds rows of
    Report | Cube | Source Type | Server | Database
meaning: <Cube> reads from <Database> on <Server> (a <Source Type>), and if
Report is filled in, <Report> uses <Cube>. With no Database, the source is the
Source Type itself (e.g. all "File" rows -> one "File" source).

  1. Reads each sheet
     - the header row is found automatically (title rows above it are fine)
     - merged cells are un-merged (the value is copied into every cell)
     - the sheet's stored "used range" is ignored, so exports that record a
       wrong size (e.g. A1:E2 for 500 rows) are read in full
  2. Empties lineage.stg_Lineage and inserts the raw rows (repeats are fine)
  3. Runs lineage.usp_LoadFromStaging, which builds the model
  All in one transaction - if anything fails, nothing changes.

Examples (run from the repo root):

  # Check the workbook only, no database needed
  python loader/load_excel_to_sql.py --excel data/cube_lineage_sample.xlsx --dry-run

  # Windows authentication, local SQL Server
  python loader/load_excel_to_sql.py --excel data/cube_lineage_sample.xlsx --server localhost --database CubeLineage

  # SQL authentication (password read from the SQL_PASSWORD environment variable)
  python loader/load_excel_to_sql.py --excel my.xlsx --server myserver --database CubeLineage --user etl_user

  # Your own sheets / column names
  python loader/load_excel_to_sql.py --excel my.xlsx --config my_config.json --dry-run

Requires: Python 3.9+, `pip install -r loader/requirements.txt`,
and Microsoft "ODBC Driver 18 for SQL Server" (or 17 - see --driver).
"""
import argparse
import json
import os
import sys

from openpyxl import load_workbook

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ["report", "cube", "source_type", "server", "database"]


class LoaderError(Exception):
    pass


def norm_header(v):
    return " ".join(str(v).split()).lower() if v is not None else ""


def cell_text(v):
    """Excel cell -> text exactly as the staging table should receive it (None for blank)."""
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)          # 2024.0 -> "2024"
    s = str(v)
    return s if s.strip() else None


def blank(v):
    return v is None or not str(v).strip()


def sheet_rows(wb, sheet_name):
    """All rows of a sheet as lists, with merged cells filled in."""
    if sheet_name not in wb.sheetnames:
        raise LoaderError(f"Sheet '{sheet_name}' not found. Sheets in the workbook: {wb.sheetnames}")
    ws = wb[sheet_name]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    for rng in ws.merged_cells.ranges:
        top_left = rows[rng.min_row - 1][rng.min_col - 1] if rng.min_row - 1 < len(rows) else None
        for r in range(rng.min_row - 1, min(rng.max_row, len(rows))):
            row = rows[r]
            while len(row) < rng.max_col:
                row.append(None)
            for col in range(rng.min_col - 1, rng.max_col):
                row[col] = top_left
    return rows


def read_sheet(wb, sheet_name, column_map):
    """Returns a list of [report, cube, source_type, server, database]; unmapped columns are None."""
    rows = sheet_rows(wb, sheet_name)
    wanted = {f: norm_header(column_map.get(f, "")) for f in FIELDS}
    needed = [w for w in wanted.values() if w]
    if not (wanted["cube"] or (wanted["report"] and (wanted["database"] or wanted["source_type"]))):
        raise LoaderError(f"Sheet '{sheet_name}': map at least Cube, or Report and Source Type (or Database).")
    header_idx = None
    for i, row in enumerate(rows[:30]):            # header = first of the top 30 rows with every mapped name
        names = {norm_header(v) for v in row}
        if all(w in names for w in needed):
            header_idx = i
            break
    if header_idx is None:
        first = next((r for r in rows if any(not blank(v) for v in r)), [])
        raise LoaderError(
            f"Could not find a header row on sheet '{sheet_name}' containing all of "
            f"{[column_map[f] for f in FIELDS if wanted[f]]}. First non-empty row: {[v for v in first if v is not None]}")
    header = [norm_header(v) for v in rows[header_idx]]
    positions = [header.index(wanted[f]) if wanted[f] else None for f in FIELDS]
    out = []
    for row in rows[header_idx + 1:]:
        vals = [cell_text(row[i]) if i is not None and i < len(row) else None for i in positions]
        if any(v is not None for v in vals):
            out.append(vals)
    return out


def fill_down(rows, col):
    prev = None
    for r in rows:
        if prev is not None and blank(r[col]):
            r[col] = prev[col]
        prev = r


def read_workbook(path, config):
    """Returns a list of (sheet, report, cube, source_type, server, database)."""
    if not os.path.exists(path):
        raise LoaderError(f"Excel file not found: {path}")
    if not config.get("sheets"):
        raise LoaderError("The config has no 'sheets' list.")
    # Not read-only mode: read-only mode trusts the stored used range and can't see merged cells.
    wb = load_workbook(path, data_only=True)
    try:
        out = []
        for s in config["sheets"]:
            rows = read_sheet(wb, s["sheet"], s["columns"])
            if s.get("fill_down_report"):
                fill_down(rows, 0)
            if s.get("fill_down_cube"):
                fill_down(rows, 1)
            out += [(s["sheet"], *r) for r in rows]
        return out
    finally:
        wb.close()


def describe(rows):
    # (sheet, report, cube, source_type, server, database): used when it has a Cube,
    # or a Report with a Database or at least a Source Type (no Database = grouped under the type)
    usable = [r for r in rows if not blank(r[2]) or (not blank(r[1]) and (not blank(r[5]) or not blank(r[3])))]
    distinct = {tuple((v or "").strip().lower() for v in r[1:]) for r in usable}
    return len(rows), len(usable), len(distinct)


def connection_string(args):
    parts = [f"DRIVER={{{args.driver}}}", f"SERVER={args.server}", f"DATABASE={args.database}"]
    if args.user:
        pwd = os.environ.get("SQL_PASSWORD")
        if pwd is None:
            import getpass
            pwd = getpass.getpass(f"Password for {args.user}: ")
        parts += [f"UID={args.user}", f"PWD={pwd}"]
    else:
        parts.append("Trusted_Connection=yes")
    if args.trust_server_certificate:
        parts.append("TrustServerCertificate=yes")
    return ";".join(parts) + ";"


def load_to_sql(args, rows):
    try:
        import pyodbc
    except ImportError:
        raise LoaderError("pyodbc is not installed. Run: pip install -r loader/requirements.txt")
    try:
        conn = pyodbc.connect(connection_string(args), autocommit=False)
    except pyodbc.Error as e:
        msg = str(e)
        hint = ""
        if "certificate" in msg.lower() or "SSL" in msg:
            hint = "\nHint: for a local/dev server with a self-signed certificate add --trust-server-certificate"
        elif "Data source name not found" in msg or "IM002" in msg:
            hint = (f"\nHint: ODBC driver '{args.driver}' is not installed. Install 'ODBC Driver 18 for SQL Server' "
                    "or pass --driver \"ODBC Driver 17 for SQL Server\"")
        raise LoaderError(f"Could not connect: {msg}{hint}")
    try:
        cur = conn.cursor()
        cur.fast_executemany = True
        cur.execute("DELETE FROM lineage.stg_Lineage;")
        if rows:
            cur.executemany(
                "INSERT INTO lineage.stg_Lineage (SheetName, ReportName, CubeName, SourceType, ServerName, DatabaseName) "
                "VALUES (?,?,?,?,?,?)", rows)
        cur.execute("EXEC lineage.usp_LoadFromStaging @ClearStaging = 1;")
        result = None
        while True:                      # skip to the procedure's summary result set
            if cur.description:
                cols = [d[0] for d in cur.description]
                result = dict(zip(cols, cur.fetchone()))
            if not cur.nextset():
                break
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main(argv=None):
    p = argparse.ArgumentParser(description="Load the lineage workbook into SQL Server.")
    p.add_argument("--excel", required=True, help="Path to the .xlsx workbook")
    p.add_argument("--config", default=os.path.join(HERE, "loader_config.json"), help="Sheet/column mapping JSON")
    p.add_argument("--server", help="SQL Server instance, e.g. localhost or MYSERVER\\SQL2022")
    p.add_argument("--database", default="CubeLineage")
    p.add_argument("--user", help="SQL login (omit for Windows authentication). Password from SQL_PASSWORD env var or prompt")
    p.add_argument("--driver", default="ODBC Driver 18 for SQL Server")
    p.add_argument("--trust-server-certificate", action="store_true",
                   help="Accept a self-signed server certificate (typical for local/dev servers)")
    p.add_argument("--dry-run", action="store_true", help="Read and validate the workbook only")
    args = p.parse_args(argv)
    try:
        with open(args.config, encoding="utf-8") as f:
            config = json.load(f)
        rows = read_workbook(args.excel, config)
        n, usable, distinct = describe(rows)
        print(f"Read {n} rows from {len(config['sheets'])} sheet(s): {usable} usable, {distinct} distinct.")
        if args.dry_run:
            print("Dry run - nothing written.")
            return 0
        if not args.server:
            raise LoaderError("--server is required unless --dry-run is used.")
        result = load_to_sql(args, rows)
        print("Load complete:", ", ".join(f"{k}={v}" for k, v in (result or {}).items()))
        return 0
    except LoaderError as e:
        print("ERROR:", e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
