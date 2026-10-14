-- Canonical assistant phase and final-response hard cut (v2).
set search_path = memory, public;
set local lock_timeout = '30s';
set local statement_timeout = '10min';
create extension if not exists pgcrypto with schema public;

select pg_advisory_xact_lock(
    hashtextextended('vestry:assistant-phase-hardcut:v2', 0)
);

create table if not exists chat_schema_migrations (
    name text primary key,
    applied_at timestamptz not null default now()
);

-- Public assistant-message phases are a hard runtime and replay boundary.
-- Provider-native response items may still omit phase; they must be classified
-- before becoming Runtime events. Historical rows are repaired only from a
-- same-item completion or an AnswerDocument final response identity.

-- vestry-assistant-phase-hardcut:core:start
-- The local/desktop wrapper executes only this marked core, so extensions
-- required by archive checksum functions must be established inside it.
create extension if not exists pgcrypto with schema public;

-- Unauthoritative legacy lifecycles are never guessed into a successful
-- answer.  Preserve every original row in one owner-only append-only archive,
-- then replace the active lifecycle with a canonical failed tombstone.  The
-- archive is audit storage only: no runtime reader or compatibility branch
-- consumes it.
create table if not exists chat_hardcut_archive (
    archive_id bigserial primary key,
    migration_name text not null,
    relation_name text not null,
    user_id text,
    session_id text,
    affected_run_ids text[] not null check (cardinality(affected_run_ids) > 0),
    row_identity jsonb not null check (jsonb_typeof(row_identity) = 'object'),
    row_data jsonb not null check (jsonb_typeof(row_data) = 'object'),
    reason_code text not null,
    row_checksum text not null
        check (row_checksum ~ '^sha256:[0-9a-f]{64}$'),
    archived_at timestamptz not null default now(),
    unique (migration_name, relation_name, row_identity)
);

create table if not exists chat_hardcut_archive_migrations (
    migration_name text primary key,
    reason_code text not null,
    run_count bigint not null check (run_count >= 0),
    row_count bigint not null check (row_count >= 0),
    relation_manifest jsonb not null
        check (jsonb_typeof(relation_manifest) = 'object'),
    manifest_checksum text not null
        check (manifest_checksum ~ '^sha256:[0-9a-f]{64}$'),
    prior_destructive_cutover boolean not null default false,
    ghost_run_count bigint not null default 0 check (ghost_run_count >= 0),
    applied_at timestamptz not null default now()
);

create or replace function enforce_chat_hardcut_archive_append_only()
returns trigger
language plpgsql
as $archive_append_only$
begin
    raise exception 'chat hard-cut archive is append-only';
end;
$archive_append_only$;

create or replace function chat_hardcut_checksum(
    relation_name text,
    row_identity jsonb,
    row_data jsonb
)
returns text
language sql
immutable
strict
as $checksum$
    select 'sha256:' || encode(
        public.digest(
            convert_to(
                jsonb_build_array(relation_name, row_identity, row_data)::text,
                'UTF8'
            ),
            'sha256'
        ),
        'hex'
    )
$checksum$;

create or replace function chat_hardcut_row_identity(
    relation_name text,
    row_data jsonb
)
returns jsonb
language plpgsql
immutable
strict
as $row_identity$
declare
    identity jsonb;
begin
    identity := case relation_name
        when 'chat_run_events' then
            jsonb_build_object('global_seq', row_data->'global_seq')
        when 'chat_protocol_records' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'thread_id', row_data->'thread_id',
                'sequence', row_data->'sequence'
            )
        when 'chat_turns' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'session_id', row_data->'session_id',
                'turn_id', row_data->'turn_id'
            )
        when 'chat_turn_inputs' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'session_id', row_data->'session_id',
                'turn_id', row_data->'turn_id',
                'ordinal', row_data->'ordinal'
            )
        when 'chat_session_turn_state' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'session_id', row_data->'session_id'
            )
        when 'chat_protocol_thread_state' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'thread_id', row_data->'thread_id'
            )
        when 'chat_session_read_state' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'session_id', row_data->'session_id'
            )
        when 'rag_conversations' then
            jsonb_build_object('id', row_data->'id')
        when 'rag_interaction_feedback' then
            jsonb_build_object(
                'interaction_id', row_data->'interaction_id'
            )
        when 'rag_memory_short' then
            jsonb_build_object('id', row_data->'id')
        when 'rag_memory_long' then
            jsonb_build_object('id', row_data->'id')
        when 'rag_memory_entity' then
            jsonb_build_object('id', row_data->'id')
        when 'rag_attribution_evaluations' then
            jsonb_build_object('result_id', row_data->'result_id')
        when 'rag_tool_result_snapshots' then
            jsonb_build_object('snapshot_id', row_data->'snapshot_id')
        when 'rag_posthoc_verifications' then
            jsonb_build_object(
                'verification_id', row_data->'verification_id'
            )
        when 'rag_tool_continuations' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'session_id', row_data->'session_id',
                'call_id', row_data->'call_id'
            )
        when 'rag_intent_checkpoints' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'session_id', row_data->'session_id',
                'run_id', row_data->'run_id'
            )
        when 'rag_intent_tool_executions' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'session_id', row_data->'session_id',
                'run_id', row_data->'run_id',
                'call_id', row_data->'call_id'
            )
        when 'rag_intent_tool_execution_attempts' then
            jsonb_build_object('event_id', row_data->'event_id')
        when 'automation_run_attempts' then
            jsonb_build_object('id', row_data->'id')
        when 'automation_runs' then
            jsonb_build_object('id', row_data->'id')
        when 'rag_run_accounting_barriers' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'run_id', row_data->'run_id'
            )
        when 'rag_run_accounting_jobs' then
            jsonb_build_object(
                'user_id', row_data->'user_id',
                'run_id', row_data->'run_id',
                'job_id', row_data->'job_id'
            )
        when 'rag_run_accounting_events' then
            jsonb_build_object('event_seq', row_data->'event_seq')
        else null
    end;

    if identity is null or exists (
        select 1
        from jsonb_each(identity) as field
        where field.value = 'null'::jsonb
    ) then
        raise exception
            'chat hard-cut archive relation % has no complete physical identity',
            relation_name;
    end if;
    return identity;
end;
$row_identity$;

create or replace function prepare_chat_hardcut_archive_row()
returns trigger
language plpgsql
as $archive_prepare$
begin
    if exists (
        select 1
        from chat_hardcut_archive_migrations as sealed
        where sealed.migration_name = new.migration_name
    ) then
        raise exception 'chat hard-cut archive batch % is sealed',
            new.migration_name;
    end if;
    new.row_identity := chat_hardcut_row_identity(
        new.relation_name,
        new.row_data
    );
    new.row_checksum := chat_hardcut_checksum(
        new.relation_name,
        new.row_identity,
        new.row_data
    );
    return new;
end;
$archive_prepare$;

create or replace function prepare_chat_hardcut_archive_manifest()
returns trigger
language plpgsql
as $manifest_prepare$
begin
    new.manifest_checksum := chat_hardcut_checksum(
        'chat_hardcut_archive_migrations',
        jsonb_build_object('migration_name', new.migration_name),
        jsonb_build_object(
            'reason_code', new.reason_code,
            'run_count', new.run_count,
            'row_count', new.row_count,
            'relation_manifest', new.relation_manifest,
            'prior_destructive_cutover', new.prior_destructive_cutover,
            'ghost_run_count', new.ghost_run_count
        )
    );
    return new;
end;
$manifest_prepare$;

drop trigger if exists trg_chat_hardcut_archive_prepare
on chat_hardcut_archive;
create trigger trg_chat_hardcut_archive_prepare
before insert on chat_hardcut_archive
for each row execute function prepare_chat_hardcut_archive_row();

drop trigger if exists trg_chat_hardcut_archive_manifest_prepare
on chat_hardcut_archive_migrations;
create trigger trg_chat_hardcut_archive_manifest_prepare
before insert on chat_hardcut_archive_migrations
for each row execute function prepare_chat_hardcut_archive_manifest();

drop trigger if exists trg_chat_hardcut_archive_append_only
on chat_hardcut_archive;
create trigger trg_chat_hardcut_archive_append_only
before update or delete on chat_hardcut_archive
for each row execute function enforce_chat_hardcut_archive_append_only();

drop trigger if exists trg_chat_hardcut_archive_migrations_append_only
on chat_hardcut_archive_migrations;
create trigger trg_chat_hardcut_archive_migrations_append_only
before update or delete on chat_hardcut_archive_migrations
for each row execute function enforce_chat_hardcut_archive_append_only();

alter table chat_hardcut_archive enable row level security;
alter table chat_hardcut_archive_migrations enable row level security;
revoke all on chat_hardcut_archive from public;
revoke all on chat_hardcut_archive_migrations from public;

do $archive_runtime_revoke$
begin
    if exists (select 1 from pg_roles where rolname = 'vestry_memory') then
        revoke all on chat_hardcut_archive from vestry_memory;
        revoke all on chat_hardcut_archive_migrations from vestry_memory;
        revoke all on sequence chat_hardcut_archive_archive_id_seq
        from vestry_memory;
    end if;
end;
$archive_runtime_revoke$;

revoke all on function chat_hardcut_checksum(text, jsonb, jsonb) from public;
revoke all on function chat_hardcut_row_identity(text, jsonb) from public;
revoke all on function prepare_chat_hardcut_archive_row() from public;
revoke all on function prepare_chat_hardcut_archive_manifest() from public;

create temp table vestry_assistant_phase_event_unresolved_candidates (
    original_global_seq bigint primary key,
    run_id text not null,
    session_id text not null,
    user_id text,
    seq integer not null,
    item_kind text not null,
    event jsonb not null,
    created_at timestamptz not null,
    reason text not null,
    detected_at timestamptz not null default now()
) on commit drop;

create temp table vestry_assistant_phase_protocol_unresolved_candidates (
    user_id text not null,
    thread_id text not null,
    turn_id text not null,
    sequence bigint not null,
    source_key text not null,
    source_sequence bigint not null,
    record_kind text not null,
    payload jsonb not null,
    context_only boolean not null,
    created_at timestamptz not null,
    reason text not null,
    detected_at timestamptz not null default now(),
    primary key (user_id, thread_id, sequence)
) on commit drop;

create temp table vestry_final_response_item_candidates
on commit drop as
select distinct
    run_id,
    case
        when jsonb_typeof(event->'response_id') = 'string'
         and nullif(event->>'response_id', '') is not null
            then event->>'response_id'
        else null
    end as response_id,
    event->>'item_id' as item_id,
    (event->>'output_index')::bigint as output_index,
    (event->>'provider_turn')::bigint as provider_turn
from chat_run_events
where item_kind = 'response_item'
  and event->>'type' = 'message'
  and event->>'role' = 'assistant'
  and event->>'phase' = 'final_answer'
  and jsonb_typeof(event->'item_id') = 'string'
  and nullif(event->>'item_id', '') is not null
  and jsonb_typeof(event->'output_index') = 'number'
  and event->>'output_index' ~ '^[0-9]+$'
  and (event->>'output_index')::numeric <= 9223372036854775807
  and jsonb_typeof(event->'provider_turn') = 'number'
  and event->>'provider_turn' ~ '^[0-9]+$'
  and (event->>'provider_turn')::numeric <= 9223372036854775807;

