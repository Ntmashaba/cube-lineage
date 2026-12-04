/* =============================================================================
   01_schema.sql
   Creates the [lineage] schema with staging tables (raw Excel rows) and the
   normalised core model:

        Report 1---* ReportCube *---1 Cube 1---* CubeDependency *---1 Cube
                                                (CubeID reads from SourceCubeID)

   "Cube" here means any source: an Analysis Services cube, a SQL Server
   database, etc. A source is identified by
        ObjectType + ServerName + DatabaseName + CubeName
   where CubeName is '' for sources that are a whole database.

   Safe to re-run: objects are only created when missing. If an older version of
   these tables (without ObjectType / SourceType) exists, they are dropped and
   recreated. Reload your data afterwards.
   All text columns use an explicit case-insensitive collation so the model
   behaves the same whatever the database default collation is, and so that
   temp tables in the load procedure never hit a collation conflict.
   ============================================================================= */
SET NOCOUNT ON;
GO

IF SCHEMA_ID(N'lineage') IS NULL
    EXEC (N'CREATE SCHEMA lineage AUTHORIZATION dbo;');
GO

/* ---------- Upgrade from the first version (no source types) ---------------- */
IF OBJECT_ID(N'lineage.Cube', N'U') IS NOT NULL AND COL_LENGTH(N'lineage.Cube', N'ObjectType') IS NULL
BEGIN
    PRINT 'Older lineage tables found: dropping them so they can be recreated with source types. Reload your data afterwards.';
    IF OBJECT_ID(N'lineage.ReportCube', N'U') IS NOT NULL     DROP TABLE lineage.ReportCube;
    IF OBJECT_ID(N'lineage.CubeDependency', N'U') IS NOT NULL DROP TABLE lineage.CubeDependency;
    DROP TABLE lineage.Cube;
END;
IF OBJECT_ID(N'lineage.stg_ReportCube', N'U') IS NOT NULL AND COL_LENGTH(N'lineage.stg_ReportCube', N'SourceType') IS NULL
    DROP TABLE lineage.stg_ReportCube;
IF OBJECT_ID(N'lineage.stg_CubeDependency', N'U') IS NOT NULL AND COL_LENGTH(N'lineage.stg_CubeDependency', N'SourceType') IS NULL
    DROP TABLE lineage.stg_CubeDependency;
GO

/* ---------- Staging: one row per Excel row, everything nullable text --------- */

IF OBJECT_ID(N'lineage.stg_ReportCube', N'U') IS NULL
CREATE TABLE lineage.stg_ReportCube
(
    RowNo        int IDENTITY(1,1) NOT NULL CONSTRAINT PK_stg_ReportCube PRIMARY KEY,
    ReportName   nvarchar(400) COLLATE Latin1_General_100_CI_AS NULL,
    SourceType   nvarchar(100) COLLATE Latin1_General_100_CI_AS NULL,   -- e.g. Analysis Services, SQL Server database
    CubeServer   nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    CubeDatabase nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    CubeName     nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,   -- blank for a whole-database source
    LoadedAt     datetime2(0) NOT NULL CONSTRAINT DF_stg_ReportCube_LoadedAt DEFAULT (SYSDATETIME())
);
GO

IF OBJECT_ID(N'lineage.stg_CubeDependency', N'U') IS NULL
CREATE TABLE lineage.stg_CubeDependency
(
    RowNo          int IDENTITY(1,1) NOT NULL CONSTRAINT PK_stg_CubeDependency PRIMARY KEY,
    CubeType       nvarchar(100) COLLATE Latin1_General_100_CI_AS NULL,
    CubeServer     nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    CubeDatabase   nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    CubeName       nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    SourceType     nvarchar(100) COLLATE Latin1_General_100_CI_AS NULL,
    SourceServer   nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    SourceDatabase nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    SourceCube     nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
    LoadedAt       datetime2(0) NOT NULL CONSTRAINT DF_stg_CubeDependency_LoadedAt DEFAULT (SYSDATETIME())
);
GO

