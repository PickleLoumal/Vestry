"""Idempotent local/desktop schema bootstrap for the Automation runtime."""

from __future__ import annotations

from typing import Any

_AUTOMATION_SCHEMA_SQL = """
CREATE SCHEMA IF NOT EXISTS memory;

CREATE TABLE IF NOT EXISTS memory.automations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    instruction TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'completed')),
    triggers JSONB NOT NULL,
    execution_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    grants JSONB NOT NULL DEFAULT '[]'::jsonb,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    next_run_at TIMESTAMPTZ,
    consecutive_failures INTEGER NOT NULL DEFAULT 0
        CHECK (consecutive_failures >= 0),
    pause_reason TEXT,
    event_cursor_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (jsonb_typeof(triggers) = 'object'),
    CHECK (jsonb_typeof(execution_config) = 'object'),
    CHECK (jsonb_typeof(grants) = 'array')
);

CREATE TABLE IF NOT EXISTS memory.automation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    automation_id UUID NOT NULL
        REFERENCES memory.automations(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    trigger TEXT NOT NULL CHECK (trigger IN ('scheduled', 'event', 'manual')),
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN (
            'queued', 'running', 'needs_approval',
            'succeeded', 'failed', 'cancelled'
        )),
    occurrence_key TEXT NOT NULL,
    scheduled_for TIMESTAMPTZ,
    available_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    instruction_snapshot TEXT NOT NULL,
    config_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    grants_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb,
    trigger_evidence_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb,
    contributing_event_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    definition_version INTEGER NOT NULL DEFAULT 1 CHECK (definition_version > 0),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    coalesced_count INTEGER NOT NULL DEFAULT 0 CHECK (coalesced_count >= 0),
    reviewed_at TIMESTAMPTZ,
    error TEXT,
    lease_owner TEXT,
    lease_expires_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (automation_id, occurrence_key),
    CHECK (jsonb_typeof(config_snapshot) = 'object'),
    CHECK (jsonb_typeof(grants_snapshot) = 'array'),
    CHECK (jsonb_typeof(trigger_evidence_snapshot) = 'array'),
    CHECK (jsonb_typeof(contributing_event_ids) = 'array')
);

ALTER TABLE memory.automation_runs
    DROP CONSTRAINT IF EXISTS automation_runs_trigger_check;
ALTER TABLE memory.automation_runs
    ADD CONSTRAINT automation_runs_trigger_check
    CHECK (trigger IN ('scheduled', 'event', 'manual'));
ALTER TABLE memory.automation_runs
    ADD COLUMN IF NOT EXISTS trigger_evidence_snapshot JSONB
        NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE memory.automation_runs
    ADD COLUMN IF NOT EXISTS contributing_event_ids JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE memory.automations
    ADD COLUMN IF NOT EXISTS event_cursor_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE memory.automation_runs
    ADD COLUMN IF NOT EXISTS definition_version INTEGER NOT NULL DEFAULT 1;

CREATE TABLE IF NOT EXISTS memory.automation_run_attempts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL
        REFERENCES memory.automation_runs(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    attempt_no INTEGER NOT NULL CHECK (attempt_no > 0),
    chat_run_id TEXT NOT NULL UNIQUE,
    session_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN (
            'running', 'needs_approval', 'succeeded', 'failed', 'cancelled'
        )),
    lease_owner TEXT NOT NULL,
    lease_expires_at TIMESTAMPTZ NOT NULL,
    heartbeat_at TIMESTAMPTZ NOT NULL,
    error TEXT,
    memory_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (memory_status IN ('pending', 'staged', 'appended', 'failed')),
    memory_error TEXT,
    pending_memory_bullets JSONB NOT NULL DEFAULT '[]'::jsonb,
    memory_entry_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, attempt_no)
);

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

CREATE TABLE IF NOT EXISTS memory.automation_local_migrations (
    name TEXT PRIMARY KEY,
    completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS memory.automation_events (
    id UUID PRIMARY KEY,
    user_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (jsonb_typeof(payload) = 'object')
);

CREATE TABLE IF NOT EXISTS memory.automation_event_deliveries (
    automation_id UUID NOT NULL REFERENCES memory.automations(id) ON DELETE CASCADE,
    event_id UUID NOT NULL REFERENCES memory.automation_events(id) ON DELETE CASCADE,
    run_id UUID REFERENCES memory.automation_runs(id) ON DELETE SET NULL,
    matched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (automation_id, event_id)
);

CREATE INDEX IF NOT EXISTS idx_automations_owner_status_next
    ON memory.automations (user_id, status, next_run_at);
CREATE INDEX IF NOT EXISTS idx_automation_runs_owner_created
    ON memory.automation_runs (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_automation_runs_due
    ON memory.automation_runs (available_at, created_at)
    WHERE status = 'queued';
DROP INDEX IF EXISTS memory.idx_automation_runs_one_queued;
CREATE UNIQUE INDEX IF NOT EXISTS idx_automation_runs_one_active
    ON memory.automation_runs (automation_id)
    WHERE status IN ('running', 'needs_approval');
CREATE INDEX IF NOT EXISTS idx_automation_attempts_run
    ON memory.automation_run_attempts (run_id, attempt_no DESC);
CREATE INDEX IF NOT EXISTS idx_automation_attempts_expired_lease
    ON memory.automation_run_attempts (lease_expires_at)
    WHERE status = 'running';
CREATE INDEX IF NOT EXISTS idx_automation_events_owner_type_time
    ON memory.automation_events (user_id, event_type, occurred_at DESC);

ALTER TABLE memory.automations ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.automation_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.automation_run_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.automation_local_migrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.automation_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.automation_event_deliveries ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS automations_owner_all ON memory.automations;
CREATE POLICY automations_owner_all ON memory.automations
FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));

DROP POLICY IF EXISTS automation_runs_owner_all ON memory.automation_runs;
CREATE POLICY automation_runs_owner_all ON memory.automation_runs
FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));

DROP POLICY IF EXISTS automation_run_attempts_owner_all
    ON memory.automation_run_attempts;
CREATE POLICY automation_run_attempts_owner_all
    ON memory.automation_run_attempts
FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));

DROP POLICY IF EXISTS automation_events_owner_all ON memory.automation_events;
CREATE POLICY automation_events_owner_all ON memory.automation_events
FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));

DROP POLICY IF EXISTS automation_event_deliveries_owner_all
    ON memory.automation_event_deliveries;
CREATE POLICY automation_event_deliveries_owner_all
    ON memory.automation_event_deliveries
FOR ALL
USING (
    EXISTS (
        SELECT 1 FROM memory.automations a
        WHERE a.id = automation_id
          AND a.user_id = current_setting('app.current_user_id', true)
    )
)
WITH CHECK (
    EXISTS (
        SELECT 1 FROM memory.automations a
        WHERE a.id = automation_id
          AND a.user_id = current_setting('app.current_user_id', true)
    )
);

CREATE OR REPLACE FUNCTION memory.list_runnable_automation_user_ids(
    at_time TIMESTAMPTZ,
    max_users INTEGER DEFAULT 100
)
RETURNS TABLE(user_id TEXT)
LANGUAGE SQL
SECURITY DEFINER
SET search_path = memory, pg_temp
AS $$
    SELECT candidate.user_id
    FROM (
        SELECT definition.user_id
        FROM automations AS definition
        WHERE definition.status = 'active'
          AND definition.next_run_at IS NOT NULL
          AND definition.next_run_at <= at_time
        UNION
        SELECT run.user_id
        FROM automation_runs AS run
        WHERE run.status = 'queued'
          AND run.available_at <= at_time
        UNION
        SELECT attempt.user_id
        FROM automation_run_attempts AS attempt
        WHERE attempt.status = 'running'
          AND attempt.lease_expires_at <= at_time
    ) AS candidate
    WHERE candidate.user_id IS NOT NULL
    ORDER BY candidate.user_id
    LIMIT LEAST(GREATEST(max_users, 1), 1000)
$$;

REVOKE ALL ON FUNCTION memory.list_runnable_automation_user_ids(
    TIMESTAMPTZ, INTEGER
) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vestry_memory') THEN
        GRANT EXECUTE ON FUNCTION memory.list_runnable_automation_user_ids(
            TIMESTAMPTZ, INTEGER
        ) TO vestry_memory;
    END IF;
END
$$;
"""


async def ensure_automation_schema(conn: Any) -> None:
    """Create the private Automation tables during local schema bootstrap."""
    await conn.execute(_AUTOMATION_SCHEMA_SQL)
