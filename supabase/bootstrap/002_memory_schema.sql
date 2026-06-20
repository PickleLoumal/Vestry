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
    parent_interaction_id text,
    branch_id text,
    branch_origin_id text,
    query text not null,
    response_summary text not null,
    tools_used text[] default '{}',
    output_schema text,
    markdown text,
    markdown_compat text,
    source_urls text[],
    thinking_steps jsonb,
    thinking_start_ms bigint,
    reasoning_text text,
    interaction_kind text,
    interaction_metadata jsonb,
    approvals jsonb,
    tool_permissions jsonb,
    "references" jsonb,
    formulas jsonb,
    parts jsonb,
    document jsonb,
    facts jsonb,
    verified_claims jsonb,
    formula_fact_ids jsonb,
    stream_version text,
    embedding vector(:embedding_dim),
    success boolean default true,
    created_at timestamptz default now()
);

create table if not exists rag_session_meta (
    session_id text primary key,
    user_id text,
    title text not null,
    active_branch_id text,
    active_tip_interaction_id text,
    title_status text,
    title_source text,
    title_error text,
    title_updated_at timestamptz,
    updated_at timestamptz default now()
);

create table if not exists rag_user_skill_preferences (
    actor text primary key,
    payload jsonb not null default '{}'::jsonb,
    updated_at timestamptz default now()
);

create table if not exists rag_user_dream_preferences (
    actor text primary key,
    payload jsonb not null default '{}'::jsonb,
    updated_at timestamptz default now()
);

