"""
Canonical dummy data for the lineage proof of concept, in the same shape as the
real tracker:   Report | Cube | Source Type | Server | Database

Read a row as: <Cube> reads from <Database> on <Server> (a <Source Type>),
and if Report is filled in, <Report> uses <Cube>.
When Source Type is Analysis Services, the Database value is the name of another cube.

Two sheets, like two kinds of data set:
  Reports - rows that name a report (some with the cube's source too, some with just the cube)
  Cubes   - technical rows with no report: which cube reads from which database / cube

Scenarios covered:
  * report row with cube AND its source ...... Daily Sales Dashboard / Sales / SalesDW
  * report row with just a cube .............. Board Pack / ExecutiveSummary
  * report reading a SQL database directly ... Ops Daily Extract (no cube)
  * report named like a cube ................. report "Sales" uses cube "Sales" - kept apart
  * cube used only by other cubes ............ ForecastAdjustments, Logistics
  * cube referenced but never described ...... Logistics (only appears as a source)
  * SQL database with a cube's name .......... SQL database "Inventory" feeds cube "Inventory" - kept apart
  * blank Source Type, Database = a cube ..... Sales_Staging_OLD reads "Sales" -> the cube Sales
  * chain of 4 cubes + SQL at the bottom ..... SalesDW > Sales > SalesPerformance > Profitability > ExecutiveSummary
  * diamond (shared source) .................. Sales feeds SalesPerformance and StockCover
  * circular reference ....................... DemandForecast <-> ForecastAdjustments
  * unused cube ............................... Sales_Staging_OLD
  * dirty input ............................... repeated rows, case-only duplicate, stray spaces
  * no Database: grouped under Source Type ..... "File" (reports and a cube read files on FS-01 / FS-02),
                                                 "SharePoint list" (no server either)
  * cube row with AS type and no Database ..... just "report uses cube" (no grouped node)
  * row with nothing to link ................... skipped and reported
"""

AS = "Analysis Services"
SQL = "SQL Server database"

# (Report, Cube, Source Type, Server, Database)
REPORT_ROWS = [
    ("Daily Sales Dashboard",   "Sales",            SQL, "SQL-PROD-01",  "SalesDW"),
    ("Daily Sales Dashboard",   "Returns",          SQL, "SQL-PROD-01",  "SalesDW"),
    ("Daily Sales Dashboard",   "Sales",            SQL, "SQL-PROD-01",  "SalesDW"),     # repeated row
    ("Daily Sales Dashboard",   "Sales",            SQL, "SQL-PROD-01",  "SalesDW"),     # repeated row
    ("Regional Sales Review",   "SalesPerformance", AS,  "SSAS-PROD-01", "Sales"),
    ("Regional Sales Review",   "SalesPerformance", AS,  "SSAS-PROD-01", "Returns"),
    ("Customer 360",            "Customer",         SQL, "SQL-PROD-02",  "CRM"),
    ("Customer 360",            "SalesPerformance", "",  "",             ""),            # just the cube
    ("Stock Cover Report",      "StockCover",       AS,  "SSAS-PROD-01", "Inventory"),
    ("Stock Cover Report",      "Inventory",        "",  "",             ""),
    (" Monthly P&L ",           "Profitability",    AS,  "SSAS-FIN-01",  "GeneralLedger"),  # stray spaces
    ("Monthly P&L",             "GeneralLedger",    SQL, "FIN-SQL-01",   "FinanceDW"),
    ("Budget vs Actual",        "Budget",           SQL, "FIN-SQL-01",   "FinanceDW"),
    ("Budget vs Actual",        "GeneralLedger",    "",  "",             ""),
    ("Board Pack",              "ExecutiveSummary", "",  "",             ""),            # just the cube
    ("HR Headcount Report",     "Headcount",        SQL, "SQL-PROD-01",  "HRDB"),
    ("hr headcount report",     "headcount",        "sql server database", "sql-prod-01", "hrdb"),  # case-only duplicate
    ("Demand Planning",         "DemandForecast",   AS,  "SSAS-PROD-02", "StockCover"),
    ("Executive KPI Scorecard", "ExecutiveSummary", AS,  "SSAS-FIN-01",  "Profitability"),
    ("Executive KPI Scorecard", "Profitability",    "",  "",             ""),
    ("Executive KPI Scorecard", "SalesPerformance", "",  "",             ""),
    ("Ops Daily Extract",       "",                 SQL, "SQL-PROD-01",  "SalesDW"),     # no cube: SQL direct
    ("Ops Daily Extract",       "",                 SQL, "SQL-PROD-01",  "SalesDW"),     # repeated row
    ("Sales",                   "Sales",            "",  "",             ""),            # report named like a cube
    ("Finance Pack",            "",                 "File", "FS-01",     ""),            # no database: grouped as "File"
    ("Finance Pack",            "",                 "File", "FS-02",     ""),            # another file server, same group
    ("Finance Pack",            "Budget",           "",  "",             ""),
    ("Ops Daily Extract",       "",                 "SharePoint list", "", ""),          # no server, no database
    ("Regional Sales Review",   "SalesPerformance", AS,  "SSAS-PROD-02", ""),            # cube type, no database: just uses the cube
    ("",                        "",                 SQL, "SQL-PROD-01",  ""),            # nothing to link: skipped
]

