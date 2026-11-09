-- Apply with the maintenance role before updating cloud workers.
-- Startup uses the same DDL core. Historical proof rows are never scanned.
SET search_path = memory, public;

-- vestry-attribution-index:core:start
CREATE TABLE IF NOT EXISTS rag_attribution_records (
    user_id TEXT NOT NULL, session_id TEXT NOT NULL, run_id TEXT NOT NULL,
    kind TEXT NOT NULL, ordinal BIGINT NOT NULL, payload JSONB NOT NULL,
    PRIMARY KEY (user_id, session_id, run_id, kind, ordinal)
);

CREATE TABLE IF NOT EXISTS rag_attribution_record_index (
    user_id TEXT NOT NULL, session_id TEXT NOT NULL, run_id TEXT NOT NULL,
    kind TEXT NOT NULL, ordinal BIGINT NOT NULL, record_key TEXT NOT NULL,
    dependencies TEXT[] NOT NULL,
    PRIMARY KEY(user_id,session_id,run_id,kind,ordinal),
    FOREIGN KEY(user_id,session_id,run_id,kind,ordinal)
      REFERENCES rag_attribution_records(user_id,session_id,run_id,kind,ordinal)
      ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_attribution_record_key
ON rag_attribution_record_index (user_id,session_id,run_id,record_key);

CREATE TABLE IF NOT EXISTS rag_attribution_index_frontiers (
    user_id TEXT NOT NULL, session_id TEXT NOT NULL, run_id TEXT NOT NULL,
    counts JSONB NOT NULL, native_results JSONB NOT NULL,
    PRIMARY KEY(user_id,session_id,run_id)
);

CREATE STATISTICS IF NOT EXISTS attribution_record_scope_stats
(dependencies,mcv) ON user_id,session_id,run_id
FROM rag_attribution_record_index;

-- Native roots now use per-run directory ordinals; no JSON expression scan.
DO $$
BEGIN
    EXECUTE format('DROP INDEX IF EXISTS %I.idx_attribution_native_result', current_schema());
END $$;

-- vestry-attribution-index:core:end

ALTER TABLE rag_attribution_records ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rag_attribution_records_owner_all ON rag_attribution_records;
CREATE POLICY rag_attribution_records_owner_all ON rag_attribution_records
FOR ALL USING (user_id = current_memory_user_id())
WITH CHECK (user_id = current_memory_user_id());
GRANT SELECT, INSERT, DELETE ON rag_attribution_records TO vestry_memory;

ALTER TABLE rag_attribution_record_index ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rag_attribution_record_index_owner_all ON rag_attribution_record_index;
CREATE POLICY rag_attribution_record_index_owner_all ON rag_attribution_record_index
FOR ALL USING (user_id = current_memory_user_id())
WITH CHECK (user_id = current_memory_user_id());
GRANT SELECT, INSERT, DELETE ON rag_attribution_record_index TO vestry_memory;

ALTER TABLE rag_attribution_index_frontiers ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rag_attribution_index_frontiers_owner_all ON rag_attribution_index_frontiers;
CREATE POLICY rag_attribution_index_frontiers_owner_all ON rag_attribution_index_frontiers
FOR ALL USING (user_id = current_memory_user_id())
WITH CHECK (user_id = current_memory_user_id());
GRANT SELECT, INSERT, UPDATE, DELETE ON rag_attribution_index_frontiers TO vestry_memory;
