set search_path = memory, public;

-- Append-only, payload-free execution facts for exact tool cost/duplication
-- accounting. The canonical execution journal answers "what may be replayed";
-- this table answers "what logical and physical work actually happened".
create table rag_intent_tool_execution_attempts (
    event_id uuid primary key default gen_random_uuid(),
    user_id text not null,
    session_id text not null,
    run_id text not null,
    attempt_id uuid not null,
    provider_call_id text not null check (btrim(provider_call_id) <> ''),
    journal_call_id text,
    related_attempt_id uuid,
    lease_id uuid not null,
    provider_turn bigint not null check (provider_turn >= 0),
    tool_name text not null check (btrim(tool_name) <> ''),
    arguments_hash text not null
        check (arguments_hash ~ '^sha256:[0-9a-f]{64}$'),
    semantic_key text not null check (btrim(semantic_key) <> ''),
    read_only boolean not null,
    stage text not null check (stage in (
        'logical_admitted', 'deduplicated', 'journal_claimed',
        'replay', 'physical_started', 'physical_completed',
        'physical_cancelled', 'physical_failed', 'uncertain'
    )),
    source_revision text,
    outcome text,
    created_at timestamptz not null default now(),
    unique (user_id, session_id, run_id, attempt_id, stage),
    check (
        (stage = 'logical_admitted'
            and journal_call_id is null and related_attempt_id is null
            and source_revision is null and outcome is null)
        or (stage = 'deduplicated'
            and journal_call_id is null and related_attempt_id is not null
            and source_revision is null and outcome is null)
        or (stage in (
                'journal_claimed', 'replay', 'physical_started', 'uncertain'
            )
            and journal_call_id is not null and related_attempt_id is null
            and source_revision is null and outcome is null)
        or (stage = 'physical_completed'
            and journal_call_id is not null and related_attempt_id is null
            and outcome is not null
            and outcome in ('success', 'error'))
        or (stage = 'physical_cancelled'
            and journal_call_id is not null and related_attempt_id is null
            and source_revision is null
            and outcome is not null and outcome = 'cancelled')
        or (stage = 'physical_failed'
            and journal_call_id is not null and related_attempt_id is null
            and source_revision is null
            and outcome is not null and btrim(outcome) <> '')
    )
);

create index idx_intent_tool_attempts_run_time
    on rag_intent_tool_execution_attempts (
        user_id, session_id, run_id, created_at, event_id
    );

create index idx_intent_tool_attempts_semantic_stage
    on rag_intent_tool_execution_attempts (
        user_id, run_id, semantic_key, stage
    );

alter table rag_intent_tool_execution_attempts enable row level security;

create policy rag_intent_tool_execution_attempts_owner_select
on rag_intent_tool_execution_attempts
for select using (user_id = current_memory_user_id());

create policy rag_intent_tool_execution_attempts_owner_insert
on rag_intent_tool_execution_attempts
for insert with check (user_id = current_memory_user_id());

-- Runtime credentials can append and inspect facts, but cannot rewrite the
-- acceptance record. Migration/maintenance ownership retains break-glass
-- authority for regulated retention and user-erasure workflows.
revoke update, delete on rag_intent_tool_execution_attempts from vestry_memory;
grant select, insert on rag_intent_tool_execution_attempts to vestry_memory;