create temp table vestry_answer_document_identity_repairs
on commit drop as
with documents as (
    select
        global_seq,
        run_id,
        case
            when jsonb_typeof(
                event->'final_response_identity'->'response_id'
            ) = 'string'
             and nullif(
                event->'final_response_identity'->>'response_id',
                ''
             ) is not null
                then event->'final_response_identity'->>'response_id'
            else null
        end as response_id,
        case
            when jsonb_typeof(
                event->'final_response_identity'->'item_id'
            ) = 'string'
             and nullif(
                event->'final_response_identity'->>'item_id',
                ''
             ) is not null
                then event->'final_response_identity'->>'item_id'
            else null
        end as item_id,
        case
            when jsonb_typeof(
                event->'final_response_identity'->'output_index'
            ) = 'number'
             and event->'final_response_identity'->>'output_index'
                    ~ '^[0-9]+$'
             and (
                event->'final_response_identity'->>'output_index'
             )::numeric <= 9223372036854775807
                then (
                    event->'final_response_identity'->>'output_index'
                )::bigint
            else null
        end as output_index,
        case
            when jsonb_typeof(
                event->'final_response_identity'->'provider_turn'
            ) = 'number'
             and event->'final_response_identity'->>'provider_turn'
                    ~ '^[0-9]+$'
             and (
                event->'final_response_identity'->>'provider_turn'
             )::numeric <= 9223372036854775807
                then (
                    event->'final_response_identity'->>'provider_turn'
                )::bigint
            else null
        end as provider_turn
    from chat_run_events
    where item_kind = 'emitted_event'
      and event->>'event' = 'answer_document'
), resolved as (
    select
        document.*,
        candidate.response_id as candidate_response_id,
        candidate.item_id as candidate_item_id,
        candidate.output_index as candidate_output_index,
        candidate.provider_turn as candidate_provider_turn
    from documents as document
    left join lateral (
        select
            min(response_id) as response_id,
            min(item_id) as item_id,
            min(output_index) as output_index,
            min(provider_turn) as provider_turn
        from vestry_final_response_item_candidates as candidate
        where candidate.run_id = document.run_id
          and (
              document.item_id is null
              or candidate.item_id = document.item_id
          )
        having count(*) = 1
    ) as candidate on true
)
select
    global_seq,
    run_id,
    jsonb_build_object(
        'response_id', coalesce(response_id, candidate_response_id),
        'item_id', coalesce(item_id, candidate_item_id),
        'output_index', coalesce(output_index, candidate_output_index),
        'provider_turn', coalesce(provider_turn, candidate_provider_turn),
        'phase', 'final_answer'
    ) as identity
from resolved
where coalesce(item_id, candidate_item_id) is not null
  and coalesce(output_index, candidate_output_index) is not null
  and coalesce(provider_turn, candidate_provider_turn) is not null;

create temp table vestry_final_response_identity_authority
on commit drop as
select
    run_id,
    (jsonb_agg(
        identity
        order by global_seq
    )->0) as identity
from vestry_answer_document_identity_repairs
group by run_id
having count(distinct identity) = 1;

create temp table vestry_final_response_identity_unresolved_runs
on commit drop as
select distinct document.run_id
from chat_run_events as document
left join vestry_answer_document_identity_repairs as repair
  on repair.global_seq = document.global_seq
where document.item_kind = 'emitted_event'
  and document.event->>'event' = 'answer_document'
  and repair.global_seq is null

union

select distinct document.run_id
from chat_run_events as document
left join vestry_final_response_identity_authority as authority
  on authority.run_id = document.run_id
where document.item_kind = 'emitted_event'
  and document.event->>'event' = 'answer_document'
  and authority.run_id is null

union

select distinct terminal.run_id
from chat_run_events as terminal
left join vestry_final_response_identity_authority as authority
  on authority.run_id = terminal.run_id
where terminal.item_kind = 'emitted_event'
  and terminal.event->>'event' = 'run_completed'
  and authority.run_id is null;

insert into vestry_assistant_phase_event_unresolved_candidates (
    original_global_seq,
    run_id,
    session_id,
    user_id,
    seq,
    item_kind,
    event,
    created_at,
    reason
)
select
    event.global_seq,
    event.run_id,
    event.session_id,
    event.user_id,
    event.seq,
    event.item_kind,
    event.event,
    event.created_at,
    'unresolved_final_response_identity'
from chat_run_events as event
join vestry_final_response_identity_unresolved_runs as unresolved
  on unresolved.run_id = event.run_id
on conflict (original_global_seq) do nothing;

create temp table vestry_assistant_phase_event_authority
on commit drop as
with completed as (
    select
        run_id,
        event->>'item_id' as item_id,
        min(event->>'phase') as phase
    from chat_run_events
    where item_kind = 'emitted_event'
      and event->>'event' = 'assistant_message'
      and nullif(event->>'item_id', '') is not null
      and event->>'phase' in ('commentary', 'final_answer')
    group by run_id, event->>'item_id'
    having count(distinct event->>'phase') = 1
), answer_documents as (
    select distinct
        run_id,
        identity->>'item_id' as item_id
    from vestry_final_response_identity_authority
    where nullif(identity->>'item_id', '') is not null
), item_keys as (
    select run_id, item_id from completed
    union
    select run_id, item_id from answer_documents
)
select
    item_keys.run_id,
    item_keys.item_id,
    case
        when answer_documents.item_id is not null then 'final_answer'
        else completed.phase
    end as phase
from item_keys
left join answer_documents
  on answer_documents.run_id = item_keys.run_id
 and answer_documents.item_id = item_keys.item_id
left join completed
  on completed.run_id = item_keys.run_id
 and completed.item_id = item_keys.item_id;

create unique index on vestry_assistant_phase_event_authority (run_id, item_id);

create temp table vestry_assistant_phase_event_repairs
on commit drop as
select event.global_seq, authority.phase
from chat_run_events as event
join vestry_assistant_phase_event_authority as authority
  on authority.run_id = event.run_id
 and authority.item_id = event.event->>'item_id'
where event.item_kind = 'emitted_event'
  and event.event->>'event' in (
      'assistant_message_started',
      'assistant_message_delta',
      'assistant_message'
  )
  and event.event->>'phase' is distinct from authority.phase;

create temp table vestry_assistant_phase_unresolved_event_items
on commit drop as
select distinct
    event.run_id,
    event.event->>'item_id' as item_id
from chat_run_events as event
left join vestry_assistant_phase_event_authority as authority
  on authority.run_id = event.run_id
 and authority.item_id = event.event->>'item_id'
where event.item_kind = 'emitted_event'
  and event.event->>'event' in (
      'assistant_message_started',
      'assistant_message_delta',
      'assistant_message'
  )
  and nullif(event.event->>'item_id', '') is not null
  and authority.item_id is null;

insert into vestry_assistant_phase_event_unresolved_candidates (
    original_global_seq,
    run_id,
    session_id,
    user_id,
    seq,
    item_kind,
    event,
    created_at,
    reason
)
select
    event.global_seq,
    event.run_id,
    event.session_id,
    event.user_id,
    event.seq,
    event.item_kind,
    event.event,
    event.created_at,
    'missing_or_conflicting_authoritative_phase'
from chat_run_events as event
join vestry_assistant_phase_unresolved_event_items as unresolved
  on unresolved.run_id = event.run_id
 and unresolved.item_id = event.event->>'item_id'
where event.item_kind = 'emitted_event'
  and event.event->>'event' in (
      'assistant_message_started',
      'assistant_message_delta',
      'assistant_message'
  )
on conflict (original_global_seq) do nothing;

insert into vestry_assistant_phase_event_unresolved_candidates (
    original_global_seq,
    run_id,
    session_id,
    user_id,
    seq,
    item_kind,
    event,
    created_at,
    reason
)
select
    event.global_seq,
    event.run_id,
    event.session_id,
    event.user_id,
    event.seq,
    event.item_kind,
    event.event,
    event.created_at,
    'missing_item_identity'
from chat_run_events as event
where event.item_kind = 'emitted_event'
  and event.event->>'event' in (
      'assistant_message_started',
      'assistant_message_delta',
      'assistant_message'
  )
  and nullif(event.event->>'item_id', '') is null
on conflict (original_global_seq) do nothing;

insert into vestry_assistant_phase_protocol_unresolved_candidates (
    user_id,
    thread_id,
    turn_id,
    sequence,
    source_key,
    source_sequence,
    record_kind,
    payload,
    context_only,
    created_at,
    reason
)
select
    record.user_id,
    record.thread_id,
    record.turn_id,
    record.sequence,
    record.source_key,
    record.source_sequence,
    record.record_kind,
    record.payload,
    record.context_only,
    record.created_at,
    'unresolved_final_response_identity'
from chat_protocol_records as record
join vestry_final_response_identity_unresolved_runs as unresolved
  on unresolved.run_id = record.turn_id
on conflict (user_id, thread_id, sequence) do nothing;

create temp table vestry_assistant_phase_protocol_authority
on commit drop as
with answer_documents as (
    select distinct
        run_id as turn_id,
        identity->>'item_id' as item_id
    from vestry_final_response_identity_authority
    where nullif(identity->>'item_id', '') is not null
), event_phases as (
    select
        run_id as turn_id,
        event->>'item_id' as item_id,
        min(event->>'phase') as phase
    from chat_run_events
    where item_kind = 'emitted_event'
      and event->>'event' = 'assistant_message'
      and nullif(event->>'item_id', '') is not null
      and event->>'phase' in ('commentary', 'final_answer')
    group by run_id, event->>'item_id'
    having count(distinct event->>'phase') = 1
), completed as (
    select
        turn_id,
        payload->'item'->>'id' as item_id,
        min(payload->'item'->>'phase') as phase
    from chat_protocol_records
    where record_kind = 'item_completed'
      and payload->'item'->>'type' = 'agentMessage'
      and nullif(payload->'item'->>'id', '') is not null
      and payload->'item'->>'phase' in ('commentary', 'final_answer')
    group by turn_id, payload->'item'->>'id'
    having count(distinct payload->'item'->>'phase') = 1
), protocol_items as (
    select distinct
        turn_id,
        payload->'item'->>'id' as item_id
    from chat_protocol_records
    where record_kind in ('item_started', 'item_completed')
      and payload->'item'->>'type' = 'agentMessage'
      and nullif(payload->'item'->>'id', '') is not null

    union

    select distinct
        turn_id,
        payload->>'itemId' as item_id
    from chat_protocol_records
    where record_kind = 'item_delta'
      and payload->>'method' = 'item/agentMessage/delta'
      and nullif(payload->>'itemId', '') is not null
), item_keys as (
    select turn_id, item_id from answer_documents
    union
    select turn_id, item_id from event_phases
    union
    select turn_id, item_id from completed
    union
    select turn_id, item_id from protocol_items
)
select
    item_keys.turn_id,
    item_keys.item_id,
    case
        when answer_documents.item_id is not null then 'final_answer'
        else coalesce(event_phases.phase, completed.phase)
    end as phase
from item_keys
left join answer_documents
  on answer_documents.turn_id = item_keys.turn_id
 and answer_documents.item_id = item_keys.item_id
left join event_phases
  on event_phases.turn_id = item_keys.turn_id
 and event_phases.item_id = item_keys.item_id
left join completed
  on completed.turn_id = item_keys.turn_id
 and completed.item_id = item_keys.item_id
