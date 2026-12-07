"""Idempotent local/desktop schema bootstrap for the Automation runtime."""

from __future__ import annotations

from typing import Any

_MEMORY_TABLE_SCHEMA_TOKEN = "__VESTRY_MEMORY_TABLE_SCHEMA__"

_AUTOMATION_SCHEMA_SQL_TEMPLATE = """
CREATE SCHEMA IF NOT EXISTS memory;

CREATE TABLE IF NOT EXISTS memory.automations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    instruction TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'completed')),
    triggers JSONB NOT NULL,
    meta JSONB NOT NULL DEFAULT '{}'::jsonb,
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
    CHECK (jsonb_typeof(meta) = 'object'),
    CHECK (jsonb_typeof(execution_config) = 'object'),
    CHECK (jsonb_typeof(grants) = 'array')
);

ALTER TABLE memory.automations
    ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'user'
        CHECK (kind IN ('user', 'system'));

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
    error TEXT,
    result JSONB,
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
    CHECK (jsonb_typeof(contributing_event_ids) = 'array'),
    CHECK (result IS NULL OR jsonb_typeof(result) = 'object')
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
ALTER TABLE memory.automation_runs
    ADD COLUMN IF NOT EXISTS result JSONB;
UPDATE memory.automation_runs
SET result = result - 'source_fingerprint'
WHERE result->>'schema_version' = '3' AND result ? 'source_fingerprint';
ALTER TABLE memory.automation_runs
    DROP CONSTRAINT IF EXISTS automation_runs_result_object;
ALTER TABLE memory.automation_runs
    ADD CONSTRAINT automation_runs_result_object
    CHECK (result IS NULL OR jsonb_typeof(result) = 'object');
ALTER TABLE memory.automations
    ADD COLUMN IF NOT EXISTS event_cursor_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE memory.automations
    ADD COLUMN IF NOT EXISTS meta JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE memory.automations
    DROP CONSTRAINT IF EXISTS automations_meta_object;
ALTER TABLE memory.automations
    ADD CONSTRAINT automations_meta_object
    CHECK (jsonb_typeof(meta) = 'object');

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

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM memory.automation_local_migrations
        WHERE name = 'automation-run-result-publication-shape-v2'
    ) THEN
        UPDATE memory.automation_runs
        SET result = (result - 'title' - 'summary' - 'verified') || jsonb_build_object(
            'schema_version', 2,
            'title', NULL,
            'summary', NULL,
            'publication_availability', 'unavailable',
            'publication_verification_status', 'unavailable',
            'source', 'verified_answer_output'
        )
        WHERE result IS NOT NULL
          AND result ? 'verified';

        INSERT INTO memory.automation_local_migrations (name)
        VALUES ('automation-run-result-publication-shape-v2');
    END IF;
END
$$;

CREATE OR REPLACE FUNCTION pg_temp.upgrade_dream_tool_config(config JSONB)
RETURNS JSONB
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT jsonb_set(config, '{enabled_tool_names}', (
        SELECT COALESCE(jsonb_agg(name ORDER BY first_position), '[]'::jsonb)
        FROM (
            SELECT name, MIN(position) AS first_position
            FROM jsonb_array_elements_text(
                COALESCE(config->'enabled_tool_names', '[]'::jsonb)
                || '["dream_profile_snapshot_read", "dream_profile_commit"]'::jsonb
            ) WITH ORDINALITY AS item(name, position)
            WHERE name NOT IN (
                'dream_profile_write', 'dream_profile_read',
                'dream_context_read', 'dream_profile_plan'
            )
            GROUP BY name
        ) AS deduplicated
    ), TRUE)
$$;

CREATE OR REPLACE FUNCTION pg_temp.upgrade_dream_tool_grants(grants JSONB)
RETURNS JSONB
LANGUAGE SQL
IMMUTABLE
AS $$
    WITH mapped AS (
        SELECT CASE
            WHEN grant_item->>'tool_name' = 'dream_profile_write'
            THEN jsonb_set(
                grant_item, '{tool_name}', '"dream_profile_commit"'::jsonb, TRUE
            )
            ELSE grant_item
        END AS grant_item, position
        FROM jsonb_array_elements(COALESCE(grants, '[]'::jsonb))
             WITH ORDINALITY AS item(grant_item, position)
        WHERE COALESCE(grant_item->>'tool_name', '') NOT IN (
            'dream_profile_read', 'dream_context_read', 'dream_profile_plan'
        )
    ), deduplicated AS (
        SELECT grant_item, MIN(position) AS first_position
        FROM mapped
        GROUP BY grant_item
    )
    SELECT COALESCE(jsonb_agg(grant_item ORDER BY first_position), '[]'::jsonb)
    FROM deduplicated
$$;

CREATE OR REPLACE FUNCTION pg_temp.contains_retired_dream_tool(snapshot JSONB)
RETURNS BOOLEAN
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT COALESCE(snapshot->>'effective_tool_name', '') IN (
            'dream_profile_write', 'dream_profile_read',
            'dream_context_read', 'dream_profile_plan'
        )
        OR COALESCE(snapshot->>'tool_ref', '') ~
            '^(dream_profile_write|dream_profile_read|dream_context_read|dream_profile_plan)@'
        OR EXISTS (
            SELECT 1
            FROM jsonb_array_elements(
                COALESCE(snapshot->'deferred_calls', '[]'::jsonb)
            ) AS deferred(call)
            WHERE COALESCE(call->>'effective_tool_name', '') IN (
                    'dream_profile_write', 'dream_profile_read',
                    'dream_context_read', 'dream_profile_plan'
                )
                OR COALESCE(call->>'tool_ref', '') ~
                    '^(dream_profile_write|dream_profile_read|dream_context_read|dream_profile_plan)@'
        )
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM memory.automation_local_migrations
        WHERE name = 'dream-structured-commit-v2-retired-contract-drain'
    ) THEN
        UPDATE __VESTRY_MEMORY_TABLE_SCHEMA__.rag_intent_tool_executions AS execution
        SET status = 'uncertain',
            updated_at = NOW()
        WHERE status = 'executing'
          AND EXISTS (
              SELECT 1
              FROM __VESTRY_MEMORY_TABLE_SCHEMA__.rag_tool_continuations AS continuation
              WHERE continuation.user_id = execution.user_id
                AND continuation.session_id = execution.session_id
                AND continuation.run_id = execution.run_id
                AND continuation.status IN ('pending', 'resolved', 'claimed')
                AND pg_temp.contains_retired_dream_tool(continuation.snapshot)
          );

        UPDATE __VESTRY_MEMORY_TABLE_SCHEMA__.rag_intent_checkpoints AS checkpoint
        SET status = 'abandoned',
            checkpoint = '{}'::jsonb,
            checkpoint_hash =
                'sha256:44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a',
            lease_id = NULL,
            lease_expires_at = NULL,
            updated_at = NOW()
        WHERE status IN ('active', 'claimed')
          AND EXISTS (
              SELECT 1
              FROM __VESTRY_MEMORY_TABLE_SCHEMA__.rag_tool_continuations AS continuation
              WHERE continuation.user_id = checkpoint.user_id
                AND continuation.session_id = checkpoint.session_id
                AND continuation.run_id = checkpoint.run_id
                AND continuation.status IN ('pending', 'resolved', 'claimed')
                AND pg_temp.contains_retired_dream_tool(continuation.snapshot)
          );

        UPDATE memory.automation_run_attempts AS attempt
        SET status = 'failed',
            error = 'dream_tool_contract_retired: start a new v2 attempt',
            lease_expires_at = NOW(),
            completed_at = NOW(),
            updated_at = NOW()
        WHERE status IN ('running', 'needs_approval')
          AND EXISTS (
              SELECT 1
              FROM __VESTRY_MEMORY_TABLE_SCHEMA__.rag_tool_continuations AS continuation
              WHERE continuation.user_id = attempt.user_id
                AND (
                    continuation.session_id = attempt.session_id
                    OR continuation.run_id = attempt.chat_run_id
                )
                AND continuation.status IN ('pending', 'resolved', 'claimed')
                AND pg_temp.contains_retired_dream_tool(continuation.snapshot)
          );

        UPDATE __VESTRY_MEMORY_TABLE_SCHEMA__.rag_tool_continuations
        SET status = 'completed',
            snapshot = '{}'::jsonb,
            version = version + 1,
            resolved_at = COALESCE(resolved_at, NOW()),
            lease_id = NULL,
            lease_expires_at = NULL,
            updated_at = NOW()
        WHERE status IN ('pending', 'resolved', 'claimed')
          AND pg_temp.contains_retired_dream_tool(snapshot);

        UPDATE memory.automation_run_attempts AS attempt
        SET status = 'failed',
            error = 'dream_tool_contract_retired: start a new v2 attempt',
            lease_expires_at = NOW(),
            completed_at = NOW(),
            updated_at = NOW()
        FROM memory.automation_runs AS run
        WHERE attempt.run_id = run.id
          AND attempt.status IN ('running', 'needs_approval')
          AND run.status IN ('running', 'needs_approval')
          AND (
              EXISTS (
                  SELECT 1 FROM jsonb_array_elements_text(
                      COALESCE(
                          run.config_snapshot->'enabled_tool_names', '[]'::jsonb
                      )
                  ) AS configured(name)
                  WHERE name IN (
                      'dream_profile_write', 'dream_profile_read',
                      'dream_context_read', 'dream_profile_plan'
                  )
              )
              OR EXISTS (
                  SELECT 1 FROM jsonb_array_elements(
                      COALESCE(run.grants_snapshot, '[]'::jsonb)
                  ) AS grant_record
                  WHERE grant_record->>'tool_name' IN (
                      'dream_profile_write', 'dream_profile_read',
                      'dream_context_read', 'dream_profile_plan'
                  )
              )
          );

        UPDATE memory.automation_runs AS run
        SET status = 'failed',
            error = 'dream_tool_contract_retired: start a new v2 attempt',
            lease_owner = NULL,
            lease_expires_at = NULL,
            completed_at = NOW(),
            updated_at = NOW()
        WHERE status IN ('running', 'needs_approval')
          AND (
              EXISTS (
                  SELECT 1
                  FROM memory.automation_run_attempts AS attempt
                  WHERE attempt.run_id = run.id
                    AND attempt.error =
                        'dream_tool_contract_retired: start a new v2 attempt'
              )
              OR
              EXISTS (
                  SELECT 1 FROM jsonb_array_elements_text(
                      COALESCE(
                          run.config_snapshot->'enabled_tool_names', '[]'::jsonb
                      )
                  ) AS configured(name)
                  WHERE name IN (
                      'dream_profile_write', 'dream_profile_read',
                      'dream_context_read', 'dream_profile_plan'
                  )
              )
              OR EXISTS (
                  SELECT 1 FROM jsonb_array_elements(
                      COALESCE(run.grants_snapshot, '[]'::jsonb)
                  ) AS grant_record
                  WHERE grant_record->>'tool_name' IN (
                      'dream_profile_write', 'dream_profile_read',
                      'dream_context_read', 'dream_profile_plan'
                  )
              )
          );

        UPDATE memory.automation_runs
        SET config_snapshot = pg_temp.upgrade_dream_tool_config(config_snapshot),
            grants_snapshot = pg_temp.upgrade_dream_tool_grants(grants_snapshot),
            updated_at = NOW()
        WHERE status = 'queued'
          AND (
              EXISTS (
                  SELECT 1 FROM jsonb_array_elements_text(
                      COALESCE(config_snapshot->'enabled_tool_names', '[]'::jsonb)
                  ) AS configured(name)
                  WHERE name IN (
                      'dream_profile_write', 'dream_profile_read',
                      'dream_context_read', 'dream_profile_plan'
                  )
              )
              OR EXISTS (
                  SELECT 1
                  FROM jsonb_array_elements(grants_snapshot) AS grant_record
                  WHERE grant_record->>'tool_name' IN (
                      'dream_profile_write', 'dream_profile_read',
                      'dream_context_read', 'dream_profile_plan'
                  )
              )
          );

        UPDATE memory.automations
        SET execution_config = pg_temp.upgrade_dream_tool_config(execution_config),
            grants = pg_temp.upgrade_dream_tool_grants(grants),
            version = version + 1,
            updated_at = NOW()
        WHERE EXISTS (
               SELECT 1 FROM jsonb_array_elements_text(
                   COALESCE(execution_config->'enabled_tool_names', '[]'::jsonb)
               ) AS configured(name)
               WHERE name IN (
                   'dream_profile_write', 'dream_profile_read',
                   'dream_context_read', 'dream_profile_plan'
               )
           )
           OR EXISTS (
               SELECT 1
               FROM jsonb_array_elements(grants) AS grant_record
               WHERE grant_record->>'tool_name' IN (
                   'dream_profile_write', 'dream_profile_read',
                   'dream_context_read', 'dream_profile_plan'
               )
           );

        INSERT INTO memory.automation_local_migrations (name)
        VALUES ('dream-structured-commit-v2-retired-contract-drain');
    END IF;
END
$$;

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

CREATE OR REPLACE FUNCTION memory.publish_automation_projection_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = memory, pg_temp
AS $$
DECLARE
    projection_user_id TEXT;
    projection_automation_id UUID;
    projection_updated_at TIMESTAMPTZ;
    changed_row RECORD;
BEGIN
    IF TG_OP = 'DELETE' THEN
        changed_row := OLD;
    ELSE
        changed_row := NEW;
    END IF;

    IF TG_TABLE_NAME = 'automations' THEN
        projection_user_id := changed_row.user_id;
        projection_automation_id := changed_row.id;
        projection_updated_at := COALESCE(changed_row.updated_at, NOW());
    ELSIF TG_TABLE_NAME = 'automation_runs' THEN
        projection_user_id := changed_row.user_id;
        projection_automation_id := changed_row.automation_id;
        projection_updated_at := COALESCE(changed_row.updated_at, NOW());
    ELSIF TG_TABLE_NAME = 'automation_run_attempts' THEN
        projection_user_id := changed_row.user_id;
        SELECT run.automation_id
        INTO projection_automation_id
        FROM memory.automation_runs AS run
        WHERE run.id = changed_row.run_id;
        projection_updated_at := COALESCE(changed_row.updated_at, NOW());
    END IF;

    IF projection_user_id IS NOT NULL AND projection_automation_id IS NOT NULL THEN
        PERFORM pg_notify(
            'vestry_app_updates',
            json_build_object(
                'user_id', projection_user_id,
                'update', json_build_object(
                    'schema_version', 1,
                    'event', 'automation_projection_changed',
                    'automation_id', projection_automation_id,
                    'updated_at', projection_updated_at
                )
            )::TEXT
        );
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS automations_projection_change ON memory.automations;
CREATE TRIGGER automations_projection_change
AFTER INSERT OR UPDATE OR DELETE ON memory.automations
FOR EACH ROW EXECUTE FUNCTION memory.publish_automation_projection_change();

DROP TRIGGER IF EXISTS automation_runs_projection_change ON memory.automation_runs;
CREATE TRIGGER automation_runs_projection_change
AFTER INSERT OR DELETE OR UPDATE OF
    status, error, result, attempt_count, coalesced_count,
    available_at, scheduled_for, started_at, completed_at,
    instruction_snapshot, config_snapshot, grants_snapshot,
    trigger_evidence_snapshot, contributing_event_ids, definition_version
ON memory.automation_runs
FOR EACH ROW EXECUTE FUNCTION memory.publish_automation_projection_change();

-- Read state is owned exclusively by chat_session_read_state.
ALTER TABLE memory.automation_runs DROP COLUMN IF EXISTS reviewed_at;

DROP TRIGGER IF EXISTS automation_attempts_projection_change
    ON memory.automation_run_attempts;
CREATE TRIGGER automation_attempts_projection_change
AFTER INSERT OR DELETE OR UPDATE OF
    status, error, memory_status, memory_error, memory_entry_at, completed_at
ON memory.automation_run_attempts
FOR EACH ROW EXECUTE FUNCTION memory.publish_automation_projection_change();

CREATE INDEX IF NOT EXISTS idx_automations_owner_status_next
    ON memory.automations (user_id, status, next_run_at);
CREATE INDEX IF NOT EXISTS idx_automation_runs_owner_created
    ON memory.automation_runs (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_user_automation_page
    ON memory.automations (user_id, created_at, id) WHERE kind = 'user';
CREATE INDEX IF NOT EXISTS idx_automation_run_page
    ON memory.automation_runs (user_id, automation_id, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_automation_runs_due
    ON memory.automation_runs (available_at, created_at)
    WHERE status = 'queued';
DROP INDEX IF EXISTS memory.idx_automation_runs_one_queued;
CREATE UNIQUE INDEX IF NOT EXISTS idx_automation_runs_one_active_scope
    ON memory.automation_runs (
        automation_id,
        (CASE WHEN config_snapshot->>'executor' = 'insight-v1'
            THEN COALESCE(config_snapshot->'insight_scope'->>'date', '')
            ELSE '' END)
    )
    WHERE status IN ('running', 'needs_approval');
DROP INDEX IF EXISTS memory.idx_automation_runs_one_active;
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


def build_local_automation_schema_sql(*, memory_table_schema: str) -> str:
    """Bind RuntimeStore-owned tables to the active local database schema."""
    if not memory_table_schema or "\x00" in memory_table_schema:
        raise ValueError(
            "memory_table_schema must be a non-empty PostgreSQL identifier"
        )
    escaped_schema = memory_table_schema.replace('"', '""')
    quoted_schema = f'"{escaped_schema}"'
    return _AUTOMATION_SCHEMA_SQL_TEMPLATE.replace(
        _MEMORY_TABLE_SCHEMA_TOKEN,
        quoted_schema,
    )


async def ensure_automation_schema(
    conn: Any,
    *,
    memory_table_schema: str,
) -> None:
    """Create the private Automation tables during local schema bootstrap."""
    await conn.execute(
        build_local_automation_schema_sql(memory_table_schema=memory_table_schema)
    )
