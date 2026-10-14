-- V3 receipts include the replay repair added after the original V2 release.
begin;
set local search_path = memory, public;
set local statement_timeout = '600s';
select pg_advisory_xact_lock(hashtextextended('20260901-runtime-persistence-hardcut-v2', 0));

-- vestry-runtime-persistence-hardcut:core:start
create table if not exists vestry_runtime_persistence_migrations (
    name text primary key,
    applied_at timestamptz not null default now()
);

create or replace function pg_temp.vestry_upgrade_tool_outcome_v2(value jsonb)
returns jsonb
language plpgsql
as $$
declare
    upgraded jsonb;
    entry record;
begin
    if value is null then
        return null;
    end if;
    if jsonb_typeof(value) = 'array' then
        select coalesce(
            jsonb_agg(pg_temp.vestry_upgrade_tool_outcome_v2(item)),
            '[]'::jsonb
        )
        into upgraded
        from jsonb_array_elements(value) as items(item);
        return upgraded;
    end if;
    if jsonb_typeof(value) <> 'object' then
        return value;
    end if;

    upgraded := '{}'::jsonb;
    for entry in select key, val from jsonb_each(value) as fields(key, val)
    loop
        upgraded := upgraded || jsonb_build_object(
            entry.key,
            pg_temp.vestry_upgrade_tool_outcome_v2(entry.val)
        );
    end loop;

    if upgraded->>'kind' = 'vestry_tool_outcome'
       and upgraded->>'schema_version' = '1' then
        upgraded := upgraded - 'publication_state';
        upgraded := jsonb_set(upgraded, '{schema_version}', '2'::jsonb);
        if upgraded->>'outcome_kind' = 'publication_suppressed' then
            upgraded := jsonb_set(upgraded, '{outcome_kind}', '"succeeded"'::jsonb);
            upgraded := jsonb_set(upgraded, '{response_action}', '"continue"'::jsonb);
            upgraded := jsonb_set(upgraded, '{error_code}', 'null'::jsonb);
        end if;
    end if;

    if upgraded->>'event' = 'tool_result' then
        if jsonb_typeof(upgraded->'outcome') is distinct from 'object' then
            upgraded := jsonb_set(
                upgraded,
                '{outcome}',
                jsonb_build_object(
                    'schema_version', 2,
                    'kind', case
                        when upgraded->>'status' = 'success' then 'succeeded'
                        else 'handler_failed'
                    end,
                    'execution_state', 'completed',
                    'side_effect_state', 'possible',
                    'response_action', case
                        when upgraded->>'status' = 'success' then 'continue'
                        else 'continue_without_result'
                    end,
                    'error_code', case
                        when upgraded->>'status' = 'success' then null
                        else coalesce(
                            upgraded #>> '{output,error_code}',
                            'tool_execution_failed'
                        )
                    end
                )
            );
        elsif upgraded #>> '{outcome,schema_version}' = '1' then
            upgraded := jsonb_set(
                upgraded,
                '{outcome}',
                (upgraded->'outcome') - 'publication_state'
            );
            upgraded := jsonb_set(
                upgraded,
                '{outcome,schema_version}',
                '2'::jsonb
            );
            if upgraded #>> '{outcome,kind}' = 'publication_suppressed' then
                upgraded := jsonb_set(
                    upgraded,
                    '{outcome,kind}',
                    '"succeeded"'::jsonb
                );
                upgraded := jsonb_set(upgraded, '{status}', '"success"'::jsonb);
                upgraded := jsonb_set(
                    upgraded,
                    '{outcome,response_action}',
                    '"continue"'::jsonb
                );
                upgraded := jsonb_set(
                    upgraded,
                    '{outcome,error_code}',
                    'null'::jsonb
                );
            end if;
        end if;
    end if;

    return upgraded;
end
$$;

do $$
declare
    replay record;