where answer_documents.item_id is not null
   or (
       coalesce(event_phases.item_id, completed.item_id) is not null
       and (
           event_phases.phase is null
           or completed.phase is null
           or event_phases.phase = completed.phase
       )
   );

create unique index on vestry_assistant_phase_protocol_authority (
    turn_id,
    item_id
);

create temp table vestry_assistant_phase_protocol_repairs
on commit drop as
select
    record.user_id,
    record.thread_id,
    record.sequence,
    authority.phase
from chat_protocol_records as record
join vestry_assistant_phase_protocol_authority as authority
  on authority.turn_id = record.turn_id
 and authority.item_id = record.payload->'item'->>'id'
where record.record_kind in ('item_started', 'item_completed')
  and record.payload->'item'->>'type' = 'agentMessage'
  and record.payload->'item'->>'phase' is distinct from authority.phase;

create temp table vestry_assistant_phase_unresolved_protocol_items
on commit drop as
with protocol_items as (
    select distinct
        turn_id,
        payload->'item'->>'id' as item_id
    from chat_protocol_records
    where record_kind in ('item_started', 'item_completed')
      and payload->'item'->>'type' = 'agentMessage'
      and nullif(payload->'item'->>'id', '') is not null

    union

    select distinct
        turn_id,
        payload->>'itemId' as item_id
    from chat_protocol_records
    where record_kind = 'item_delta'
      and payload->>'method' = 'item/agentMessage/delta'
      and nullif(payload->>'itemId', '') is not null
)
select protocol_items.turn_id, protocol_items.item_id
from protocol_items
left join vestry_assistant_phase_protocol_authority as authority
  on authority.turn_id = protocol_items.turn_id
 and authority.item_id = protocol_items.item_id
where authority.item_id is null;

insert into vestry_assistant_phase_protocol_unresolved_candidates (
    user_id,
    thread_id,
    turn_id,
    sequence,
    source_key,
    source_sequence,
    record_kind,
    payload,
    context_only,
    created_at,
    reason
)
select
    record.user_id,
    record.thread_id,
    record.turn_id,
    record.sequence,
    record.source_key,
    record.source_sequence,
    record.record_kind,
    record.payload,
    record.context_only,
    record.created_at,
    'missing_or_conflicting_authoritative_phase'
from chat_protocol_records as record
join vestry_assistant_phase_unresolved_protocol_items as unresolved
  on unresolved.turn_id = record.turn_id
 and (
      (
          record.record_kind in ('item_started', 'item_completed')
          and record.payload->'item'->>'type' = 'agentMessage'
          and record.payload->'item'->>'id' = unresolved.item_id
      )
      or (
          record.record_kind = 'item_delta'
          and record.payload->>'method' = 'item/agentMessage/delta'
          and record.payload->>'itemId' = unresolved.item_id
      )
 )
on conflict (user_id, thread_id, sequence) do nothing;

insert into vestry_assistant_phase_protocol_unresolved_candidates (
    user_id,
    thread_id,
    turn_id,
    sequence,
    source_key,
    source_sequence,
    record_kind,
    payload,
    context_only,
    created_at,
    reason
)
select
    record.user_id,
    record.thread_id,
    record.turn_id,
    record.sequence,
    record.source_key,
    record.source_sequence,
    record.record_kind,
    record.payload,
    record.context_only,
    record.created_at,
    'missing_item_identity'
from chat_protocol_records as record
where (
        record.record_kind in ('item_started', 'item_completed')
        and record.payload->'item'->>'type' = 'agentMessage'
        and nullif(record.payload->'item'->>'id', '') is null
    )
   or (
        record.record_kind = 'item_delta'
        and record.payload->>'method' = 'item/agentMessage/delta'
        and nullif(record.payload->>'itemId', '') is null
    )
on conflict (user_id, thread_id, sequence) do nothing;

-- Stage the exact legacy normalization rows before the v2 archive is sealed.
-- These are the only pre-v2 destructive shapes that the retired hard-cut
-- normalized.  Keeping them here makes the archive the first writer.
create temp table vestry_assistant_phase_legacy_event_actions (
    global_seq bigint primary key,
    run_id text not null,
    action text not null check (action in ('delete', 'interrupt', 'strip_graph')),
    replacement_global_seq bigint,
    reason text not null
) on commit drop;

insert into vestry_assistant_phase_legacy_event_actions
select
    redundant.global_seq,
    redundant.run_id,
    'delete',
    canonical.global_seq,
    'redundant_turn_aborted_terminal'
from chat_run_events as redundant
join lateral (
    select candidate.global_seq
    from chat_run_events as candidate
    where candidate.run_id = redundant.run_id
      and candidate.item_kind = 'emitted_event'
      and candidate.event->>'event' in (
          'run_completed', 'run_interrupted', 'run_failed'
      )
      and candidate.event->'error'->>'code' is distinct from 'TURN_ABORTED'
      and candidate.global_seq < redundant.global_seq
    order by candidate.global_seq
    limit 1
) as canonical on true
where redundant.item_kind = 'emitted_event'
  and redundant.event->>'event' = 'run_failed'
  and redundant.event->'error'->>'code' = 'TURN_ABORTED'
on conflict (global_seq) do nothing;

insert into vestry_assistant_phase_legacy_event_actions
select
    event.global_seq,
    event.run_id,
    'interrupt',
    null,
    'turn_aborted_terminal'
from chat_run_events as event
where event.item_kind = 'emitted_event'
  and event.event->>'event' = 'run_failed'
  and event.event->'error'->>'code' = 'TURN_ABORTED'
on conflict (global_seq) do nothing;

insert into vestry_assistant_phase_legacy_event_actions
select
    event.global_seq,
    event.run_id,
    'strip_graph',
    null,
    'retired_run_started_graph'
from chat_run_events as event
where event.item_kind = 'emitted_event'
  and event.event->>'event' = 'run_started'
  and event.event ? 'graph'
on conflict (global_seq) do nothing;

insert into vestry_assistant_phase_legacy_event_actions
select
    redundant.global_seq,
    redundant.run_id,
    'delete',
    canonical.global_seq,
    'redundant_permission_resume_start'
from chat_run_events as redundant
join chat_run_events as canonical
  on canonical.run_id = redundant.run_id
 and canonical.item_kind = 'emitted_event'
 and canonical.event->>'event' = 'run_started'
 and canonical.global_seq < redundant.global_seq
join chat_run_events as permission_result
  on permission_result.run_id = redundant.run_id
 and permission_result.item_kind = 'emitted_event'
 and permission_result.seq = redundant.seq - 1
 and permission_result.event->>'event' = 'tool_result'
where redundant.item_kind = 'emitted_event'
  and redundant.event->>'event' = 'run_started'
on conflict (global_seq) do update
set action = 'delete',
    replacement_global_seq = excluded.replacement_global_seq,
    reason = excluded.reason;

create temp table vestry_assistant_phase_v1_ghost_runs
on commit drop as
select distinct turn.turn_id as run_id
from chat_turns as turn
join chat_schema_migrations as legacy
  on legacy.name = '20260816-assistant-phase-hardcut-v1'
where turn.status = 'completed'
  and turn.completed_at is not null
  and turn.completed_at <= legacy.applied_at
  and not exists (
      select 1 from chat_run_events as event
      where event.run_id = turn.turn_id
  )
  and not exists (
      select 1 from chat_protocol_records as record
      where record.turn_id = turn.turn_id
        and record.record_kind in ('turn_completed', 'error')
  );

create unique index on vestry_assistant_phase_v1_ghost_runs (run_id);

-- Any legacy chat interaction without a rollout has no strict final response
-- identity.  It is not fed through the retired materializer: the v2 hard-cut
-- archives it and emits a canonical failed lifecycle instead.
create temp table vestry_assistant_phase_legacy_conversation_ghost_runs
on commit drop as
select distinct conversation.id as run_id
from rag_conversations as conversation
where coalesce(conversation.interaction_kind, 'chat_turn') = 'chat_turn'
  and not exists (
      select 1 from chat_run_events as event
      where event.run_id = conversation.id
  );

create unique index on vestry_assistant_phase_legacy_conversation_ghost_runs (
    run_id
);

-- A durable turn/frontier with no terminal event is resumable historical
-- state, even when it never emitted an assistant item.  It has no successful
-- final-response authority and must enter the same canonical failed closure.
create temp table vestry_assistant_phase_incomplete_lifecycle_runs
on commit drop as
select distinct candidate.run_id
from (
    select turn.turn_id as run_id
    from chat_turns as turn

    union

    select checkpoint.run_id
    from rag_intent_checkpoints as checkpoint
    where checkpoint.status in ('active', 'claimed')

    union

    select attempt.chat_run_id
    from automation_run_attempts as attempt
    where attempt.status in ('running', 'needs_approval')
) as candidate
where not exists (
    select 1
    from chat_run_events as terminal
    where terminal.run_id = candidate.run_id
      and terminal.item_kind = 'emitted_event'
      and terminal.event->>'event' in (
          'run_completed', 'run_interrupted', 'run_failed'
      )
);

create unique index on vestry_assistant_phase_incomplete_lifecycle_runs (
    run_id
);

create temp table vestry_assistant_phase_unresolved_runs
on commit drop as
select run_id, bool_or(prior_destructive_cutover) as prior_destructive_cutover
from (
    select distinct run_id, false as prior_destructive_cutover
    from vestry_assistant_phase_event_unresolved_candidates

    union all

    select distinct turn_id as run_id, false
    from vestry_assistant_phase_protocol_unresolved_candidates

    union all

    select run_id, true
    from vestry_assistant_phase_v1_ghost_runs

    union all

    select ghost.run_id,
           exists (
               select 1 from chat_schema_migrations
               where name = '20260816-assistant-phase-hardcut-v1'
           )
    from vestry_assistant_phase_legacy_conversation_ghost_runs as ghost

    union all

    select run_id, false
    from vestry_assistant_phase_incomplete_lifecycle_runs
) as candidates
group by run_id;

create unique index on vestry_assistant_phase_unresolved_runs (run_id);

-- A nullable continuation can bind only through its owner/session/call
-- permission request.  Treat those requests as a graph: if any run in an
-- ambiguous call group already requires the hard cut, every still-unresolved
-- request owner in that group must fail closed.  Completing the shared
-- continuation while leaving one request live would strand that run behind
-- SessionActor's unresolved-permission guard.
create temp table vestry_assistant_phase_unscoped_permission_edges
on commit drop as
select distinct
    continuation.user_id,
    continuation.session_id,
    continuation.call_id,
    request.run_id
from rag_tool_continuations as continuation
join chat_run_events as request
  on request.user_id = continuation.user_id
 and request.session_id = continuation.session_id
 and request.item_kind = 'emitted_event'
 and request.event->>'event' = 'tool_permission_request'
 and request.event->>'call_id' = continuation.call_id
where continuation.run_id is null
  and continuation.status in ('pending', 'resolved', 'claimed')
  and not exists (
      select 1
      from chat_run_events as resolution
      where resolution.user_id = request.user_id
        and resolution.session_id = request.session_id
        and resolution.run_id = request.run_id
        and resolution.item_kind = 'emitted_event'
        and resolution.event->>'event' = 'tool_permission_resolved'
        and resolution.event->>'call_id' = continuation.call_id
  );

create unique index on vestry_assistant_phase_unscoped_permission_edges (
    user_id, session_id, call_id, run_id
);

