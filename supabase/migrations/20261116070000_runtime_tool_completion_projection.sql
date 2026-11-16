-- Reconcile the canonical completion with its already upgraded source event.
-- Historical sidecars remain historical records; the current projector owns
-- one dynamicToolCall item and must reproduce it without a recovery exception.
begin;
set local search_path = memory, public;
set local statement_timeout = '600s';
select pg_advisory_xact_lock(hashtextextended('20260901-runtime-persistence-hardcut-v2', 0));

-- vestry-runtime-persistence-hardcut:core:start
do $$
begin
    if exists (select 1 from vestry_runtime_persistence_migrations
               where name = '20261116-runtime-tool-completion-v4') then
        return;
    end if;
    if to_regclass('chat_protocol_records') is not null
       and to_regclass('chat_run_events') is not null then
        update chat_protocol_records as completion
        set payload = jsonb_set(completion.payload, '{item}',
            (completion.payload->'item') || jsonb_build_object(
                'outcome', source.event->'outcome',
                'success', source.event->>'status' = 'success',
                'status', case when source.event->>'status' = 'success'
                               then 'completed' else 'failed' end))
        from chat_run_events as source
        where source.item_kind = 'emitted_event'
          and source.event->>'event' = 'tool_result'
          and source.event #>> '{outcome,schema_version}' = '2'
          and completion.turn_id = source.run_id
          and completion.source_sequence = source.global_seq
          and completion.source_key = 'rollout:' || source.run_id || ':emitted_event:0'
          and (completion.user_id = source.user_id or (
              source.user_id is null
              and exists (select 1 from chat_turns as origin
                  where origin.user_id = completion.user_id
                    and origin.session_id = source.session_id
                    and origin.turn_id = source.run_id)
              and not exists (select 1 from chat_turns as other_owner
                  where other_owner.session_id = source.session_id
                    and other_owner.turn_id = source.run_id
                    and other_owner.user_id <> completion.user_id)))
          and completion.record_kind = 'item_completed'
          and completion.payload #>> '{item,type}' = 'dynamicToolCall'
          and (completion.payload #> '{item,outcome}' is distinct from source.event->'outcome'
               or completion.payload #>> '{item,success}' is distinct from
                  (source.event->>'status' = 'success')::text
               or completion.payload #>> '{item,status}' is distinct from
                  case when source.event->>'status' = 'success'
                       then 'completed' else 'failed' end);
    end if;
end
$$;
insert into vestry_runtime_persistence_migrations (name)
values ('20261116-runtime-tool-completion-v4') on conflict (name) do nothing;
-- vestry-runtime-persistence-hardcut:core:end
commit;
