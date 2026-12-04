/* =============================================================================
   03_views.sql
   Read-side views. Power BI (or anything else) should read these, not the tables.

     lineage.vNode                one row per node (cube or other source), with a friendly label
     lineage.vReport              one row per report
     lineage.vReportNode          report -> node it uses directly
     lineage.vNodeUpstreamPaths   every "reads from" path, walked recursively (internal)
     lineage.vNodeLineage         node -> related node, Direction 'Reads from' / 'Read by', with Depth
     lineage.vNodeCycle           nodes that sit on a circular reference
     lineage.vReportSource        report -> EVERY node it depends on (direct + all upstream), with
                                  the node's type, so you can ask e.g. "which SQL databases does
                                  this report ultimately read?"
     lineage.vNodeSummary         one row per node with all the counts

   Depth 1 = direct link, 2+ = through other nodes. In vReportSource, 0 = used directly.
   Requires SQL Server 2017+ (CONCAT, STRING_AGG ... WITHIN GROUP, CREATE OR ALTER).
   ============================================================================= */
SET NOCOUNT ON;
GO

CREATE OR ALTER VIEW lineage.vNode
AS
SELECT  n.NodeID,
        n.NodeKind,
        n.ObjectType,
        n.ServerName,
        n.Name,
        NodeLabel = CASE WHEN n.NodeKind = N'Group'
                         THEN CONCAT(n.Name, N'  [source type, no database given]')
                         ELSE CONCAT(n.Name, N'  [',
                                     CASE WHEN n.ObjectType <> N'' THEN n.ObjectType ELSE N'no type' END,
                                     CASE WHEN n.ServerName <> N'' THEN CONCAT(N' · ', n.ServerName) ELSE N'' END, N']') END
FROM lineage.Node AS n;
GO

CREATE OR ALTER VIEW lineage.vReport
AS
SELECT ReportID, ReportName FROM lineage.Report;
GO

CREATE OR ALTER VIEW lineage.vReportNode
AS
SELECT rn.ReportID, rn.NodeID FROM lineage.ReportNode AS rn;
GO

/* Walks "reads from" links from every node.
   - PathIDs ('/3/7/12/') stops a walk from visiting the same node twice,
     so circular references cannot loop forever.
   - A step back to the starting node is allowed once (ReachedNodeID = StartNodeID)
     so cycles can be detected, then the walk stops.
   Default MAXRECURSION (100 levels) is far beyond any realistic chain. */
CREATE OR ALTER VIEW lineage.vNodeUpstreamPaths
AS
WITH Walk AS
(
    SELECT  StartNodeID   = d.NodeID,
            ReachedNodeID = d.SourceNodeID,
            Depth         = 1,
            PathIDs       = CAST(CONCAT(N'/', d.NodeID, N'/', d.SourceNodeID, N'/') AS nvarchar(4000))
    FROM lineage.NodeDependency AS d

    UNION ALL

    SELECT  w.StartNodeID,
            d.SourceNodeID,
            w.Depth + 1,
            CAST(CONCAT(w.PathIDs, d.SourceNodeID, N'/') AS nvarchar(4000))
    FROM Walk AS w
    JOIN lineage.NodeDependency AS d
      ON d.NodeID = w.ReachedNodeID
    WHERE w.ReachedNodeID <> w.StartNodeID                                  -- back at start: stop
      AND (   w.PathIDs NOT LIKE CONCAT(N'%/', d.SourceNodeID, N'/%')        -- not visited on this path
           OR d.SourceNodeID = w.StartNodeID)                               -- ...or closing a cycle
)
SELECT StartNodeID, ReachedNodeID, Depth, PathIDs
FROM Walk;
GO

CREATE OR ALTER VIEW lineage.vNodeLineage
AS
/* Node reads from RelatedNode (upstream) */
SELECT  NodeID        = p.StartNodeID,
        RelatedNodeID = p.ReachedNodeID,
        Direction     = CAST(N'Reads from' AS nvarchar(20)),
        Depth         = MIN(p.Depth),
        IsDirect      = CAST(CASE WHEN MIN(p.Depth) = 1 THEN 1 ELSE 0 END AS bit)
FROM lineage.vNodeUpstreamPaths AS p
WHERE p.ReachedNodeID <> p.StartNodeID
GROUP BY p.StartNodeID, p.ReachedNodeID

UNION ALL

/* Node is read by RelatedNode (downstream) - same paths, seen from the other end */
SELECT  NodeID        = p.ReachedNodeID,
        RelatedNodeID = p.StartNodeID,
        Direction     = CAST(N'Read by' AS nvarchar(20)),
        Depth         = MIN(p.Depth),
        IsDirect      = CAST(CASE WHEN MIN(p.Depth) = 1 THEN 1 ELSE 0 END AS bit)
FROM lineage.vNodeUpstreamPaths AS p
WHERE p.ReachedNodeID <> p.StartNodeID
GROUP BY p.ReachedNodeID, p.StartNodeID;
GO