with recursive reachable(run_id) as (
    select unresolved.run_id
    from vestry_assistant_phase_unresolved_runs as unresolved

    union

    select peer.run_id
    from reachable
    join vestry_assistant_phase_unscoped_permission_edges as owner
      on owner.run_id = reachable.run_id
    join vestry_assistant_phase_unscoped_permission_edges as peer
      on peer.user_id = owner.user_id
     and peer.session_id = owner.session_id
     and peer.call_id = owner.call_id
)
insert into vestry_assistant_phase_unresolved_runs (
    run_id, prior_destructive_cutover
)
select distinct reachable.run_id, false
from reachable
on conflict (run_id) do nothing;

create temp table vestry_assistant_phase_archive_runs
on commit drop as
select run_id, prior_destructive_cutover
from vestry_assistant_phase_unresolved_runs
union
select action.run_id, false
from vestry_assistant_phase_legacy_event_actions as action;

create unique index on vestry_assistant_phase_archive_runs (run_id);

-- Resolve only lifecycle ownership and the original request.  No answer text
-- or phase is inferred here.
create temp table vestry_assistant_phase_run_contexts
on commit drop as
with run_keys as (
    select run_id from vestry_assistant_phase_unresolved_runs
), resolved as (
    select
        run_keys.run_id,
        coalesce(
            first_event.session_id,
            conversation.session_id,
            checkpoint.session_id,
            first_turn.session_id
        ) as session_id,
        coalesce(
            first_event.user_id,
            conversation.user_id,
            session.user_id,
            checkpoint.user_id,
            first_turn.user_id
        ) as user_id,
        coalesce(
            conversation.query,
            first_start.event->>'input',
            first_input.input_text
        ) as query,
        coalesce(
            first_input.input,
            case
                when conversation.query is not null then
                    jsonb_build_array(jsonb_build_object(
                        'type', 'text', 'text', conversation.query
                    ))
                when first_start.event->>'input' is not null then
                    jsonb_build_array(jsonb_build_object(
                        'type', 'text', 'text', first_start.event->>'input'
                    ))
                else null
            end
        ) as user_content,
        coalesce(
            first_turn.client_user_message_id,
            first_input.client_user_message_id
        ) as client_user_message_id,
        coalesce(
            first_start.created_at,
            first_event.created_at,
            conversation.created_at,
            first_turn.started_at,
            now()
        ) as started_at,
        coalesce(
            first_turn.kind,
            case
                when checkpoint.checkpoint->'runtime_metadata'->>'surface'
                         like 'automation.%'
                  or coalesce(
                         first_event.session_id,
                         conversation.session_id,
                         checkpoint.session_id,
                         first_turn.session_id
                     ) like 'automation:%'
                    then 'automation'
                else 'regular'
            end
        ) as kind
    from run_keys
    left join lateral (
        select event.session_id, event.user_id, event.created_at
        from chat_run_events as event
        where event.run_id = run_keys.run_id
        order by event.global_seq
        limit 1
    ) as first_event on true
    left join lateral (
        select event.event, event.created_at
        from chat_run_events as event
        where event.run_id = run_keys.run_id
          and event.item_kind = 'emitted_event'
          and event.event->>'event' = 'run_started'
        order by event.global_seq
        limit 1
    ) as first_start on true
    left join lateral (
        select
            turn_input.input,
            turn_input.client_user_message_id,
            (
                select string_agg(
                    part.value->>'text',
                    '' order by part.ordinality
                )
                from jsonb_array_elements(
                    case
                        when jsonb_typeof(turn_input.input) = 'array'
                            then turn_input.input
                        else '[]'::jsonb
                    end
                ) with ordinality as part(value, ordinality)
                where part.value->>'type' = 'text'
                  and nullif(part.value->>'text', '') is not null
            ) as input_text
        from chat_turn_inputs as turn_input
        where turn_input.turn_id = run_keys.run_id
          and turn_input.state = 'committed'
        order by turn_input.ordinal, turn_input.accepted_at
        limit 1
    ) as first_input on true
    left join rag_conversations as conversation
      on conversation.id = run_keys.run_id
    left join rag_session_meta as session
      on session.session_id = conversation.session_id
    left join lateral (
        select checkpoint.user_id, checkpoint.session_id, checkpoint.checkpoint
        from rag_intent_checkpoints as checkpoint
        where checkpoint.run_id = run_keys.run_id
        order by checkpoint.updated_at desc
        limit 1
    ) as checkpoint on true
    left join lateral (
        select
            turn.user_id,
            turn.session_id,
            turn.kind,
            turn.started_at,
            turn.client_user_message_id
        from chat_turns as turn
        where turn.turn_id = run_keys.run_id
        order by turn.created_at, turn.session_id
        limit 1
    ) as first_turn on true
)
select * from resolved;

do $run_context_verify$
begin
    if exists (
        select 1
        from vestry_assistant_phase_run_contexts
        where nullif(user_id, '') is null
           or nullif(session_id, '') is null
    ) then
        raise exception
            'assistant phase hard-cut cannot prove lifecycle owner/session';
    end if;
end;
$run_context_verify$;

create temp table vestry_assistant_phase_affected_sessions
on commit drop as
select distinct context.user_id, context.session_id
from vestry_assistant_phase_run_contexts as context
union
select distinct turn.user_id, turn.session_id
from chat_turns as turn
join vestry_assistant_phase_unresolved_runs as unresolved
  on unresolved.run_id = turn.turn_id;

create unique index on vestry_assistant_phase_affected_sessions (
    user_id, session_id
);

-- A legacy permission continuation may predate durable run_id ownership.
-- Resolve its authority only from the immutable permission-request event for
-- the same owner/session/call.  Zero matches are retired with the affected
-- session, one match may repair run_id, and multiple matches remain unscoped;
-- no branch guesses which run owns an ambiguous continuation.
create temp table vestry_assistant_phase_continuation_targets (
    user_id text not null,
    session_id text not null,
    call_id text not null,
    affected_run_ids text[] not null,
    matched_run_count integer,
    matched_run_id text,
    reason_code text not null,
    primary key (user_id, session_id, call_id)
) on commit drop;

insert into vestry_assistant_phase_continuation_targets (
    user_id, session_id, call_id, affected_run_ids,
    matched_run_count, matched_run_id, reason_code
)
select
    continuation.user_id,
    continuation.session_id,
    continuation.call_id,
    array[continuation.run_id]::text[],
    1,
    continuation.run_id,
    'unresolved_resume_state'
from rag_tool_continuations as continuation
join vestry_assistant_phase_unresolved_runs as unresolved
  on unresolved.run_id = continuation.run_id;

with nullable_authority as (
    select
        continuation.user_id,
        continuation.session_id,
        continuation.call_id,
        count(distinct request.run_id)::integer as matched_run_count,
        min(request.run_id) as matched_run_id,
        coalesce(
            array_agg(distinct unresolved.run_id order by unresolved.run_id)
                filter (where unresolved.run_id is not null),
            '{}'::text[]
        ) as unresolved_run_ids
    from rag_tool_continuations as continuation
    left join vestry_assistant_phase_unscoped_permission_edges as request
      on request.user_id = continuation.user_id
     and request.session_id = continuation.session_id
     and request.call_id = continuation.call_id
    left join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = request.run_id
    where continuation.run_id is null
      and continuation.status in ('pending', 'resolved', 'claimed')
    group by continuation.user_id, continuation.session_id,
             continuation.call_id
), targets as (
    select
        authority.user_id,
        authority.session_id,
        authority.call_id,
        case
            when cardinality(authority.unresolved_run_ids) > 0
                then authority.unresolved_run_ids
            else array(
                select context.run_id
                from vestry_assistant_phase_run_contexts as context
                where context.user_id = authority.user_id
                  and context.session_id = authority.session_id
                order by context.run_id
            )::text[]
        end as affected_run_ids,
        authority.matched_run_count,
        case
            when authority.matched_run_count = 1
             and cardinality(authority.unresolved_run_ids) = 1
                then authority.matched_run_id
            else null
        end as matched_run_id,
        case authority.matched_run_count
            when 0 then 'unresolved_resume_state_missing_permission_authority'
            when 1 then 'unresolved_resume_state_unique_permission_authority'
            else 'unresolved_resume_state_ambiguous_permission_authority'
        end as reason_code
    from nullable_authority as authority
    where cardinality(authority.unresolved_run_ids) > 0
       or (
           authority.matched_run_count = 0
           and exists (
               select 1
               from vestry_assistant_phase_affected_sessions as affected
               where affected.user_id = authority.user_id
                 and affected.session_id = authority.session_id
           )
       )
)
insert into vestry_assistant_phase_continuation_targets (
    user_id, session_id, call_id, affected_run_ids,
    matched_run_count, matched_run_id, reason_code
)
select
    user_id, session_id, call_id, affected_run_ids,
    matched_run_count, matched_run_id, reason_code
from targets
where cardinality(affected_run_ids) > 0
on conflict (user_id, session_id, call_id) do nothing;

create temp table vestry_assistant_phase_archive_expected (
    migration_name text not null,
    relation_name text not null,
    user_id text,
    session_id text,
    affected_run_ids text[] not null,
    row_identity jsonb not null,
    row_data jsonb not null,
    reason_code text not null,
    row_checksum text not null,
    primary key (relation_name, row_identity)
) on commit drop;

create or replace function pg_temp.vestry_assistant_archive_rows(
    p_relation_name text,
    p_query text
)
returns void
language plpgsql
as $archive_rows$
begin
    if to_regclass(p_relation_name) is null then
        return;
    end if;
    execute format(
        $sql$
        insert into vestry_assistant_phase_archive_expected (
            migration_name, relation_name, user_id, session_id,
            affected_run_ids, row_identity, row_data, reason_code, row_checksum
        )
        select
            '20260816-assistant-phase-hardcut-v2',
            %1$L,
            source.user_id,
            source.session_id,
            source.affected_run_ids,
            chat_hardcut_row_identity(%1$L, source.row_data),
            source.row_data,
            source.reason_code,
            chat_hardcut_checksum(
                %1$L,
                chat_hardcut_row_identity(%1$L, source.row_data),
                source.row_data
            )
        from (%2$s) as source
        on conflict (relation_name, row_identity) do nothing
        $sql$,
        p_relation_name,
        p_query
    );
end;
$archive_rows$;

