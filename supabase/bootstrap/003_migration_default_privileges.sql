-- Supabase migration-role default privileges for Vestry.
--
-- Run as vestry_migration after 001_project_bootstrap.sql.
-- Supabase's postgres admin session is not necessarily a member of custom
-- roles, so vestry_migration must set defaults for objects it creates.

set search_path = app, memory, public;

alter default privileges in schema app
    grant select, insert, update, delete on tables to vestry_app;
alter default privileges in schema app
    grant usage, select on sequences to vestry_app;

alter default privileges in schema memory
    grant select, insert, update, delete on tables to vestry_memory;
alter default privileges in schema memory
    grant usage, select on sequences to vestry_memory;
