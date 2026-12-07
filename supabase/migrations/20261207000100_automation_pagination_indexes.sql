BEGIN;
CREATE INDEX IF NOT EXISTS idx_user_automation_page
    ON memory.automations (user_id, created_at, id) WHERE kind = 'user';
CREATE INDEX IF NOT EXISTS idx_automation_run_page
    ON memory.automation_runs (user_id, automation_id, created_at DESC, id DESC);
COMMIT;
