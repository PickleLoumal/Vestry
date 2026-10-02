-- Codex Memory V2 owns memory files and jobs. Ordinary runtime rows stay in place.
SET search_path = memory, public;

-- vestry-memory-v2:core:start
CREATE TABLE IF NOT EXISTS chat_schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM chat_schema_migrations
               WHERE name = '20260930-memory-v2-hardcut') THEN
        RETURN;
    END IF;

    ALTER TABLE rag_session_meta
        ADD COLUMN IF NOT EXISTS memory_mode TEXT NOT NULL DEFAULT 'enabled'
        CHECK (memory_mode IN ('enabled', 'disabled', 'polluted'));
    DROP TABLE IF EXISTS rag_memory_consolidation_log;
    DROP TABLE IF EXISTS rag_memory_curated;
    DROP TABLE IF EXISTS rag_memory_entity;
    DROP TABLE IF EXISTS rag_memory_long;
    DROP TABLE IF EXISTS rag_memory_short;
    DROP TABLE IF EXISTS rag_knowledge;
    DROP TABLE IF EXISTS rag_documents;
    ALTER TABLE rag_conversations DROP COLUMN IF EXISTS embedding;
    DROP EXTENSION IF EXISTS vector;

    INSERT INTO chat_schema_migrations (name) VALUES ('20260930-memory-v2-hardcut');
END
$$;
-- vestry-memory-v2:core:end
