-- Durable, chat-backed Automation definitions and run queue.
--
-- These tables live beside the existing RAG/session tables in the private
-- `memory` schema. Vestry's backend sets app.current_user_id for every scoped
-- MemoryService transaction; RLS therefore remains effective even if a future
-- deployment grants the runtime role broader schema access.

create schema if not exists memory;
create extension if not exists pgcrypto with schema public;

create table if not exists memory.automations (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    name text not null,
    instruction text not null,
    status text not null default 'active'
        check (status in ('active', 'paused', 'completed')),
    triggers jsonb not null,
    execution_config jsonb not null default '{}'::jsonb,
    grants jsonb not null default '[]'::jsonb,
    version integer not null default 1 check (version > 0),
    next_run_at timestamptz,
    consecutive_failures integer not null default 0
        check (consecutive_failures >= 0),
    pause_reason text,
    event_cursor_at timestamptz not null default now(),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (jsonb_typeof(triggers) = 'object'),
    check (jsonb_typeof(execution_config) = 'object'),
    check (jsonb_typeof(grants) = 'array')
);

create table if not exists memory.automation_runs (
    id uuid primary key default gen_random_uuid(),
    automation_id uuid not null references memory.automations(id) on delete cascade,
    user_id text not null,
    trigger text not null check (trigger in ('scheduled', 'event', 'manual')),
    status text not null default 'queued'
        check (status in (
            'queued', 'running', 'needs_approval',
            'succeeded', 'failed', 'cancelled'
        )),
    occurrence_key text not null,
    scheduled_for timestamptz,
    available_at timestamptz not null default now(),
    instruction_snapshot text not null,
    config_snapshot jsonb not null default '{}'::jsonb,
    grants_snapshot jsonb not null default '[]'::jsonb,
    trigger_facts_snapshot jsonb not null default '[]'::jsonb,
    contributing_event_ids jsonb not null default '[]'::jsonb,
    definition_version integer not null default 1 check (definition_version > 0),
    attempt_count integer not null default 0 check (attempt_count >= 0),
    coalesced_count integer not null default 0 check (coalesced_count >= 0),
    reviewed_at timestamptz,
    error text,
    lease_owner text,
    lease_expires_at timestamptz,
    started_at timestamptz,
    completed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (automation_id, occurrence_key),
    check (jsonb_typeof(config_snapshot) = 'object'),
    check (jsonb_typeof(grants_snapshot) = 'array'),
    check (jsonb_typeof(trigger_facts_snapshot) = 'array'),
    check (jsonb_typeof(contributing_event_ids) = 'array')
);

alter table memory.automation_runs
    add column if not exists definition_version integer not null default 1;

create table if not exists memory.automation_run_attempts (
    id uuid primary key default gen_random_uuid(),
    run_id uuid not null references memory.automation_runs(id) on delete cascade,
    user_id text not null,
    attempt_no integer not null check (attempt_no > 0),
    chat_run_id text not null unique,
    status text not null default 'running'
        check (status in (
            'running', 'needs_approval', 'succeeded', 'failed', 'cancelled'
        )),
    lease_owner text not null,
    lease_expires_at timestamptz not null,
    heartbeat_at timestamptz not null,
    error text,
    started_at timestamptz not null default now(),
    completed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (run_id, attempt_no)
);

create table if not exists memory.automation_events (
    id uuid primary key,
    user_id text not null,
    event_type text not null,
    source_ref text not null,
    occurred_at timestamptz not null,
    payload jsonb not null,
    created_at timestamptz not null default now(),
    check (jsonb_typeof(payload) = 'object')
);

create table if not exists memory.automation_event_deliveries (
    automation_id uuid not null references memory.automations(id) on delete cascade,
    event_id uuid not null references memory.automation_events(id) on delete cascade,
    run_id uuid references memory.automation_runs(id) on delete set null,
    matched_at timestamptz not null default now(),
    primary key (automation_id, event_id)
);

