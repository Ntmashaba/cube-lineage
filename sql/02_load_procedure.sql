/* =============================================================================
   02_load_procedure.sql
   lineage.usp_LoadFromStaging
     Turns the raw rows in lineage.stg_Lineage into the model (full refresh):
       - cleans names, removes repeated rows (case-insensitive)
       - Cube + Database ........ the cube reads from that database
       - Report + Cube .......... the report uses the cube
       - Report, no Cube ........ the report reads the database directly
       - a Source Type matching lineage.CubeTypePattern means the Database value
         is a cube's NAME, so it is the same node as that cube; a blank Source
         Type whose Database matches a known cube name is treated the same way
       - all other sources are identified by Source Type + Server + Database
       - keeps existing IDs, rebuilds the links, removes what's no longer mentioned
       - writes one row to lineage.LoadLog and returns it
     Runs in a single transaction: either everything loads or nothing changes.
   ============================================================================= */
CREATE OR ALTER PROCEDURE lineage.usp_LoadFromStaging
    @ClearStaging bit = 1   -- 1 = empty the staging table after a successful load
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    /* ---- 1. Clean rows (repeated rows collapse here) ---- */
    CREATE TABLE #row
    (
        ReportName   nvarchar(400) COLLATE Latin1_General_100_CI_AS NULL,
        CubeName     nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
        SourceType   nvarchar(100) COLLATE Latin1_General_100_CI_AS NULL,
        ServerName   nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
        DatabaseName nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL
    );
    INSERT INTO #row (ReportName, CubeName, SourceType, ServerName, DatabaseName)
    SELECT DISTINCT x.ReportName, x.CubeName, x.SourceType, x.ServerName, x.DatabaseName
    FROM lineage.stg_Lineage AS s
    CROSS APPLY (SELECT ReportName   = lineage.fn_Clean(s.ReportName),
                        CubeName     = lineage.fn_Clean(s.CubeName),
                        SourceType   = lineage.fn_Clean(s.SourceType),
                        ServerName   = lineage.fn_Clean(s.ServerName),
                        DatabaseName = lineage.fn_Clean(s.DatabaseName)) AS x
    WHERE x.CubeName IS NOT NULL
       OR (x.ReportName IS NOT NULL AND x.DatabaseName IS NOT NULL);

    /* ---- 2. Known cube names, and the label cubes are shown with ---- */
    CREATE TABLE #cubeName (Name nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL PRIMARY KEY);
    INSERT INTO #cubeName (Name) SELECT DISTINCT CubeName FROM #row WHERE CubeName IS NOT NULL;

    -- the most common cube-like Source Type in the raw rows, e.g. 'Analysis Services'
    DECLARE @CubeLabel nvarchar(100) = ISNULL(
        (SELECT TOP (1) x.SourceType
         FROM lineage.stg_Lineage AS s
         CROSS APPLY (SELECT SourceType   = lineage.fn_Clean(s.SourceType),
                             DatabaseName = lineage.fn_Clean(s.DatabaseName)) AS x
         WHERE x.DatabaseName IS NOT NULL
           AND EXISTS (SELECT 1 FROM lineage.CubeTypePattern AS p WHERE x.SourceType LIKE p.Pattern)
         GROUP BY x.SourceType
         ORDER BY COUNT(*) DESC, x.SourceType), N'Analysis Services');

    /* ---- 3. Resolve what each row's Database points at ---- */
    CREATE TABLE #link
    (
        ReportName nvarchar(400) COLLATE Latin1_General_100_CI_AS NULL,
        CubeName   nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
        SrcKind    nvarchar(10)  COLLATE Latin1_General_100_CI_AS NULL,   -- NULL = row has no Database
        SrcType    nvarchar(100) COLLATE Latin1_General_100_CI_AS NULL,
        SrcServer  nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL,
        SrcName    nvarchar(200) COLLATE Latin1_General_100_CI_AS NULL
    );
    INSERT INTO #link (ReportName, CubeName, SrcKind, SrcType, SrcServer, SrcName)
    SELECT r.ReportName, r.CubeName, k.SrcKind,
           CASE k.SrcKind WHEN N'Cube' THEN @CubeLabel ELSE ISNULL(r.SourceType, N'') END,
           CASE k.SrcKind WHEN N'Cube' THEN N''        ELSE ISNULL(r.ServerName, N'') END,
           r.DatabaseName
    FROM #row AS r
    CROSS APPLY (SELECT SrcKind = CASE
        WHEN r.DatabaseName IS NULL THEN NULL
        WHEN EXISTS (SELECT 1 FROM lineage.CubeTypePattern AS p WHERE r.SourceType LIKE p.Pattern) THEN N'Cube'
        WHEN r.SourceType IS NULL AND EXISTS (SELECT 1 FROM #cubeName AS c WHERE c.Name = r.DatabaseName) THEN N'Cube'
        ELSE N'Source' END) AS k;

    /* ---- 4. Every node mentioned ---- */
    CREATE TABLE #node
    (
        NodeKind   nvarchar(10)  COLLATE Latin1_General_100_CI_AS NOT NULL,
        ObjectType nvarchar(100) COLLATE Latin1_General_100_CI_AS NOT NULL,
        ServerName nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL,
        Name       nvarchar(200) COLLATE Latin1_General_100_CI_AS NOT NULL
    );
    INSERT INTO #node (NodeKind, ObjectType, ServerName, Name)
    SELECT N'Cube', @CubeLabel, N'', CubeName FROM #link WHERE CubeName IS NOT NULL
    UNION
    SELECT SrcKind, SrcType, SrcServer, SrcName FROM #link WHERE SrcKind IS NOT NULL;

    DECLARE @stagingRows int = (SELECT COUNT(*) FROM lineage.stg_Lineage),
            @usableRows  int = (SELECT COUNT(*) FROM #row);

    BEGIN TRY
        BEGIN TRANSACTION;

        -- cubes take the current label (it only changes if the data's wording changes)
        UPDATE lineage.Node SET ObjectType = @CubeLabel WHERE NodeKind = N'Cube' AND ObjectType <> @CubeLabel;

        INSERT INTO lineage.Node (NodeKind, ObjectType, ServerName, Name)
        SELECT n.NodeKind, n.ObjectType, n.ServerName, n.Name
        FROM #node AS n
        WHERE NOT EXISTS (SELECT 1 FROM lineage.Node AS k
                          WHERE k.NodeKind = n.NodeKind AND k.ObjectType = n.ObjectType
                            AND k.ServerName = n.ServerName AND k.Name = n.Name);

        INSERT INTO lineage.Report (ReportName)
        SELECT DISTINCT l.ReportName
        FROM #link AS l
        WHERE l.ReportName IS NOT NULL
          AND (l.CubeName IS NOT NULL OR l.SrcKind IS NOT NULL)
          AND NOT EXISTS (SELECT 1 FROM lineage.Report AS p WHERE p.ReportName = l.ReportName);

        DELETE FROM lineage.ReportNode;
        DELETE FROM lineage.NodeDependency;

        /* report uses cube */
        INSERT INTO lineage.ReportNode (ReportID, NodeID)
        SELECT DISTINCT p.ReportID, k.NodeID
        FROM #link AS l
        JOIN lineage.Report AS p ON p.ReportName = l.ReportName
        JOIN lineage.Node   AS k ON k.NodeKind = N'Cube' AND k.Name = l.CubeName
        WHERE l.CubeName IS NOT NULL
        UNION
        /* report with no cube reads the source directly */
        SELECT p.ReportID, k.NodeID
        FROM #link AS l
        JOIN lineage.Report AS p ON p.ReportName = l.ReportName
        JOIN lineage.Node   AS k ON k.NodeKind = l.SrcKind AND k.ObjectType = l.SrcType
                                AND k.ServerName = l.SrcServer AND k.Name = l.SrcName
        WHERE l.CubeName IS NULL AND l.SrcKind IS NOT NULL;

        /* cube reads from source */
        INSERT INTO lineage.NodeDependency (NodeID, SourceNodeID)
        SELECT DISTINCT c.NodeID, s.NodeID
        FROM #link AS l
        JOIN lineage.Node AS c ON c.NodeKind = N'Cube' AND c.Name = l.CubeName
        JOIN lineage.Node AS s ON s.NodeKind = l.SrcKind AND s.ObjectType = l.SrcType
                              AND s.ServerName = l.SrcServer AND s.Name = l.SrcName
        WHERE l.CubeName IS NOT NULL
          AND c.NodeID <> s.NodeID;                     -- a cube reading from itself is ignored

        /* remove what is no longer mentioned */
        DELETE k
        FROM lineage.Node AS k
        WHERE NOT EXISTS (SELECT 1 FROM #node AS n
                          WHERE n.NodeKind = k.NodeKind AND n.ObjectType = k.ObjectType
                            AND n.ServerName = k.ServerName AND n.Name = k.Name);

        DELETE p
        FROM lineage.Report AS p
        WHERE NOT EXISTS (SELECT 1 FROM lineage.ReportNode AS rn WHERE rn.ReportID = p.ReportID);

        INSERT INTO lineage.LoadLog (StagingRows, UsableRows, Reports, Nodes, ReportLinks, Dependencies, CubeLabel)
        SELECT @stagingRows, @usableRows,
               (SELECT COUNT(*) FROM lineage.Report),
               (SELECT COUNT(*) FROM lineage.Node),
               (SELECT COUNT(*) FROM lineage.ReportNode),
               (SELECT COUNT(*) FROM lineage.NodeDependency),
               @CubeLabel;

        IF @ClearStaging = 1
            DELETE FROM lineage.stg_Lineage;

        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
        THROW;
    END CATCH;

    SELECT TOP (1) LoadID, LoadedAt, StagingRows, UsableRows, Reports, Nodes, ReportLinks, Dependencies, CubeLabel
    FROM lineage.LoadLog
    ORDER BY LoadID DESC;
END;
GO

PRINT '02_load_procedure.sql completed.';
GO