select pg_temp.vestry_assistant_archive_rows(
    'chat_run_events',
    $query$
    select
        run_event.user_id,
        run_event.session_id,
        array[run_event.run_id]::text[] as affected_run_ids,
        to_jsonb(run_event) as row_data,
        case
            when unresolved.run_id is not null
                then 'unresolved_final_response_identity_or_phase'
            else action.reason
        end as reason_code
    from chat_run_events as run_event
    left join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = run_event.run_id
    left join vestry_assistant_phase_legacy_event_actions as action
      on action.global_seq = run_event.global_seq
    where unresolved.run_id is not null or action.global_seq is not null
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'chat_protocol_records',
    $query$
    select
        record.user_id,
        record.thread_id as session_id,
        array[record.turn_id]::text[] as affected_run_ids,
        to_jsonb(record) as row_data,
        case
            when unresolved.run_id is not null
                then 'unresolved_final_response_identity_or_phase'
            else 'protocol_resequence'
        end as reason_code
    from chat_protocol_records as record
    join vestry_assistant_phase_affected_sessions as affected
      on affected.user_id = record.user_id
     and affected.session_id = record.thread_id
    left join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = record.turn_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'chat_turns',
    $query$
    select
        turn.user_id,
        turn.session_id,
        array[turn.turn_id]::text[] as affected_run_ids,
        to_jsonb(turn) as row_data,
        'unresolved_final_response_identity_or_phase'::text as reason_code
    from chat_turns as turn
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = turn.turn_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'chat_turn_inputs',
    $query$
    select
        turn_input.user_id,
        turn_input.session_id,
        array[turn_input.turn_id]::text[] as affected_run_ids,
        to_jsonb(turn_input) as row_data,
        'unresolved_final_response_identity_or_phase'::text as reason_code
    from chat_turn_inputs as turn_input
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = turn_input.turn_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'chat_session_turn_state',
    $query$
    select
        state.user_id,
        state.session_id,
        array[state.active_turn_id]::text[] as affected_run_ids,
        to_jsonb(state) as row_data,
        'unresolved_final_response_identity_or_phase'::text as reason_code
    from chat_session_turn_state as state
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = state.active_turn_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'chat_protocol_thread_state',
    $query$
    select
        state.user_id,
        state.thread_id as session_id,
        coalesce(array_agg(distinct turn.turn_id order by turn.turn_id),
                 array['thread-state:' || state.thread_id])::text[]
            as affected_run_ids,
        to_jsonb(state) as row_data,
        'protocol_resequence'::text as reason_code
    from chat_protocol_thread_state as state
    join vestry_assistant_phase_affected_sessions as affected
      on affected.user_id = state.user_id
     and affected.session_id = state.thread_id
    left join chat_turns as turn
      on turn.user_id = state.user_id
     and turn.session_id = state.thread_id
     and exists (
         select 1 from vestry_assistant_phase_unresolved_runs as unresolved
         where unresolved.run_id = turn.turn_id
     )
    group by state.user_id, state.thread_id, state.next_sequence,
             state.updated_at
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'chat_session_read_state',
    $query$
    select
        state.user_id,
        state.session_id,
        coalesce(array_agg(distinct turn.turn_id order by turn.turn_id),
                 array['read-state:' || state.session_id])::text[]
            as affected_run_ids,
        to_jsonb(state) as row_data,
        'protocol_resequence'::text as reason_code
    from chat_session_read_state as state
    join vestry_assistant_phase_affected_sessions as affected
      on affected.user_id = state.user_id
     and affected.session_id = state.session_id
    left join chat_turns as turn
      on turn.user_id = state.user_id
     and turn.session_id = state.session_id
     and exists (
         select 1 from vestry_assistant_phase_unresolved_runs as unresolved
         where unresolved.run_id = turn.turn_id
     )
    group by state.user_id, state.session_id, state.last_read_global_seq,
             state.updated_at
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_conversations',
    $query$
    select
        conversation.user_id,
        conversation.session_id,
        array[conversation.id]::text[] as affected_run_ids,
        to_jsonb(conversation) as row_data,
        'unresolved_final_response_identity_or_phase'::text as reason_code
    from rag_conversations as conversation
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = conversation.id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_interaction_feedback',
    $query$
    select
        feedback.user_id,
        feedback.session_id,
        array[feedback.interaction_id]::text[] as affected_run_ids,
        to_jsonb(feedback) as row_data,
        'unresolved_read_model'::text as reason_code
    from rag_interaction_feedback as feedback
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = feedback.interaction_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_memory_short',
    $query$
    select
        context.user_id,
        memory.session_id,
        array[memory.id]::text[] as affected_run_ids,
        to_jsonb(memory) as row_data,
        'unresolved_read_model'::text as reason_code
    from rag_memory_short as memory
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = memory.id
    left join vestry_assistant_phase_run_contexts as context
      on context.run_id = memory.id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_memory_long',
    $query$
    select
        affected.user_id,
        memory.session_id,
        array_agg(distinct unresolved.run_id order by unresolved.run_id)::text[]
            as affected_run_ids,
        to_jsonb(memory) as row_data,
        'unresolved_session_digest'::text as reason_code
    from rag_memory_long as memory
    join vestry_assistant_phase_affected_sessions as affected
      on affected.session_id = memory.session_id
    join vestry_assistant_phase_run_contexts as context
      on context.user_id = affected.user_id
     and context.session_id = affected.session_id
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = context.run_id
    group by affected.user_id, memory.id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_memory_entity',
    $query$
    select
        context.user_id,
        entity.source_session_id as session_id,
        array[entity.source_interaction_id]::text[] as affected_run_ids,
        to_jsonb(entity) as row_data,
        'unresolved_read_model'::text as reason_code
    from rag_memory_entity as entity
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = entity.source_interaction_id
    left join vestry_assistant_phase_run_contexts as context
      on context.run_id = entity.source_interaction_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_attribution_evaluations',
    $query$
    select
        context.user_id,
        evaluation.session_id,
        array[evaluation.run_id]::text[] as affected_run_ids,
        to_jsonb(evaluation) as row_data,
        'unresolved_evidence_sidecar'::text as reason_code
    from rag_attribution_evaluations as evaluation
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = evaluation.run_id
    left join vestry_assistant_phase_run_contexts as context
      on context.run_id = evaluation.run_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_tool_result_snapshots',
    $query$
    select
        snapshot.user_id,
        snapshot.session_id,
        array[snapshot.run_id]::text[] as affected_run_ids,
        to_jsonb(snapshot) as row_data,
        'unresolved_evidence_sidecar'::text as reason_code
    from rag_tool_result_snapshots as snapshot
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = snapshot.run_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_posthoc_verifications',
    $query$
    select
        verification.user_id,
        verification.session_id,
        array[verification.interaction_id]::text[] as affected_run_ids,
        to_jsonb(verification) as row_data,
        'unresolved_evidence_sidecar'::text as reason_code
    from rag_posthoc_verifications as verification
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = verification.interaction_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_tool_continuations',
    $query$
    select
        continuation.user_id,
        continuation.session_id,
        target.affected_run_ids,
        to_jsonb(continuation) as row_data,
        target.reason_code
    from rag_tool_continuations as continuation
    join vestry_assistant_phase_continuation_targets as target
      on target.user_id = continuation.user_id
     and target.session_id = continuation.session_id
     and target.call_id = continuation.call_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_intent_checkpoints',
    $query$
    select
        intent_checkpoint.user_id,
        intent_checkpoint.session_id,
        array[intent_checkpoint.run_id]::text[] as affected_run_ids,
        to_jsonb(intent_checkpoint) as row_data,
        'unresolved_resume_state'::text as reason_code
    from rag_intent_checkpoints as intent_checkpoint
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = intent_checkpoint.run_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_intent_tool_executions',
    $query$
    select
        execution.user_id,
        execution.session_id,
        array[execution.run_id]::text[] as affected_run_ids,
        to_jsonb(execution) as row_data,
        'unresolved_resume_state'::text as reason_code
    from rag_intent_tool_executions as execution
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = execution.run_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_intent_tool_execution_attempts',
    $query$
    select
        attempt.user_id,
        attempt.session_id,
        array[attempt.run_id]::text[] as affected_run_ids,
        to_jsonb(attempt) as row_data,
        'immutable_execution_audit'::text as reason_code
    from rag_intent_tool_execution_attempts as attempt
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = attempt.run_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'automation_run_attempts',
    $query$
    select
        attempt.user_id,
        context.session_id,
        array[attempt.chat_run_id]::text[] as affected_run_ids,
        to_jsonb(attempt) as row_data,
        'unresolved_automation_attempt'::text as reason_code
    from automation_run_attempts as attempt
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = attempt.chat_run_id
    left join vestry_assistant_phase_run_contexts as context
      on context.run_id = attempt.chat_run_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'automation_runs',
    $query$
    select
        run.user_id,
        context.session_id,
        array_agg(distinct attempt.chat_run_id order by attempt.chat_run_id)::text[]
            as affected_run_ids,
        to_jsonb(run) as row_data,
        'unresolved_automation_run'::text as reason_code
    from automation_runs as run
    join automation_run_attempts as attempt on attempt.run_id = run.id
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = attempt.chat_run_id
    left join vestry_assistant_phase_run_contexts as context
      on context.run_id = attempt.chat_run_id
    group by run.id, context.session_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_run_accounting_barriers',
    $query$
    select
        barrier.user_id,
        barrier.session_id,
        array[barrier.run_id]::text[] as affected_run_ids,
        to_jsonb(barrier) as row_data,
        'terminal_accounting_identity'::text as reason_code
    from rag_run_accounting_barriers as barrier
    join vestry_assistant_phase_archive_runs as affected
      on affected.run_id = barrier.run_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_run_accounting_jobs',
    $query$
    select
        job.user_id,
        barrier.session_id,
        array[job.run_id]::text[] as affected_run_ids,
        to_jsonb(job) as row_data,
        'terminal_accounting_identity'::text as reason_code
    from rag_run_accounting_jobs as job
    join rag_run_accounting_barriers as barrier
      on barrier.user_id = job.user_id and barrier.run_id = job.run_id
    join vestry_assistant_phase_archive_runs as affected
      on affected.run_id = job.run_id
    $query$
);

select pg_temp.vestry_assistant_archive_rows(
    'rag_run_accounting_events',
    $query$
    select
        event.user_id,
        event.session_id,
        array[event.run_id]::text[] as affected_run_ids,
        to_jsonb(event) as row_data,
        'terminal_accounting_identity'::text as reason_code
    from rag_run_accounting_events as event
    join vestry_assistant_phase_archive_runs as affected
      on affected.run_id = event.run_id
    $query$
);

insert into chat_hardcut_archive (
    migration_name, relation_name, user_id, session_id, affected_run_ids,
    row_identity, row_data, reason_code, row_checksum
)
select
    migration_name, relation_name, user_id, session_id, affected_run_ids,
    row_identity, row_data, reason_code, row_checksum
from vestry_assistant_phase_archive_expected
on conflict (migration_name, relation_name, row_identity) do nothing;

do $archive_verify$
begin
    if exists (
        select relation_name, row_identity, row_checksum
        from vestry_assistant_phase_archive_expected
        except
        select relation_name, row_identity, row_checksum
        from chat_hardcut_archive
        where migration_name = '20260816-assistant-phase-hardcut-v2'
    ) then
        raise exception 'assistant phase hard-cut archive verification failed';
    end if;
end;
$archive_verify$;

insert into chat_hardcut_archive_migrations (
    migration_name, reason_code, run_count, row_count, relation_manifest,
    manifest_checksum, prior_destructive_cutover, ghost_run_count
)
select
    '20260816-assistant-phase-hardcut-v2',
    'unresolved_final_response_identity_or_phase',
    (select count(*) from vestry_assistant_phase_unresolved_runs),
    (select count(*) from vestry_assistant_phase_archive_expected),
    coalesce(jsonb_object_agg(
        relation_name,
        jsonb_build_object(
            'row_count', relation_count,
            'checksum', relation_checksum
        ) order by relation_name
    ), '{}'::jsonb),
    'sha256:' || repeat('0', 64),
    coalesce((
        select bool_or(prior_destructive_cutover)
        from vestry_assistant_phase_unresolved_runs
    ), false),
    (
        select count(*)
        from (
            select run_id from vestry_assistant_phase_v1_ghost_runs
            union
            select run_id
            from vestry_assistant_phase_legacy_conversation_ghost_runs
        ) as ghosts
    )
