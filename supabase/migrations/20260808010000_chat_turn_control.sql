set search_path = memory, public;

-- vestry-chat-hardcut:normalization:start
-- Hard-cut legacy cancellation terminals into the canonical interrupted state.
drop index if exists idx_chat_run_events_one_terminal;
drop index if exists idx_chat_run_events_one_start;

delete from chat_run_events as interrupted
using chat_run_events as canonical
where interrupted.run_id = canonical.run_id
  and interrupted.item_kind = 'emitted_event'
  and canonical.item_kind = 'emitted_event'
  and interrupted.global_seq > canonical.global_seq
  and interrupted.event->>'event' = 'run_failed'
  and interrupted.event->'error'->>'code' = 'TURN_ABORTED'
  and canonical.event->>'event' in ('run_completed', 'run_interrupted', 'run_failed')
  and canonical.event->'error'->>'code' is distinct from 'TURN_ABORTED';

update chat_run_events
set event = (event - 'error') || jsonb_build_object(
    'event', 'run_interrupted',
    'reason', coalesce(event->'error'->'details'->>'reason', 'interrupted')
)
where item_kind = 'emitted_event'
  and event->>'event' = 'run_failed'
  and event->'error'->>'code' = 'TURN_ABORTED';

-- Remove the retired pre-contract runtime identity field once so every live
-- parser can remain strict without a replay compatibility adapter.
update chat_run_events
set event = event - 'graph'
where item_kind = 'emitted_event'
  and event->>'event' = 'run_started'
  and event ? 'graph';

-- The retired permission-resume implementation emitted a second lifecycle
-- start immediately after its durable tool result. Rewrite that one exact
-- shape once; every other duplicate remains a migration-stopping invariant.
delete from chat_run_events as redundant
using chat_run_events as canonical,
      chat_run_events as permission_result
where redundant.run_id = canonical.run_id
  and permission_result.run_id = redundant.run_id
  and redundant.item_kind = 'emitted_event'
  and canonical.item_kind = 'emitted_event'
  and permission_result.item_kind = 'emitted_event'
  and redundant.global_seq > canonical.global_seq
  and redundant.event->>'event' = 'run_started'
  and canonical.event->>'event' = 'run_started'
  and permission_result.seq = redundant.seq - 1
  and permission_result.event->>'event' = 'tool_result';

create unique index idx_chat_run_events_one_terminal
    on chat_run_events (run_id)
    where item_kind = 'emitted_event'
      and event->>'event' in ('run_completed', 'run_interrupted', 'run_failed');

create unique index idx_chat_run_events_one_start
    on chat_run_events (run_id)
    where item_kind = 'emitted_event'
      and event->>'event' = 'run_started';
-- vestry-chat-hardcut:normalization:end

alter table rag_run_accounting_barriers
    drop constraint if exists rag_run_accounting_barriers_terminal_event_check;
alter table rag_run_accounting_barriers
    add constraint rag_run_accounting_barriers_terminal_event_check
    check (terminal_event in ('run_completed', 'run_interrupted', 'run_failed'));

