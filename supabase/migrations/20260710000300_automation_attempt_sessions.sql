ALTER TABLE memory.automations
    DROP COLUMN IF EXISTS session_id;

ALTER TABLE memory.automation_runs
    DROP COLUMN IF EXISTS session_id;

ALTER TABLE memory.automation_run_attempts
    ADD COLUMN IF NOT EXISTS session_id TEXT;

UPDATE memory.automation_run_attempts AS attempt
SET session_id = 'automation-attempt-session:' || attempt.id::text
WHERE session_id IS NULL;

ALTER TABLE memory.automation_run_attempts
    ALTER COLUMN session_id SET NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_automation_attempts_session
    ON memory.automation_run_attempts (session_id);

ALTER TABLE memory.automation_run_attempts
    ADD COLUMN IF NOT EXISTS memory_status TEXT NOT NULL DEFAULT 'pending';

ALTER TABLE memory.automation_run_attempts
    ADD COLUMN IF NOT EXISTS memory_error TEXT;

ALTER TABLE memory.automation_run_attempts
    ADD COLUMN IF NOT EXISTS pending_memory_bullets JSONB NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE memory.automation_run_attempts
    ADD COLUMN IF NOT EXISTS memory_entry_at TIMESTAMPTZ;

ALTER TABLE public.rag_session_meta
    ADD COLUMN IF NOT EXISTS source_kind TEXT,
    ADD COLUMN IF NOT EXISTS automation_id TEXT,
    ADD COLUMN IF NOT EXISTS automation_name TEXT,
    ADD COLUMN IF NOT EXISTS automation_run_id TEXT,
    ADD COLUMN IF NOT EXISTS automation_attempt_id TEXT;
