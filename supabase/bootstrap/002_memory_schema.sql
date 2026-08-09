-- Supabase memory schema bootstrap for Vestry.
--
-- Run after 001_project_bootstrap.sql with a migration/maintenance role.
-- Required psql variable:
--   embedding_dim  -- usually the same value as RAG_EMBEDDING_DIM

set search_path = memory, public;

create extension if not exists pgcrypto with schema public;
create extension if not exists vector with schema public;

create or replace function current_memory_user_id()
returns text
language sql
stable
as $$
    select nullif(current_setting('app.current_user_id', true), '')
$$;

create table if not exists rag_documents (
    id text primary key,
    collection text not null,
    document text not null,
    metadata jsonb default '{}'::jsonb,
    embedding vector(:embedding_dim),
    created_at timestamptz default now(),
    updated_at timestamptz default now()
);

create table if not exists rag_knowledge (
    id text primary key,
    category text not null,
    source text not null,
    title text not null,
    content text not null,
    tags text[] default '{}',
    metadata jsonb default '{}'::jsonb,
    embedding vector(:embedding_dim),
    created_at timestamptz default now(),
    updated_at timestamptz default now()
);

create table if not exists rag_conversations (
    id text primary key,
    user_id text,
    session_id text not null,
    query text not null,
    response_summary text not null,
    tools_used text[] default '{}',
    output_schema text,
    answer_plain_text text,
    thinking_steps jsonb,
    thinking_start_ms bigint,
    reasoning_text text,
    interaction_kind text,
    interaction_metadata jsonb,
    tool_permissions jsonb,
    document jsonb,
    attribution jsonb,
    embedding vector(:embedding_dim),
    success boolean default true,
    created_at timestamptz default now(),
    constraint rag_conversations_attribution_pair check (
        (document is null) = (attribution is null)
        and (
            document is null
            or (
                document @> '{"schema_version": 2}'::jsonb
                and attribution @> '{"schema_version": 2}'::jsonb
                and document->>'document_id' = attribution->>'document_id'
                and document->>'revision' = attribution->>'revision'
            )
        )
    ),
    constraint rag_conversations_successful_answer check (
        success is not true
        or coalesce(interaction_kind, 'chat_turn') <> 'chat_turn'
        or (document is not null and attribution is not null)
    )
);

create table if not exists rag_session_meta (
    session_id text primary key,
    user_id text,
    title text not null,
    title_status text,
    title_source text,
    title_error text,
    title_updated_at timestamptz,
    is_pinned boolean not null default false,
    archived_at timestamptz,
    updated_at timestamptz default now()
);

-- Backend-private checkpoints for resumable question/permission turns. These
-- rows are never projected into session history responses.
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

create index if not exists idx_tool_continuations_pending
    on rag_tool_continuations (user_id, session_id, status, updated_at desc);

create unique index if not exists idx_tool_continuations_decision_id
    on rag_tool_continuations (decision_id)
    where decision_id is not null;

-- Private restart points for long-running provider/tool intents. The row is
-- advanced only after a completed tool frontier, so recovery continues with
-- the next provider request and never intentionally re-runs committed tools.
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
    cancel_requested_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (user_id, session_id, run_id)
);

create index if not exists idx_intent_checkpoints_recoverable
    on rag_intent_checkpoints (
        user_id, session_id, status, lease_expires_at, updated_at
    );

create unique index if not exists idx_intent_checkpoints_one_active_session
    on rag_intent_checkpoints (user_id, session_id)
    where status in ('active', 'claimed');

-- A tool result is part of the durable frontier. Completed calls are replayed
-- after recovery; interrupted writes stay uncertain until reconciled instead
-- of being executed twice.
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

create index if not exists idx_intent_tool_executions_status
    on rag_intent_tool_executions (user_id, session_id, run_id, status);

create unique index if not exists idx_intent_write_execution_once
    on rag_intent_tool_executions (
        user_id, session_id, run_id, provider_turn, tool_name, arguments_hash
    )
    where read_only = false;

