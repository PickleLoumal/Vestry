set search_path = memory, public;

create table if not exists rag_intent_checkpoints (
    user_id text not null,
    session_id text not null,
    run_id text not null,
    status text not null default 'active'
        check (status in ('active', 'claimed', 'completed', 'abandoned')),
    frontier_index bigint not null default 0 check (frontier_index >= 0),
    checkpoint jsonb not null,
    checkpoint_hash text not null,
    version bigint not null default 1 check (version > 0),
    lease_id uuid,
    lease_expires_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (user_id, session_id, run_id)
);

-- This migration was developed in stages.  If an earlier draft already
-- created the table, leave its unverified checkpoints nullable so the runtime
-- can abandon them through the normal corruption path instead of trusting a
-- fabricated hash.  Every new admission always writes a real hash.
alter table rag_intent_checkpoints
    add column if not exists checkpoint_hash text;

create index if not exists idx_intent_checkpoints_recoverable
    on rag_intent_checkpoints (
        user_id, session_id, status, lease_expires_at, updated_at
    );

create unique index if not exists idx_intent_checkpoints_one_active_session
    on rag_intent_checkpoints (user_id, session_id)
    where status in ('active', 'claimed');

-- Admission is the execution fence.  Tool calls are journalled separately so
-- a recovered frontier can replay completed results and refuse to guess after
-- an ambiguous write-side crash.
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

alter table rag_intent_checkpoints enable row level security;
alter table rag_intent_tool_executions enable row level security;
drop policy if exists rag_intent_checkpoints_owner_all on rag_intent_checkpoints;
create policy rag_intent_checkpoints_owner_all on rag_intent_checkpoints
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

drop policy if exists rag_intent_tool_executions_owner_all
    on rag_intent_tool_executions;
create policy rag_intent_tool_executions_owner_all
on rag_intent_tool_executions
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());
