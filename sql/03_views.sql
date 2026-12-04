/* =============================================================================
   03_views.sql
   Read-side views. Power BI (or anything else) should read these, not the tables.

     lineage.vCube                 one row per source (cube, SQL database, ...), with a friendly label
     lineage.vReport               one row per report
     lineage.vReportCube           report -> cube it uses directly
     lineage.vCubeUpstreamPaths    every "reads from" path, walked recursively (internal)
     lineage.vCubeLineage          cube -> related cube, Direction 'Reads from' / 'Read by', with Depth
     lineage.vCubeCycle            cubes that sit on a circular reference
     lineage.vReportDependency     report -> every cube it depends on (direct + upstream)
     lineage.vCubeSummary          one row per cube with all the counts

   Depth 1 = direct link, 2+ = indirect (through other cubes).
   Requires SQL Server 2017+ (CONCAT, STRING_AGG ... WITHIN GROUP, CREATE OR ALTER).
   ============================================================================= */
SET NOCOUNT ON;
GO

CREATE OR ALTER VIEW lineage.vCube
AS
SELECT  c.CubeID,
        c.ObjectType,
        c.ServerName,
        c.DatabaseName,
        c.CubeName,
        ObjectName = COALESCE(NULLIF(c.CubeName, N''), c.DatabaseName),   -- cube, or the database for whole-database sources
        CubeLabel  = CONCAT(COALESCE(NULLIF(c.CubeName, N''), c.DatabaseName), N'  [',
                            CASE WHEN c.ObjectType <> N'' THEN CONCAT(c.ObjectType, N' · ') ELSE N'' END,
                            c.ServerName,
                            CASE WHEN c.CubeName <> N'' THEN CONCAT(N' / ', c.DatabaseName) ELSE N'' END, N']')
FROM lineage.Cube AS c;
GO

CREATE OR ALTER VIEW lineage.vReport
AS
SELECT ReportID, ReportName FROM lineage.Report;
GO

CREATE OR ALTER VIEW lineage.vReportCube
AS
SELECT rc.ReportID, rc.CubeID
FROM lineage.ReportCube AS rc;
GO

/* Walks "reads from" links from every cube.
   - PathIDs ('/3/7/12/') stops a walk from visiting the same cube twice,
     so circular references cannot loop forever.
   - A step back to the starting cube is allowed once (ReachedCubeID = StartCubeID)
     so cycles can be detected, then the walk stops.
   Default MAXRECURSION (100 levels) is far beyond any realistic cube chain. */
CREATE OR ALTER VIEW lineage.vCubeUpstreamPaths
AS
WITH Walk AS
(
    SELECT  StartCubeID   = d.CubeID,
            ReachedCubeID = d.SourceCubeID,
            Depth         = 1,
            PathIDs       = CAST(CONCAT(N'/', d.CubeID, N'/', d.SourceCubeID, N'/') AS nvarchar(4000))
    FROM lineage.CubeDependency AS d

    UNION ALL

    SELECT  w.StartCubeID,
            d.SourceCubeID,
            w.Depth + 1,
            CAST(CONCAT(w.PathIDs, d.SourceCubeID, N'/') AS nvarchar(4000))
    FROM Walk AS w
    JOIN lineage.CubeDependency AS d
      ON d.CubeID = w.ReachedCubeID
    WHERE w.ReachedCubeID <> w.StartCubeID                                  -- back at start: stop
      AND (   w.PathIDs NOT LIKE CONCAT(N'%/', d.SourceCubeID, N'/%')        -- not visited on this path
           OR d.SourceCubeID = w.StartCubeID)                               -- ...or closing a cycle
)
SELECT StartCubeID, ReachedCubeID, Depth, PathIDs
FROM Walk;
GO

CREATE OR ALTER VIEW lineage.vCubeLineage
AS
/* Cube reads from RelatedCube (upstream) */
SELECT  CubeID        = p.StartCubeID,
        RelatedCubeID = p.ReachedCubeID,
        Direction     = CAST(N'Reads from' AS nvarchar(20)),
        Depth         = MIN(p.Depth),
        IsDirect      = CAST(CASE WHEN MIN(p.Depth) = 1 THEN 1 ELSE 0 END AS bit)
FROM lineage.vCubeUpstreamPaths AS p
WHERE p.ReachedCubeID <> p.StartCubeID
GROUP BY p.StartCubeID, p.ReachedCubeID

UNION ALL

/* Cube is read by RelatedCube (downstream) - same paths, seen from the other end */
SELECT  CubeID        = p.ReachedCubeID,
        RelatedCubeID = p.StartCubeID,
        Direction     = CAST(N'Read by' AS nvarchar(20)),
        Depth         = MIN(p.Depth),
        IsDirect      = CAST(CASE WHEN MIN(p.Depth) = 1 THEN 1 ELSE 0 END AS bit)