create table chat_turns (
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

create unique index idx_chat_turns_one_active_thread
    on chat_turns (user_id, session_id)
    where status = 'inProgress';
create index idx_chat_turns_thread_started
    on chat_turns (user_id, session_id, ordinal);
create unique index idx_chat_turns_thread_ordinal
    on chat_turns (user_id, session_id, ordinal);

create table chat_turn_inputs (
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

create index idx_chat_turn_inputs_pending
    on chat_turn_inputs (user_id, session_id, turn_id, ordinal)
    where state = 'pending';

create table chat_session_turn_state (
    user_id text not null,
    session_id text not null,
    active_turn_id text,
    interrupt_requested_at timestamptz,
    updated_at timestamptz not null default now(),
    primary key (user_id, session_id),
    foreign key (user_id, session_id, active_turn_id)
        references chat_turns (user_id, session_id, turn_id)
);

create table chat_thread_forks (
    user_id text not null,
    thread_id text not null,
    forked_from_id text not null,
    last_turn_id text,
    before_turn_id text,
    created_at timestamptz not null default now(),
    primary key (user_id, thread_id),
    check (last_turn_id is null or before_turn_id is null)
);

-- Runtime configuration is owned by every thread, including roots. Fork
-- provenance must not double as a second metadata store.
create table chat_thread_metadata (
    user_id text not null,
    thread_id text not null,
    metadata jsonb not null check (jsonb_typeof(metadata) = 'object'),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (user_id, thread_id)
);

-- The canonical record payload is thread-neutral. Thread identity belongs to
-- the row so a fork can own an immutable copy without rewriting wire payloads.
create table chat_protocol_records (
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

create index idx_chat_protocol_records_turn_sequence
    on chat_protocol_records (user_id, thread_id, turn_id, sequence);

create table chat_protocol_thread_state (
    user_id text not null,
    thread_id text not null,
    next_sequence bigint not null check (next_sequence >= 1),
    updated_at timestamptz not null default now(),
    primary key (user_id, thread_id)
);

-- Every existing root becomes an owned thread before runtime code switches to
-- the new store. Execution-specific defaults are normalized from the running
-- app configuration on first load; no legacy transcript is consulted.
insert into chat_thread_metadata (user_id, thread_id, metadata)
select user_id, session_id, '{}'::jsonb
from rag_session_meta
where user_id is not null;

alter table chat_turns enable row level security;
alter table chat_turn_inputs enable row level security;
alter table chat_session_turn_state enable row level security;
alter table chat_thread_forks enable row level security;
alter table chat_thread_metadata enable row level security;
alter table chat_protocol_records enable row level security;
alter table chat_protocol_thread_state enable row level security;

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

-- One-time hard cut for sessions that predate the append-only rollout. The
-- migration materializes their typed turn history; runtime code never reads a
-- second transcript source after this point.
-- vestry-chat-hardcut:legacy-turns:start
with legacy_turns as (
    select
        conversation.id as run_id,
        conversation.session_id,
        coalesce(conversation.user_id, session.user_id) as user_id,
        conversation.query,
        conversation.response_summary,
        conversation.thinking_steps,
        conversation.reasoning_text,
        conversation.document,
        conversation.attribution,
        conversation.interaction_metadata,
        conversation.success,
        conversation.created_at
    from rag_conversations as conversation
    left join rag_session_meta as session
      on session.session_id = conversation.session_id
    where coalesce(conversation.interaction_kind, 'chat_turn') = 'chat_turn'
      and coalesce(conversation.user_id, session.user_id) is not null
      and not exists (
          select 1 from chat_run_events as event
          where event.run_id = conversation.id
      )
), stored_steps as (
    select
        turn.run_id,
        turn.session_id,
        turn.user_id,
        10 + step.ordinality::bigint as sort_key,
        step.value as payload,
        turn.created_at
    from legacy_turns as turn
    cross join lateral jsonb_array_elements(
        case
            when jsonb_typeof(turn.thinking_steps) = 'array'
                then turn.thinking_steps
            else '[]'::jsonb
        end
    ) with ordinality as step(value, ordinality)
    where jsonb_typeof(step.value) = 'object'
      and step.value->>'event' in (
          'work_update', 'work_activity', 'retrieval',
          'tool_call', 'tool_permission_request',
          'tool_permission_resolved', 'tool_result', 'verification',
          'reasoning_window_started', 'reasoning_delta',
          'reasoning_window_completed', 'assistant_message_started',
          'assistant_message_delta', 'assistant_message', 'artifact'
      )
), materialized_parts as (
    select
        run_id, session_id, user_id, 0::bigint as sort_key,
        jsonb_build_object(
            'event', 'run_started',
            'input', query,
            'thread_id', session_id,
            'metadata', coalesce(interaction_metadata, '{}'::jsonb)
        ) as payload,
        created_at
    from legacy_turns

    union all

    select
        turn.run_id, turn.session_id, turn.user_id, 1,
        jsonb_build_object(
            'event', 'reasoning_window_started',
            'window_id', turn.run_id || ':reasoning:0',
            'provider_turn', 0
        ),
        turn.created_at
    from legacy_turns as turn
    where coalesce(turn.reasoning_text, '') <> ''
      and not exists (
          select 1 from stored_steps as step
          where step.run_id = turn.run_id
            and step.payload->>'event' = 'reasoning_delta'
      )

    union all

    select
        turn.run_id, turn.session_id, turn.user_id, 2,
        jsonb_build_object(
            'event', 'reasoning_delta',
            'window_id', turn.run_id || ':reasoning:0',
            'provider_turn', 0,
            'chunk_seq', 0,
            'delta', turn.reasoning_text
        ),
        turn.created_at
    from legacy_turns as turn
    where coalesce(turn.reasoning_text, '') <> ''
      and not exists (
          select 1 from stored_steps as step
          where step.run_id = turn.run_id
            and step.payload->>'event' = 'reasoning_delta'
      )

    union all

    select
        turn.run_id, turn.session_id, turn.user_id, 3,
        jsonb_build_object(
            'event', 'reasoning_window_completed',
            'window_id', turn.run_id || ':reasoning:0',
            'provider_turn', 0,
            'duration_ms', 0,
            'reasoning_tokens', 0,
            'status', 'completed'
        ),
        turn.created_at
    from legacy_turns as turn
    where coalesce(turn.reasoning_text, '') <> ''
      and not exists (
          select 1 from stored_steps as step
          where step.run_id = turn.run_id
            and step.payload->>'event' = 'reasoning_delta'
      )

    union all

    select run_id, session_id, user_id, sort_key, payload, created_at
    from stored_steps

    union all

    select
        run_id, session_id, user_id, 1000000,
        jsonb_build_object(
            'event', 'answer_document',
            'document', document,
            'attribution', attribution
        ),
        created_at
    from legacy_turns
    where document is not null and attribution is not null

    union all

    select
        run_id, session_id, user_id, 1000001,
        case
            when success is true and document is not null and attribution is not null
                then jsonb_build_object(
                    'event', 'run_completed',
                    'output', jsonb_build_object(
                        'document', document,
                        'attribution', attribution,
                        'artifacts', '[]'::jsonb
                    )
                )
            else jsonb_build_object(
                'event', 'run_failed',
                'error', jsonb_build_object(
                    'code', 'MIGRATED_TURN_FAILED',
                    'message', coalesce(
                        nullif(response_summary, ''),
                        'Historical turn did not complete'
                    ),
                    'retryable', false,
                    'details', '{}'::jsonb
                )
            )
        end,
        created_at
    from legacy_turns
), ranked_parts as (
    select
        run_id,
        session_id,
        user_id,
        payload,
        created_at,
        row_number() over (
            partition by run_id order by sort_key, payload->>'event'
        ) - 1 as seq
    from materialized_parts
)
insert into chat_run_events (
    run_id, session_id, user_id, seq, item_kind, event, created_at
)
select
    run_id,
    session_id,
    user_id,
    seq::integer,
    'emitted_event',
    (payload - 'run_id' - 'sequence') || jsonb_build_object(
        'run_id', run_id,
        'sequence', seq
    ),
    created_at + seq * interval '1 microsecond'
from ranked_parts
order by created_at, run_id, seq;

insert into chat_run_events (
    run_id, session_id, user_id, seq, item_kind, event, created_at
)
select
    conversation.id,
    conversation.session_id,
    coalesce(conversation.user_id, session.user_id),
    0,
    'thread_item',
    jsonb_build_object(
        'type', 'userMessage',
        'id', conversation.id || ':user:0',
        'clientId', null,
        'content', jsonb_build_array(jsonb_build_object(
            'type', 'text',
            'text', conversation.query
        ))
    ),
    conversation.created_at
from rag_conversations as conversation
left join rag_session_meta as session
  on session.session_id = conversation.session_id
where coalesce(conversation.interaction_kind, 'chat_turn') = 'chat_turn'
  and coalesce(conversation.user_id, session.user_id) is not null
  and exists (
      select 1 from chat_run_events as start
      where start.run_id = conversation.id
        and start.item_kind = 'emitted_event'
        and start.event->>'event' = 'run_started'
  )
  and not exists (
      select 1 from chat_run_events as item
      where item.run_id = conversation.id
        and item.item_kind = 'thread_item'
        and item.seq = 0
  );

-- Materialize the one canonical Turn state machine from the existing rollout.
-- Live durable checkpoints are included so process restart can resume without
-- a runtime translation or a second ownership model.
with event_users as (
    select distinct on (run_id)
        run_id, user_id
    from chat_run_events
    where user_id is not null
    order by run_id, global_seq
), starts as (
    select distinct on (run_id)
        run_id, session_id, event, created_at
    from chat_run_events
    where item_kind = 'emitted_event'
      and event->>'event' = 'run_started'
    order by run_id, global_seq
), terminals as (
    select distinct on (run_id)
        run_id, event, created_at
    from chat_run_events
    where item_kind = 'emitted_event'
      and event->>'event' in ('run_completed', 'run_interrupted', 'run_failed')
    order by run_id, global_seq
), initial_items as (
    select distinct on (run_id)
        run_id, event
    from chat_run_events
    where item_kind = 'thread_item'
      and seq = 0
      and event->>'type' = 'userMessage'
    order by run_id, global_seq
), first_events as (
    select distinct on (run_id)
        run_id, session_id, created_at
    from chat_run_events
    order by run_id, global_seq
), resolved as (
    select
        first_events.run_id,
        first_events.session_id,
        coalesce(
            event_users.user_id,
            checkpoint.user_id,
            conversation.user_id,
            session.user_id
        ) as user_id,
        starts.event as start_event,
        terminals.event as terminal_event,
        coalesce(starts.created_at, first_events.created_at) as started_at,
        terminals.created_at as completed_at,
        checkpoint.checkpoint,
        initial_items.event->>'clientId' as client_user_message_id
    from first_events
    left join event_users using (run_id)
    left join starts using (run_id, session_id)
    left join terminals using (run_id)
    left join initial_items using (run_id)
    left join rag_intent_checkpoints as checkpoint
      on checkpoint.run_id = first_events.run_id
     and checkpoint.session_id = first_events.session_id
    left join rag_conversations as conversation
      on conversation.id = first_events.run_id
     and conversation.session_id = first_events.session_id
    left join rag_session_meta as session
      on session.session_id = first_events.session_id
)
insert into chat_turns (
    user_id, session_id, turn_id, ordinal, kind, status,
    client_user_message_id, error,
    started_at, completed_at, created_at, updated_at
)
select
    user_id,
    session_id,
    run_id,
    row_number() over (
        partition by user_id, session_id order by started_at, run_id
    ) - 1,
    case
        when coalesce(checkpoint->'runtime_metadata'->>'surface', '')
                 like 'automation.%'
          or session_id like 'automation:%'
            then 'automation'
        else 'regular'
    end,
    case terminal_event->>'event'
        when 'run_completed' then 'completed'
        when 'run_interrupted' then 'interrupted'
        when 'run_failed' then 'failed'
        else 'inProgress'
    end,
    client_user_message_id,
    case
        when terminal_event->>'event' = 'run_failed'
            then jsonb_build_object(
                'message', coalesce(
                    terminal_event->'error'->>'message',
                    'Chat turn failed'
                ),
                'codexErrorInfo', null,
                'additionalDetails', case
                    when coalesce(terminal_event->'error'->'details', '{}'::jsonb)
                         <> '{}'::jsonb
                        then (terminal_event->'error'->'details')::text
                    else null
                end
            )
        else null
    end,
    started_at,
    completed_at,
    started_at,
    coalesce(completed_at, started_at)
from resolved
where user_id is not null
  and start_event is not null
on conflict (user_id, session_id, turn_id) do nothing;

insert into chat_turn_inputs (
    user_id, session_id, turn_id, ordinal,
    client_user_message_id, input, state, accepted_at, committed_at
)
select
    turn.user_id,
    turn.session_id,
    turn.turn_id,
    0,
    item.event->>'clientId',
    coalesce(
        item.event->'content',
        jsonb_build_array(jsonb_build_object(
            'type', 'text',
            'text', start.event->>'input'
        ))
    ),
    'committed',
    coalesce(item.created_at, start.created_at),
    coalesce(item.created_at, start.created_at)
from chat_turns as turn
join lateral (
    select event, created_at
    from chat_run_events
    where run_id = turn.turn_id
      and item_kind = 'emitted_event'
      and event->>'event' = 'run_started'
    order by global_seq
    limit 1
) as start on true
left join lateral (
    select event, created_at
    from chat_run_events
    where run_id = turn.turn_id
      and item_kind = 'thread_item'
      and seq = 0
      and event->>'type' = 'userMessage'
    order by global_seq
    limit 1
) as item on true
on conflict (user_id, session_id, turn_id, ordinal) do nothing;

with active as (
    select user_id, session_id, turn_id
    from chat_turns
    where status = 'inProgress'
)
insert into chat_session_turn_state (
    user_id, session_id, active_turn_id, updated_at
)
select
    active.user_id,
    active.session_id,
    active.turn_id,
    now()
from active
on conflict (user_id, session_id) do update
set active_turn_id = excluded.active_turn_id,
    updated_at = excluded.updated_at
where chat_session_turn_state.active_turn_id is null;
-- vestry-chat-hardcut:legacy-turns:end

-- One-time canonical protocol projection. The runtime never reads
-- chat_run_events as a transcript fallback after this migration.
with source as (
    select
        event.global_seq,
        event.run_id,
        event.session_id as thread_id,
        turn.user_id,
        event.item_kind,
        event.event,
        event.created_at,
        turn.status,
        turn.error as turn_error,
        turn.started_at,
        turn.completed_at
    from chat_run_events as event
    join chat_turns as turn
      on turn.session_id = event.session_id
     and turn.turn_id = event.run_id
), projected as (
    select
        source.*, 0::integer as slot, 'item_started'::text as record_kind,
        jsonb_build_object(
            'item', source.event,
            'atMs', floor(extract(epoch from source.created_at) * 1000)::bigint
        ) as payload
    from source
    where item_kind = 'thread_item'

    union all

    select
        source.*, 1, 'item_completed',
        jsonb_build_object(
            'item', source.event,
            'atMs', floor(extract(epoch from source.created_at) * 1000)::bigint
        )
    from source
    where item_kind = 'thread_item'

    union all

    select
        source.*, 0, 'turn_started',
        jsonb_build_object('turn', jsonb_build_object(
            'id', run_id,
            'items', '[]'::jsonb,
            'itemsView', 'notLoaded',
            'error', null,
            'status', 'inProgress',
            'startedAt', floor(extract(epoch from started_at))::bigint,
            'completedAt', null,
            'durationMs', null
        ))
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'run_started'

    union all

    select
        source.*,
        case when event->>'event' = 'run_failed' then 1 else 0 end,
        'turn_completed',
        jsonb_build_object('turn', jsonb_build_object(
            'id', run_id,
            'items', '[]'::jsonb,
            'itemsView', 'notLoaded',
            'error', turn_error,
            'status', status,
            'startedAt', floor(extract(epoch from started_at))::bigint,
            'completedAt', floor(extract(epoch from completed_at))::bigint,
            'durationMs', greatest(
                0,
                floor(extract(epoch from (completed_at - started_at)) * 1000)::bigint
            )
        ))
    from source
    where item_kind = 'emitted_event'
      and event->>'event' in ('run_completed', 'run_interrupted', 'run_failed')

    union all

    select
        source.*, 0, 'error',
        jsonb_build_object(
            'error', coalesce(turn_error, jsonb_build_object(
                'message', coalesce(event->'error'->>'message', 'Chat turn failed'),
                'codexErrorInfo', null,
                'additionalDetails', null
            )),
            'willRetry', false
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'run_failed'

    union all

    select
        source.*, 0, 'error',
        jsonb_build_object(
            'error', jsonb_build_object(
                'message', coalesce(event->>'message', 'Provider stream failed'),
                'codexErrorInfo', null,
                'additionalDetails', null
            ),
            'willRetry', true
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'stream_error'

    union all

    select
        source.*, 0, 'item_started',
        jsonb_build_object(
            'item', jsonb_build_object(
                'type', 'reasoning',
                'id', event->>'window_id',
                'summary', '[]'::jsonb,
                'content', '[]'::jsonb
            ),
            'atMs', floor(extract(epoch from created_at) * 1000)::bigint
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'reasoning_window_started'

    union all

    select
        source.*, 0, 'item_delta',
        jsonb_build_object(
            'method', 'item/reasoning/textDelta',
            'itemId', event->>'window_id',
            'contentIndex', 0,
            'delta', coalesce(event->>'delta', '')
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'reasoning_delta'

    union all

    select
        source.*, 0, 'item_completed',
        jsonb_build_object(
            'item', jsonb_build_object(
                'type', 'reasoning',
                'id', event->>'window_id',
                'summary', '[]'::jsonb,
                'content', case
                    when coalesce((
                        select string_agg(delta.event->>'delta', '' order by delta.global_seq)
                        from source as delta
                        where delta.run_id = source.run_id
                          and delta.item_kind = 'emitted_event'
                          and delta.event->>'event' = 'reasoning_delta'
                          and delta.event->>'window_id' = source.event->>'window_id'
                          and delta.global_seq <= source.global_seq
                    ), '') = '' then '[]'::jsonb
                    else jsonb_build_array((
                        select string_agg(delta.event->>'delta', '' order by delta.global_seq)
                        from source as delta
                        where delta.run_id = source.run_id
                          and delta.item_kind = 'emitted_event'
                          and delta.event->>'event' = 'reasoning_delta'
                          and delta.event->>'window_id' = source.event->>'window_id'
                          and delta.global_seq <= source.global_seq
                    ))
                end
            ),
            'atMs', floor(extract(epoch from created_at) * 1000)::bigint
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'reasoning_window_completed'
      and event->>'status' = 'completed'

    union all

    select
        source.*, 0, 'item_started',
        jsonb_build_object(
            'item', jsonb_build_object(
                'type', 'agentMessage',
                'id', event->>'item_id',
                'text', '',
                'phase', event->'phase',
                'memoryCitation', null
            ),
            'atMs', floor(extract(epoch from created_at) * 1000)::bigint
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'assistant_message_started'

    union all

    select
        source.*, 0, 'item_delta',
        jsonb_build_object(
            'method', 'item/agentMessage/delta',
            'itemId', event->>'item_id',
            'delta', coalesce(event->>'delta', '')
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'assistant_message_delta'

    union all

    select
        source.*, 0, 'item_completed',
        jsonb_build_object(
            'item', jsonb_build_object(
                'type', 'agentMessage',
                'id', event->>'item_id',
                'text', event->>'text',
                'phase', event->'phase',
                'memoryCitation', null
            ),
            'atMs', floor(extract(epoch from created_at) * 1000)::bigint
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'assistant_message'

    union all

    select
        source.*, 0, 'item_started',
        jsonb_build_object(
            'item', jsonb_build_object(
                'type', 'dynamicToolCall',
                'id', coalesce(event->>'item_id', event->>'call_id'),
                'namespace', null,
                'tool', event->>'tool_name',
                'arguments', coalesce(event->'arguments', '{}'::jsonb),
                'status', 'inProgress',
                'contentItems', null,
                'success', null,
                'durationMs', null
            ),
            'atMs', floor(extract(epoch from created_at) * 1000)::bigint
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'tool_call'

    union all

    select
        source.*, 0, 'item_completed',
        jsonb_build_object(
            'item', jsonb_build_object(
                'type', 'dynamicToolCall',
                'id', coalesce(event->>'item_id', event->>'call_id'),
                'namespace', null,
                'tool', event->>'tool_name',
                'arguments', coalesce((
                    select call.event->'arguments'
                    from source as call
                    where call.run_id = source.run_id
                      and call.event->>'event' = 'tool_call'
                      and call.event->>'call_id' = source.event->>'call_id'
                      and call.global_seq < source.global_seq
                    order by call.global_seq desc
                    limit 1
                ), '{}'::jsonb),
                'status', case
                    when event->>'status' = 'success' then 'completed'
                    else 'failed'
                end,
                'contentItems', case
                    when coalesce(event->>'summary', '') = '' then null
                    else jsonb_build_array(jsonb_build_object(
                        'type', 'inputText', 'text', event->>'summary'
                    ))
                end,
                'success', event->>'status' = 'success',
                'durationMs', event->'duration_ms'
            ),
            'atMs', floor(extract(epoch from created_at) * 1000)::bigint
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'tool_result'

    union all

    select
        source.*, 0, 'item_started',
        jsonb_build_object(
            'item', jsonb_build_object(
                'type', 'agentMessage',
                'id', coalesce(
                    event->'final_response_identity'->>'item_id',
                    run_id || ':assistant'
                ),
                'text', event->'document'->>'plain_text',
                'phase', case
                    when event->'final_response_identity' ? 'phase'
                        then event->'final_response_identity'->'phase'
                    else '"final_answer"'::jsonb
                end,
                'memoryCitation', null
            ),
            'atMs', floor(extract(epoch from created_at) * 1000)::bigint
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'answer_document'
      and coalesce(event->'document'->>'plain_text', '') <> ''
      and not exists (
          select 1
          from source as started
          where started.run_id = source.run_id
            and started.item_kind = 'emitted_event'
            and started.event->>'event' = 'assistant_message_started'
            and started.event->>'item_id' = coalesce(
                source.event->'final_response_identity'->>'item_id',
                source.run_id || ':assistant'
            )
            and started.global_seq < source.global_seq
      )

    union all

    select
        source.*, 1, 'item_completed',
        jsonb_build_object(
            'item', jsonb_build_object(
                'type', 'agentMessage',
                'id', coalesce(
                    event->'final_response_identity'->>'item_id',
                    run_id || ':assistant'
                ),
                'text', event->'document'->>'plain_text',
                'phase', case
                    when event->'final_response_identity' ? 'phase'
                        then event->'final_response_identity'->'phase'
                    else '"final_answer"'::jsonb
                end,
                'memoryCitation', null
            ),
            'atMs', floor(extract(epoch from created_at) * 1000)::bigint
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' = 'answer_document'
      and coalesce(event->'document'->>'plain_text', '') <> ''

    union all

    select
        source.*,
        case when event->>'event' = 'answer_document' then 2 else 0 end,
        'sidecar',
        jsonb_build_object(
            'method', case event->>'event'
                when 'work_update' then 'vestry/work/update'
                when 'work_activity' then 'vestry/work/activity'
                when 'retrieval' then 'vestry/retrieval'
                when 'tool_permission_request' then 'vestry/toolPermission/requested'
                when 'tool_permission_resolved' then 'vestry/toolPermission/resolved'
                when 'verification' then 'vestry/verification/updated'
                when 'answer_document' then 'vestry/answer/document'
                when 'artifact' then 'vestry/artifact/created'
            end,
            'params', event - 'event' - 'final_response_identity'
        )
    from source
    where item_kind = 'emitted_event'
      and event->>'event' in (
          'work_update', 'work_activity', 'retrieval',
          'tool_permission_request', 'tool_permission_resolved',
          'verification', 'answer_document', 'artifact'
      )
), ranked as (
    select
        user_id,
        thread_id,
        run_id as turn_id,
        row_number() over (
            partition by user_id, thread_id
            order by global_seq, slot
        ) as sequence,
        'rollout:' || run_id || ':' || item_kind || ':' || slot as source_key,
        global_seq as source_sequence,
        record_kind,
        payload,
        created_at
    from projected
)
insert into chat_protocol_records (
    user_id, thread_id, turn_id, sequence,
    source_key, source_sequence, record_kind,
    payload, context_only, created_at
)
select
    user_id, thread_id, turn_id, sequence,
    source_key, source_sequence, record_kind,
    payload, false, created_at
from ranked
order by user_id, thread_id, sequence;

-- Provider-visible rollout items, compaction checkpoints, and attribution
-- frontiers are owned by the same immutable thread snapshot. They never
-- project to UI notifications; the model-context assembler consumes them as
-- context-only canonical records.
with marker_source as (
    select
        turn.user_id,
        event.session_id as thread_id,
        event.run_id as turn_id,
        event.global_seq,
        event.item_kind,
        event.event,
        event.created_at
    from chat_run_events as event
    join chat_turns as turn
      on turn.session_id = event.session_id
     and turn.turn_id = event.run_id
    where event.item_kind in (
        'response_item', 'context_checkpoint', 'attribution_frontier'
    ) or (
        event.item_kind = 'emitted_event'
        and event.event->>'event' = 'run_completed'
    )
), bases as (
    select
        thread.user_id,
        thread.thread_id,
        coalesce(max(record.sequence) + 1, 1) as next_sequence
    from (
        select distinct user_id, thread_id
        from marker_source
    ) as thread
    left join chat_protocol_records as record
      on record.user_id = thread.user_id
     and record.thread_id = thread.thread_id
    group by thread.user_id, thread.thread_id
), ranked_markers as (
    select
        source.user_id,
        source.thread_id,
        source.turn_id,
        bases.next_sequence + row_number() over (
            partition by source.user_id, source.thread_id
            order by source.global_seq
        ) - 1 as sequence,
        'rollout:' || source.turn_id || ':' || source.item_kind || ':' ||
            case when source.item_kind = 'emitted_event' then '1' else '0' end
            as source_key,
        source.global_seq as source_sequence,
        jsonb_build_object(
            'markerKind', source.item_kind,
            'item', source.event
        ) as payload,
        source.created_at
    from marker_source as source
    join bases
      on bases.user_id = source.user_id
     and bases.thread_id = source.thread_id
)
insert into chat_protocol_records (
    user_id, thread_id, turn_id, sequence,
    source_key, source_sequence, record_kind,
    payload, context_only, created_at
)
select
    user_id, thread_id, turn_id, sequence,
    source_key, source_sequence, 'context_marker',
    payload, true, created_at
from ranked_markers
order by user_id, thread_id, sequence;

insert into chat_protocol_thread_state (
    user_id, thread_id, next_sequence, updated_at
)
select
    user_id,
    thread_id,
    coalesce(max(sequence) + 1, 1),
    now()
from chat_protocol_records
group by user_id, thread_id;

do $$
begin
    if exists (
        select 1
        from rag_intent_checkpoints as checkpoint
        left join chat_turns as turn
          on turn.user_id = checkpoint.user_id
         and turn.session_id = checkpoint.session_id
         and turn.turn_id = checkpoint.run_id
        where checkpoint.status in ('active', 'claimed')
          and turn.turn_id is null
    ) then
        raise exception 'live intent checkpoint has no canonical chat turn';
    end if;
end
$$;

-- The event/turn backfill above is the only legacy conversion boundary.
-- After it succeeds, RAG remains a retrieval sidecar and owns no transcript
-- branch or active-tip state.
alter table rag_conversations
    drop column if exists parent_interaction_id,
    drop column if exists branch_id,
    drop column if exists branch_origin_id;

alter table rag_session_meta
    drop column if exists active_branch_id,
    drop column if exists active_tip_interaction_id;
