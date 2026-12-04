/* =============================================================================
   01_schema.sql
   Creates the [lineage] schema: one staging table that takes the Excel rows as
   they are, and the normalised model built from them.

   Input rows:   Report | Cube | Source Type | Server | Database
     <Cube> reads from <Database> on <Server> (a <Source Type>);
     if Report is filled in, <Report> uses <Cube>;
     a Report with no Cube reads the Database directly.

   Model:
        Report 1---* ReportNode *---1 Node 1---* NodeDependency *---1 Node
                                              (NodeID reads from SourceNodeID)

   A Node is either
     - a Cube   : identified by its name (NodeKind = 'Cube', ServerName = '')
     - a Source : anything else, identified by type + server + database
                  (NodeKind = 'Source', Name = the database)
     - a Group  : rows with no Database, grouped under their Source Type
                  (NodeKind = 'Group', ObjectType = Name = the Source Type, ServerName = '')
   A source whose Source Type matches lineage.CubeTypePattern (Analysis
   Services, SSAS, Tabular...) IS a cube: its Database value is the cube's name.

   Safe to re-run. Tables from earlier versions of this project are dropped and
   recreated (reload your data afterwards). All text columns use an explicit
   case-insensitive collation, so the model behaves the same whatever the
   database default is and temp tables never hit a collation conflict.
   ============================================================================= */
SET NOCOUNT ON;
GO

IF SCHEMA_ID(N'lineage') IS NULL
    EXEC (N'CREATE SCHEMA lineage AUTHORIZATION dbo;');
GO

/* ---------- Remove objects from earlier versions ----------------------------- */
DECLARE @old TABLE (name sysname, kind char(1));
INSERT INTO @old VALUES
    (N'lineage.vCubeSummary','V'), (N'lineage.vReportDependency','V'), (N'lineage.vCubeCycle','V'),
    (N'lineage.vCubeLineage','V'), (N'lineage.vCubeUpstreamPaths','V'), (N'lineage.vReportCube','V'),
    (N'lineage.vCube','V'),
    (N'lineage.ReportCube','U'), (N'lineage.CubeDependency','U'), (N'lineage.Cube','U'),
    (N'lineage.stg_ReportCube','U'), (N'lineage.stg_CubeDependency','U');
DECLARE @name sysname, @kind char(1), @sql nvarchar(400);
DECLARE c CURSOR LOCAL FAST_FORWARD FOR SELECT name, kind FROM @old;
OPEN c;
FETCH NEXT FROM c INTO @name, @kind;
WHILE @@FETCH_STATUS = 0
BEGIN
    IF OBJECT_ID(@name, @kind) IS NOT NULL
    BEGIN
        SET @sql = CASE @kind WHEN 'V' THEN N'DROP VIEW ' ELSE N'DROP TABLE ' END + @name + N';';
        EXEC (@sql);
        PRINT 'Removed old object ' + @name;
    END;
    FETCH NEXT FROM c INTO @name, @kind;
END;
CLOSE c;
DEALLOCATE c;
-- LoadLog from earlier versions has different columns
IF OBJECT_ID(N'lineage.LoadLog', N'U') IS NOT NULL AND COL_LENGTH(N'lineage.LoadLog', N'Nodes') IS NULL
    DROP TABLE lineage.LoadLog;
GO

/* ---------- Staging: the Excel rows as they are ------------------------------ */
IF OBJECT_ID(N'lineage.stg_Lineage', N'U') IS NULL
CREATE TABLE lineage.stg_Lineage
(
    RowNo        int IDENTITY(1,1) NOT NULL CONSTRAINT PK_stg_Lineage PRIMARY KEY,
    SheetName    nvarchar(128) COLLATE Latin1_General_100_CI_AS NULL,   -- which sheet the row came from (info only)
    ReportName   nvarchar(400) COLLATE Latin1_General_100_CI_AS NULL,
    CubeName     nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    SourceType   nvarchar(100) COLLATE Latin1_General_100_CI_AS NULL,   -- e.g. Analysis Services, SQL Server database
    ServerName   nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    DatabaseName nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    LoadedAt     datetime2(0) NOT NULL CONSTRAINT DF_stg_Lineage_LoadedAt DEFAULT (SYSDATETIME())
);
GO

/* ---------- Which Source Types are cubes ------------------------------------- */
/* LIKE patterns. A row whose Source Type matches one of these points at a cube,
   and its Database value is that cube's name. Add your own labels here. */
IF OBJECT_ID(N'lineage.CubeTypePattern', N'U') IS NULL
CREATE TABLE lineage.CubeTypePattern
(
    Pattern nvarchar(100) COLLATE Latin1_General_100_CI_AS NOT NULL CONSTRAINT PK_CubeTypePattern PRIMARY KEY
);
GO
IF NOT EXISTS (SELECT 1 FROM lineage.CubeTypePattern)
    INSERT INTO lineage.CubeTypePattern (Pattern)
    VALUES (N'%analysis%'), (N'%ssas%'), (N'%tabular%'), (N'%olap%'), (N'%cube%');
GO

