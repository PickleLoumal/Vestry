-- Independent read-only insight dates can execute together. User Automations
-- and refreshes of the same insight date retain database-enforced exclusion.
CREATE UNIQUE INDEX IF NOT EXISTS idx_automation_runs_one_active_scope
    ON memory.automation_runs (
        automation_id,
        (CASE WHEN config_snapshot->>'executor' = 'insight-v1'
            THEN COALESCE(config_snapshot->'insight_scope'->>'date', '')
            ELSE '' END)
    )
    WHERE status IN ('running', 'needs_approval');
DROP INDEX IF EXISTS memory.idx_automation_runs_one_active;
