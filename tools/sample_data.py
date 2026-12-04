"""
Canonical dummy data for the cube lineage proof of concept.

Every scenario the explorer and the SQL model must handle is represented here:

  * Report uses several cubes ............ "Daily Sales Dashboard", "Executive KPI Scorecard"
  * Cube used by several reports ......... SalesPerformance, ExecutiveSummary, GeneralLedger
  * Database name == cube name ........... SSAS-PROD-01 / Sales / Sales
  * Same cube name on two servers ........ Sales on SSAS-PROD-01 and on SSAS-PROD-02
  * Multi-level chain (4 levels) ......... Sales -> SalesPerformance -> Profitability -> ExecutiveSummary
  * Diamond (shared source) .............. Sales feeds both SalesPerformance and StockCover
  * Cross-server dependency .............. Profitability (FIN-01) reads SalesPerformance (PROD-02)
  * Circular reference ................... DemandForecast <-> ForecastAdjustments
  * Dead-end cube (no reports, no users) . Sales_Staging_OLD
  * No direct report, only cube consumers  ForecastAdjustments
  * Dirty input .......................... duplicate rows, a case-only duplicate and stray whitespace
"""

# (Report, Server, Database, Cube)
REPORT_CUBE = [
    ("Daily Sales Dashboard",   "SSAS-PROD-01", "Sales",       "Sales"),
    ("Daily Sales Dashboard",   "SSAS-PROD-01", "Sales",       "Returns"),
    ("Daily Sales Dashboard",   "SSAS-PROD-01", "Sales",       "Sales"),          # duplicate row on purpose
    ("Regional Sales Review",   "SSAS-PROD-02", "Commercial",  "SalesPerformance"),
    ("Sales Ops (DR)",          "SSAS-PROD-02", "Sales",       "Sales"),          # same cube name, other server
    ("Customer 360",            "SSAS-PROD-02", "Customer",    "Customer"),
    ("Customer 360",            "SSAS-PROD-02", "Commercial",  "SalesPerformance"),
    ("Stock Cover Report",      "SSAS-PROD-02", "SupplyChain", "StockCover"),
    ("Stock Cover Report",      "SSAS-PROD-01", "Inventory",   "Inventory"),
    (" Monthly P&L ",           "SSAS-FIN-01",  "Finance",     "Profitability"),  # stray spaces on purpose
    ("Monthly P&L",             "SSAS-FIN-01",  "Finance",     "GeneralLedger"),
    ("Budget vs Actual",        "SSAS-FIN-01",  "Finance",     "Budget"),
    ("Budget vs Actual",        "SSAS-FIN-01",  "Finance",     "GeneralLedger"),
    ("Board Pack",              "SSAS-FIN-01",  "Executive",   "ExecutiveSummary"),
    ("HR Headcount Report",     "SSAS-PROD-01", "HR",          "Headcount"),
    ("hr headcount report",     "ssas-prod-01", "hr",          "headcount"),      # case-only duplicate on purpose
    ("Demand Planning",         "SSAS-PROD-02", "Forecast",    "DemandForecast"),
    ("Executive KPI Scorecard", "SSAS-FIN-01",  "Executive",   "ExecutiveSummary"),
    ("Executive KPI Scorecard", "SSAS-FIN-01",  "Finance",     "Profitability"),
    ("Executive KPI Scorecard", "SSAS-PROD-02", "Commercial",  "SalesPerformance"),
]

# (Server, Database, Cube, SourceServer, SourceDatabase, SourceCube)
# Read as: <Cube> reads from <SourceCube>
CUBE_DEPENDENCY = [
    ("SSAS-PROD-02", "Commercial",  "SalesPerformance",    "SSAS-PROD-01", "Sales",      "Sales"),
    ("SSAS-PROD-02", "Commercial",  "SalesPerformance",    "SSAS-PROD-01", "Sales",      "Returns"),
    ("SSAS-PROD-02", "Commercial",  "SalesPerformance",    "SSAS-PROD-02", "Customer",   "Customer"),
    ("SSAS-PROD-02", "SupplyChain", "StockCover",          "SSAS-PROD-01", "Inventory",  "Inventory"),
    ("SSAS-PROD-02", "SupplyChain", "StockCover",          "SSAS-PROD-01", "Sales",      "Sales"),
    ("SSAS-FIN-01",  "Finance",     "Profitability",       "SSAS-FIN-01",  "Finance",    "GeneralLedger"),
    ("SSAS-FIN-01",  "Finance",     "Profitability",       "SSAS-FIN-01",  "Finance",    "Budget"),
    ("SSAS-FIN-01",  "Finance",     "Profitability",       "SSAS-PROD-02", "Commercial", "SalesPerformance"),
    ("SSAS-FIN-01",  "Executive",   "ExecutiveSummary",    "SSAS-FIN-01",  "Finance",    "Profitability"),
    ("SSAS-FIN-01",  "Executive",   "ExecutiveSummary",    "SSAS-PROD-02", "SupplyChain", "StockCover"),
    ("SSAS-FIN-01",  "Executive",   "ExecutiveSummary",    "SSAS-PROD-01", "HR",         "Headcount"),
    ("SSAS-PROD-02", "Forecast",    "DemandForecast",      "SSAS-PROD-02", "SupplyChain", "StockCover"),
    ("SSAS-PROD-02", "Forecast",    "DemandForecast",      "SSAS-PROD-02", "Forecast",   "ForecastAdjustments"),
    ("SSAS-PROD-02", "Forecast",    "ForecastAdjustments", "SSAS-PROD-02", "Forecast",   "DemandForecast"),  # cycle
    ("SSAS-PROD-01", "Staging",     "Sales_Staging_OLD",   "SSAS-PROD-01", "Sales",      "Sales"),           # dead end
    ("SSAS-PROD-02", "Commercial",  "SalesPerformance",    "SSAS-PROD-01", "Sales",      "Sales"),           # duplicate row on purpose
]
