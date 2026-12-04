/* =============================================================================
   02_load_procedure.sql
   lineage.usp_LoadFromStaging
     Cleans the staging rows and does a full refresh of the core model:
       - trims names, drops blank rows, removes duplicates (case-insensitive)
       - adds new cubes / reports, keeps existing IDs stable
       - rebuilds both link tables
       - removes cubes / reports that no longer appear anywhere
       - writes one row to lineage.LoadLog and returns it
     Runs in a single transaction: either everything loads or nothing changes.
   ============================================================================= */
CREATE OR ALTER PROCEDURE lineage.usp_LoadFromStaging
    @ClearStaging bit = 1   -- 1 = empty the staging tables after a successful load
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    /* ---- 1. Clean report -> cube rows ---- */
    CREATE TABLE #rc
    (
        ReportName   nvarchar(400) COLLATE Latin1_General_100_CI_AS NOT NULL,
        ServerName   nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL,
        DatabaseName nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL,
        CubeName     nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL
    );

    INSERT INTO #rc (ReportName, ServerName, DatabaseName, CubeName)
    SELECT DISTINCT x.ReportName, x.ServerName, x.DatabaseName, x.CubeName
    FROM lineage.stg_ReportCube AS s
    CROSS APPLY (SELECT ReportName   = lineage.fn_Clean(s.ReportName),
                        ServerName   = ISNULL(lineage.fn_Clean(s.CubeServer), N''),
                        DatabaseName = ISNULL(lineage.fn_Clean(s.CubeDatabase), N''),
                        CubeName     = lineage.fn_Clean(s.CubeName)) AS x
    WHERE x.ReportName IS NOT NULL
      AND x.CubeName   IS NOT NULL;

    /* ---- 2. Clean cube -> source cube rows ---- */
    CREATE TABLE #dep
    (
        ServerName     nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL,
        DatabaseName   nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL,
        CubeName       nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL,
        SourceServer   nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL,
        SourceDatabase nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL,
        SourceCube     nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL
    );

    INSERT INTO #dep (ServerName, DatabaseName, CubeName, SourceServer, SourceDatabase, SourceCube)
    SELECT DISTINCT x.ServerName, x.DatabaseName, x.CubeName, x.SourceServer, x.SourceDatabase, x.SourceCube
    FROM lineage.stg_CubeDependency AS s
    CROSS APPLY (SELECT ServerName     = ISNULL(lineage.fn_Clean(s.CubeServer), N''),
                        DatabaseName   = ISNULL(lineage.fn_Clean(s.CubeDatabase), N''),
                        CubeName       = lineage.fn_Clean(s.CubeName),
                        SourceServer   = ISNULL(lineage.fn_Clean(s.SourceServer), N''),
                        SourceDatabase = ISNULL(lineage.fn_Clean(s.SourceDatabase), N''),
                        SourceCube     = lineage.fn_Clean(s.SourceCube)) AS x
    WHERE x.CubeName   IS NOT NULL
      AND x.SourceCube IS NOT NULL
      AND NOT (    x.ServerName   = x.SourceServer   COLLATE Latin1_General_100_CI_AS  -- a cube cannot
               AND x.DatabaseName = x.SourceDatabase COLLATE Latin1_General_100_CI_AS  -- read from itself
               AND x.CubeName     = x.SourceCube     COLLATE Latin1_General_100_CI_AS);

    /* ---- 3. Every distinct cube mentioned anywhere ---- */
    CREATE TABLE #cube
    (
        ServerName   nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL,
        DatabaseName nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL,
        CubeName     nvarchar(256) COLLATE Latin1_General_100_CI_AS NOT NULL
    );

    INSERT INTO #cube (ServerName, DatabaseName, CubeName)
    SELECT ServerName, DatabaseName, CubeName FROM #rc
    UNION
    SELECT ServerName, DatabaseName, CubeName FROM #dep
    UNION
    SELECT SourceServer, SourceDatabase, SourceCube FROM #dep;

    DECLARE @stgReportRows int = (SELECT COUNT(*) FROM lineage.stg_ReportCube),
            @stgDepRows    int = (SELECT COUNT(*) FROM lineage.stg_CubeDependency);

    BEGIN TRY
        BEGIN TRANSACTION;

        /* New cubes and reports (existing ones keep their IDs) */
        INSERT INTO lineage.Cube (ServerName, DatabaseName, CubeName)
        SELECT c.ServerName, c.DatabaseName, c.CubeName
        FROM #cube AS c
        WHERE NOT EXISTS (SELECT 1 FROM lineage.Cube AS k
                          WHERE k.ServerName = c.ServerName
                            AND k.DatabaseName = c.DatabaseName
                            AND k.CubeName = c.CubeName);

        INSERT INTO lineage.Report (ReportName)
        SELECT DISTINCT r.ReportName
        FROM #rc AS r
        WHERE NOT EXISTS (SELECT 1 FROM lineage.Report AS p WHERE p.ReportName = r.ReportName);

        /* Rebuild the links */
        DELETE FROM lineage.ReportCube;
        DELETE FROM lineage.CubeDependency;

        INSERT INTO lineage.ReportCube (ReportID, CubeID)
        SELECT DISTINCT p.ReportID, k.CubeID
        FROM #rc AS r
        JOIN lineage.Report AS p ON p.ReportName = r.ReportName
        JOIN lineage.Cube   AS k ON k.ServerName = r.ServerName
                                AND k.DatabaseName = r.DatabaseName
                                AND k.CubeName = r.CubeName;

        INSERT INTO lineage.CubeDependency (CubeID, SourceCubeID)
        SELECT DISTINCT k.CubeID, src.CubeID
        FROM #dep AS d
        JOIN lineage.Cube AS k   ON k.ServerName = d.ServerName
                                AND k.DatabaseName = d.DatabaseName
                                AND k.CubeName = d.CubeName
        JOIN lineage.Cube AS src ON src.ServerName = d.SourceServer
                                AND src.DatabaseName = d.SourceDatabase
                                AND src.CubeName = d.SourceCube;

        /* Remove cubes and reports that are no longer mentioned */
        DELETE k
        FROM lineage.Cube AS k
        WHERE NOT EXISTS (SELECT 1 FROM lineage.ReportCube     AS rc WHERE rc.CubeID = k.CubeID)
          AND NOT EXISTS (SELECT 1 FROM lineage.CubeDependency AS d  WHERE d.CubeID = k.CubeID)
          AND NOT EXISTS (SELECT 1 FROM lineage.CubeDependency AS d  WHERE d.SourceCubeID = k.CubeID);

        DELETE p
        FROM lineage.Report AS p
        WHERE NOT EXISTS (SELECT 1 FROM lineage.ReportCube AS rc WHERE rc.ReportID = p.ReportID);

        INSERT INTO lineage.LoadLog
            (StagingReportRows, StagingDependencyRows, Reports, Cubes, ReportCubeLinks, CubeDependencyLinks)
        SELECT @stgReportRows,
               @stgDepRows,
               (SELECT COUNT(*) FROM lineage.Report),
               (SELECT COUNT(*) FROM lineage.Cube),
               (SELECT COUNT(*) FROM lineage.ReportCube),
               (SELECT COUNT(*) FROM lineage.CubeDependency);

        IF @ClearStaging = 1
        BEGIN
            DELETE FROM lineage.stg_ReportCube;
            DELETE FROM lineage.stg_CubeDependency;
        END;

        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
        THROW;
    END CATCH;

    SELECT TOP (1) LoadID, LoadedAt, StagingReportRows, StagingDependencyRows,
                   Reports, Cubes, ReportCubeLinks, CubeDependencyLinks
    FROM lineage.LoadLog
    ORDER BY LoadID DESC;
END;
GO

PRINT '02_load_procedure.sql completed.';
GO
