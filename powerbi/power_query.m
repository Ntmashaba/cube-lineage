// =============================================================================
// Power Query (M) for the lineage report.
// Optional: the guide shows how to do the same with clicks (Get data > SQL Server).
// Use this if you prefer to paste queries: Home > Transform data > New Source >
// Blank Query > Advanced Editor, paste one block, name the query as shown.
// Create two text parameters first (Home > Manage Parameters):
//   SqlServer   e.g.  localhost
//   SqlDatabase e.g.  CubeLineage
// =============================================================================

// ---- Query name: Node ----   (cubes and other sources, with all the counts)
let
    Source = Sql.Database(SqlServer, SqlDatabase),
    Data   = Source{[Schema = "lineage", Item = "vNodeSummary"]}[Data]
in
    Data

// ---- Query name: Related Node ----   (a second copy of the node list, for "the other end" of a link)
let
    Source  = Sql.Database(SqlServer, SqlDatabase),
    Data    = Source{[Schema = "lineage", Item = "vNode"]}[Data],
    Renamed = Table.RenameColumns(Data, {
                {"NodeID", "Related NodeID"}, {"NodeKind", "Related Kind"}, {"ObjectType", "Related Type"},
                {"ServerName", "Related Server"}, {"Name", "Related Name"}, {"NodeLabel", "Related Label"}})
in
    Renamed

// ---- Query name: Node Lineage ----
let
    Source = Sql.Database(SqlServer, SqlDatabase),
    Data   = Source{[Schema = "lineage", Item = "vNodeLineage"]}[Data]
in
    Data

// ---- Query name: Report ----
let
    Source = Sql.Database(SqlServer, SqlDatabase),
    Data   = Source{[Schema = "lineage", Item = "vReport"]}[Data]
in
    Data

// ---- Query name: Report Node ----
let
    Source = Sql.Database(SqlServer, SqlDatabase),
    Data   = Source{[Schema = "lineage", Item = "vReportNode"]}[Data]
in
    Data

// ---- Query name: Report Source ----   (report -> every node it depends on, keep only ID columns + Depth)
let
    Source = Sql.Database(SqlServer, SqlDatabase),
    Data   = Source{[Schema = "lineage", Item = "vReportSource"]}[Data],
    Keep   = Table.SelectColumns(Data, {"ReportID", "NodeID", "Depth", "IsDirect"})
in
    Keep