from (
    select
        relation_name,
        count(*) as relation_count,
        'sha256:' || encode(
            public.digest(
                convert_to(
                    string_agg(row_checksum, '' order by row_identity),
                    'UTF8'
                ),
                'sha256'
            ),
            'hex'
        ) as relation_checksum
    from vestry_assistant_phase_archive_expected
    group by relation_name
) as manifest;

-- The archive is sealed.  All mutations below are deterministic projections
-- of the staged rows.
drop index if exists idx_chat_run_events_one_terminal;
drop index if exists idx_chat_run_events_one_start;

alter table rag_run_accounting_barriers
    disable trigger trg_run_accounting_barrier_state;

update rag_run_accounting_barriers as barrier
set terminal_global_seq = action.replacement_global_seq,
    terminal_event = replacement.event->>'event',
    updated_at = now()
from vestry_assistant_phase_legacy_event_actions as action
join chat_run_events as replacement
  on replacement.global_seq = action.replacement_global_seq
where action.action = 'delete'
  and barrier.terminal_global_seq = action.global_seq;

delete from chat_run_events as event
using vestry_assistant_phase_legacy_event_actions as action
where action.action = 'delete'
  and event.global_seq = action.global_seq;

update chat_run_events as event
set event = (event.event - 'error') || jsonb_build_object(
    'event', 'run_interrupted',
    'reason', coalesce(event.event->'error'->'details'->>'reason', 'interrupted')
)
from vestry_assistant_phase_legacy_event_actions as action
where action.action = 'interrupt'
  and event.global_seq = action.global_seq;

update rag_run_accounting_barriers as barrier
set terminal_event = 'run_interrupted', updated_at = now()
from vestry_assistant_phase_legacy_event_actions as action
where action.action = 'interrupt'
  and barrier.terminal_global_seq = action.global_seq;

update chat_run_events as event
set event = event.event - 'graph'
from vestry_assistant_phase_legacy_event_actions as action
where action.action = 'strip_graph'
  and event.global_seq = action.global_seq;

-- Apply non-destructive authoritative repairs only after originals are staged.
update chat_run_events as event
set event = jsonb_set(
    event.event, '{final_response_identity}', repair.identity, true
)
from vestry_answer_document_identity_repairs as repair
where repair.global_seq = event.global_seq
  and not exists (
      select 1 from vestry_assistant_phase_unresolved_runs as unresolved
      where unresolved.run_id = event.run_id
  );

update chat_run_events as terminal
set event = jsonb_set(
    terminal.event, '{final_response_identity}', authority.identity, true
)
from vestry_final_response_identity_authority as authority
where terminal.run_id = authority.run_id
  and terminal.item_kind = 'emitted_event'
  and terminal.event->>'event' = 'run_completed'
  and not exists (
      select 1 from vestry_assistant_phase_unresolved_runs as unresolved
      where unresolved.run_id = terminal.run_id
  );

update chat_run_events as event
set event = jsonb_set(event.event, '{phase}', to_jsonb(repair.phase), true)
from vestry_assistant_phase_event_repairs as repair
where repair.global_seq = event.global_seq
  and not exists (
      select 1 from vestry_assistant_phase_unresolved_runs as unresolved
      where unresolved.run_id = event.run_id
  );

update chat_protocol_records as record
set payload = jsonb_set(
    record.payload,
    '{params}',
    coalesce(record.payload->'params', '{}'::jsonb)
        || jsonb_build_object('final_response_identity', authority.identity),
    true
)
from vestry_final_response_identity_authority as authority
where record.turn_id = authority.run_id
  and record.record_kind = 'sidecar'
  and record.payload->>'method' = 'vestry/answer/document'
  and not exists (
      select 1 from vestry_assistant_phase_unresolved_runs as unresolved
      where unresolved.run_id = record.turn_id
  );

update chat_protocol_records as record
set payload = jsonb_set(
    record.payload, '{item,phase}', to_jsonb(repair.phase), true
)
from vestry_assistant_phase_protocol_repairs as repair
where repair.user_id = record.user_id
  and repair.thread_id = record.thread_id
  and repair.sequence = record.sequence
  and not exists (
      select 1 from vestry_assistant_phase_unresolved_runs as unresolved
      where unresolved.run_id = record.turn_id
  );

-- Materialize missing legacy turn envelopes without materializing an answer.
with missing as (
    select context.*,
           coalesce((
               select max(turn.ordinal) + 1
               from chat_turns as turn
               where turn.user_id = context.user_id
                 and turn.session_id = context.session_id
           ), 0) + row_number() over (
               partition by context.user_id, context.session_id
               order by context.started_at, context.run_id
           ) - 1 as ordinal
    from vestry_assistant_phase_run_contexts as context
    where not exists (
        select 1 from chat_turns as turn
        where turn.user_id = context.user_id
          and turn.session_id = context.session_id
          and turn.turn_id = context.run_id
    )
)
insert into chat_turns (
    user_id, session_id, turn_id, ordinal, kind, status,
    client_user_message_id, error, interrupt_requested_at,
    started_at, completed_at, created_at, updated_at
)
select
    user_id, session_id, run_id, ordinal, kind, 'inProgress',
    client_user_message_id, null, null, started_at, null, started_at, now()
from missing
order by user_id, session_id, ordinal;

insert into chat_turn_inputs (
    user_id, session_id, turn_id, ordinal, client_user_message_id,
    input, state, accepted_at, committed_at
)
select
    context.user_id, context.session_id, context.run_id, 0,
    context.client_user_message_id,
    context.user_content,
    'committed', context.started_at, context.started_at
from vestry_assistant_phase_run_contexts as context
where context.user_content is not null
  and not exists (
      select 1 from chat_turn_inputs as input
      where input.user_id = context.user_id
        and input.session_id = context.session_id
        and input.turn_id = context.run_id
  );

insert into chat_run_events (
    run_id, session_id, user_id, seq, item_kind, event, created_at
)
select
    context.run_id,
    context.session_id,
    context.user_id,
    coalesce((
        select max(event.seq) + 1
        from chat_run_events as event
        where event.run_id = context.run_id
          and event.item_kind = 'emitted_event'
    ), 0),
    'emitted_event',
    jsonb_build_object(
        'event', 'run_started',
        'run_id', context.run_id,
        'sequence', coalesce((
            select max(event.seq) + 1
            from chat_run_events as event
            where event.run_id = context.run_id
              and event.item_kind = 'emitted_event'
        ), 0),
        'input', context.query,
        'thread_id', context.session_id,
        'metadata', '{}'::jsonb
    ),
    context.started_at
from vestry_assistant_phase_run_contexts as context
where not exists (
    select 1 from chat_run_events as event
    where event.run_id = context.run_id
      and event.item_kind = 'emitted_event'
      and event.event->>'event' = 'run_started'
);

insert into chat_run_events (
    run_id, session_id, user_id, seq, item_kind, event, created_at
)
select
    context.run_id,
    context.session_id,
    context.user_id,
    coalesce((
        select max(event.seq) + 1
        from chat_run_events as event
        where event.run_id = context.run_id
          and event.item_kind = 'thread_item'
    ), 0),
    'thread_item',
    jsonb_build_object(
        'type', 'userMessage',
        'id', context.run_id || ':user:0',
        'clientId', context.client_user_message_id,
        'content', context.user_content
    ),
    context.started_at + interval '1 microsecond'
from vestry_assistant_phase_run_contexts as context
where context.user_content is not null
  and not exists (
      select 1 from chat_run_events as event
      where event.run_id = context.run_id
        and event.item_kind = 'thread_item'
        and event.event->>'type' = 'userMessage'
  );

insert into chat_run_events (
    run_id, session_id, user_id, seq, item_kind, event, created_at
)
select
    context.run_id,
    context.session_id,
    context.user_id,
    coalesce((
        select max(event.seq) + 1
        from chat_run_events as event
        where event.run_id = context.run_id
          and event.item_kind = 'emitted_event'
    ), 0),
    'emitted_event',
    jsonb_build_object(
        'event', 'run_failed',
        'run_id', context.run_id,
        'sequence', coalesce((
            select max(event.seq) + 1
            from chat_run_events as event
            where event.run_id = context.run_id
              and event.item_kind = 'emitted_event'
        ), 0),
        'error', jsonb_build_object(
            'code', 'LEGACY_FINAL_RESPONSE_IDENTITY_UNRESOLVED',
            'message', 'Historical answer could not be migrated safely',
            'retryable', false,
            'details', jsonb_build_object(
                'migration', '20260816-assistant-phase-hardcut-v2',
                'reason', 'unresolved_final_response_identity'
            )
        )
    ),
    greatest(context.started_at, now())
from vestry_assistant_phase_run_contexts as context
where not exists (
    select 1 from chat_run_events as event
    where event.run_id = context.run_id
      and event.item_kind = 'emitted_event'
      and event.event->>'event' in (
          'run_completed', 'run_interrupted', 'run_failed'
      )
);

create temp table vestry_assistant_phase_canonical_terminals
on commit drop as
select
    unresolved.run_id,
    min(event.global_seq) as global_seq,
    min(event.created_at) as created_at
from vestry_assistant_phase_unresolved_runs as unresolved
join chat_run_events as event
  on event.run_id = unresolved.run_id
 and event.item_kind = 'emitted_event'
 and event.event->>'event' in ('run_completed', 'run_interrupted', 'run_failed')
group by unresolved.run_id
having count(*) = 1;

do $terminal_verify$
begin
    if exists (
        select 1
        from vestry_assistant_phase_unresolved_runs as unresolved
        left join vestry_assistant_phase_canonical_terminals as terminal
          on terminal.run_id = unresolved.run_id
        where terminal.run_id is null
    ) then
        raise exception
            'assistant phase hard-cut could not establish one terminal';
    end if;
end;
$terminal_verify$;

update chat_run_events as terminal
set event = jsonb_build_object(
    'event', 'run_failed',
    'run_id', terminal.run_id,
    'sequence', terminal.seq,
    'error', jsonb_build_object(
        'code', 'LEGACY_FINAL_RESPONSE_IDENTITY_UNRESOLVED',
        'message', 'Historical answer could not be migrated safely',
        'retryable', false,
        'details', jsonb_build_object(
            'migration', '20260816-assistant-phase-hardcut-v2',
            'reason', 'unresolved_final_response_identity'
        )
    )
)
from vestry_assistant_phase_canonical_terminals as canonical
where terminal.global_seq = canonical.global_seq;

update rag_run_accounting_barriers as barrier
set terminal_event = 'run_failed',
    terminal_global_seq = terminal.global_seq,
    updated_at = now()
from vestry_assistant_phase_canonical_terminals as terminal
where barrier.run_id = terminal.run_id;

alter table rag_run_accounting_barriers
    enable trigger trg_run_accounting_barrier_state;

do $accounting_verify$
begin
    if exists (
        select 1
        from pg_trigger
        where tgrelid = 'rag_run_accounting_barriers'::regclass
          and tgname = 'trg_run_accounting_barrier_state'
          and tgenabled <> 'O'
    ) then
        raise exception 'accounting barrier trigger was not restored';
    end if;
    if exists (
        select 1
        from rag_run_accounting_barriers as barrier
        join vestry_assistant_phase_unresolved_runs as unresolved
          on unresolved.run_id = barrier.run_id
        left join chat_run_events as event
          on event.global_seq = barrier.terminal_global_seq
         and event.run_id = barrier.run_id
         and event.session_id = barrier.session_id
         and event.user_id = barrier.user_id
         and event.item_kind = 'emitted_event'
         and event.event->>'event' = 'run_failed'
        where event.global_seq is null or barrier.terminal_event <> 'run_failed'
    ) then
        raise exception 'accounting terminal identity diverged during hard-cut';
    end if;
