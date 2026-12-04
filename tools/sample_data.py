"""
Canonical dummy data for the lineage proof of concept.

A "source" is anything a report or cube reads from. Its identity is
  Source Type + Server + Database + Cube
where Cube is blank for sources that are a whole database (e.g. a SQL Server database).

Scenarios covered:
  * Report uses several sources ............. "Daily Sales Dashboard", "Executive KPI Scorecard"
  * Source used by several reports .......... SalesPerformance, ExecutiveSummary, GeneralLedger
  * Database name == cube name .............. SSAS-PROD-01 / Sales / Sales
  * Same cube name on two servers ........... Sales on SSAS-PROD-01 and on SSAS-PROD-02
  * Non-cube sources (SQL Server databases) . SalesDW, FinanceDW, InventoryDB (Cube column blank)
  * Report reading a SQL database directly .. "Ops Daily Extract"
  * Multi-level chain (5 levels) ............ SalesDW -> Sales -> SalesPerformance -> Profitability -> ExecutiveSummary
  * Diamond (shared source) ................. Sales feeds both SalesPerformance and StockCover
  * Cross-server dependency ................. Profitability (FIN-01) reads SalesPerformance (PROD-02)
  * Circular reference ...................... DemandForecast <-> ForecastAdjustments
  * Unused cube (no reports, no readers) .... Sales_Staging_OLD
  * No direct report, only cube consumers ... ForecastAdjustments
  * Blank Source Type ....................... resolved from other rows when the name is unambiguous
  * Dirty input ............................. exact duplicates, a case-only duplicate, stray whitespace
"""

AS = "Analysis Services"
SQL = "SQL Server database"

# (Report, Source Type, Server, Database, Cube)
REPORT_CUBE = [
    ("Daily Sales Dashboard",   AS,  "SSAS-PROD-01", "Sales",       "Sales"),
    ("Daily Sales Dashboard",   AS,  "SSAS-PROD-01", "Sales",       "Returns"),
    ("Daily Sales Dashboard",   AS,  "SSAS-PROD-01", "Sales",       "Sales"),          # exact duplicate
    ("Daily Sales Dashboard",   AS,  "SSAS-PROD-01", "Sales",       "Sales"),          # exact duplicate
    ("Regional Sales Review",   AS,  "SSAS-PROD-02", "Commercial",  "SalesPerformance"),
    ("Sales Ops (DR)",          AS,  "SSAS-PROD-02", "Sales",       "Sales"),          # same cube name, other server
    ("Customer 360",            AS,  "SSAS-PROD-02", "Customer",    "Customer"),
    ("Customer 360",            AS,  "SSAS-PROD-02", "Commercial",  "SalesPerformance"),
    ("Stock Cover Report",      AS,  "SSAS-PROD-02", "SupplyChain", "StockCover"),
    ("Stock Cover Report",      AS,  "SSAS-PROD-01", "Inventory",   "Inventory"),
    (" Monthly P&L ",           AS,  "SSAS-FIN-01",  "Finance",     "Profitability"),  # stray spaces
    ("Monthly P&L",             AS,  "SSAS-FIN-01",  "Finance",     "GeneralLedger"),
    ("Budget vs Actual",        AS,  "SSAS-FIN-01",  "Finance",     "Budget"),
    ("Budget vs Actual",        AS,  "SSAS-FIN-01",  "Finance",     "GeneralLedger"),
    ("Board Pack",              AS,  "SSAS-FIN-01",  "Executive",   "ExecutiveSummary"),
    ("HR Headcount Report",     AS,  "SSAS-PROD-01", "HR",          "Headcount"),
    ("hr headcount report",     "analysis services", "ssas-prod-01", "hr", "headcount"),  # case-only duplicate
    ("Demand Planning",         AS,  "SSAS-PROD-02", "Forecast",    "DemandForecast"),
    ("Executive KPI Scorecard", AS,  "SSAS-FIN-01",  "Executive",   "ExecutiveSummary"),
    ("Executive KPI Scorecard", AS,  "SSAS-FIN-01",  "Finance",     "Profitability"),
    ("Executive KPI Scorecard", AS,  "SSAS-PROD-02", "Commercial",  "SalesPerformance"),
    ("Ops Daily Extract",       SQL, "SQL-PROD-01",  "SalesDW",     ""),               # report on a SQL database
    ("Ops Daily Extract",       SQL, "SQL-PROD-01",  "SalesDW",     ""),               # exact duplicate
]

