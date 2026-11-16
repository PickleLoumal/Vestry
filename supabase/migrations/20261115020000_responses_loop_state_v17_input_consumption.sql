-- Preserve existing live v16 payloads, decisions, leases and original hashes.
-- Apply the writer-capability migration before admitting v17 writers.
-- Old claimants cannot execute v17; the write boundary preserves its frontier.
BEGIN;
SET LOCAL search_path = memory, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '120s';
SELECT pg_advisory_xact_lock(hashtextextended('20261115-responses-loop-state-v17-input-consumption', 0));
LOCK TABLE rag_intent_checkpoints, rag_tool_continuations IN ACCESS EXCLUSIVE MODE;
ALTER TABLE rag_tool_continuations DROP CONSTRAINT IF EXISTS rag_tool_continuations_loop_state_v16_live;
ALTER TABLE rag_tool_continuations DROP CONSTRAINT IF EXISTS rag_tool_continuations_loop_state_v17_live;
ALTER TABLE rag_tool_continuations ADD CONSTRAINT rag_tool_continuations_loop_state_v17_live CHECK (status NOT IN ('pending', 'resolved', 'claimed') OR ((
        jsonb_typeof(snapshot->'loop_state') = 'object'
        AND snapshot #> '{loop_state,schema_version}'
             IN ('16'::jsonb, '17'::jsonb)
        AND (snapshot #> '{loop_state,schema_version}' = '16'::jsonb
             OR (jsonb_typeof(snapshot #> '{loop_state,consumed_input_ordinal}')
                    IN ('null', 'number')
                 AND jsonb_typeof(snapshot #> '{loop_state,frontier_revision}')
                    IN ('null', 'number')))
        AND jsonb_typeof(
            snapshot #> '{loop_state,visible_evidence_ids}'
        ) = 'array'
        AND NOT (snapshot->'loop_state' ?| ARRAY[
            'catalog_seen_evidence_ids', 'catalog_delivered_risk_evidence_ids',
            'emitted_source_urls', 'onboarding_text_only_closeout'
        ])
        AND NOT (snapshot->'loop_state' ?| ARRAY['proposal_text_only_closeout', 'force_final_synthesis'])
        AND jsonb_typeof(snapshot #> '{loop_state,empty_response_count}') = 'number' AND NOT (snapshot->'loop_state' ?| ARRAY['last_frontier_fingerprint', 'seen_frontier_fingerprints', 'repeated_frontier_count'])
        AND NOT (snapshot->'loop_state' ? 'answer_draft')
    ) IS TRUE));
ALTER TABLE rag_intent_checkpoints DROP CONSTRAINT IF EXISTS rag_intent_checkpoints_loop_state_v16_live;
ALTER TABLE rag_intent_checkpoints DROP CONSTRAINT IF EXISTS rag_intent_checkpoints_loop_state_v17_live;
ALTER TABLE rag_intent_checkpoints ADD CONSTRAINT rag_intent_checkpoints_loop_state_v17_live CHECK (status NOT IN ('active', 'claimed') OR (
            (
        jsonb_typeof(checkpoint->'loop_state') = 'object'
        AND checkpoint #> '{loop_state,schema_version}'
             IN ('16'::jsonb, '17'::jsonb)
        AND (checkpoint #> '{loop_state,schema_version}' = '16'::jsonb
             OR (jsonb_typeof(checkpoint #> '{loop_state,consumed_input_ordinal}')
                    IN ('null', 'number')
                 AND jsonb_typeof(checkpoint #> '{loop_state,frontier_revision}')
                    IN ('null', 'number')))
        AND jsonb_typeof(
            checkpoint #> '{loop_state,visible_evidence_ids}'
        ) = 'array'
        AND NOT (checkpoint->'loop_state' ?| ARRAY[
            'catalog_seen_evidence_ids', 'catalog_delivered_risk_evidence_ids',
            'emitted_source_urls', 'onboarding_text_only_closeout'
        ])
        AND NOT (checkpoint->'loop_state' ?| ARRAY['proposal_text_only_closeout', 'force_final_synthesis'])
        AND jsonb_typeof(checkpoint #> '{loop_state,empty_response_count}') = 'number' AND NOT (checkpoint->'loop_state' ?| ARRAY['last_frontier_fingerprint', 'seen_frontier_fingerprints', 'repeated_frontier_count'])
        AND NOT (checkpoint->'loop_state' ? 'answer_draft')
    ) IS TRUE OR (
                frontier_index = 0 AND checkpoint->>'phase' = 'admitted'
                AND checkpoint->'frontier_index' = '0'::jsonb
                AND (NOT (checkpoint ? 'loop_state')
                     OR checkpoint->'loop_state' = 'null'::jsonb)
            ) IS TRUE
        ));
INSERT INTO chat_schema_migrations (name) VALUES ('20261115-responses-loop-state-v17-input-consumption') ON CONFLICT DO NOTHING;
COMMIT;
