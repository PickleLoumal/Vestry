set search_path = memory, public;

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

-- Translate the old runtime-event cursor once. Only the read/unread truth is
-- carried across; the two sequence domains are deliberately never compared at
-- runtime after this migration.
do $migration$
begin
    if to_regclass('chat_session_read_cursors') is not null then
        execute $sql$
            with legacy_attention as (
                select event.session_id, event.user_id,
                       max(event.global_seq) as sequence
                from chat_run_events as event
                where event.item_kind = 'emitted_event'
                  and event.event->>'event' in (
                    'run_completed', 'run_failed', 'run_interrupted',
                    'tool_permission_request'
                  )
                group by event.session_id, event.user_id
            ), canonical_attention as (
                select record.thread_id as session_id, record.user_id,
                       max(record.sequence) as sequence
                from chat_protocol_records as record
                where (
                    record.record_kind = 'turn_completed'
                    and record.payload #>> '{turn,status}' in (
                        'completed', 'failed', 'interrupted'
                    )
                  ) or (
                    record.record_kind = 'sidecar'
                    and record.payload->>'method' =
                        'vestry/toolPermission/requested'
                  )
                group by record.thread_id, record.user_id
            )
            insert into chat_session_read_state (
                user_id, session_id, last_read_global_seq, updated_at
            )
            select legacy.user_id, legacy.session_id,
                   case
                     when legacy.last_read_global_seq >= coalesce(old.sequence, 0)
                     then coalesce(canonical.sequence, 0)
                     else 0
                   end,
                   legacy.updated_at
            from chat_session_read_cursors as legacy
            left join legacy_attention as old
              on old.session_id = legacy.session_id
             and old.user_id = legacy.user_id
            left join canonical_attention as canonical
              on canonical.session_id = legacy.session_id
             and canonical.user_id = legacy.user_id
            on conflict (user_id, session_id) do nothing
        $sql$;
        execute 'drop table chat_session_read_cursors';
    end if;
end
$migration$;

-- Sessions which never had a legacy cursor are existing history, not newly
-- arrived work. Seed them at their current canonical attention frontier.
insert into chat_session_read_state (
    user_id, session_id, last_read_global_seq, updated_at
)
select
    meta.user_id,
    meta.session_id,
    coalesce(
        max(record.sequence) filter (
            where (
                record.record_kind = 'turn_completed'
                and record.payload #>> '{turn,status}' in (
                    'completed', 'failed', 'interrupted'
                )
              ) or (
                record.record_kind = 'sidecar'
                and record.payload->>'method' =
                    'vestry/toolPermission/requested'
              )
        ),
        0
    ),
    now()
from rag_session_meta as meta
left join chat_protocol_records as record
  on record.thread_id = meta.session_id
 and record.user_id = meta.user_id
where meta.user_id is not null
group by meta.user_id, meta.session_id
on conflict (user_id, session_id) do nothing;

alter table chat_session_read_state enable row level security;

drop policy if exists chat_session_read_state_owner_all
    on chat_session_read_state;
create policy chat_session_read_state_owner_all
    on chat_session_read_state
    for all
    using (user_id = current_memory_user_id())
    with check (user_id = current_memory_user_id());