# (Type, Server, Database, Cube, Source Type, Source Server, Source Database, Source Cube)
# Read as: <Cube> reads from <Source>
CUBE_DEPENDENCY = [
    (AS, "SSAS-PROD-02", "Commercial",  "SalesPerformance",    AS,  "SSAS-PROD-01", "Sales",       "Sales"),
    (AS, "SSAS-PROD-02", "Commercial",  "SalesPerformance",    AS,  "SSAS-PROD-01", "Sales",       "Returns"),
    (AS, "SSAS-PROD-02", "Commercial",  "SalesPerformance",    AS,  "SSAS-PROD-02", "Customer",    "Customer"),
    (AS, "SSAS-PROD-02", "SupplyChain", "StockCover",          AS,  "SSAS-PROD-01", "Inventory",   "Inventory"),
    (AS, "SSAS-PROD-02", "SupplyChain", "StockCover",          AS,  "SSAS-PROD-01", "Sales",       "Sales"),
    (AS, "SSAS-FIN-01",  "Finance",     "Profitability",       AS,  "SSAS-FIN-01",  "Finance",     "GeneralLedger"),
    (AS, "SSAS-FIN-01",  "Finance",     "Profitability",       AS,  "SSAS-FIN-01",  "Finance",     "Budget"),
    (AS, "SSAS-FIN-01",  "Finance",     "Profitability",       AS,  "SSAS-PROD-02", "Commercial",  "SalesPerformance"),
    (AS, "SSAS-FIN-01",  "Executive",   "ExecutiveSummary",    AS,  "SSAS-FIN-01",  "Finance",     "Profitability"),
    (AS, "SSAS-FIN-01",  "Executive",   "ExecutiveSummary",    AS,  "SSAS-PROD-02", "SupplyChain", "StockCover"),
    (AS, "SSAS-FIN-01",  "Executive",   "ExecutiveSummary",    AS,  "SSAS-PROD-01", "HR",          "Headcount"),
    (AS, "SSAS-PROD-02", "Forecast",    "DemandForecast",      AS,  "SSAS-PROD-02", "SupplyChain", "StockCover"),
    (AS, "SSAS-PROD-02", "Forecast",    "DemandForecast",      AS,  "SSAS-PROD-02", "Forecast",    "ForecastAdjustments"),
    (AS, "SSAS-PROD-02", "Forecast",    "ForecastAdjustments", AS,  "SSAS-PROD-02", "Forecast",    "DemandForecast"),  # cycle
    ("", "SSAS-PROD-01", "Staging",     "Sales_Staging_OLD",   "",  "SSAS-PROD-01", "Sales",       "Sales"),           # blank types
    (AS, "SSAS-PROD-02", "Commercial",  "SalesPerformance",    AS,  "SSAS-PROD-01", "Sales",       "Sales"),           # duplicate
    # cubes reading from SQL Server databases (whole-database sources: Cube blank)
    (AS, "SSAS-PROD-01", "Sales",       "Sales",               SQL, "SQL-PROD-01",  "SalesDW",     ""),
    (AS, "SSAS-PROD-01", "Sales",       "Returns",             SQL, "SQL-PROD-01",  "SalesDW",     ""),
    (AS, "SSAS-PROD-01", "Inventory",   "Inventory",           SQL, "SQL-PROD-01",  "InventoryDB", ""),
    (AS, "SSAS-FIN-01",  "Finance",     "GeneralLedger",       SQL, "FIN-SQL-01",   "FinanceDW",   ""),
    (AS, "SSAS-FIN-01",  "Finance",     "Budget",              SQL, "FIN-SQL-01",   "FinanceDW",   ""),
]