/* ---------- Core model ------------------------------------------------------- */
IF OBJECT_ID(N'lineage.Node', N'U') IS NULL
CREATE TABLE lineage.Node
(
    NodeID     int IDENTITY(1,1) NOT NULL CONSTRAINT PK_Node PRIMARY KEY,
    NodeKind   nvarchar(10)  COLLATE Latin1_General_100_CI_AS NOT NULL
               CONSTRAINT CK_Node_Kind CHECK (NodeKind IN (N'Cube', N'Source', N'Group')),
    ObjectType nvarchar(100) COLLATE Latin1_General_100_CI_AS NOT NULL,   -- '' when unknown
    ServerName nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,   -- '' for cubes / unknown
    Name       nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,   -- cube name, or database name
    CONSTRAINT UQ_Node_Identity UNIQUE (NodeKind, ObjectType, ServerName, Name),
    CONSTRAINT CK_Node_Name CHECK (Name <> N'')
);
GO
-- All cubes share ObjectType (the cube label) and ServerName '', so UQ_Node_Identity also
-- makes a cube unique by name. (A filtered unique index would say this more directly, but it
-- needs QUOTED_IDENTIFIER ON in every session that writes, which sqlcmd doesn't set by default.)

-- databases created by an earlier version: allow the 'Group' kind
IF EXISTS (SELECT 1 FROM sys.check_constraints
           WHERE name = N'CK_Node_Kind' AND parent_object_id = OBJECT_ID(N'lineage.Node')
             AND definition NOT LIKE N'%Group%')
BEGIN
    ALTER TABLE lineage.Node DROP CONSTRAINT CK_Node_Kind;
    ALTER TABLE lineage.Node ADD CONSTRAINT CK_Node_Kind CHECK (NodeKind IN (N'Cube', N'Source', N'Group'));
END;
GO

IF OBJECT_ID(N'lineage.Report', N'U') IS NULL
CREATE TABLE lineage.Report
(
    ReportID   int IDENTITY(1,1) NOT NULL CONSTRAINT PK_Report PRIMARY KEY,
    ReportName nvarchar(400) COLLATE Latin1_General_100_CI_AS NOT NULL CONSTRAINT UQ_Report_ReportName UNIQUE
);
GO

IF OBJECT_ID(N'lineage.ReportNode', N'U') IS NULL
CREATE TABLE lineage.ReportNode
(
    ReportID int NOT NULL CONSTRAINT FK_ReportNode_Report REFERENCES lineage.Report (ReportID),
    NodeID   int NOT NULL CONSTRAINT FK_ReportNode_Node   REFERENCES lineage.Node (NodeID),
    CONSTRAINT PK_ReportNode PRIMARY KEY (ReportID, NodeID)
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_ReportNode_NodeID' AND object_id = OBJECT_ID(N'lineage.ReportNode'))
    CREATE INDEX IX_ReportNode_NodeID ON lineage.ReportNode (NodeID);
GO

IF OBJECT_ID(N'lineage.NodeDependency', N'U') IS NULL
CREATE TABLE lineage.NodeDependency
(
    NodeID       int NOT NULL CONSTRAINT FK_NodeDependency_Node   REFERENCES lineage.Node (NodeID),
    SourceNodeID int NOT NULL CONSTRAINT FK_NodeDependency_Source REFERENCES lineage.Node (NodeID),
    CONSTRAINT PK_NodeDependency PRIMARY KEY (NodeID, SourceNodeID),
    CONSTRAINT CK_NodeDependency_NotSelf CHECK (NodeID <> SourceNodeID)
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_NodeDependency_SourceNodeID' AND object_id = OBJECT_ID(N'lineage.NodeDependency'))
    CREATE INDEX IX_NodeDependency_SourceNodeID ON lineage.NodeDependency (SourceNodeID);
GO

IF OBJECT_ID(N'lineage.LoadLog', N'U') IS NULL
CREATE TABLE lineage.LoadLog
(
    LoadID       int IDENTITY(1,1) NOT NULL CONSTRAINT PK_LoadLog PRIMARY KEY,
    LoadedAt     datetime2(0) NOT NULL CONSTRAINT DF_LoadLog_LoadedAt DEFAULT (SYSDATETIME()),
    LoadedBy     nvarchar(256) NOT NULL CONSTRAINT DF_LoadLog_LoadedBy DEFAULT (SUSER_SNAME()),
    StagingRows  int NOT NULL,
    UsableRows   int NOT NULL,
    Reports      int NOT NULL,
    Nodes        int NOT NULL,
    ReportLinks  int NOT NULL,
    Dependencies int NOT NULL,
    CubeLabel    nvarchar(100) NOT NULL
);
GO

/* ---------- Helper: the one cleaning rule used everywhere -------------------- */
/* Tabs, line breaks and non-breaking spaces become spaces, then trim.
   Blank becomes NULL. (Same rule as the Python loader and the HTML explorer.) */
CREATE OR ALTER FUNCTION lineage.fn_Clean (@value nvarchar(400))
RETURNS nvarchar(400)
WITH SCHEMABINDING
AS
BEGIN
    RETURN NULLIF(LTRIM(RTRIM(
               REPLACE(REPLACE(REPLACE(REPLACE(@value,
                   NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' ')
           )), N'');
END;
GO

PRINT '01_schema.sql completed.';
GO
