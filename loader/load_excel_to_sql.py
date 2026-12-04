"""
Loads the lineage workbook into SQL Server.

  1. Reads the sheets/columns named in loader_config.json
  2. Empties lineage.stg_ReportCube and lineage.stg_CubeDependency
  3. Inserts the raw rows
  4. Runs lineage.usp_LoadFromStaging (cleans, de-duplicates, rebuilds the model)
  All in one transaction - if anything fails, nothing changes.

Examples (run from the repo root):

  # Check the workbook only, no database needed
  python loader/load_excel_to_sql.py --excel data/cube_lineage_sample.xlsx --dry-run

  # Windows authentication, local SQL Server
  python loader/load_excel_to_sql.py --excel data/cube_lineage_sample.xlsx --server localhost --database CubeLineage

  # SQL authentication (password read from the SQL_PASSWORD environment variable)
  python loader/load_excel_to_sql.py --excel my.xlsx --server myserver --database CubeLineage --user etl_user

  # Your own sheet layout
  python loader/load_excel_to_sql.py --excel my.xlsx --config my_config.json --server localhost --dry-run

Requires: Python 3.9+, `pip install -r loader/requirements.txt`,
and Microsoft "ODBC Driver 18 for SQL Server" (or 17 - see --driver).
"""
import argparse
import json
import os
import sys

from openpyxl import load_workbook

HERE = os.path.dirname(os.path.abspath(__file__))

REPORT_FIELDS = ["report", "server", "database", "cube"]
DEP_FIELDS = ["server", "database", "cube", "source_server", "source_database", "source_cube"]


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


def read_sheet(wb, sheet_name, column_map, fields):
    """Returns a list of tuples in `fields` order. Unmapped ("") columns come back as None."""
    if sheet_name not in wb.sheetnames:
        raise LoaderError(f"Sheet '{sheet_name}' not found. Sheets in the workbook: {wb.sheetnames}")
    ws = wb[sheet_name]
    rows = ws.iter_rows(values_only=True)
    try:
        header = next(rows)
    except StopIteration:
        raise LoaderError(f"Sheet '{sheet_name}' is empty.")
    index = {norm_header(h): i for i, h in enumerate(header) if norm_header(h)}

    positions = []
    for f in fields:
        wanted = column_map.get(f, "")
        if not wanted:
            positions.append(None)
            continue
        i = index.get(norm_header(wanted))
        if i is None:
            raise LoaderError(
                f"Column '{wanted}' (for '{f}') not found on sheet '{sheet_name}'. "
                f"Headers found: {[h for h in header if h is not None]}"
            )
        positions.append(i)

    out = []
    for row in rows:
        vals = tuple(cell_text(row[i]) if i is not None and i < len(row) else None for i in positions)
        if any(v is not None for v in vals):
            out.append(vals)
    return out


def read_workbook(path, config):
    if not os.path.exists(path):
        raise LoaderError(f"Excel file not found: {path}")
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        layout = config.get("layout", "two-sheet")
        if layout == "two-sheet":
            c = config["two_sheet"]
            report_rows = read_sheet(wb, c["report_sheet"], c["report_columns"], REPORT_FIELDS)
            dep_rows = read_sheet(wb, c["dependency_sheet"], c["dependency_columns"], DEP_FIELDS)
        elif layout == "flat":
            c = config["flat"]
            allf = ["report", "server", "database", "cube", "source_server", "source_database", "source_cube"]
            rows = read_sheet(wb, c["sheet"], c["columns"], allf)
            # A flat row can carry a report link, a cube link, or both
            report_rows = [r[:4] for r in rows if r[0] is not None and r[3] is not None]
            dep_rows = [r[1:] for r in rows if r[3] is not None and r[6] is not None]
        else:
            raise LoaderError(f"Unknown layout '{layout}' in config (use 'two-sheet' or 'flat').")
    finally:
        wb.close()
    return report_rows, dep_rows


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


def load_to_sql(args, report_rows, dep_rows):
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
        cur.execute("DELETE FROM lineage.stg_ReportCube; DELETE FROM lineage.stg_CubeDependency;")
        if report_rows:
            cur.executemany(
                "INSERT INTO lineage.stg_ReportCube (ReportName, CubeServer, CubeDatabase, CubeName) VALUES (?,?,?,?)",
                report_rows)
        if dep_rows:
            cur.executemany(
                "INSERT INTO lineage.stg_CubeDependency "
                "(CubeServer, CubeDatabase, CubeName, SourceServer, SourceDatabase, SourceCube) VALUES (?,?,?,?,?,?)",
                dep_rows)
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
    p = argparse.ArgumentParser(description="Load the cube lineage workbook into SQL Server.")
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
        report_rows, dep_rows = read_workbook(args.excel, config)
        print(f"Read {len(report_rows)} report->cube rows and {len(dep_rows)} cube->source rows "
              f"(layout: {config.get('layout', 'two-sheet')}).")
        if args.dry_run:
            print("Dry run - nothing written.")
            return 0
        if not args.server:
            raise LoaderError("--server is required unless --dry-run is used.")
        result = load_to_sql(args, report_rows, dep_rows)
        print("Load complete:", ", ".join(f"{k}={v}" for k, v in (result or {}).items()))
        return 0
    except LoaderError as e:
        print("ERROR:", e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
