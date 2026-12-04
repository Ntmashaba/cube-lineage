/* =============================================================================
   02_load_procedure.sql
   lineage.usp_LoadFromStaging
     Cleans the staging rows and does a full refresh of the core model:
       - trims names, drops blank rows, removes repeated rows (case-insensitive)
       - a source needs a Database or a Cube (Cube blank = whole-database source)
       - a blank type is filled in when every other mention of the same
         server + database + cube uses one single type
       - adds new sources / reports, keeps existing IDs stable
       - rebuilds both link tables
       - removes sources / reports that no longer appear anywhere
       - writes one row to lineage.LoadLog and returns it
     Runs in a single transaction: either everything loads or nothing changes.
   ============================================================================= */
CREATE OR ALTER PROCEDURE lineage.usp_LoadFromStaging
    @ClearStaging bit = 1   -- 1 = empty the staging tables after a successful load
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    /* ---- 1. Clean report -> source rows ---- */
    CREATE TABLE #rc
    (
        ReportName   nvarchar(400) COLLATE Latin1_General_100_CI_AS NOT NULL,
        ObjectType   nvarchar(100) COLLATE Latin1_General_100_CI_AS NOT NULL,
        ServerName   nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        DatabaseName nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        CubeName     nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL
    );

    INSERT INTO #rc (ReportName, ObjectType, ServerName, DatabaseName, CubeName)
    SELECT DISTINCT x.ReportName, ISNULL(x.ObjectType, N''), ISNULL(x.ServerName, N''),
                    ISNULL(x.DatabaseName, N''), ISNULL(x.CubeName, N'')
    FROM lineage.stg_ReportCube AS s
    CROSS APPLY (SELECT ReportName   = lineage.fn_Clean(s.ReportName),
                        ObjectType   = lineage.fn_Clean(s.SourceType),
                        ServerName   = lineage.fn_Clean(s.CubeServer),
                        DatabaseName = lineage.fn_Clean(s.CubeDatabase),
                        CubeName     = lineage.fn_Clean(s.CubeName)) AS x
    WHERE x.ReportName IS NOT NULL
      AND (x.DatabaseName IS NOT NULL OR x.CubeName IS NOT NULL);

    /* ---- 2. Clean cube -> source rows ---- */
    CREATE TABLE #dep
    (
        ObjectType     nvarchar(100) COLLATE Latin1_General_100_CI_AS NOT NULL,
        ServerName     nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        DatabaseName   nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        CubeName       nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        SourceType     nvarchar(100) COLLATE Latin1_General_100_CI_AS NOT NULL,
        SourceServer   nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        SourceDatabase nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        SourceCube     nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL
    );

    INSERT INTO #dep (ObjectType, ServerName, DatabaseName, CubeName, SourceType, SourceServer, SourceDatabase, SourceCube)
    SELECT DISTINCT ISNULL(x.ObjectType, N''), ISNULL(x.ServerName, N''), ISNULL(x.DatabaseName, N''), ISNULL(x.CubeName, N''),
                    ISNULL(x.SourceType, N''), ISNULL(x.SourceServer, N''), ISNULL(x.SourceDatabase, N''), ISNULL(x.SourceCube, N'')
    FROM lineage.stg_CubeDependency AS s
    CROSS APPLY (SELECT ObjectType     = lineage.fn_Clean(s.CubeType),
                        ServerName     = lineage.fn_Clean(s.CubeServer),
                        DatabaseName   = lineage.fn_Clean(s.CubeDatabase),
                        CubeName       = lineage.fn_Clean(s.CubeName),
                        SourceType     = lineage.fn_Clean(s.SourceType),
                        SourceServer   = lineage.fn_Clean(s.SourceServer),
                        SourceDatabase = lineage.fn_Clean(s.SourceDatabase),
                        SourceCube     = lineage.fn_Clean(s.SourceCube)) AS x
    WHERE (x.DatabaseName   IS NOT NULL OR x.CubeName   IS NOT NULL)
      AND (x.SourceDatabase IS NOT NULL OR x.SourceCube IS NOT NULL);

    /* ---- 3. Fill blank types where the name is unambiguous ---- */
    CREATE TABLE #mention
    (
        ObjectType   nvarchar(100) COLLATE Latin1_General_100_CI_AS NOT NULL,
        ServerName   nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        DatabaseName nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        CubeName     nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL
    );
    INSERT INTO #mention (ObjectType, ServerName, DatabaseName, CubeName)
    SELECT ObjectType, ServerName, DatabaseName, CubeName FROM #rc  WHERE ObjectType <> N''
    UNION
    SELECT ObjectType, ServerName, DatabaseName, CubeName FROM #dep WHERE ObjectType <> N''
    UNION
    SELECT SourceType, SourceServer, SourceDatabase, SourceCube FROM #dep WHERE SourceType <> N'';

    CREATE TABLE #onetype
    (
        ObjectType   nvarchar(100) COLLATE Latin1_General_100_CI_AS NOT NULL,
        ServerName   nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        DatabaseName nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        CubeName     nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL
    );
    INSERT INTO #onetype (ObjectType, ServerName, DatabaseName, CubeName)
    SELECT MIN(ObjectType), ServerName, DatabaseName, CubeName
    FROM #mention
    GROUP BY ServerName, DatabaseName, CubeName
    HAVING COUNT(*) = 1;            -- #mention is already distinct, so 1 row = 1 type

    UPDATE r SET ObjectType = t.ObjectType
    FROM #rc AS r
    JOIN #onetype AS t ON t.ServerName = r.ServerName AND t.DatabaseName = r.DatabaseName AND t.CubeName = r.CubeName
    WHERE r.ObjectType = N'';

    UPDATE d SET ObjectType = t.ObjectType
    FROM #dep AS d
    JOIN #onetype AS t ON t.ServerName = d.ServerName AND t.DatabaseName = d.DatabaseName AND t.CubeName = d.CubeName
    WHERE d.ObjectType = N'';

    UPDATE d SET SourceType = t.ObjectType
    FROM #dep AS d
    JOIN #onetype AS t ON t.ServerName = d.SourceServer AND t.DatabaseName = d.SourceDatabase AND t.CubeName = d.SourceCube
    WHERE d.SourceType = N'';

    /* ---- 4. Every distinct source mentioned anywhere ---- */
    CREATE TABLE #cube
    (
        ObjectType   nvarchar(100) COLLATE Latin1_General_100_CI_AS NOT NULL,
        ServerName   nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        DatabaseName nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        CubeName     nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL
    );
    INSERT INTO #cube (ObjectType, ServerName, DatabaseName, CubeName)
    SELECT ObjectType, ServerName, DatabaseName, CubeName FROM #rc
    UNION
    SELECT ObjectType, ServerName, DatabaseName, CubeName FROM #dep
    UNION
    SELECT SourceType, SourceServer, SourceDatabase, SourceCube FROM #dep;

    DECLARE @stgReportRows int = (SELECT COUNT(*) FROM lineage.stg_ReportCube),
            @stgDepRows    int = (SELECT COUNT(*) FROM lineage.stg_CubeDependency);

    BEGIN TRY
        BEGIN TRANSACTION;

        /* New sources and reports (existing ones keep their IDs) */
        INSERT INTO lineage.Cube (ObjectType, ServerName, DatabaseName, CubeName)
        SELECT c.ObjectType, c.ServerName, c.DatabaseName, c.CubeName
        FROM #cube AS c
        WHERE NOT EXISTS (SELECT 1 FROM lineage.Cube AS k
                          WHERE k.ObjectType = c.ObjectType AND k.ServerName = c.ServerName
                            AND k.DatabaseName = c.DatabaseName AND k.CubeName = c.CubeName);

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
        JOIN lineage.Cube   AS k ON k.ObjectType = r.ObjectType AND k.ServerName = r.ServerName
                                AND k.DatabaseName = r.DatabaseName AND k.CubeName = r.CubeName;

        INSERT INTO lineage.CubeDependency (CubeID, SourceCubeID)
        SELECT DISTINCT k.CubeID, src.CubeID
        FROM #dep AS d
        JOIN lineage.Cube AS k   ON k.ObjectType = d.ObjectType AND k.ServerName = d.ServerName
                                AND k.DatabaseName = d.DatabaseName AND k.CubeName = d.CubeName
        JOIN lineage.Cube AS src ON src.ObjectType = d.SourceType AND src.ServerName = d.SourceServer
                                AND src.DatabaseName = d.SourceDatabase AND src.CubeName = d.SourceCube
        WHERE k.CubeID <> src.CubeID;                 -- something reading from itself is ignored

        /* Remove sources and reports that are no longer mentioned */
        DELETE k
        FROM lineage.Cube AS k
        WHERE NOT EXISTS (SELECT 1 FROM lineage.ReportCube     AS rc WHERE rc.CubeID = k.CubeID)
          AND NOT EXISTS (SELECT 1 FROM lineage.CubeDependency AS d  WHERE d.CubeID = k.CubeID)
          AND NOT EXISTS (SELECT 1 FROM lineage.CubeDependency AS d  WHERE d.SourceCubeID = k.CubeID)
          AND NOT EXISTS (SELECT 1 FROM #cube AS c
                          WHERE c.ObjectType = k.ObjectType AND c.ServerName = k.ServerName
                            AND c.DatabaseName = k.DatabaseName AND c.CubeName = k.CubeName);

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