-- Immutable execution facts distinguish provider-visible logical calls,
-- journal replay/dedupe, and physical work. Raw arguments and outputs never
-- enter this acceptance/operations audit surface.
create table if not exists rag_intent_tool_execution_attempts (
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

create index if not exists idx_intent_tool_attempts_run_time
    on rag_intent_tool_execution_attempts (
        user_id, session_id, run_id, created_at, event_id
    );

create index if not exists idx_intent_tool_attempts_semantic_stage
    on rag_intent_tool_execution_attempts (
        user_id, run_id, semantic_key, stage
    );

create index if not exists idx_session_meta_owner_archive
    on rag_session_meta (user_id, archived_at);

create index if not exists idx_session_meta_owner_pinned
    on rag_session_meta (user_id, updated_at desc)
    where is_pinned = true and archived_at is null;

create table if not exists rag_user_skill_preferences (
    actor text primary key,
    payload jsonb not null default '{}'::jsonb,
    updated_at timestamptz default now()
);

create table if not exists automations (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    name text not null,
    instruction text not null,
    status text not null default 'active'
        check (status in ('active', 'paused', 'completed')),
    triggers jsonb not null,
    meta jsonb not null default '{}'::jsonb,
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
    check (jsonb_typeof(meta) = 'object'),
    check (jsonb_typeof(execution_config) = 'object'),
    check (jsonb_typeof(grants) = 'array')
);

create table if not exists automation_runs (
    id uuid primary key default gen_random_uuid(),
    automation_id uuid not null references automations(id) on delete cascade,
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
    trigger_evidence_snapshot jsonb not null default '[]'::jsonb,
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
    check (jsonb_typeof(trigger_evidence_snapshot) = 'array'),
    check (jsonb_typeof(contributing_event_ids) = 'array')
);

create table if not exists automation_run_attempts (
    id uuid primary key default gen_random_uuid(),
    run_id uuid not null references automation_runs(id) on delete cascade,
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

create table if not exists automation_events (
    id uuid primary key,
    user_id text not null,
    event_type text not null,
    source_ref text not null,
    occurred_at timestamptz not null,
    payload jsonb not null,
    created_at timestamptz not null default now(),
    check (jsonb_typeof(payload) = 'object')
);

create table if not exists automation_event_deliveries (
    automation_id uuid not null references automations(id) on delete cascade,
    event_id uuid not null references automation_events(id) on delete cascade,
    run_id uuid references automation_runs(id) on delete set null,
    matched_at timestamptz not null default now(),
    primary key (automation_id, event_id)
);

create table if not exists rag_dream_profile_blocks (
    id uuid primary key default gen_random_uuid(),
    user_id text not null unique,
    title text not null,
    current_revision_id uuid,
    current_revision_no bigint,
    content_markdown text not null default '',
    source text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists rag_dream_profile_revisions (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    revision_no bigint not null,
    source text not null,
    title text not null,
    title_before text not null,
    base_revision_id uuid,
    content_before text not null default '',
    content_after text not null default '',
    evaluation_id uuid,
    created_at timestamptz not null default now()
);

create unique index if not exists idx_dream_profile_revisions_owner_id
on rag_dream_profile_revisions (user_id, id);

create unique index if not exists idx_dream_profile_revisions_owner_no
on rag_dream_profile_revisions (user_id, revision_no);

create table if not exists rag_dream_profile_evaluations (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    base_revision_id uuid,
    base_revision_no bigint not null check (base_revision_no >= 0),
    decision text not null check (decision in ('update', 'no_change', 'blocked')),
    status text not null check (status in ('planned', 'recorded', 'committed')),
    candidate_title text,
    candidate_content_markdown text,
    evaluated_claims jsonb not null default '[]'::jsonb,
    conflicts jsonb not null default '[]'::jsonb,
    stale_claims jsonb not null default '[]'::jsonb,
    evidence_refs jsonb not null default '[]'::jsonb,
    context_snapshot jsonb not null default '{}'::jsonb,
    snapshot_id text,
    change_set_hash text,
    operations jsonb not null default '[]'::jsonb,
    automation_id text,
    automation_run_id text,
    automation_attempt_id text,
    committed_revision_id uuid,
    created_at timestamptz not null default now(),
    committed_at timestamptz,
    check (jsonb_typeof(evaluated_claims) = 'array'),
    check (jsonb_typeof(conflicts) = 'array'),
    check (jsonb_typeof(stale_claims) = 'array'),
    check (jsonb_typeof(evidence_refs) = 'array'),
    check (jsonb_typeof(context_snapshot) = 'object'),
    constraint dream_profile_evaluations_operations_array
        check (jsonb_typeof(operations) = 'array'),
    check (
        (decision = 'update' and candidate_title is not null
            and candidate_content_markdown is not null)
        or decision in ('no_change', 'blocked')
    ),
    constraint dream_profile_evaluations_base_revision_fkey
        foreign key (user_id, base_revision_id)
        references rag_dream_profile_revisions (user_id, id)
);

create unique index if not exists idx_dream_profile_evaluations_owner_id
on rag_dream_profile_evaluations (user_id, id);

create index if not exists idx_dream_profile_evaluations_owner_created
on rag_dream_profile_evaluations (user_id, created_at desc);

create unique index if not exists idx_dream_profile_evaluations_change_set
on rag_dream_profile_evaluations (user_id, change_set_hash)
where change_set_hash is not null;

do $$
begin
    if not exists (
        select 1 from pg_constraint
        where conname = 'dream_profile_blocks_current_revision_fkey'
          and conrelid = 'rag_dream_profile_blocks'::regclass
    ) then
        alter table rag_dream_profile_blocks
            add constraint dream_profile_blocks_current_revision_fkey
            foreign key (user_id, current_revision_id)
            references rag_dream_profile_revisions (user_id, id);
    end if;

    if not exists (
        select 1 from pg_constraint
        where conname = 'dream_profile_revisions_base_revision_fkey'
          and conrelid = 'rag_dream_profile_revisions'::regclass
    ) then
        alter table rag_dream_profile_revisions
            add constraint dream_profile_revisions_base_revision_fkey
            foreign key (user_id, base_revision_id)
            references rag_dream_profile_revisions (user_id, id);
    end if;

    if not exists (
        select 1 from pg_constraint
        where conname = 'dream_profile_revisions_evaluation_fkey'
          and conrelid = 'rag_dream_profile_revisions'::regclass
    ) then
        alter table rag_dream_profile_revisions
            add constraint dream_profile_revisions_evaluation_fkey
            foreign key (user_id, evaluation_id)
            references rag_dream_profile_evaluations (user_id, id);
    end if;

    if not exists (
        select 1 from pg_constraint
        where conname = 'dream_profile_evaluations_committed_revision_fkey'
          and conrelid = 'rag_dream_profile_evaluations'::regclass
    ) then
        alter table rag_dream_profile_evaluations
            add constraint dream_profile_evaluations_committed_revision_fkey
            foreign key (user_id, committed_revision_id)
            references rag_dream_profile_revisions (user_id, id);
    end if;
end
$$;

create table if not exists rag_dream_profile_read_cursors (
    user_id text primary key,
    last_seen_revision_id uuid not null,
    last_seen_revision_no bigint not null check (last_seen_revision_no > 0),
    updated_at timestamptz not null default now(),
    constraint dream_profile_read_cursors_revision_fkey
        foreign key (user_id, last_seen_revision_id)
        references rag_dream_profile_revisions (user_id, id)
        on delete cascade
);

create table if not exists rag_interaction_feedback (
    interaction_id text primary key references rag_conversations(id) on delete cascade,
    user_id text,
    session_id text not null,
    actor text not null,
    vote smallint not null check (vote in (-1, 1)),
    created_at timestamptz default now(),
    updated_at timestamptz default now()
);

create table if not exists chat_run_events (
    global_seq bigserial primary key,
    run_id text not null,
    session_id text not null,
    seq integer not null,
    item_kind text not null default 'emitted_event',
    event jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    user_id text
);

create table if not exists chat_turns (
    user_id text not null,
    session_id text not null,
    turn_id text not null,
    ordinal bigint not null check (ordinal >= 0),
    kind text not null
        check (kind in ('regular', 'automation')),
    status text not null
        check (status in ('inProgress', 'completed', 'interrupted', 'failed')),
    client_user_message_id text,
    error jsonb,
    interrupt_requested_at timestamptz,
    started_at timestamptz not null default now(),
    completed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (user_id, session_id, turn_id),
    check ((status = 'failed') = (error is not null)),
    check ((status = 'inProgress') = (completed_at is null))
);

create table if not exists chat_turn_inputs (
    user_id text not null,
    session_id text not null,
    turn_id text not null,
    ordinal bigint not null check (ordinal >= 0),
    client_user_message_id text,
    input jsonb not null check (jsonb_typeof(input) = 'array'),
    state text not null check (state in ('pending', 'committed', 'cancelled')),
    accepted_at timestamptz not null default now(),
    committed_at timestamptz,
    primary key (user_id, session_id, turn_id, ordinal),
    foreign key (user_id, session_id, turn_id)
        references chat_turns (user_id, session_id, turn_id)
        on delete cascade,
    check ((state = 'committed') = (committed_at is not null))
);

create table if not exists chat_session_turn_state (
    user_id text not null,
    session_id text not null,
    active_turn_id text,
    interrupt_requested_at timestamptz,
    updated_at timestamptz not null default now(),
    primary key (user_id, session_id),
    foreign key (user_id, session_id, active_turn_id)
        references chat_turns (user_id, session_id, turn_id)
);

create table if not exists chat_thread_forks (
    user_id text not null,
    thread_id text not null,
    forked_from_id text not null,
    last_turn_id text,
    before_turn_id text,
    created_at timestamptz not null default now(),
    primary key (user_id, thread_id),
    check (last_turn_id is null or before_turn_id is null)
);

create table if not exists chat_thread_metadata (
    user_id text not null,
    thread_id text not null,
    metadata jsonb not null check (jsonb_typeof(metadata) = 'object'),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (user_id, thread_id)
);

create table if not exists chat_protocol_records (
    user_id text not null,
    thread_id text not null,
    turn_id text not null,
    sequence bigint not null check (sequence >= 1),
    source_key text not null check (source_key <> ''),
    source_sequence bigint not null check (source_sequence >= 0),
    record_kind text not null check (record_kind in (
        'turn_started', 'turn_completed',
        'item_started', 'item_delta', 'item_completed',
        'error', 'sidecar', 'context_marker'
    )),
    payload jsonb not null check (jsonb_typeof(payload) = 'object'),
    context_only boolean not null default false,
    created_at timestamptz not null default now(),
    primary key (user_id, thread_id, sequence),
    unique (user_id, thread_id, source_key, source_sequence),
    foreign key (user_id, thread_id, turn_id)
        references chat_turns (user_id, session_id, turn_id)
        on delete cascade,
    check ((record_kind = 'context_marker') = context_only)
);

create table if not exists chat_protocol_thread_state (
    user_id text not null,
    thread_id text not null,
    next_sequence bigint not null check (next_sequence >= 1),
    updated_at timestamptz not null default now(),
    primary key (user_id, thread_id)
);

create unique index if not exists idx_session_meta_owner_session_unique
on rag_session_meta (user_id, session_id);

create table if not exists chat_session_read_state (
    user_id text not null,
    session_id text not null,
    last_read_global_seq bigint not null default 0
        check (last_read_global_seq >= 0),
    updated_at timestamptz not null default now(),
    primary key (user_id, session_id),
    constraint chat_session_read_state_owner_session_fkey
        foreign key (user_id, session_id)
        references rag_session_meta (user_id, session_id)
        on delete cascade
);

-- Post-terminal accounting freezes the complete background-work manifest
-- before clients poll for quiescence. Projections are monotonic and the event
-- log is append-only/payload-free.
create table if not exists rag_run_accounting_barriers (
    user_id text not null,
    run_id text not null,
    session_id text not null,
    terminal_event text not null
        check (terminal_event in ('run_completed', 'run_interrupted', 'run_failed')),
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

create table if not exists rag_memory_short (
    id text primary key,
    session_id text not null,
    query text not null,
    response_summary text not null,
    tools_used text[] default '{}',
    output_schema text,
    answer_plain_text text,
    thinking_steps jsonb,
    thinking_start_ms bigint,
    reasoning_text text,
    interaction_kind text,
    interaction_metadata jsonb,
    tool_permissions jsonb,
    document jsonb,
    attribution jsonb,
    embedding vector(:embedding_dim),
    success boolean default true,
    importance_weight real default 1.0,
    created_at timestamptz default now(),
    expires_at timestamptz default (now() + interval '7 days'),
    constraint rag_memory_short_attribution_pair check (
        (document is null) = (attribution is null)
        and (
            document is null
            or (
                document @> '{"schema_version": 2}'::jsonb
                and attribution @> '{"schema_version": 2}'::jsonb
                and document->>'document_id' = attribution->>'document_id'
                and document->>'revision' = attribution->>'revision'
            )
        )
    ),
    constraint rag_memory_short_successful_answer check (
        success is not true
        or coalesce(interaction_kind, 'chat_turn') <> 'chat_turn'
        or (document is not null and attribution is not null)
    )
);

create table if not exists rag_memory_long (
    id text primary key,
    session_id text not null,
    summary text not null,
    key_insights text[] default '{}',
    tools_used text[] default '{}',
    entities_extracted text[] default '{}',
    emotional_tone text,
    interaction_count integer default 0,
    query_themes text[] default '{}',
    tool_runtime_state jsonb,
    embedding vector(:embedding_dim),
    importance_weight real default 1.0,
    created_at timestamptz default now(),
    session_start timestamptz,
    session_end timestamptz
);

create table if not exists rag_memory_entity (
    id text primary key,
    entity_name text not null,
    entity_type text not null,
    entity_value text,
    entity_value_numeric double precision,
    source_type text not null,
    source_session_id text,
    source_interaction_id text,
    confidence real not null default 0.5,
    corroboration_count integer default 1,
    tags text[] default '{}',
    metadata jsonb default '{}',
    embedding vector(:embedding_dim),
    first_seen_at timestamptz default now(),
    last_seen_at timestamptz default now(),
    superseded_by text
);

create table if not exists rag_memory_curated (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    memory_type text not null,
    title text not null,
    body text not null,
    embedding vector(:embedding_dim),
    source text not null,
    source_session_id text,
    confidence real not null default 0.8,
    superseded_by uuid references rag_memory_curated(id) on delete set null,
    last_referenced_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_rag_documents_collection on rag_documents (collection);
create index if not exists idx_knowledge_category on rag_knowledge (category);
create index if not exists idx_knowledge_source on rag_knowledge (source);
create index if not exists idx_knowledge_tags on rag_knowledge using gin (tags);
create index if not exists idx_conversations_session on rag_conversations (session_id);
create index if not exists idx_conversations_user_session on rag_conversations (user_id, session_id);
create index if not exists idx_conversations_created on rag_conversations (created_at desc);
create index if not exists idx_conversations_session_created on rag_conversations (session_id, created_at desc);
create index if not exists idx_dream_profile_revisions_user_created on rag_dream_profile_revisions (user_id, created_at desc);
create index if not exists idx_interaction_feedback_session on rag_interaction_feedback (session_id);
create index if not exists idx_interaction_feedback_user_session on rag_interaction_feedback (user_id, session_id);
create unique index if not exists idx_chat_run_events_run_kind_seq on chat_run_events (run_id, item_kind, seq);
create unique index if not exists idx_chat_turns_one_active_thread
    on chat_turns (user_id, session_id)
    where status = 'inProgress';
create index if not exists idx_chat_turns_thread_started
    on chat_turns (user_id, session_id, ordinal);
create unique index if not exists idx_chat_turns_thread_ordinal
    on chat_turns (user_id, session_id, ordinal);
create index if not exists idx_chat_turn_inputs_pending
    on chat_turn_inputs (user_id, session_id, turn_id, ordinal)
    where state = 'pending';
create index if not exists idx_chat_protocol_records_turn_sequence
    on chat_protocol_records (user_id, thread_id, turn_id, sequence);
do $$
begin
    if exists (
        select 1
        from chat_run_events
        where item_kind = 'emitted_event'
          and event->>'event' in ('run_completed', 'run_interrupted', 'run_failed')
        group by run_id
        having count(*) > 1
    ) then
        raise exception 'chat_run_events contains multiple terminals for one run';
    end if;
    if exists (
        select 1
        from chat_run_events
        where item_kind = 'emitted_event'
          and event->>'event' = 'run_started'
        group by run_id
        having count(*) > 1
    ) then
        raise exception 'chat_run_events contains multiple starts for one run';
    end if;
end
$$;
create unique index if not exists idx_chat_run_events_one_terminal
    on chat_run_events (run_id)
    where item_kind = 'emitted_event'
      and event->>'event' in ('run_completed', 'run_interrupted', 'run_failed');
create unique index if not exists idx_chat_run_events_one_start
    on chat_run_events (run_id)
    where item_kind = 'emitted_event'
      and event->>'event' = 'run_started';
create index if not exists idx_chat_run_events_session_seq on chat_run_events (session_id, global_seq);
create index if not exists idx_chat_run_events_user_session_seq on chat_run_events (user_id, session_id, global_seq);
create index if not exists idx_chat_run_events_session_created on chat_run_events (session_id, created_at);
create index if not exists idx_chat_run_events_run on chat_run_events (run_id, seq);
create index if not exists idx_run_accounting_jobs_state on rag_run_accounting_jobs (user_id, run_id, status, job_kind);
create unique index if not exists idx_run_accounting_events_run_fact on rag_run_accounting_events (user_id, run_id, event_type) where job_id is null;
create unique index if not exists idx_run_accounting_events_job_fact on rag_run_accounting_events (user_id, run_id, job_id, event_type) where job_id is not null;
create index if not exists idx_run_accounting_events_run_time on rag_run_accounting_events (user_id, run_id, event_seq);
create index if not exists idx_automations_owner_status_next on automations (user_id, status, next_run_at);
create index if not exists idx_automation_runs_owner_created on automation_runs (user_id, created_at desc);
create index if not exists idx_automation_runs_due on automation_runs (available_at, created_at) where status = 'queued';
create unique index if not exists idx_automation_runs_one_active on automation_runs (automation_id) where status in ('running', 'needs_approval');
create index if not exists idx_automation_attempts_run on automation_run_attempts (run_id, attempt_no desc);
create index if not exists idx_automation_attempts_expired_lease on automation_run_attempts (lease_expires_at) where status = 'running';
create index if not exists idx_automation_events_owner_type_time on automation_events (user_id, event_type, occurred_at desc);
create index if not exists idx_short_session on rag_memory_short (session_id);
create index if not exists idx_short_session_created on rag_memory_short (session_id, created_at desc);
create index if not exists idx_short_created on rag_memory_short (created_at desc);
create index if not exists idx_short_expires on rag_memory_short (expires_at);
create index if not exists idx_long_session on rag_memory_long (session_id);
create index if not exists idx_long_created on rag_memory_long (created_at desc);
create index if not exists idx_long_themes on rag_memory_long using gin (query_themes);
create index if not exists idx_entity_name on rag_memory_entity (entity_name);
create index if not exists idx_entity_type on rag_memory_entity (entity_type);
create index if not exists idx_entity_source on rag_memory_entity (source_type);
create index if not exists idx_entity_confidence on rag_memory_entity (confidence desc);
create index if not exists idx_entity_last_seen on rag_memory_entity (last_seen_at desc);
create index if not exists idx_entity_name_type on rag_memory_entity (entity_name, entity_type);
create index if not exists idx_entity_tags on rag_memory_entity using gin (tags);
create index if not exists idx_curated_user_type on rag_memory_curated (user_id, memory_type);
create index if not exists idx_curated_user_active on rag_memory_curated (user_id) where superseded_by is null;
do $$
begin
    create index if not exists idx_rag_documents_embedding
    on rag_documents using ivfflat (embedding vector_cosine_ops) with (lists = 100);
exception when others then
    null;
end
$$;

do $$
begin
    create index if not exists idx_knowledge_embedding
    on rag_knowledge using ivfflat (embedding vector_cosine_ops) with (lists = 50);
exception when others then
    null;
end
$$;

do $$
begin
    create index if not exists idx_curated_embedding
    on rag_memory_curated using hnsw (embedding vector_cosine_ops);
exception when others then
    create index if not exists idx_curated_embedding
    on rag_memory_curated using ivfflat (embedding vector_cosine_ops);
end
$$;

create or replace function current_user_owns_memory_session(target_session_id text)
returns boolean
language sql
stable
as $$
    select exists (
        select 1
        from rag_session_meta
        where session_id = target_session_id
          and user_id = current_memory_user_id()
    )
$$;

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
            select 1 from chat_run_events as event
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

do $$
declare
    table_name text;
begin
    foreach table_name in array array[
        'rag_documents',
        'rag_knowledge',
        'rag_conversations',
        'rag_session_meta',
        'rag_tool_continuations',
        'rag_intent_checkpoints',
        'rag_intent_tool_executions',
        'rag_intent_tool_execution_attempts',
        'automations',
        'automation_runs',
        'automation_run_attempts',
        'automation_events',
        'automation_event_deliveries',
        'rag_dream_profile_blocks',
        'rag_dream_profile_revisions',
        'rag_dream_profile_evaluations',
        'rag_dream_profile_read_cursors',
        'rag_interaction_feedback',
        'chat_run_events',
        'chat_turns',
        'chat_turn_inputs',
        'chat_session_turn_state',
        'chat_thread_forks',
        'chat_thread_metadata',
        'chat_protocol_records',
        'chat_protocol_thread_state',
        'chat_session_read_state',
        'rag_run_accounting_barriers',
        'rag_run_accounting_jobs',
        'rag_run_accounting_events',
        'rag_memory_curated'
    ] loop
        execute format('alter table %I enable row level security', table_name);
        execute format('drop policy if exists %I on %I', table_name || '_owner_all', table_name);
    end loop;
end
$$;

create policy rag_documents_owner_all on rag_documents
for all using (current_memory_user_id() is not null)
with check (current_memory_user_id() is not null);

create policy rag_knowledge_owner_all on rag_knowledge
for all using (current_memory_user_id() is not null)
with check (current_memory_user_id() is not null);

create policy rag_conversations_owner_all on rag_conversations
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_session_meta_owner_all on rag_session_meta
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_tool_continuations_owner_all on rag_tool_continuations
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_intent_checkpoints_owner_all on rag_intent_checkpoints
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_intent_tool_executions_owner_all
on rag_intent_tool_executions
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

drop policy if exists rag_intent_tool_execution_attempts_owner_select
on rag_intent_tool_execution_attempts;
create policy rag_intent_tool_execution_attempts_owner_select
on rag_intent_tool_execution_attempts
for select using (user_id = current_memory_user_id());

drop policy if exists rag_intent_tool_execution_attempts_owner_insert
on rag_intent_tool_execution_attempts;
create policy rag_intent_tool_execution_attempts_owner_insert
on rag_intent_tool_execution_attempts
for insert with check (user_id = current_memory_user_id());

revoke update, delete on rag_intent_tool_execution_attempts from vestry_memory;
grant select, insert on rag_intent_tool_execution_attempts to vestry_memory;

create policy automations_owner_all on automations
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy automation_runs_owner_all on automation_runs
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy automation_run_attempts_owner_all on automation_run_attempts
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy automation_events_owner_all on automation_events
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy automation_event_deliveries_owner_all on automation_event_deliveries
for all using (exists (
    select 1 from automations a
    where a.id = automation_id and a.user_id = current_memory_user_id()
))
with check (exists (
    select 1 from automations a
    where a.id = automation_id and a.user_id = current_memory_user_id()
));

create or replace function list_runnable_automation_user_ids(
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

revoke all on function list_runnable_automation_user_ids(
    timestamptz, integer
) from public;

do $$
begin
    if exists (select 1 from pg_roles where rolname = 'vestry_memory') then
        grant execute on function list_runnable_automation_user_ids(
            timestamptz, integer
        ) to vestry_memory;
    end if;
end
$$;

create policy rag_dream_profile_blocks_owner_all on rag_dream_profile_blocks
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_dream_profile_revisions_owner_all on rag_dream_profile_revisions
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_dream_profile_evaluations_owner_all on rag_dream_profile_evaluations
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_dream_profile_read_cursors_owner_all on rag_dream_profile_read_cursors
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_interaction_feedback_owner_all on rag_interaction_feedback
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy chat_run_events_owner_all on chat_run_events
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy chat_turns_owner_all on chat_turns
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy chat_turn_inputs_owner_all on chat_turn_inputs
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy chat_session_turn_state_owner_all on chat_session_turn_state
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy chat_thread_forks_owner_all on chat_thread_forks
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy chat_thread_metadata_owner_all on chat_thread_metadata
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy chat_protocol_records_owner_all on chat_protocol_records
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy chat_protocol_thread_state_owner_all on chat_protocol_thread_state
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy chat_session_read_state_owner_all on chat_session_read_state
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_run_accounting_barriers_owner_all
on rag_run_accounting_barriers
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_run_accounting_jobs_owner_all
on rag_run_accounting_jobs
for all using (user_id = current_memory_user_id())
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

revoke delete on rag_run_accounting_barriers from vestry_memory;
revoke delete on rag_run_accounting_jobs from vestry_memory;
revoke update, delete on rag_run_accounting_events from vestry_memory;
grant select, insert, update on rag_run_accounting_barriers to vestry_memory;
grant select, insert, update on rag_run_accounting_jobs to vestry_memory;
grant select, insert on rag_run_accounting_events to vestry_memory;
grant usage, select on sequence rag_run_accounting_events_event_seq_seq
to vestry_memory;

create policy rag_memory_curated_owner_all on rag_memory_curated
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

alter table rag_user_skill_preferences enable row level security;
drop policy if exists rag_user_skill_preferences_owner_all on rag_user_skill_preferences;
create policy rag_user_skill_preferences_owner_all on rag_user_skill_preferences
for all using (actor = current_memory_user_id())
with check (actor = current_memory_user_id());

alter table rag_memory_short enable row level security;
drop policy if exists rag_memory_short_owner_all on rag_memory_short;
create policy rag_memory_short_owner_all on rag_memory_short
for all using (current_user_owns_memory_session(session_id))
with check (current_user_owns_memory_session(session_id));

alter table rag_memory_long enable row level security;
drop policy if exists rag_memory_long_owner_all on rag_memory_long;
create policy rag_memory_long_owner_all on rag_memory_long
for all using (current_user_owns_memory_session(session_id))
with check (current_user_owns_memory_session(session_id));

alter table rag_memory_entity enable row level security;
drop policy if exists rag_memory_entity_owner_all on rag_memory_entity;
create policy rag_memory_entity_owner_all on rag_memory_entity
for all using (current_user_owns_memory_session(source_session_id))
with check (current_user_owns_memory_session(source_session_id));

create table if not exists rag_attribution_evaluations (
    result_id text primary key,
    graph_id text not null,
    graph_hash text not null,
    run_id text not null,
    session_id text not null,
    document_id text not null,
    document_revision integer not null check (document_revision >= 1),
    evaluator_version text not null,
    checker_version text,
    payload jsonb not null,
    created_at timestamptz not null default now(),
    constraint rag_attribution_evaluations_payload_shape check (
        payload @> '{"schema_version": 1}'::jsonb
        and payload->>'result_id' = result_id
        and payload->>'graph_id' = graph_id
        and payload->>'graph_hash' = graph_hash
        and payload->>'run_id' = run_id
        and payload->>'session_id' = session_id
        and payload->>'document_id' = document_id
    )
);

create index if not exists idx_attribution_evaluations_run
on rag_attribution_evaluations (run_id, created_at desc);

create index if not exists idx_attribution_evaluations_graph
on rag_attribution_evaluations (graph_hash, created_at desc);

alter table rag_attribution_evaluations enable row level security;
drop policy if exists rag_attribution_evaluations_owner_all
on rag_attribution_evaluations;
create policy rag_attribution_evaluations_owner_all
on rag_attribution_evaluations
for all using (current_user_owns_memory_session(session_id))
with check (current_user_owns_memory_session(session_id));

create table if not exists rag_tool_result_snapshots (
    snapshot_id text primary key,
    interaction_id text not null,
    user_id text not null,
    session_id text not null,
    run_id text not null,
    call_id text not null,
    tool_name text not null,
    ledger_id text,
    arguments_hash text not null,
    payload_hash text not null,
    canonicalization_version text not null,
    extractor_version text not null,
    payload jsonb not null,
    captured_at timestamptz not null,
    constraint rag_tool_result_snapshots_payload_shape check (
        payload @> '{"schema_version": 1}'::jsonb
        and payload->>'snapshot_id' = snapshot_id
        and payload->>'interaction_id' = interaction_id
        and payload->>'user_id' = user_id
        and payload->>'session_id' = session_id
        and payload->>'run_id' = run_id
        and payload->>'call_id' = call_id
        and payload->>'tool_name' = tool_name
        and payload->>'arguments_hash' = arguments_hash
        and payload->>'payload_hash' = payload_hash
        and payload->>'canonicalization_version' = canonicalization_version
        and payload->>'extractor_version' = extractor_version
    ),
    constraint rag_tool_result_snapshots_run_binding check (
        interaction_id = run_id
    ),
    constraint rag_tool_result_snapshots_call_unique unique (
        user_id, run_id, call_id
    )
);

create index if not exists idx_tool_result_snapshots_interaction
on rag_tool_result_snapshots (user_id, session_id, interaction_id, call_id);

alter table rag_tool_result_snapshots enable row level security;
drop policy if exists rag_tool_result_snapshots_owner_all
on rag_tool_result_snapshots;
create policy rag_tool_result_snapshots_owner_all
on rag_tool_result_snapshots
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create table if not exists rag_posthoc_verifications (
    verification_id text primary key,
    interaction_id text not null,
    user_id text not null,
    session_id text not null,
    graph_id text not null,
    graph_hash text not null,
    algorithm_version text not null,
    input_digest text not null,
    payload jsonb not null,
    verified_at timestamptz not null default now(),
    constraint rag_posthoc_verifications_payload_shape check (
        payload @> '{"schema_version": 2}'::jsonb
        and payload->>'verification_id' = verification_id
        and payload->>'interaction_id' = interaction_id
        and payload->>'session_id' = session_id
        and payload->>'graph_id' = graph_id
        and payload->>'graph_hash' = graph_hash
        and payload->>'algorithm_version' = algorithm_version
        and payload->>'input_digest' = input_digest
    )
);

create unique index if not exists idx_posthoc_verifications_snapshot
on rag_posthoc_verifications (
    interaction_id, graph_hash, algorithm_version, input_digest
);

create index if not exists idx_posthoc_verifications_latest
on rag_posthoc_verifications (interaction_id, verified_at desc);

alter table rag_posthoc_verifications enable row level security;
drop policy if exists rag_posthoc_verifications_owner_all
on rag_posthoc_verifications;
create policy rag_posthoc_verifications_owner_all
on rag_posthoc_verifications
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());
