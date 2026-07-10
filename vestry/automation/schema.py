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
    schedule JSONB NOT NULL,
    execution_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    grants JSONB NOT NULL DEFAULT '[]'::jsonb,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    next_run_at TIMESTAMPTZ,
    consecutive_failures INTEGER NOT NULL DEFAULT 0
        CHECK (consecutive_failures >= 0),
    pause_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (jsonb_typeof(schedule) = 'object'),
    CHECK (jsonb_typeof(execution_config) = 'object'),
    CHECK (jsonb_typeof(grants) = 'array')
);

CREATE TABLE IF NOT EXISTS memory.automation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    automation_id UUID NOT NULL
        REFERENCES memory.automations(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    trigger TEXT NOT NULL CHECK (trigger IN ('scheduled', 'manual')),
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
    CHECK (jsonb_typeof(grants_snapshot) = 'array')
);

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

CREATE INDEX IF NOT EXISTS idx_automations_owner_status_next
    ON memory.automations (user_id, status, next_run_at);
CREATE INDEX IF NOT EXISTS idx_automation_runs_owner_created
    ON memory.automation_runs (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_automation_runs_due
    ON memory.automation_runs (available_at, created_at)
    WHERE status = 'queued';
CREATE UNIQUE INDEX IF NOT EXISTS idx_automation_runs_one_queued
    ON memory.automation_runs (automation_id)
    WHERE status = 'queued';
CREATE UNIQUE INDEX IF NOT EXISTS idx_automation_runs_one_active
    ON memory.automation_runs (automation_id)
    WHERE status IN ('running', 'needs_approval');
CREATE INDEX IF NOT EXISTS idx_automation_attempts_run
    ON memory.automation_run_attempts (run_id, attempt_no DESC);
CREATE INDEX IF NOT EXISTS idx_automation_attempts_expired_lease
    ON memory.automation_run_attempts (lease_expires_at)
    WHERE status = 'running';

ALTER TABLE memory.automations ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.automation_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.automation_run_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.automation_local_migrations ENABLE ROW LEVEL SECURITY;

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


_DREAM_TO_AUTOMATION_MIGRATION_SQL = """
CREATE TEMP TABLE IF NOT EXISTS vestry_dream_automation_candidates (
    user_id TEXT PRIMARY KEY,
    preference JSONB NOT NULL DEFAULT '{}'::jsonb
) ON COMMIT DROP;

TRUNCATE vestry_dream_automation_candidates;

DO $$
BEGIN
    IF to_regclass('public.rag_memory_curated') IS NOT NULL THEN
        EXECUTE $sql$
            INSERT INTO vestry_dream_automation_candidates (user_id)
            SELECT DISTINCT user_id
            FROM public.rag_memory_curated
            WHERE superseded_by IS NULL
              AND NULLIF(BTRIM(user_id), '') IS NOT NULL
            ON CONFLICT (user_id) DO NOTHING
        $sql$;
    END IF;

    IF to_regclass('memory.rag_memory_curated') IS NOT NULL THEN
        EXECUTE $sql$
            INSERT INTO vestry_dream_automation_candidates (user_id)
            SELECT DISTINCT user_id
            FROM memory.rag_memory_curated
            WHERE superseded_by IS NULL
              AND NULLIF(BTRIM(user_id), '') IS NOT NULL
            ON CONFLICT (user_id) DO NOTHING
        $sql$;
    END IF;

    IF to_regclass('public.rag_profile_signals') IS NOT NULL THEN
        EXECUTE $sql$
            INSERT INTO vestry_dream_automation_candidates (user_id)
            SELECT DISTINCT user_id
            FROM public.rag_profile_signals
            WHERE consolidated_at IS NULL
              AND NULLIF(BTRIM(user_id), '') IS NOT NULL
            ON CONFLICT (user_id) DO NOTHING
        $sql$;
    END IF;

    IF to_regclass('memory.rag_profile_signals') IS NOT NULL THEN
        EXECUTE $sql$
            INSERT INTO vestry_dream_automation_candidates (user_id)
            SELECT DISTINCT user_id
            FROM memory.rag_profile_signals
            WHERE consolidated_at IS NULL
              AND NULLIF(BTRIM(user_id), '') IS NOT NULL
            ON CONFLICT (user_id) DO NOTHING
        $sql$;
    END IF;

    IF to_regclass('public.rag_user_dream_preferences') IS NOT NULL THEN
        EXECUTE $sql$
            INSERT INTO vestry_dream_automation_candidates (user_id, preference)
            SELECT
                BTRIM(actor),
                CASE
                    WHEN jsonb_typeof(payload) = 'object' THEN payload
                    ELSE '{}'::jsonb
                END
            FROM public.rag_user_dream_preferences
            WHERE NULLIF(BTRIM(actor), '') IS NOT NULL
            ON CONFLICT (user_id) DO UPDATE
            SET preference = vestry_dream_automation_candidates.preference
                || EXCLUDED.preference
        $sql$;
    END IF;

    IF to_regclass('memory.rag_user_dream_preferences') IS NOT NULL THEN
        EXECUTE $sql$
            INSERT INTO vestry_dream_automation_candidates (user_id, preference)
            SELECT
                BTRIM(actor),
                CASE
                    WHEN jsonb_typeof(payload) = 'object' THEN payload
                    ELSE '{}'::jsonb
                END
            FROM memory.rag_user_dream_preferences
            WHERE NULLIF(BTRIM(actor), '') IS NOT NULL
            ON CONFLICT (user_id) DO UPDATE
            SET preference = vestry_dream_automation_candidates.preference
                || EXCLUDED.preference
        $sql$;
    END IF;

    WITH normalized AS (
        SELECT
            user_id,
            preference,
            COALESCE(
                NULLIF(preference ->> 'mode', ''),
                NULLIF(preference ->> 'model', ''),
                'reasoning'
            ) AS mode_id
        FROM vestry_dream_automation_candidates
    ), configured AS (
        SELECT
            gen_random_uuid() AS automation_id,
            user_id,
            COALESCE(
                NULLIF(preference ->> 'provider', ''),
                CASE
                    WHEN mode_id IN ('gemini', 'gemini-thinking') THEN 'gemini'
                    WHEN mode_id IN ('glm', 'glm-thinking') THEN 'glm'
                    ELSE 'xai'
                END
            ) AS provider,
            COALESCE(
                NULLIF(preference ->> 'provider_model', ''),
                CASE
                    WHEN NULLIF(preference ->> 'model', '') IS NOT NULL
                         AND preference ->> 'model' NOT IN (
                             'fast', 'reasoning', 'gemini', 'gemini-thinking',
                             'glm', 'glm-thinking'
                         )
                        THEN preference ->> 'model'
                    WHEN mode_id IN ('gemini', 'gemini-thinking')
                        THEN 'gemini-3.5-flash'
                    WHEN mode_id IN ('glm', 'glm-thinking') THEN 'glm-5.2'
                    ELSE 'grok-4.3-latest'
                END
            ) AS provider_model
        FROM normalized
    )
    INSERT INTO memory.automations (
        id,
        user_id,
        name,
        instruction,
        status,
        schedule,
        execution_config,
        grants,
        next_run_at,
        pause_reason
    )
    SELECT
        automation_id,
        user_id,
        'Dream profile consolidation',
        'Load the dream-profile skill, call memory_dream_consolidate exactly '
            || 'once with force=false, then summarize the result without '
            || 'repeating private evidence.',
        'paused',
        jsonb_build_object(
            'kind', 'cron',
            'expression', '0 3 * * *',
            'timezone', 'Asia/Hong_Kong'
        ),
        jsonb_build_object(
            'template_id', 'dream',
            'provider', provider,
            'model', provider_model,
            'options', '{}'::jsonb,
            'web_search', false,
            'skill_ids', jsonb_build_array('dream-profile'),
            'enabled_tool_names',
                jsonb_build_array('memory_dream_consolidate')
        ),
        jsonb_build_array(
            jsonb_build_object(
                'tool_name', 'memory_dream_consolidate',
                'actions', jsonb_build_array('invoke'),
                'scope', jsonb_build_object(
                    'user_id', user_id,
                    'force', false
                )
            )
        ),
        CASE
            WHEN (NOW() AT TIME ZONE 'Asia/Hong_Kong')::time < time '03:00'
                THEN (
                    date_trunc('day', NOW() AT TIME ZONE 'Asia/Hong_Kong')
                    + interval '3 hours'
                ) AT TIME ZONE 'Asia/Hong_Kong'
            ELSE (
                date_trunc('day', NOW() AT TIME ZONE 'Asia/Hong_Kong')
                + interval '1 day 3 hours'
            ) AT TIME ZONE 'Asia/Hong_Kong'
        END,
        'migrated_requires_enable'
    FROM configured
    WHERE NOT EXISTS (
        SELECT 1
        FROM memory.automations AS existing
        WHERE existing.user_id = configured.user_id
          AND existing.execution_config ->> 'template_id' = 'dream'
    );
END
$$;

INSERT INTO memory.automation_local_migrations (name, completed_at)
VALUES ('dream_to_automation_v1', NOW())
ON CONFLICT (name) DO NOTHING;
"""


async def ensure_automation_schema(conn: Any) -> None:
    """Create the private Automation tables during local schema bootstrap."""
    await conn.execute(_AUTOMATION_SCHEMA_SQL)
    await migrate_dream_automations(conn)


async def migrate_dream_automations(conn: Any) -> None:
    """Backfill one paused Dream Automation for each existing owner."""
    has_dream_source = await conn.fetchval(
        """
        SELECT
            to_regclass('memory.rag_user_dream_preferences') IS NOT NULL
            OR to_regclass('public.rag_user_dream_preferences') IS NOT NULL
            OR to_regclass('memory.rag_memory_dream_runs') IS NOT NULL
            OR to_regclass('public.rag_memory_dream_runs') IS NOT NULL
            OR to_regclass('memory.rag_memory_dream_run_events') IS NOT NULL
            OR to_regclass('public.rag_memory_dream_run_events') IS NOT NULL
        """
    )
    if not has_dream_source:
        return
    already_migrated = await conn.fetchval(
        """
        SELECT EXISTS (
            SELECT 1
            FROM memory.automation_local_migrations
            WHERE name = 'dream_to_automation_v1'
        )
        """
    )
    if already_migrated:
        return
    async with conn.transaction():
        await conn.execute(_DREAM_TO_AUTOMATION_MIGRATION_SQL)
