/* =============================================================================
   00_create_database.sql
   Optional: creates an empty database for the proof of concept.
   Skip this script if you want to install into an existing database.
   Requires: SQL Server 2017 or later (2022 / 2025 recommended) or Azure SQL Database
             (on Azure SQL, create the database in the portal and skip this file).
   ============================================================================= */
IF DB_ID(N'CubeLineage') IS NULL
BEGIN
    CREATE DATABASE CubeLineage;
    PRINT 'Database CubeLineage created.';
END
ELSE
    PRINT 'Database CubeLineage already exists - nothing to do.';
GO
