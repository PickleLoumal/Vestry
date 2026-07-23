-- Run-scoped post-terminal accounting barrier.
--
-- The state tables are monotonic projections. The event table is append-only
-- and payload-free so acceptance can distinguish true quiescence from the
-- scheduler gap immediately after a client-visible run terminal.

set search_path = memory, public;

create unique index if not exists idx_session_meta_owner_session_unique
on rag_session_meta (user_id, session_id);

create table if not exists rag_run_accounting_barriers (
    user_id text not null,
    run_id text not null,
    session_id text not null,
    terminal_event text not null
        check (terminal_event in ('run_completed', 'run_failed')),
    terminal_global_seq bigint not null,
    expected_job_count integer not null check (expected_job_count >= 0),
    manifest_fingerprint text not null
        check (manifest_fingerprint ~ '^sha256:[0-9a-f]{64}$'),
    sealed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (user_id, run_id),
    unique (user_id, session_id, run_id),
    constraint rag_run_accounting_session_fkey
        foreign key (user_id, session_id)
        references rag_session_meta (user_id, session_id)
        on delete cascade,
    constraint rag_run_accounting_terminal_fkey
        foreign key (terminal_global_seq)
        references chat_run_events (global_seq)
        on delete restrict
);

create table if not exists rag_run_accounting_jobs (
    user_id text not null,
    run_id text not null,
    job_id text not null check (
        job_id ~ '^[A-Za-z0-9][A-Za-z0-9._:-]{0,191}$'
    ),
    job_kind text not null check (job_kind ~ '^[a-z][a-z0-9_]{0,95}$'),
    status text not null default 'expected' check (status in (
        'expected', 'registered', 'running',
        'completed', 'failed', 'cancelled'
    )),
    registered_at timestamptz,
    started_at timestamptz,
    terminal_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (user_id, run_id, job_id),
    constraint rag_run_accounting_jobs_barrier_fkey
        foreign key (user_id, run_id)
        references rag_run_accounting_barriers (user_id, run_id)
        on delete cascade,
    constraint rag_run_accounting_jobs_timestamps check (
        (status = 'expected'
            and registered_at is null
            and started_at is null
            and terminal_at is null)
        or (status = 'registered'
            and registered_at is not null
            and started_at is null
            and terminal_at is null)
        or (status = 'running'
            and registered_at is not null
            and started_at is not null
            and terminal_at is null)
        or (status in ('completed', 'failed', 'cancelled')
            and registered_at is not null
            and terminal_at is not null)
    )
);

create index if not exists idx_run_accounting_jobs_state
on rag_run_accounting_jobs (user_id, run_id, status, job_kind);

create table if not exists rag_run_accounting_events (
    event_seq bigserial primary key,
    user_id text not null,
    run_id text not null,
    session_id text not null,
    event_type text not null check (event_type in (
        'terminal_observed', 'job_expected', 'job_registered', 'job_started',
        'job_completed', 'job_failed', 'job_cancelled', 'barrier_sealed'
    )),
    job_id text,
    job_kind text,
    created_at timestamptz not null default now(),
    constraint rag_run_accounting_events_barrier_fkey
        foreign key (user_id, session_id, run_id)
        references rag_run_accounting_barriers (user_id, session_id, run_id)
        on delete cascade,
    constraint rag_run_accounting_events_job_fkey
        foreign key (user_id, run_id, job_id)
        references rag_run_accounting_jobs (user_id, run_id, job_id)
        on delete cascade,
    constraint rag_run_accounting_events_shape check (
        (event_type in ('terminal_observed', 'barrier_sealed')
            and job_id is null and job_kind is null)
        or (event_type in (
                'job_expected', 'job_registered', 'job_started',
                'job_completed', 'job_failed', 'job_cancelled'
            ) and job_id is not null and job_kind is not null)
    )
);

create unique index if not exists idx_run_accounting_events_run_fact
on rag_run_accounting_events (user_id, run_id, event_type)
where job_id is null;

create unique index if not exists idx_run_accounting_events_job_fact
on rag_run_accounting_events (user_id, run_id, job_id, event_type)
where job_id is not null;

create index if not exists idx_run_accounting_events_run_time
on rag_run_accounting_events (user_id, run_id, event_seq);

create or replace function enforce_run_accounting_barrier_state()
returns trigger
language plpgsql
as $$
declare
    terminal_matches boolean;
    actual_jobs integer;
    unregistered_jobs integer;
begin
    if tg_op = 'DELETE' then
        if pg_trigger_depth() > 1 then
            return old;
        end if;
        raise exception 'run accounting barriers are durable';
    end if;
    if tg_op = 'INSERT' then
        select exists (
            select 1
            from chat_run_events as event
            where event.global_seq = new.terminal_global_seq
              and event.user_id = new.user_id
              and event.session_id = new.session_id
              and event.run_id = new.run_id
              and event.item_kind = 'emitted_event'
              and event.event->>'event' = new.terminal_event
        ) into terminal_matches;
        if not terminal_matches then
            raise exception 'run accounting terminal is not durable';
        end if;
        return new;
    end if;
    if (new.user_id, new.run_id, new.session_id, new.terminal_event,
        new.terminal_global_seq, new.expected_job_count,
        new.manifest_fingerprint, new.created_at)
       is distinct from
       (old.user_id, old.run_id, old.session_id, old.terminal_event,
        old.terminal_global_seq, old.expected_job_count,
        old.manifest_fingerprint, old.created_at) then
        raise exception 'run accounting barrier identity is immutable';
    end if;
    if old.sealed_at is not null and new.sealed_at is distinct from old.sealed_at then
        raise exception 'run accounting barrier seal is immutable';
    end if;
    if old.sealed_at is null and new.sealed_at is not null then
        select count(*), count(*) filter (where status = 'expected')
        into actual_jobs, unregistered_jobs
        from rag_run_accounting_jobs
        where user_id = new.user_id and run_id = new.run_id;
        if actual_jobs <> new.expected_job_count or unregistered_jobs <> 0 then
            raise exception 'run accounting manifest is not ready to seal';
        end if;
    end if;
    return new;
