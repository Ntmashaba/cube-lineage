// =============================================================================
// Power Query (M) for the Cube Lineage report.
// Optional: the guide shows how to do the same with clicks (Get data > SQL Server).
// Use this if you prefer to paste queries: Home > Transform data > New Source >
// Blank Query > Advanced Editor, paste one block, name the query as shown.
// Create two text parameters first (Home > Manage Parameters):
//   SqlServer   e.g.  localhost
//   SqlDatabase e.g.  CubeLineage
// =============================================================================

// ---- Query name: Cube ----
let
    Source = Sql.Database(SqlServer, SqlDatabase),
    Data   = Source{[Schema = "lineage", Item = "vCubeSummary"]}[Data]
in
    Data

// ---- Query name: Related Cube ----   (a second copy of the cube list, for "the other end" of a link)
let
    Source  = Sql.Database(SqlServer, SqlDatabase),
    Data    = Source{[Schema = "lineage", Item = "vCube"]}[Data],
    Renamed = Table.RenameColumns(Data, {
                {"CubeID", "Related CubeID"}, {"ObjectType", "Related Type"}, {"ServerName", "Related Server"},
                {"DatabaseName", "Related Database"}, {"CubeName", "Related Cube"},
                {"ObjectName", "Related Name"}, {"CubeLabel", "Related Cube Label"}})
in
    Renamed

// ---- Query name: Cube Lineage ----
let
    Source = Sql.Database(SqlServer, SqlDatabase),
    Data   = Source{[Schema = "lineage", Item = "vCubeLineage"]}[Data]
in
    Data

// ---- Query name: Report ----
let
    Source = Sql.Database(SqlServer, SqlDatabase),
    Data   = Source{[Schema = "lineage", Item = "vReport"]}[Data]
in
    Data

// ---- Query name: Report Cube ----
let
    Source = Sql.Database(SqlServer, SqlDatabase),
    Data   = Source{[Schema = "lineage", Item = "vReportCube"]}[Data]
in
    Data

// ---- Query name: Report Dependency ----
let
    Source = Sql.Database(SqlServer, SqlDatabase),
    Data   = Source{[Schema = "lineage", Item = "vReportDependency"]}[Data]
in
    Data
