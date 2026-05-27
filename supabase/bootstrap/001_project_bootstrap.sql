-- Supabase project bootstrap for Vestry.
--
-- Run with psql against the project using a maintenance/migration connection.
-- Required psql variables:
--   vestry_app_password
--   vestry_memory_password
--   vestry_migration_password
--
-- After this file succeeds, connect as vestry_migration and run:
--   supabase/bootstrap/003_migration_default_privileges.sql

create schema if not exists app;
create schema if not exists memory;

create extension if not exists pgcrypto with schema public;
create extension if not exists vector with schema public;

select format('create role vestry_app login password %L', :'vestry_app_password')
where not exists (select 1 from pg_roles where rolname = 'vestry_app')\gexec

select format('create role vestry_memory login password %L', :'vestry_memory_password')
where not exists (select 1 from pg_roles where rolname = 'vestry_memory')\gexec

select format('create role vestry_migration login password %L', :'vestry_migration_password')
where not exists (select 1 from pg_roles where rolname = 'vestry_migration')\gexec

select format('alter role vestry_app login password %L', :'vestry_app_password')\gexec
select format('alter role vestry_memory login password %L', :'vestry_memory_password')\gexec
select format('alter role vestry_migration login password %L', :'vestry_migration_password')\gexec

alter role vestry_app set search_path = app, public;
alter role vestry_memory set search_path = memory, public;
alter role vestry_migration set search_path = app, memory, public;

grant usage on schema app, public to vestry_app;
grant usage on schema memory, public to vestry_memory;
grant usage, create on schema app, memory, public to vestry_migration;

grant select, insert, update, delete on all tables in schema app to vestry_app;
grant usage, select on all sequences in schema app to vestry_app;
grant select, insert, update, delete on all tables in schema memory to vestry_memory;
grant usage, select on all sequences in schema memory to vestry_memory;

alter default privileges in schema app
    grant select, insert, update, delete on tables to vestry_app;
alter default privileges in schema app
    grant usage, select on sequences to vestry_app;
alter default privileges in schema memory
    grant select, insert, update, delete on tables to vestry_memory;
alter default privileges in schema memory
    grant usage, select on sequences to vestry_memory;

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
    'avatars',
    'avatars',
    true,
    2097152,
    array['image/jpeg', 'image/png', 'image/webp']
)
on conflict (id) do update
set
    public = excluded.public,
    file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;

do $$
begin
    if not exists (
        select 1
        from pg_policies
        where schemaname = 'storage'
          and tablename = 'objects'
          and policyname = 'avatars_public_read'
    ) then
        create policy avatars_public_read
        on storage.objects
        for select
        using (bucket_id = 'avatars');
    end if;
end
$$;