/* ---------- Core model ------------------------------------------------------ */

IF OBJECT_ID(N'lineage.Cube', N'U') IS NULL
CREATE TABLE lineage.Cube
(
    CubeID       int IDENTITY(1,1) NOT NULL CONSTRAINT PK_Cube PRIMARY KEY,
    ObjectType   nvarchar(100) COLLATE Latin1_General_100_CI_AS NOT NULL,  -- '' when unknown
    ServerName   nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,  -- '' when unknown
    DatabaseName nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,  -- '' when unknown
    CubeName     nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,  -- '' for a whole-database source
    -- A source is identified by type + server + database + cube, never by name alone
    CONSTRAINT UQ_Cube_Identity UNIQUE (ObjectType, ServerName, DatabaseName, CubeName),
    CONSTRAINT CK_Cube_HasName CHECK (DatabaseName <> N'' OR CubeName <> N'')
);
GO

IF OBJECT_ID(N'lineage.Report', N'U') IS NULL
CREATE TABLE lineage.Report
(
    ReportID   int IDENTITY(1,1) NOT NULL CONSTRAINT PK_Report PRIMARY KEY,
    ReportName nvarchar(400) COLLATE Latin1_General_100_CI_AS NOT NULL
        CONSTRAINT UQ_Report_ReportName UNIQUE
);
GO

IF OBJECT_ID(N'lineage.ReportCube', N'U') IS NULL
CREATE TABLE lineage.ReportCube
(
    ReportID int NOT NULL CONSTRAINT FK_ReportCube_Report REFERENCES lineage.Report (ReportID),
    CubeID   int NOT NULL CONSTRAINT FK_ReportCube_Cube   REFERENCES lineage.Cube (CubeID),
    CONSTRAINT PK_ReportCube PRIMARY KEY (ReportID, CubeID)
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_ReportCube_CubeID'
               AND object_id = OBJECT_ID(N'lineage.ReportCube'))
    CREATE INDEX IX_ReportCube_CubeID ON lineage.ReportCube (CubeID);
GO

IF OBJECT_ID(N'lineage.CubeDependency', N'U') IS NULL
CREATE TABLE lineage.CubeDependency
(
    CubeID       int NOT NULL CONSTRAINT FK_CubeDependency_Cube   REFERENCES lineage.Cube (CubeID),
    SourceCubeID int NOT NULL CONSTRAINT FK_CubeDependency_Source REFERENCES lineage.Cube (CubeID),
    CONSTRAINT PK_CubeDependency PRIMARY KEY (CubeID, SourceCubeID),
    CONSTRAINT CK_CubeDependency_NotSelf CHECK (CubeID <> SourceCubeID)
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_CubeDependency_SourceCubeID'
               AND object_id = OBJECT_ID(N'lineage.CubeDependency'))
    CREATE INDEX IX_CubeDependency_SourceCubeID ON lineage.CubeDependency (SourceCubeID);
GO

IF OBJECT_ID(N'lineage.LoadLog', N'U') IS NULL
CREATE TABLE lineage.LoadLog
(
    LoadID                int IDENTITY(1,1) NOT NULL CONSTRAINT PK_LoadLog PRIMARY KEY,
    LoadedAt              datetime2(0) NOT NULL CONSTRAINT DF_LoadLog_LoadedAt DEFAULT (SYSDATETIME()),
    LoadedBy              nvarchar(256) NOT NULL CONSTRAINT DF_LoadLog_LoadedBy DEFAULT (SUSER_SNAME()),
    StagingReportRows     int NOT NULL,
    StagingDependencyRows int NOT NULL,
    Reports               int NOT NULL,
    Cubes                 int NOT NULL,
    ReportCubeLinks       int NOT NULL,
    CubeDependencyLinks   int NOT NULL
);
GO

/* ---------- Helper: the one cleaning rule used everywhere ------------------- */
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