end
$$;

drop trigger if exists trg_run_accounting_barrier_state
on rag_run_accounting_barriers;
create trigger trg_run_accounting_barrier_state
before insert or update or delete on rag_run_accounting_barriers
for each row execute function enforce_run_accounting_barrier_state();

create or replace function enforce_run_accounting_job_state()
returns trigger
language plpgsql
as $$
declare
    barrier_sealed timestamptz;
begin
    if tg_op = 'DELETE' then
        if pg_trigger_depth() > 1 then
            return old;
        end if;
        raise exception 'run accounting jobs are durable';
    end if;
    select sealed_at into barrier_sealed
    from rag_run_accounting_barriers
    where user_id = new.user_id and run_id = new.run_id;
    if tg_op = 'INSERT' then
        if new.status <> 'expected' or barrier_sealed is not null then
            raise exception 'accounting jobs must enter as expected before seal';
        end if;
        return new;
    end if;
    if (new.user_id, new.run_id, new.job_id, new.job_kind, new.created_at)
       is distinct from
       (old.user_id, old.run_id, old.job_id, old.job_kind, old.created_at) then
        raise exception 'run accounting job identity is immutable';
    end if;
    if old.status = new.status then
        return new;
    end if;
    if old.status = 'expected' then
        if new.status <> 'registered' or barrier_sealed is not null then
            raise exception 'invalid accounting job registration';
        end if;
    elsif old.status = 'registered' then
        if new.status not in ('running', 'completed', 'failed', 'cancelled') then
            raise exception 'invalid registered accounting job transition';
        end if;
    elsif old.status = 'running' then
        if new.status not in ('completed', 'failed', 'cancelled') then
            raise exception 'invalid running accounting job transition';
        end if;
    else
        raise exception 'terminal accounting job is immutable';
    end if;
    return new;
end
$$;

drop trigger if exists trg_run_accounting_job_state
on rag_run_accounting_jobs;
create trigger trg_run_accounting_job_state
before insert or update or delete on rag_run_accounting_jobs
for each row execute function enforce_run_accounting_job_state();

create or replace function enforce_run_accounting_event_append_only()
returns trigger
language plpgsql
as $$
begin
    if tg_op = 'DELETE' and pg_trigger_depth() > 1 then
        return old;
    end if;
    raise exception 'run accounting events are append-only';
end
$$;

drop trigger if exists trg_run_accounting_event_append_only
on rag_run_accounting_events;
create trigger trg_run_accounting_event_append_only
before update or delete on rag_run_accounting_events
for each row execute function enforce_run_accounting_event_append_only();

alter table rag_run_accounting_barriers enable row level security;
alter table rag_run_accounting_jobs enable row level security;
alter table rag_run_accounting_events enable row level security;

drop policy if exists rag_run_accounting_barriers_owner_select
on rag_run_accounting_barriers;
create policy rag_run_accounting_barriers_owner_select
on rag_run_accounting_barriers
for select using (user_id = current_memory_user_id());
drop policy if exists rag_run_accounting_barriers_owner_insert
on rag_run_accounting_barriers;
create policy rag_run_accounting_barriers_owner_insert
on rag_run_accounting_barriers
for insert with check (user_id = current_memory_user_id());
drop policy if exists rag_run_accounting_barriers_owner_update
on rag_run_accounting_barriers;
create policy rag_run_accounting_barriers_owner_update
on rag_run_accounting_barriers
for update using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

drop policy if exists rag_run_accounting_jobs_owner_select
on rag_run_accounting_jobs;
create policy rag_run_accounting_jobs_owner_select
on rag_run_accounting_jobs
for select using (user_id = current_memory_user_id());
drop policy if exists rag_run_accounting_jobs_owner_insert
on rag_run_accounting_jobs;
create policy rag_run_accounting_jobs_owner_insert
on rag_run_accounting_jobs
for insert with check (user_id = current_memory_user_id());
drop policy if exists rag_run_accounting_jobs_owner_update
on rag_run_accounting_jobs;
create policy rag_run_accounting_jobs_owner_update
on rag_run_accounting_jobs
for update using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

drop policy if exists rag_run_accounting_events_owner_select
on rag_run_accounting_events;
create policy rag_run_accounting_events_owner_select
on rag_run_accounting_events
for select using (user_id = current_memory_user_id());
drop policy if exists rag_run_accounting_events_owner_insert
on rag_run_accounting_events;
create policy rag_run_accounting_events_owner_insert
on rag_run_accounting_events
for insert with check (user_id = current_memory_user_id());

do $$
begin
    if exists (select 1 from pg_roles where rolname = 'vestry_memory') then
        revoke delete on rag_run_accounting_barriers from vestry_memory;
        revoke delete on rag_run_accounting_jobs from vestry_memory;
        revoke update, delete on rag_run_accounting_events from vestry_memory;
        grant select, insert, update on rag_run_accounting_barriers
            to vestry_memory;
        grant select, insert, update on rag_run_accounting_jobs
            to vestry_memory;
        grant select, insert on rag_run_accounting_events to vestry_memory;
        grant usage, select on sequence rag_run_accounting_events_event_seq_seq
            to vestry_memory;
    end if;
end
$$;