# Rows with no report: the technical "what reads from what" data set
CUBE_ROWS = [
    ("", "Sales",               SQL, "SQL-PROD-01",  "SalesDW"),
    ("", "Returns",             SQL, "SQL-PROD-01",  "SalesDW"),
    ("", "Customer",            SQL, "SQL-PROD-02",  "CRM"),
    ("", "Inventory",           SQL, "SQL-PROD-01",  "Inventory"),        # SQL database named like the cube
    ("", "Headcount",           SQL, "SQL-PROD-01",  "HRDB"),
    ("", "GeneralLedger",       SQL, "FIN-SQL-01",   "FinanceDW"),
    ("", "Budget",              SQL, "FIN-SQL-01",   "FinanceDW"),
    ("", "SalesPerformance",    AS,  "SSAS-PROD-01", "Sales"),
    ("", "SalesPerformance",    AS,  "SSAS-PROD-01", "Returns"),
    ("", "SalesPerformance",    AS,  "SSAS-PROD-02", "Customer"),
    ("", "StockCover",          AS,  "SSAS-PROD-01", "Inventory"),
    ("", "StockCover",          AS,  "SSAS-PROD-01", "Sales"),
    ("", "StockCover",          AS,  "SSAS-PROD-02", "Logistics"),       # cube never described itself
    ("", "Profitability",       AS,  "SSAS-FIN-01",  "GeneralLedger"),
    ("", "Profitability",       AS,  "SSAS-FIN-01",  "Budget"),
    ("", "Profitability",       AS,  "SSAS-PROD-02", "SalesPerformance"),
    ("", "ExecutiveSummary",    AS,  "SSAS-FIN-01",  "Profitability"),
    ("", "ExecutiveSummary",    AS,  "SSAS-PROD-02", "StockCover"),
    ("", "ExecutiveSummary",    AS,  "SSAS-PROD-01", "Headcount"),
    ("", "DemandForecast",      AS,  "SSAS-PROD-02", "StockCover"),
    ("", "DemandForecast",      AS,  "SSAS-PROD-02", "ForecastAdjustments"),
    ("", "ForecastAdjustments", AS,  "SSAS-PROD-02", "DemandForecast"),  # circular reference
    ("", "Sales_Staging_OLD",   "",  "SSAS-PROD-01", "Sales"),           # blank type, names a cube
    ("", "SalesPerformance",    AS,  "SSAS-PROD-01", "Sales"),           # repeated row
    ("", "Budget",              "File", "FS-01",     ""),                # cube reading a file: grouped as "File"
]

ROWS = REPORT_ROWS + CUBE_ROWS
HEADERS = ["Report", "Cube", "Source Type", "Server", "Database"]