create table if not exists rag_dream_profile_blocks (
    id uuid primary key default gen_random_uuid(),
    user_id text not null unique,
    title text not null,
    current_revision_id uuid,
    sections jsonb not null default '[]'::jsonb,
    rendered_markdown text not null default '',
    source text,
    last_successful_run_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists rag_dream_profile_revisions (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    source text not null,
    title text not null,
    base_revision_id uuid,
    sections_before jsonb not null default '[]'::jsonb,
    sections_after jsonb not null default '[]'::jsonb,
    rendered_before text not null default '',
    rendered_after text not null default '',
    patches jsonb not null default '[]'::jsonb,
    evidence_payload jsonb not null default '{}'::jsonb,
    model text,
    run_id uuid,
    created_at timestamptz not null default now()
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

create table if not exists rag_memory_short (
    id text primary key,
    session_id text not null,
    query text not null,
    response_summary text not null,
    tools_used text[] default '{}',
    output_schema text,
    markdown text,
    markdown_compat text,
    source_urls text[],
    thinking_steps jsonb,
    thinking_start_ms bigint,
    reasoning_text text,
    interaction_kind text,
    interaction_metadata jsonb,
    approvals jsonb,
    tool_permissions jsonb,
    "references" jsonb,
    formulas jsonb,
    parts jsonb,
    document jsonb,
    facts jsonb,
    verified_claims jsonb,
    formula_fact_ids jsonb,
    stream_version text,
    embedding vector(:embedding_dim),
    success boolean default true,
    importance_weight real default 1.0,
    created_at timestamptz default now(),
    expires_at timestamptz default (now() + interval '7 days')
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

create table if not exists rag_memory_consolidation_log (
    user_id text primary key,
    last_consolidated_at timestamptz,
    last_run_status text,
    last_run_ops_applied integer not null default 0,
    last_run_failure_reason text,
    updated_at timestamptz not null default now()
);

create table if not exists rag_memory_dream_runs (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    trigger text not null,
    force boolean not null default false,
    retry_of_run_id uuid references rag_memory_dream_runs(id),
    status text not null,
    current_phase text,
    gate_status text,
    gate_detail text,
    sessions_since_last integer not null default 0,
    inventory_size integer not null default 0,
    profile_candidate_count integer not null default 0,
    ops_proposed integer not null default 0,
    ops_applied integer not null default 0,
    deleted_ids uuid[] not null default '{}',
    superseded_ids uuid[] not null default '{}',
    rewritten_ids uuid[] not null default '{}',
    validated_ops jsonb not null default '[]'::jsonb,
    usage jsonb not null default '{}'::jsonb,
    error text,
    cancel_requested_at timestamptz,
    cancel_reason text,
    started_at timestamptz,
    completed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists rag_memory_dream_run_events (
    id bigserial primary key,
    run_id uuid not null references rag_memory_dream_runs(id) on delete cascade,
    seq integer not null,
    event text not null,
    phase text,
    message text not null,
    payload jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    unique (run_id, seq)
);

create table if not exists rag_profile_signals (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    signal_key text not null,
    signal_type text not null,
    source_kind text not null,
    source_id text not null,
    observed_at timestamptz not null,
    label text not null,
    metadata jsonb not null default '{}'::jsonb,
    confidence real not null default 0.7,
    consolidated_at timestamptz,
    created_at timestamptz not null default now(),
    check (source_kind in ('transaction', 'session')),
    check (confidence >= 0.0 and confidence <= 1.0)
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
create index if not exists idx_chat_run_events_session_seq on chat_run_events (session_id, global_seq);
create index if not exists idx_chat_run_events_user_session_seq on chat_run_events (user_id, session_id, global_seq);
create index if not exists idx_chat_run_events_session_created on chat_run_events (session_id, created_at);
create index if not exists idx_chat_run_events_run on chat_run_events (run_id, seq);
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
create index if not exists idx_dream_runs_user_created on rag_memory_dream_runs (user_id, created_at desc);
create index if not exists idx_dream_runs_active on rag_memory_dream_runs (user_id, status) where status in ('queued', 'running');
create index if not exists idx_dream_run_events_run_seq on rag_memory_dream_run_events (run_id, seq);
create unique index if not exists idx_dream_runs_one_legacy_per_user on rag_memory_dream_runs (user_id) where trigger = 'legacy';
create unique index if not exists idx_profile_signals_unique_evidence on rag_profile_signals (user_id, signal_key, source_kind, source_id);
create index if not exists idx_profile_signals_pending on rag_profile_signals (user_id, consolidated_at, observed_at desc) where consolidated_at is null;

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

create or replace function current_user_owns_dream_run(target_run_id uuid)
returns boolean
language sql
stable
as $$
    select exists (
        select 1
        from rag_memory_dream_runs
        where id = target_run_id
          and user_id = current_memory_user_id()
    )
$$;

do $$
declare
    table_name text;
begin
    foreach table_name in array array[
        'rag_documents',
        'rag_knowledge',
        'rag_conversations',
        'rag_session_meta',
        'rag_dream_profile_blocks',
        'rag_dream_profile_revisions',
        'rag_interaction_feedback',
        'chat_run_events',
        'rag_memory_curated',
        'rag_memory_consolidation_log',
        'rag_memory_dream_runs',
        'rag_profile_signals'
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

create policy rag_dream_profile_blocks_owner_all on rag_dream_profile_blocks
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_dream_profile_revisions_owner_all on rag_dream_profile_revisions
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_interaction_feedback_owner_all on rag_interaction_feedback
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy chat_run_events_owner_all on chat_run_events
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_memory_curated_owner_all on rag_memory_curated
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_memory_consolidation_log_owner_all on rag_memory_consolidation_log
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_memory_dream_runs_owner_all on rag_memory_dream_runs
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

create policy rag_profile_signals_owner_all on rag_profile_signals
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());

alter table rag_user_skill_preferences enable row level security;
drop policy if exists rag_user_skill_preferences_owner_all on rag_user_skill_preferences;
create policy rag_user_skill_preferences_owner_all on rag_user_skill_preferences
for all using (actor = current_memory_user_id())
with check (actor = current_memory_user_id());

alter table rag_user_dream_preferences enable row level security;
drop policy if exists rag_user_dream_preferences_owner_all on rag_user_dream_preferences;
create policy rag_user_dream_preferences_owner_all on rag_user_dream_preferences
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

alter table rag_memory_dream_run_events enable row level security;
drop policy if exists rag_memory_dream_run_events_owner_all on rag_memory_dream_run_events;
create policy rag_memory_dream_run_events_owner_all on rag_memory_dream_run_events
for all using (current_user_owns_dream_run(run_id))
with check (current_user_owns_dream_run(run_id));
