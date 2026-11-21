-- Old workers must not claim, abandon or delete a frontier they cannot decode.
-- This is a writer compatibility boundary, not an authorization mechanism.
BEGIN;
SET LOCAL search_path = memory, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '120s';
SELECT pg_advisory_xact_lock(hashtextextended('vestry:responses-loop-writer-capability', 0));

-- vestry-responses-loop-state-writer-capability:core:start
CREATE OR REPLACE FUNCTION vestry_require_loop_state_writer() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
DECLARE
    stored_version integer;
    writer_version integer := COALESCE(
        NULLIF(current_setting('app.responses_loop_version', true), '')::integer, 16
    );
BEGIN
    IF TG_TABLE_NAME = 'rag_intent_checkpoints' THEN
        stored_version := (OLD.checkpoint #>> '{loop_state,schema_version}')::integer;
    ELSE
        stored_version := (OLD.snapshot #>> '{loop_state,schema_version}')::integer;
    END IF;
    IF stored_version > writer_version THEN
        RAISE EXCEPTION 'Runtime supports loop state %, stored frontier requires %',
            writer_version, stored_version USING ERRCODE = '0A000';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS require_loop_state_writer ON rag_intent_checkpoints;
CREATE TRIGGER require_loop_state_writer
BEFORE UPDATE OR DELETE ON rag_intent_checkpoints
FOR EACH ROW EXECUTE FUNCTION vestry_require_loop_state_writer();
DROP TRIGGER IF EXISTS require_loop_state_writer ON rag_tool_continuations;
CREATE TRIGGER require_loop_state_writer
BEFORE UPDATE OR DELETE ON rag_tool_continuations
FOR EACH ROW EXECUTE FUNCTION vestry_require_loop_state_writer();
-- vestry-responses-loop-state-writer-capability:core:end

INSERT INTO chat_schema_migrations(name)
VALUES ('20261116-responses-loop-writer-capability') ON CONFLICT DO NOTHING;
COMMIT;
