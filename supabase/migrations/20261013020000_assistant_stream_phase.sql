-- Provisional assistant messages can stream before their phase is resolved.
-- Missing/invalid phase and unresolved normal completions remain rejected.
-- Final answer identity constraints are deliberately unchanged.
SET search_path = memory, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '10min';

-- vestry-assistant-stream-phase:core:start
ALTER TABLE chat_run_events DROP CONSTRAINT IF EXISTS chat_run_events_assistant_phase_required;
ALTER TABLE chat_run_events ADD constraint chat_run_events_assistant_phase_required check (
        case
            when item_kind = 'emitted_event'
             and event->>'event' in (
                 'assistant_message_started',
                 'assistant_message_delta',
                 'assistant_message'
             )
                then coalesce(
                    (
                        jsonb_typeof(event->'phase') = 'string'
                        and event->>'phase' in ('commentary', 'final_answer')
                    ) or (
                        jsonb_typeof(event->'phase') = 'null'
                        and (
                            event->>'event' in (
                                'assistant_message_started',
                                'assistant_message_delta'
                            )
                            or event->>'status' = 'retracted'
                        )
                    ),
                    false
                )
            else true
        end
    ) NOT VALID;
ALTER TABLE chat_run_events VALIDATE CONSTRAINT chat_run_events_assistant_phase_required;

ALTER TABLE chat_protocol_records DROP CONSTRAINT IF EXISTS chat_protocol_records_assistant_phase_required;
ALTER TABLE chat_protocol_records ADD constraint chat_protocol_records_assistant_phase_required check (
        case
            when record_kind in ('item_started', 'item_completed')
             and payload->'item'->>'type' = 'agentMessage'
                then coalesce(
                    (
                        jsonb_typeof(payload->'item'->'phase') = 'string'
                        and payload->'item'->>'phase' in (
                            'commentary',
                            'final_answer'
                        )
                    ) or (
                        jsonb_typeof(payload->'item'->'phase') = 'null'
                        and (
                            record_kind = 'item_started'
                            or payload->'item'->>'status' = 'retracted'
                        )
                    ),
                    false
                )
            else true
        end
    ) NOT VALID;
ALTER TABLE chat_protocol_records VALIDATE CONSTRAINT chat_protocol_records_assistant_phase_required;
-- vestry-assistant-stream-phase:core:end

INSERT INTO chat_schema_migrations (name)
VALUES ('20261013-assistant-stream-phase-v1')
ON CONFLICT (name) DO NOTHING;