end;
$accounting_verify$;

-- Keep only the canonical start, every original userMessage, and the failed
-- terminal.  All assistant/reasoning/tool/final payloads remain in the archive.
delete from chat_run_events as event
using vestry_assistant_phase_unresolved_runs as unresolved
where event.run_id = unresolved.run_id
  and not (
      event.item_kind = 'emitted_event'
      and event.event->>'event' = 'run_started'
      and event.global_seq = (
          select min(start.global_seq)
          from chat_run_events as start
          where start.run_id = event.run_id
            and start.item_kind = 'emitted_event'
            and start.event->>'event' = 'run_started'
      )
  )
  and not (
      event.item_kind = 'thread_item'
      and event.event->>'type' = 'userMessage'
  )
  and not (
      event.global_seq = (
          select terminal.global_seq
          from vestry_assistant_phase_canonical_terminals as terminal
          where terminal.run_id = event.run_id
      )
  );

update chat_turns as turn
set status = 'failed',
    error = jsonb_build_object(
        'message', 'Historical answer could not be migrated safely',
        'codexErrorInfo', 'other',
        'additionalDetails',
            '{"migration": "20260816-assistant-phase-hardcut-v2", "reason": "unresolved_final_response_identity"}'
    ),
    interrupt_requested_at = null,
    completed_at = coalesce(turn.completed_at, terminal.created_at, now()),
    updated_at = now()
from vestry_assistant_phase_canonical_terminals as terminal
where turn.turn_id = terminal.run_id;

update chat_turn_inputs as input
set state = 'cancelled', committed_at = null
from vestry_assistant_phase_unresolved_runs as unresolved
where input.turn_id = unresolved.run_id
  and input.state = 'pending';

update chat_session_turn_state as state
set active_turn_id = null,
    interrupt_requested_at = null,
    updated_at = now()
from vestry_assistant_phase_unresolved_runs as unresolved
where state.active_turn_id = unresolved.run_id;

-- Retire every resumable frontier and clear model-visible snapshots.
update rag_intent_tool_executions as execution
set status = 'uncertain', output = null, updated_at = now()
from vestry_assistant_phase_unresolved_runs as unresolved
where execution.run_id = unresolved.run_id
  and execution.status = 'executing';

update rag_intent_checkpoints as checkpoint
set status = 'abandoned',
    checkpoint = '{}'::jsonb,
    checkpoint_hash =
        'sha256:44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a',
    lease_id = null,
    lease_expires_at = null,
    cancel_requested_at = null,
    updated_at = now()
from vestry_assistant_phase_unresolved_runs as unresolved
where checkpoint.run_id = unresolved.run_id
  and checkpoint.status in ('active', 'claimed');

update rag_tool_continuations as continuation
set run_id = coalesce(target.matched_run_id, continuation.run_id),
    status = 'completed',
    snapshot = '{}'::jsonb,
    version = continuation.version + 1,
    resolved_at = coalesce(continuation.resolved_at, now()),
    lease_id = null,
    lease_expires_at = null,
    updated_at = now()
from vestry_assistant_phase_continuation_targets as target
where target.user_id = continuation.user_id
  and target.session_id = continuation.session_id
  and target.call_id = continuation.call_id;

update automation_run_attempts as attempt
set status = 'failed',
    error = 'LEGACY_FINAL_RESPONSE_IDENTITY_UNRESOLVED',
    lease_expires_at = now(),
    completed_at = coalesce(attempt.completed_at, now()),
    updated_at = now()
from vestry_assistant_phase_unresolved_runs as unresolved
where attempt.chat_run_id = unresolved.run_id
  and attempt.status in ('running', 'needs_approval');

update automation_runs as run
set status = 'failed',
    error = 'LEGACY_FINAL_RESPONSE_IDENTITY_UNRESOLVED',
    lease_owner = null,
    lease_expires_at = null,
    completed_at = coalesce(run.completed_at, now()),
    updated_at = now()
where run.status in ('queued', 'running', 'needs_approval')
  and exists (
      select 1
      from automation_run_attempts as attempt
      join vestry_assistant_phase_unresolved_runs as unresolved
        on unresolved.run_id = attempt.chat_run_id
      where attempt.run_id = run.id
  );

-- Remove user-facing and model-visible read/evidence projections.  Immutable
-- physical execution attempts and accounting rows remain as audit facts.
delete from rag_interaction_feedback as feedback
using vestry_assistant_phase_unresolved_runs as unresolved
where feedback.interaction_id = unresolved.run_id;

delete from rag_posthoc_verifications as verification
using vestry_assistant_phase_unresolved_runs as unresolved
where verification.interaction_id = unresolved.run_id;

delete from rag_tool_result_snapshots as snapshot
using vestry_assistant_phase_unresolved_runs as unresolved
where snapshot.run_id = unresolved.run_id;

delete from rag_attribution_evaluations as evaluation
using vestry_assistant_phase_unresolved_runs as unresolved
where evaluation.run_id = unresolved.run_id;

-- Tiered memory is optional in local/custom deployments. If present, remove
-- every model-visible projection; if disabled, do not force-create a dormant
-- read model merely to run the hard cut.
do $optional_tiered_memory_cleanup$
begin
    if to_regclass('rag_memory_entity') is not null then
        execute $cleanup$
            delete from rag_memory_entity as entity
            using vestry_assistant_phase_unresolved_runs as unresolved
            where entity.source_interaction_id = unresolved.run_id
        $cleanup$;
    end if;
    if to_regclass('rag_memory_short') is not null then
        execute $cleanup$
            delete from rag_memory_short as memory
            using vestry_assistant_phase_unresolved_runs as unresolved
            where memory.id = unresolved.run_id
        $cleanup$;
    end if;
    if to_regclass('rag_memory_long') is not null then
        execute $cleanup$
            delete from rag_memory_long as memory
            using vestry_assistant_phase_affected_sessions as affected
            where memory.session_id = affected.session_id
        $cleanup$;
    end if;
end;
$optional_tiered_memory_cleanup$;

delete from rag_conversations as conversation
using vestry_assistant_phase_unresolved_runs as unresolved
where conversation.id = unresolved.run_id;

-- Rebuild affected thread projections once, including immutable fork copies.
create temp table vestry_assistant_phase_cursor_before
on commit drop as
select
    affected.user_id,
    affected.session_id as thread_id,
    cursor.last_read_global_seq,
    coalesce(max(record.sequence), 0) as old_max_sequence
from vestry_assistant_phase_affected_sessions as affected
left join chat_session_read_state as cursor
  on cursor.user_id = affected.user_id
 and cursor.session_id = affected.session_id
left join chat_protocol_records as record
  on record.user_id = affected.user_id
 and record.thread_id = affected.session_id
group by affected.user_id, affected.session_id,
         cursor.last_read_global_seq;

create temp table vestry_assistant_phase_protocol_rebuild
on commit drop as
with preserved as (
    select
        record.user_id,
        record.thread_id,
        record.turn_id,
        record.source_key,
        record.source_sequence,
        record.record_kind,
        record.payload,
        record.context_only,
        record.created_at,
        record.sequence as old_sequence,
        case record.record_kind
            when 'turn_started' then 0
            when 'turn_completed' then 3
            when 'context_marker' then 4
            when 'sidecar' then 4
            else 2
        end as lifecycle_order,
        record.sequence as local_order
    from chat_protocol_records as record
    join vestry_assistant_phase_affected_sessions as affected
      on affected.user_id = record.user_id
     and affected.session_id = record.thread_id
    where not exists (
        select 1 from vestry_assistant_phase_unresolved_runs as unresolved
        where unresolved.run_id = record.turn_id
    )
       or (
           record.record_kind = 'context_marker'
           and record.context_only
           and record.payload->>'type' = 'turn_aborted'
           and record.payload->>'turnId' = record.turn_id
           and record.source_key like 'fork:%:turn_aborted'
       )
), starts as (
    select
        turn.user_id,
        turn.session_id as thread_id,
        turn.turn_id,
        'rollout:' || turn.turn_id || ':emitted_event:0' as source_key,
        event.global_seq as source_sequence,
        'turn_started'::text as record_kind,
        jsonb_build_object('turn', jsonb_build_object(
            'id', turn.turn_id,
            'items', '[]'::jsonb,
            'itemsView', 'notLoaded',
            'error', null,
            'status', 'inProgress',
            'startedAt', floor(extract(epoch from turn.started_at))::bigint,
            'completedAt', null,
            'durationMs', null
        )) as payload,
        false as context_only,
        event.created_at,
        null::bigint as old_sequence,
        0 as lifecycle_order,
        0::bigint as local_order
    from chat_turns as turn
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = turn.turn_id
    join lateral (
        select event.global_seq, event.created_at
        from chat_run_events as event
        where event.run_id = turn.turn_id
          and event.item_kind = 'emitted_event'
          and event.event->>'event' = 'run_started'
        order by event.global_seq
        limit 1
    ) as event on true
), user_items as (
    select
        turn.user_id,
        turn.session_id as thread_id,
        turn.turn_id,
        'rollout:' || turn.turn_id || ':thread_item:' || slot.slot_no
            as source_key,
        event.global_seq as source_sequence,
        case slot.slot_no when 0 then 'item_started' else 'item_completed' end
            as record_kind,
        jsonb_build_object(
            'item', event.event,
            'atMs', floor(extract(epoch from event.created_at) * 1000)::bigint
        ) as payload,
        false as context_only,
        event.created_at,
        null::bigint as old_sequence,
        1 as lifecycle_order,
        event.global_seq * 2 + slot.slot_no as local_order
    from chat_turns as turn
    join vestry_assistant_phase_unresolved_runs as unresolved
      on unresolved.run_id = turn.turn_id
    join chat_run_events as event
      on event.run_id = turn.turn_id
     and event.item_kind = 'thread_item'
     and event.event->>'type' = 'userMessage'
    cross join (values (0::bigint), (1::bigint)) as slot(slot_no)
), terminals as (
    select
        turn.user_id,
        turn.session_id as thread_id,
        turn.turn_id,
        'rollout:' || turn.turn_id || ':emitted_event:' || slot.slot_no
            as source_key,
        terminal.global_seq as source_sequence,
        case slot.slot_no when 0 then 'error' else 'turn_completed' end
            as record_kind,
        case slot.slot_no
            when 0 then jsonb_build_object(
                'error', turn.error,
                'willRetry', false
            )
            else jsonb_build_object('turn', jsonb_build_object(
                'id', turn.turn_id,
                'items', '[]'::jsonb,
                'itemsView', 'notLoaded',
                'error', turn.error,
                'status', 'failed',
                'startedAt', floor(extract(epoch from turn.started_at))::bigint,
                'completedAt', floor(extract(epoch from turn.completed_at))::bigint,
                'durationMs', greatest(0, trunc(
                    extract(epoch from (turn.completed_at - turn.started_at)) * 1000
                )::bigint)
            ))
        end as payload,
        false as context_only,
        terminal.created_at,
        null::bigint as old_sequence,
        case slot.slot_no when 0 then 2 else 3 end as lifecycle_order,
        slot.slot_no as local_order
    from chat_turns as turn
    join vestry_assistant_phase_canonical_terminals as terminal
      on terminal.run_id = turn.turn_id
    cross join (values (0::bigint), (1::bigint)) as slot(slot_no)
), combined as (
    select * from preserved
    union all select * from starts
    union all select * from user_items
    union all select * from terminals
)
select
    combined.*,
    row_number() over (
        partition by combined.user_id, combined.thread_id
        order by turn.ordinal, combined.lifecycle_order,
                 combined.created_at, combined.local_order,
                 combined.source_key
    ) as new_sequence