begin
    if exists (select 1 from vestry_runtime_persistence_migrations
               where name = '20261013-runtime-persistence-hardcut-v3') then
        return;
    end if;
    if to_regclass('rag_intent_tool_executions') is not null then
        alter table rag_intent_tool_executions
            add column if not exists semantic_key text,
            add column if not exists execution_mode text;

        if exists (
            select 1
            from information_schema.columns
            where table_schema = current_schema()
              and table_name = 'rag_intent_tool_executions'
              and column_name = 'read_only'
        ) then
            update rag_intent_tool_executions
            set semantic_key = coalesce(
                    nullif(semantic_key, ''),
                    tool_name || ':turn:' || provider_turn || ':arguments:' || arguments_hash
                ),
                execution_mode = coalesce(
                    nullif(execution_mode, ''),
                    case when read_only then 'read' else 'external_write' end
                );
            alter table rag_intent_tool_executions drop column read_only;
        end if;

        -- Match DurableToolExecutionAttempt.create exactly. Identical arguments
        -- in different provider turns are distinct executions, not duplicates.
        -- Also repair rows written by the initial hardcut, without touching
        -- tool-owned logical identities or workspace call identities.
        update rag_intent_tool_executions
        set semantic_key = tool_name || ':turn:' || provider_turn
            || ':arguments:' || arguments_hash
        where semantic_key = tool_name || ':' || arguments_hash;

        if exists (
            select 1 from rag_intent_tool_executions
            where semantic_key is null
               or btrim(semantic_key) = ''
               or execution_mode not in (
                    'read', 'workspace_write', 'external_write'
               )
        ) then
            raise exception 'intent execution hardcut produced invalid rows';
        end if;

        alter table rag_intent_tool_executions
            alter column semantic_key set not null,
            alter column execution_mode set not null;
        alter table rag_intent_tool_executions
            drop constraint if exists rag_intent_tool_executions_execution_mode_check;
        alter table rag_intent_tool_executions
            add constraint rag_intent_tool_executions_execution_mode_check
            check (execution_mode in (
                'read', 'workspace_write', 'external_write'
            ));

        drop index if exists idx_intent_write_execution_once;
        drop index if exists idx_intent_mutating_execution_once;
        create unique index idx_intent_mutating_execution_once
        on rag_intent_tool_executions (
            user_id, session_id, run_id, tool_name, semantic_key
        )
        where execution_mode <> 'read';
        create index if not exists idx_intent_tool_execution_semantic
        on rag_intent_tool_executions (
            user_id, session_id, run_id, tool_name, semantic_key
        );
    end if;

    if to_regclass('rag_intent_tool_execution_attempts') is not null then
        alter table rag_intent_tool_execution_attempts
            add column if not exists execution_mode text;

        if exists (
            select 1
            from information_schema.columns
            where table_schema = current_schema()
              and table_name = 'rag_intent_tool_execution_attempts'
              and column_name = 'read_only'
        ) then
            update rag_intent_tool_execution_attempts
            set execution_mode = coalesce(
                nullif(execution_mode, ''),
                case when read_only then 'read' else 'external_write' end
            );
            alter table rag_intent_tool_execution_attempts drop column read_only;
        end if;

        -- Keep attempt audit identity aligned with the migrated journal row.
        update rag_intent_tool_execution_attempts
        set semantic_key = tool_name || ':turn:' || provider_turn
            || ':arguments:' || arguments_hash
        where semantic_key = tool_name || ':' || arguments_hash;

        if exists (
            select 1 from rag_intent_tool_execution_attempts
            where execution_mode not in (
                'read', 'workspace_write', 'external_write'
            )
        ) then
            raise exception 'intent attempt hardcut produced invalid rows';
        end if;

        alter table rag_intent_tool_execution_attempts
            alter column execution_mode set not null;
        alter table rag_intent_tool_execution_attempts
            drop constraint if exists
                rag_intent_tool_execution_attempts_execution_mode_check;
        alter table rag_intent_tool_execution_attempts
            add constraint
                rag_intent_tool_execution_attempts_execution_mode_check
            check (execution_mode in (
                'read', 'workspace_write', 'external_write'
            ));
    end if;

    if to_regclass('chat_run_events') is not null then
        update chat_run_events
        set event = pg_temp.vestry_upgrade_tool_outcome_v2(event)
        where event->>'event' = 'tool_result'
          and (
              jsonb_typeof(event->'outcome') is distinct from 'object'
              or event #>> '{outcome,schema_version}' is distinct from '2'
              or event->'outcome' ? 'publication_state'
          );
    end if;

    -- The public replay is durable too. Upgrade it in the same transaction as
    -- its source events, preserving source identities, sequence and timestamps.
    -- Otherwise actor recovery conflicts with the v1 projection and clients
    -- receive a v1 outcome even though chat_run_events already passed startup.
    if to_regclass('chat_protocol_records') is not null then
        update chat_protocol_records
        set payload = jsonb_set(
            payload,
            '{params}',
            pg_temp.vestry_upgrade_tool_outcome_v2(
                (payload->'params') || '{"event":"tool_result"}'::jsonb
            ) - 'event'
        )
        where record_kind = 'sidecar'
          and payload->>'method' = 'vestry/tool/result'
          and (
              jsonb_typeof(payload #> '{params,outcome}') is distinct from 'object'
              or payload #>> '{params,outcome,schema_version}' is distinct from '2'
              or payload #> '{params,outcome}' ? 'publication_state'
          );

        -- A retired publication_suppressed result now owns a succeeded outcome.
        -- Keep its adjacent canonical item completion consistent with the
        -- upgraded sidecar without replaying the physical tool invocation.
        -- Resolve each completion through its unique source identity. The old
        -- self-join repeatedly planned a whole-history join at every startup.
        for replay in
            select user_id, thread_id, turn_id, source_sequence,
                   left(source_key, -1) || '0' as completion_source_key,
                   payload #>> '{params,status}' = 'success' as success
            from chat_protocol_records
            where record_kind = 'sidecar'
              and payload->>'method' = 'vestry/tool/result'
              and source_key like 'rollout:%:emitted_event:1'
        loop
            update chat_protocol_records as completion
            set payload = jsonb_set(
                jsonb_set(completion.payload, '{item,status}',
                    to_jsonb(case when replay.success then 'completed'::text
                                  else 'failed'::text end)),
                '{item,success}', to_jsonb(replay.success))
            where completion.user_id = replay.user_id
              and completion.thread_id = replay.thread_id
              and completion.source_key = replay.completion_source_key
              and completion.source_sequence = replay.source_sequence
              and completion.turn_id = replay.turn_id
              and completion.record_kind = 'item_completed'
              and completion.payload #>> '{item,type}' = 'dynamicToolCall'
              and (completion.payload #>> '{item,status}' is distinct from
                       case when replay.success then 'completed' else 'failed' end
                   or completion.payload #>> '{item,success}' is distinct from
                       replay.success::text);
        end loop;
    end if;

    if to_regclass('rag_intent_tool_executions') is not null then
        update rag_intent_tool_executions
        set output = pg_temp.vestry_upgrade_tool_outcome_v2(output)
        where output->>'kind' = 'vestry_tool_outcome'
          and (
              output->>'schema_version' is distinct from '2'
              or output ? 'publication_state'
          );
    end if;

    if to_regclass('rag_tool_continuations') is not null then
        update rag_tool_continuations
        set snapshot = pg_temp.vestry_upgrade_tool_outcome_v2(snapshot),
            version = version + 1,
            updated_at = now()
        where status in ('pending', 'resolved', 'claimed')
          and snapshot is distinct from
              pg_temp.vestry_upgrade_tool_outcome_v2(snapshot);
    end if;
    if to_regclass('chat_run_events') is not null then
        if exists (select 1 from chat_run_events
                   where event->>'event' = 'tool_result'
                     and (jsonb_typeof(event->'outcome') is distinct from 'object'
                          or event #>> '{outcome,schema_version}' is distinct from '2'
                          or event->'outcome' ? 'publication_state')) then
            raise exception 'RAG runtime persistence retains a pre-v2 tool outcome';
        end if;
    end if;
    if to_regclass('chat_protocol_records') is not null then
        if exists (select 1 from chat_protocol_records
                   where record_kind = 'sidecar'
                     and payload->>'method' = 'vestry/tool/result'
                     and (jsonb_typeof(payload #> '{params,outcome}') is distinct from 'object'
                          or payload #>> '{params,outcome,schema_version}' is distinct from '2'
                          or payload #> '{params,outcome}' ? 'publication_state')) then
            raise exception 'RAG runtime persistence retains a pre-v2 tool replay outcome';
        end if;
    end if;
end
$$;

insert into vestry_runtime_persistence_migrations (name)
values ('20260901-runtime-persistence-hardcut-v2'),
       ('20261013-runtime-persistence-hardcut-v3')
on conflict (name) do nothing;
-- vestry-runtime-persistence-hardcut:core:end

commit;
