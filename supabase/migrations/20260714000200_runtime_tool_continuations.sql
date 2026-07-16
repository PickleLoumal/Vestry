set search_path = memory, public;

create table if not exists rag_tool_continuations (
    user_id text not null,
    session_id text not null,
    call_id text not null,
    run_id text,
    status text not null default 'pending'
        check (status in ('pending', 'resolved', 'claimed', 'completed')),
    snapshot jsonb not null,
    version bigint not null default 1 check (version > 0),
    decision_id uuid,
    resolved_at timestamptz,
    lease_id uuid,
    lease_expires_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (user_id, session_id, call_id)
);

-- The runtime bootstrap may have created the table before this migration ran.
-- Keep the migration additive so those installations receive the immutable
-- decision identity used by first-write-wins resolution as well.
alter table rag_tool_continuations
    add column if not exists decision_id uuid;
alter table rag_tool_continuations
    add column if not exists resolved_at timestamptz;

create index if not exists idx_tool_continuations_pending
    on rag_tool_continuations (user_id, session_id, status, updated_at desc);

create unique index if not exists idx_tool_continuations_decision_id
    on rag_tool_continuations (decision_id)
    where decision_id is not null;

alter table rag_tool_continuations enable row level security;
drop policy if exists rag_tool_continuations_owner_all on rag_tool_continuations;
create policy rag_tool_continuations_owner_all on rag_tool_continuations
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());