FROM lineage.vCubeUpstreamPaths AS p
WHERE p.ReachedCubeID <> p.StartCubeID
GROUP BY p.ReachedCubeID, p.StartCubeID;
GO

CREATE OR ALTER VIEW lineage.vCubeCycle
AS
SELECT DISTINCT CubeID = p.StartCubeID
FROM lineage.vCubeUpstreamPaths AS p
WHERE p.ReachedCubeID = p.StartCubeID;
GO

CREATE OR ALTER VIEW lineage.vReportDependency
AS
SELECT  x.ReportID,
        x.CubeID,
        Depth    = MIN(x.Depth),                     -- 0 = report uses the cube directly
        IsDirect = CAST(CASE WHEN MIN(x.Depth) = 0 THEN 1 ELSE 0 END AS bit)
FROM
(
    SELECT rc.ReportID, rc.CubeID, Depth = 0
    FROM lineage.ReportCube AS rc
    UNION ALL
    SELECT rc.ReportID, l.RelatedCubeID, l.Depth
    FROM lineage.ReportCube AS rc
    JOIN lineage.vCubeLineage AS l
      ON l.CubeID = rc.CubeID
     AND l.Direction = N'Reads from'
) AS x
GROUP BY x.ReportID, x.CubeID;
GO

CREATE OR ALTER VIEW lineage.vCubeSummary
AS
SELECT  c.CubeID,
        c.ObjectType,
        c.ServerName,
        c.DatabaseName,
        c.CubeName,
        c.ObjectName,
        c.CubeLabel,
        n.DirectUpstream,
        n.TotalUpstream,
        n.DirectDownstream,
        n.TotalDownstream,
        n.DirectReports,
        n.ImpactedReports,
        n.InCycle,
        Status = CASE
                    WHEN n.DirectReports = 0 AND n.DirectDownstream = 0 THEN N'Unused'
                    WHEN n.DirectReports = 0                            THEN N'Feeds other sources only'
                    ELSE N'Used by reports'
                 END,
        ReadsFrom = (SELECT STRING_AGG(CAST(s.CubeLabel AS nvarchar(max)), N'; ') WITHIN GROUP (ORDER BY s.CubeLabel)
                     FROM lineage.CubeDependency AS d
                     JOIN lineage.vCube AS s ON s.CubeID = d.SourceCubeID
                     WHERE d.CubeID = c.CubeID),
        ReadBy    = (SELECT STRING_AGG(CAST(t.CubeLabel AS nvarchar(max)), N'; ') WITHIN GROUP (ORDER BY t.CubeLabel)
                     FROM lineage.CubeDependency AS d
                     JOIN lineage.vCube AS t ON t.CubeID = d.CubeID
                     WHERE d.SourceCubeID = c.CubeID),
        Reports   = (SELECT STRING_AGG(CAST(r.ReportName AS nvarchar(max)), N'; ') WITHIN GROUP (ORDER BY r.ReportName)
                     FROM lineage.ReportCube AS rc
                     JOIN lineage.Report AS r ON r.ReportID = rc.ReportID
                     WHERE rc.CubeID = c.CubeID)
FROM lineage.vCube AS c
CROSS APPLY
(
    SELECT
        DirectUpstream   = (SELECT COUNT(*) FROM lineage.CubeDependency AS d WHERE d.CubeID = c.CubeID),
        TotalUpstream    = (SELECT COUNT(*) FROM lineage.vCubeLineage AS l
                            WHERE l.CubeID = c.CubeID AND l.Direction = N'Reads from'),
        DirectDownstream = (SELECT COUNT(*) FROM lineage.CubeDependency AS d WHERE d.SourceCubeID = c.CubeID),
        TotalDownstream  = (SELECT COUNT(*) FROM lineage.vCubeLineage AS l
                            WHERE l.CubeID = c.CubeID AND l.Direction = N'Read by'),
        DirectReports    = (SELECT COUNT(*) FROM lineage.ReportCube AS rc WHERE rc.CubeID = c.CubeID),
        ImpactedReports  = (SELECT COUNT(DISTINCT rc.ReportID)
                            FROM lineage.ReportCube AS rc
                            WHERE rc.CubeID = c.CubeID
                               OR rc.CubeID IN (SELECT l.RelatedCubeID FROM lineage.vCubeLineage AS l
                                                WHERE l.CubeID = c.CubeID AND l.Direction = N'Read by')),
        InCycle          = CAST(CASE WHEN EXISTS (SELECT 1 FROM lineage.vCubeCycle AS y WHERE y.CubeID = c.CubeID)
                                     THEN 1 ELSE 0 END AS bit)
) AS n;
GO

PRINT '03_views.sql completed.';
GO
