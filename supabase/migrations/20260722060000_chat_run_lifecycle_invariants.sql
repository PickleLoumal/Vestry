set search_path = memory, public;

-- Repair the one unambiguous legacy corruption shape before installing the
-- hard CAS invariant.  The earlier provider/loop terminal is canonical; a
-- later synthetic TURN_ABORTED was emitted by the old actor cleanup path.
delete from chat_run_events as redundant
using chat_run_events as canonical
where redundant.run_id = canonical.run_id
  and redundant.item_kind = 'emitted_event'
  and canonical.item_kind = 'emitted_event'
  and redundant.global_seq > canonical.global_seq
  and redundant.event->>'event' = 'run_failed'
  and redundant.event->'error'->>'code' = 'TURN_ABORTED'
  and canonical.event->>'event' in ('run_completed', 'run_failed');

-- The legacy permission-resume path persisted its tool result, then re-entered
-- the loop and emitted another run_started for the same run.  Delete only this
-- structurally exact continuation marker; every other duplicate remains fatal.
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

-- Refuse to hide pre-existing lifecycle corruption. Operators must inspect and
-- repair the affected run before this hard invariant can be installed.
do $$
begin
    if exists (
        select 1
        from chat_run_events
        where item_kind = 'emitted_event'
          and event->>'event' in ('run_completed', 'run_failed')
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

-- One run has exactly one terminal state. The runtime's run-scoped advisory
-- lock produces deterministic idempotent/conflict outcomes; this partial
-- unique index is the storage-level CAS that remains authoritative if a writer
-- bypasses that module or two process generations overlap during deployment.
create unique index if not exists idx_chat_run_events_one_terminal
    on chat_run_events (run_id)
    where item_kind = 'emitted_event'
      and event->>'event' in ('run_completed', 'run_failed');

-- Resumes continue the same run without publishing another start. Persisting a
-- second start would make context reconstruction ambiguous, so fail closed.
create unique index if not exists idx_chat_run_events_one_start
    on chat_run_events (run_id)
    where item_kind = 'emitted_event'
      and event->>'event' = 'run_started';
