-- Store arbitrary source text losslessly without PostgreSQL JSONB's NUL limit.
SET search_path = memory, public;

-- vestry-tool-result-storage:core:start
CREATE TABLE IF NOT EXISTS chat_schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    LOCK TABLE chat_schema_migrations IN SHARE ROW EXCLUSIVE MODE;
    IF EXISTS (SELECT 1 FROM chat_schema_migrations
               WHERE name = '20261015-tool-result-snapshot-json-text') THEN
        RETURN;
    END IF;

    UPDATE rag_tool_result_snapshots
    SET payload = jsonb_set(
        jsonb_set(payload, '{canonical_arguments}',
            to_jsonb((payload->'canonical_arguments')::text)),
        '{canonical_payload}', to_jsonb((payload->'canonical_payload')::text))
    WHERE jsonb_typeof(payload->'canonical_payload') = 'object';

    INSERT INTO chat_schema_migrations (name)
    VALUES ('20261015-tool-result-snapshot-json-text');
END
$$;
-- vestry-tool-result-storage:core:end