CREATE OR ALTER VIEW lineage.vNodeCycle
AS
SELECT DISTINCT NodeID = p.StartNodeID
FROM lineage.vNodeUpstreamPaths AS p
WHERE p.ReachedNodeID = p.StartNodeID;
GO

CREATE OR ALTER VIEW lineage.vReportSource
AS
SELECT  r.ReportID,
        r.ReportName,
        n.NodeID,
        n.NodeKind,
        n.ObjectType,
        n.ServerName,
        n.Name,
        n.NodeLabel,
        x.Depth,                                              -- 0 = the report uses it directly
        IsDirect = CAST(CASE WHEN x.Depth = 0 THEN 1 ELSE 0 END AS bit)
FROM
(
    SELECT y.ReportID, y.NodeID, Depth = MIN(y.Depth)
    FROM
    (
        SELECT rn.ReportID, rn.NodeID, Depth = 0
        FROM lineage.ReportNode AS rn
        UNION ALL
        SELECT rn.ReportID, l.RelatedNodeID, l.Depth
        FROM lineage.ReportNode AS rn
        JOIN lineage.vNodeLineage AS l
          ON l.NodeID = rn.NodeID
         AND l.Direction = N'Reads from'
    ) AS y
    GROUP BY y.ReportID, y.NodeID
) AS x
JOIN lineage.Report AS r ON r.ReportID = x.ReportID
JOIN lineage.vNode  AS n ON n.NodeID = x.NodeID;
GO

CREATE OR ALTER VIEW lineage.vNodeSummary
AS
SELECT  c.NodeID,
        c.NodeKind,
        c.ObjectType,
        c.ServerName,
        c.Name,
        c.NodeLabel,
        n.DirectUpstream,
        n.TotalUpstream,
        n.DirectDownstream,
        n.TotalDownstream,
        n.DirectReports,
        n.ImpactedReports,
        n.InCycle,
        Status = CASE
                    WHEN n.DirectReports = 0 AND n.DirectDownstream = 0 THEN N'Unused'
                    WHEN n.DirectReports = 0                            THEN N'Feeds other cubes only'
                    ELSE N'Used by reports'
                 END,
        ReadsFrom = (SELECT STRING_AGG(CAST(s.NodeLabel AS nvarchar(max)), N'; ') WITHIN GROUP (ORDER BY s.NodeLabel)
                     FROM lineage.NodeDependency AS d
                     JOIN lineage.vNode AS s ON s.NodeID = d.SourceNodeID
                     WHERE d.NodeID = c.NodeID),
        ReadBy    = (SELECT STRING_AGG(CAST(t.NodeLabel AS nvarchar(max)), N'; ') WITHIN GROUP (ORDER BY t.NodeLabel)
                     FROM lineage.NodeDependency AS d
                     JOIN lineage.vNode AS t ON t.NodeID = d.NodeID
                     WHERE d.SourceNodeID = c.NodeID),
        Reports   = (SELECT STRING_AGG(CAST(r.ReportName AS nvarchar(max)), N'; ') WITHIN GROUP (ORDER BY r.ReportName)
                     FROM lineage.ReportNode AS rn
                     JOIN lineage.Report AS r ON r.ReportID = rn.ReportID
                     WHERE rn.NodeID = c.NodeID)
FROM lineage.vNode AS c
CROSS APPLY
(
    SELECT
        DirectUpstream   = (SELECT COUNT(*) FROM lineage.NodeDependency AS d WHERE d.NodeID = c.NodeID),
        TotalUpstream    = (SELECT COUNT(*) FROM lineage.vNodeLineage AS l
                            WHERE l.NodeID = c.NodeID AND l.Direction = N'Reads from'),
        DirectDownstream = (SELECT COUNT(*) FROM lineage.NodeDependency AS d WHERE d.SourceNodeID = c.NodeID),
        TotalDownstream  = (SELECT COUNT(*) FROM lineage.vNodeLineage AS l
                            WHERE l.NodeID = c.NodeID AND l.Direction = N'Read by'),
        DirectReports    = (SELECT COUNT(*) FROM lineage.ReportNode AS rn WHERE rn.NodeID = c.NodeID),
        ImpactedReports  = (SELECT COUNT(DISTINCT rn.ReportID)
                            FROM lineage.ReportNode AS rn
                            WHERE rn.NodeID = c.NodeID
                               OR rn.NodeID IN (SELECT l.RelatedNodeID FROM lineage.vNodeLineage AS l
                                                WHERE l.NodeID = c.NodeID AND l.Direction = N'Read by')),
        InCycle          = CAST(CASE WHEN EXISTS (SELECT 1 FROM lineage.vNodeCycle AS y WHERE y.NodeID = c.NodeID)
                                     THEN 1 ELSE 0 END AS bit)
) AS n;
GO

PRINT '03_views.sql completed.';
GO