from combined
join chat_turns as turn
  on turn.user_id = combined.user_id
 and turn.session_id = combined.thread_id
 and turn.turn_id = combined.turn_id;

-- This startup repair renumbers canonical records; discard derived indexes
-- in the same transaction. Older databases predate the optional read model.
do $$
begin
    if to_regclass('chat_turn_history') is not null then
        delete from chat_turn_history as history
        using vestry_assistant_phase_affected_sessions as affected
        where history.user_id = affected.user_id
          and history.thread_id = affected.session_id;
    end if;
end
$$;

delete from chat_protocol_records as record
using vestry_assistant_phase_affected_sessions as affected
where record.user_id = affected.user_id
  and record.thread_id = affected.session_id;

insert into chat_protocol_records (
    user_id, thread_id, turn_id, sequence, source_key, source_sequence,
    record_kind, payload, context_only, created_at
)
select
    user_id, thread_id, turn_id, new_sequence, source_key, source_sequence,
    record_kind, payload, context_only, created_at
from vestry_assistant_phase_protocol_rebuild
order by user_id, thread_id, new_sequence;

insert into chat_protocol_thread_state (
    user_id, thread_id, next_sequence, updated_at
)
select
    affected.user_id,
    affected.session_id,
    coalesce(max(record.sequence) + 1, 1),
    now()
from vestry_assistant_phase_affected_sessions as affected
left join chat_protocol_records as record
  on record.user_id = affected.user_id
 and record.thread_id = affected.session_id
group by affected.user_id, affected.session_id
on conflict (user_id, thread_id) do update
set next_sequence = excluded.next_sequence,
    updated_at = excluded.updated_at;

update chat_session_read_state as cursor
set last_read_global_seq = case
        when before.last_read_global_seq is null then cursor.last_read_global_seq
        when before.last_read_global_seq >= before.old_max_sequence then
            coalesce((
                select max(rebuild.new_sequence)
                from vestry_assistant_phase_protocol_rebuild as rebuild
                where rebuild.user_id = cursor.user_id
                  and rebuild.thread_id = cursor.session_id
            ), 0)
        else coalesce((
            select max(rebuild.new_sequence)
            from vestry_assistant_phase_protocol_rebuild as rebuild
            where rebuild.user_id = cursor.user_id
              and rebuild.thread_id = cursor.session_id
              and rebuild.old_sequence <= before.last_read_global_seq
        ), 0)
    end,
    updated_at = now()
from vestry_assistant_phase_cursor_before as before
where cursor.user_id = before.user_id
  and cursor.session_id = before.thread_id;

create unique index if not exists idx_chat_run_events_one_terminal
    on chat_run_events (run_id)
    where item_kind = 'emitted_event'
      and event->>'event' in ('run_completed', 'run_interrupted', 'run_failed');

create unique index if not exists idx_chat_run_events_one_start
    on chat_run_events (run_id)
    where item_kind = 'emitted_event'
      and event->>'event' = 'run_started';

do $hardcut_verify$
begin
    if exists (
        select 1
        from vestry_assistant_phase_unresolved_runs as unresolved
        where (
            select count(*)
            from chat_run_events as event
            where event.run_id = unresolved.run_id
              and event.item_kind = 'emitted_event'
              and event.event->>'event' = 'run_failed'
        ) <> 1
           or exists (
               select 1 from chat_run_events as leaked
               where leaked.run_id = unresolved.run_id
                 and (
                     leaked.item_kind in (
                         'response_item', 'context_checkpoint',
                         'attribution_frontier'
                     )
                     or (
                         leaked.item_kind = 'emitted_event'
                         and leaked.event->>'event' not in (
                             'run_started', 'run_failed'
                         )
                     )
                 )
           )
    ) then
        raise exception 'assistant phase hard-cut left a noncanonical lifecycle';
    end if;
    if exists (
        select 1
        from chat_protocol_records as record
        join vestry_assistant_phase_unresolved_runs as unresolved
          on unresolved.run_id = record.turn_id
        where record.record_kind not in (
            'turn_started', 'item_started', 'item_completed',
            'error', 'turn_completed', 'context_marker'
        )
           or (
               record.record_kind in ('item_started', 'item_completed')
               and record.payload->'item'->>'type' <> 'userMessage'
           )
           or (
               record.record_kind = 'context_marker'
               and not (
                   record.context_only
                   and record.payload->>'type' = 'turn_aborted'
                   and record.payload->>'turnId' = record.turn_id
                   and record.source_key like 'fork:%:turn_aborted'
               )
           )
    ) then
        raise exception 'assistant phase hard-cut leaked protocol answer content';
    end if;
    if exists (
        select 1
        from chat_turns as turn
        join vestry_assistant_phase_unresolved_runs as unresolved
          on unresolved.run_id = turn.turn_id
        where turn.status <> 'failed' or turn.error is null
    ) then
        raise exception 'assistant phase hard-cut left a resumable turn';
    end if;
end;
$hardcut_verify$;

alter table chat_run_events
    drop constraint if exists chat_run_events_assistant_phase_required;
alter table chat_run_events
    add constraint chat_run_events_assistant_phase_required check (
        case
            when item_kind = 'emitted_event'
             and event->>'event' in (
                 'assistant_message_started',
                 'assistant_message_delta',
                 'assistant_message'
             )
                then coalesce(
                    jsonb_typeof(event->'phase') = 'string'
                    and event->>'phase' in ('commentary', 'final_answer'),
                    false
                )
            else true
        end
    ) not valid;
alter table chat_run_events
    validate constraint chat_run_events_assistant_phase_required;

alter table chat_run_events
    drop constraint if exists chat_run_events_answer_document_identity_required;
alter table chat_run_events
    drop constraint if exists chat_run_events_final_response_identity_required;
alter table chat_run_events
    add constraint chat_run_events_final_response_identity_required check (
        case
            when item_kind = 'emitted_event'
             and event->>'event' in ('answer_document', 'run_completed')
                then coalesce(
                    jsonb_typeof(event->'final_response_identity') = 'object'
                    and event->'final_response_identity' ? 'response_id'
                    and case
                        when jsonb_typeof(
                            event->'final_response_identity'->'response_id'
                        ) = 'null' then true
                        when jsonb_typeof(
                            event->'final_response_identity'->'response_id'
                        ) = 'string' then nullif(
                            event->'final_response_identity'->>'response_id',
                            ''
                        ) is not null
                        else false
                    end
                    and jsonb_typeof(
                        event->'final_response_identity'->'item_id'
                    ) = 'string'
                    and nullif(
                        event->'final_response_identity'->>'item_id',
                        ''
                    ) is not null
                    and case
                        when jsonb_typeof(
                            event->'final_response_identity'->'output_index'
                        ) = 'number' then
                            (
                                event->'final_response_identity'
                                    ->>'output_index'
                            )::numeric >= 0
                            and trunc(
                                (
                                    event->'final_response_identity'
                                        ->>'output_index'
                                )::numeric
                            ) = (
                                event->'final_response_identity'
                                    ->>'output_index'
                            )::numeric
                        else false
                    end
                    and case
                        when jsonb_typeof(
                            event->'final_response_identity'->'provider_turn'
                        ) = 'number' then
                            (
                                event->'final_response_identity'
                                    ->>'provider_turn'
                            )::numeric >= 0
                            and trunc(
                                (
                                    event->'final_response_identity'
                                        ->>'provider_turn'
                                )::numeric
                            ) = (
                                event->'final_response_identity'
                                    ->>'provider_turn'
                            )::numeric
                        else false
                    end
                    and jsonb_typeof(
                        event->'final_response_identity'->'phase'
                    ) = 'string'
                    and event->'final_response_identity'->>'phase'
                        = 'final_answer',
                    false
                )
            else true
        end
    ) not valid;
alter table chat_run_events
    validate constraint chat_run_events_final_response_identity_required;

alter table chat_protocol_records
    drop constraint if exists chat_protocol_records_assistant_phase_required;
alter table chat_protocol_records
    add constraint chat_protocol_records_assistant_phase_required check (
        case
            when record_kind in ('item_started', 'item_completed')
             and payload->'item'->>'type' = 'agentMessage'
                then coalesce(
                    jsonb_typeof(payload->'item'->'phase') = 'string'
                    and payload->'item'->>'phase' in (
                        'commentary',
                        'final_answer'
                    ),
                    false
                )
            else true
        end
    ) not valid;
alter table chat_protocol_records
    validate constraint chat_protocol_records_assistant_phase_required;

alter table chat_protocol_records
    drop constraint if exists
        chat_protocol_records_answer_document_identity_required;
alter table chat_protocol_records
    add constraint chat_protocol_records_answer_document_identity_required check (
        case
            when record_kind = 'sidecar'
             and payload->>'method' = 'vestry/answer/document'
                then coalesce(
                    jsonb_typeof(
                        payload->'params'->'final_response_identity'
                    ) = 'object'
                    and payload->'params'->'final_response_identity'
                        ? 'response_id'
                    and case
                        when jsonb_typeof(
                            payload->'params'->'final_response_identity'
                                ->'response_id'
                        ) = 'null' then true
                        when jsonb_typeof(
                            payload->'params'->'final_response_identity'
                                ->'response_id'
                        ) = 'string' then nullif(
                            payload->'params'->'final_response_identity'
                                ->>'response_id',
                            ''
                        ) is not null
                        else false
                    end
                    and jsonb_typeof(
                        payload->'params'->'final_response_identity'
                            ->'item_id'
                    ) = 'string'
                    and nullif(
                        payload->'params'->'final_response_identity'
                            ->>'item_id',
                        ''
                    ) is not null
                    and jsonb_typeof(
                        payload->'params'->'final_response_identity'
                            ->'output_index'
                    ) = 'number'
                    and payload->'params'->'final_response_identity'
                            ->>'output_index' ~ '^[0-9]+$'
                    and jsonb_typeof(
                        payload->'params'->'final_response_identity'
                            ->'provider_turn'
                    ) = 'number'
                    and payload->'params'->'final_response_identity'
                            ->>'provider_turn' ~ '^[0-9]+$'
                    and jsonb_typeof(
                        payload->'params'->'final_response_identity'
                            ->'phase'
                    ) = 'string'
                    and payload->'params'->'final_response_identity'
                            ->>'phase' = 'final_answer',
                    false
                )
            else true
        end
    ) not valid;
alter table chat_protocol_records
    validate constraint
        chat_protocol_records_answer_document_identity_required;

-- vestry-assistant-phase-hardcut:core:end

insert into chat_schema_migrations (name)
values ('20260816-assistant-phase-hardcut-v2')
on conflict (name) do nothing;
