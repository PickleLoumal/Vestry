set search_path = memory, public;

-- Forward-only upgrade for databases that already applied the original
-- durable-intent checkpoint migration.  A previously persisted checkpoint has
-- no trustworthy Python-canonical payload hash, so active rows are abandoned
-- rather than resumed under a fabricated integrity guarantee.  Terminal rows
-- retain no restart state and can safely receive the canonical empty hash.
alter table rag_intent_checkpoints
    add column if not exists checkpoint_hash text;

update rag_intent_checkpoints
set status = case
        when status in ('active', 'claimed') then 'abandoned'
        else status
    end,
    checkpoint = '{}'::jsonb,
    checkpoint_hash =
        'sha256:44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a',
    lease_id = null,
    lease_expires_at = null,
    updated_at = now()
where checkpoint_hash is null;

alter table rag_intent_checkpoints
    alter column checkpoint_hash set not null;

create table if not exists rag_intent_tool_executions (
    user_id text not null,
    session_id text not null,
    run_id text not null,
    call_id text not null,
    tool_name text not null,
    provider_turn bigint not null check (provider_turn >= 0),
    arguments_hash text not null,
    read_only boolean not null,
    status text not null default 'executing'
        check (status in ('executing', 'completed', 'uncertain')),
    lease_id uuid not null,
    output jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (user_id, session_id, run_id, call_id),
    foreign key (user_id, session_id, run_id)
        references rag_intent_checkpoints (user_id, session_id, run_id)
        on delete cascade
);

alter table rag_intent_tool_executions
    add column if not exists provider_turn bigint;

update rag_intent_tool_executions
set provider_turn = 0
where provider_turn is null;

alter table rag_intent_tool_executions
    alter column provider_turn set not null;

create index if not exists idx_intent_tool_executions_status
    on rag_intent_tool_executions (user_id, session_id, run_id, status);

create unique index if not exists idx_intent_write_execution_once
    on rag_intent_tool_executions (
        user_id, session_id, run_id, provider_turn, tool_name, arguments_hash
    )
    where read_only = false;

alter table rag_intent_tool_executions enable row level security;

drop policy if exists rag_intent_tool_executions_owner_all
    on rag_intent_tool_executions;
create policy rag_intent_tool_executions_owner_all
on rag_intent_tool_executions
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());