create index if not exists idx_automations_owner_status_next
    on memory.automations (user_id, status, next_run_at);
create index if not exists idx_automation_runs_owner_created
    on memory.automation_runs (user_id, created_at desc);
create index if not exists idx_automation_runs_due
    on memory.automation_runs (available_at, created_at)
    where status = 'queued';
create unique index if not exists idx_automation_runs_one_active
    on memory.automation_runs (automation_id)
    where status in ('running', 'needs_approval');
create index if not exists idx_automation_attempts_run
    on memory.automation_run_attempts (run_id, attempt_no desc);
create index if not exists idx_automation_attempts_expired_lease
    on memory.automation_run_attempts (lease_expires_at)
    where status = 'running';
create index if not exists idx_automation_events_owner_type_time
    on memory.automation_events (user_id, event_type, occurred_at desc);

alter table memory.automations enable row level security;
alter table memory.automation_runs enable row level security;
alter table memory.automation_run_attempts enable row level security;
alter table memory.automation_events enable row level security;
alter table memory.automation_event_deliveries enable row level security;

drop policy if exists automations_owner_all on memory.automations;
create policy automations_owner_all on memory.automations
for all
using (user_id = current_setting('app.current_user_id', true))
with check (user_id = current_setting('app.current_user_id', true));

drop policy if exists automation_runs_owner_all on memory.automation_runs;
create policy automation_runs_owner_all on memory.automation_runs
for all
using (user_id = current_setting('app.current_user_id', true))
with check (user_id = current_setting('app.current_user_id', true));

drop policy if exists automation_run_attempts_owner_all
    on memory.automation_run_attempts;
create policy automation_run_attempts_owner_all
    on memory.automation_run_attempts
for all
using (user_id = current_setting('app.current_user_id', true))
with check (user_id = current_setting('app.current_user_id', true));

drop policy if exists automation_events_owner_all on memory.automation_events;
create policy automation_events_owner_all on memory.automation_events
for all
using (user_id = current_setting('app.current_user_id', true))
with check (user_id = current_setting('app.current_user_id', true));

drop policy if exists automation_event_deliveries_owner_all on memory.automation_event_deliveries;
create policy automation_event_deliveries_owner_all on memory.automation_event_deliveries
for all
using (exists (
    select 1 from memory.automations a
    where a.id = automation_id
      and a.user_id = current_setting('app.current_user_id', true)
))
with check (exists (
    select 1 from memory.automations a
    where a.id = automation_id
      and a.user_id = current_setting('app.current_user_id', true)
));

-- The embedded scheduler cannot set an owner scope until it knows which owner
-- has runnable work. Expose only that minimal identifier list through a private,
-- fixed-search-path function; all actual reads and writes remain owner-scoped.
create or replace function memory.list_runnable_automation_user_ids(
    at_time timestamptz,
    max_users integer default 100
)
returns table(user_id text)
language sql
security definer
set search_path = memory, pg_temp
as $$
    select candidate.user_id
    from (
        select definition.user_id
        from automations as definition
        where definition.status = 'active'
          and definition.next_run_at is not null
          and definition.next_run_at <= at_time
        union
        select run.user_id
        from automation_runs as run
        where run.status = 'queued'
          and run.available_at <= at_time
        union
        select attempt.user_id
        from automation_run_attempts as attempt
        where attempt.status = 'running'
          and attempt.lease_expires_at <= at_time
    ) as candidate
    where candidate.user_id is not null
    order by candidate.user_id
    limit least(greatest(max_users, 1), 1000)
$$;

revoke all on function memory.list_runnable_automation_user_ids(
    timestamptz, integer
) from public;

do $$
begin
    if exists (select 1 from pg_roles where rolname = 'vestry_memory') then
        grant execute on function memory.list_runnable_automation_user_ids(
            timestamptz, integer
        ) to vestry_memory;
    end if;
end
$$;
