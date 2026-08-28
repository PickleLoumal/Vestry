"""Idempotent PostgreSQL schema for the Financial Mission runtime."""

from __future__ import annotations

from typing import Any

FINANCIAL_MISSION_SCHEMA_SQL = r"""
CREATE SCHEMA IF NOT EXISTS memory;

DROP FUNCTION IF EXISTS memory.list_runnable_financial_mission_user_ids(
    TIMESTAMPTZ, INTEGER
);

CREATE TABLE IF NOT EXISTS memory.financial_missions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    ledger_id UUID NOT NULL,
    origin_session_id TEXT,
    create_command_id TEXT NOT NULL,
    create_command_hash TEXT NOT NULL
        CHECK (create_command_hash ~ '^sha256:[0-9a-f]{64}$'),
    objective TEXT NOT NULL
        CHECK (length(btrim(objective)) BETWEEN 1 AND 4000),
    acceptance_clauses JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(acceptance_clauses) = 'array'),
    outcome_evaluation_plan JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(outcome_evaluation_plan) = 'object'),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'blocked', 'completed', 'failed', 'cancelled')),
    -- Non-negativity is enforced by the named constraint added below, which
    -- also covers databases that adopt the column through the ALTER path.
    active_ledger_revision BIGINT,
    token_budget BIGINT CHECK (token_budget IS NULL OR token_budget > 0),
    tokens_used BIGINT NOT NULL DEFAULT 0 CHECK (tokens_used >= 0),
    deadline_at TIMESTAMPTZ,
    version BIGINT NOT NULL DEFAULT 1 CHECK (version > 0),
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, id),
    UNIQUE (user_id, create_command_id),
    CHECK (length(create_command_id) BETWEEN 1 AND 192),
    CHECK ((status = 'completed') = (completed_at IS NOT NULL))
);

ALTER TABLE memory.financial_missions
    ADD COLUMN IF NOT EXISTS active_ledger_revision BIGINT;
ALTER TABLE memory.financial_missions
    DROP CONSTRAINT IF EXISTS financial_missions_active_ledger_revision_non_negative;
ALTER TABLE memory.financial_missions
    ADD CONSTRAINT financial_missions_active_ledger_revision_non_negative
    CHECK (active_ledger_revision IS NULL OR active_ledger_revision >= 0);
ALTER TABLE memory.financial_missions
    DROP CONSTRAINT IF EXISTS financial_missions_snapshot_triplet;
-- Missions used to pin a frozen Ledger copy. The frozen copy is gone; the
-- revision it was captured at is the only part that carried meaning.
DO $block$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'memory'
          AND table_name = 'financial_missions'
          AND column_name = 'active_snapshot_revision'
    ) THEN
        UPDATE memory.financial_missions
        SET active_ledger_revision = active_snapshot_revision
        WHERE active_ledger_revision IS NULL
          AND active_snapshot_revision IS NOT NULL;
    END IF;
END
$block$;
ALTER TABLE memory.financial_missions
    DROP COLUMN IF EXISTS active_snapshot_revision;
ALTER TABLE memory.financial_missions
    DROP COLUMN IF EXISTS active_snapshot_fingerprint;
ALTER TABLE memory.financial_missions
    DROP COLUMN IF EXISTS active_snapshot_id;
ALTER TABLE memory.financial_missions
    DROP COLUMN IF EXISTS snapshot_sync_pending;
ALTER TABLE memory.financial_missions
    DROP COLUMN IF EXISTS max_parallelism;
DROP INDEX IF EXISTS memory.idx_financial_missions_due;
ALTER TABLE memory.financial_missions
    DROP COLUMN IF EXISTS next_evaluation_at;

CREATE TABLE IF NOT EXISTS memory.financial_mission_nodes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    mission_id UUID NOT NULL,
    node_key TEXT NOT NULL CHECK (length(node_key) BETWEEN 1 AND 191),
    kind TEXT NOT NULL CONSTRAINT financial_mission_nodes_kind_allowed
        CHECK (kind IN (
            'research', 'compute', 'compare', 'verify',
            'synthesize', 'evaluate', 'publish', 'monitor'
        )),
    executor TEXT NOT NULL CHECK (length(executor) BETWEEN 1 AND 191),
    title TEXT NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 500),
    instruction TEXT NOT NULL
        CHECK (length(btrim(instruction)) BETWEEN 1 AND 12000),
    spec JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(spec) = 'object'),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')),
    position INTEGER NOT NULL DEFAULT 0 CHECK (position >= 0),
    input_fingerprint TEXT NOT NULL
        CHECK (input_fingerprint ~ '^sha256:[0-9a-f]{64}$'),
    executed_input_fingerprint TEXT
        CHECK (
            executed_input_fingerprint IS NULL
            OR executed_input_fingerprint ~ '^sha256:[0-9a-f]{64}$'
        ),
    -- Non-negativity is enforced by the named constraint added below, which
    -- also covers databases that adopt the column through the ALTER path.
    executed_ledger_revision BIGINT,
    output_fingerprint TEXT
        CHECK (
            output_fingerprint IS NULL
            OR output_fingerprint ~ '^sha256:[0-9a-f]{64}$'
        ),
    last_error JSONB CHECK (
        last_error IS NULL OR jsonb_typeof(last_error) = 'object'
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (mission_id, node_key),
    UNIQUE (user_id, mission_id, id),
    FOREIGN KEY (user_id, mission_id)
        REFERENCES memory.financial_missions (user_id, id)
        ON DELETE CASCADE
);

ALTER TABLE memory.financial_mission_nodes
    DROP COLUMN IF EXISTS attempt_count;

-- Staleness used to be encoded by rewriting input_fingerprint on every Ledger
-- write, which erased the fact that a step had run. The Ledger position a step
-- was computed against now lives in its own column, so identity and freshness
-- are independent. Existing succeeded rows adopt their Mission's pinned
-- revision: they were computed against it.
ALTER TABLE memory.financial_mission_nodes
    ADD COLUMN IF NOT EXISTS executed_ledger_revision BIGINT;
ALTER TABLE memory.financial_mission_nodes
    DROP CONSTRAINT IF EXISTS financial_mission_nodes_executed_revision_non_negative;
ALTER TABLE memory.financial_mission_nodes
    ADD CONSTRAINT financial_mission_nodes_executed_revision_non_negative
    CHECK (executed_ledger_revision IS NULL OR executed_ledger_revision >= 0);
UPDATE memory.financial_mission_nodes AS node
SET executed_ledger_revision = mission.active_ledger_revision
FROM memory.financial_missions AS mission
WHERE mission.user_id = node.user_id
  AND mission.id = node.mission_id
  AND node.status = 'succeeded'
  AND node.executed_input_fingerprint IS NOT NULL
  AND node.executed_ledger_revision IS NULL;

-- 'capture_snapshot' steps froze a Ledger copy that no longer exists; the
-- surviving intent of such a step is an ordinary read.
UPDATE memory.financial_mission_nodes
SET kind = 'research', updated_at = NOW()
WHERE kind = 'capture_snapshot';
ALTER TABLE memory.financial_mission_nodes
    DROP CONSTRAINT IF EXISTS financial_mission_nodes_kind_check;
DO $block$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'financial_mission_nodes_kind_allowed'
          AND conrelid = 'memory.financial_mission_nodes'::regclass
    ) THEN
        ALTER TABLE memory.financial_mission_nodes
            ADD CONSTRAINT financial_mission_nodes_kind_allowed CHECK (kind IN (
                'research', 'compute', 'compare', 'verify',
                'synthesize', 'evaluate', 'publish', 'monitor'
            ));
    END IF;
END
$block$;

CREATE TABLE IF NOT EXISTS memory.financial_mission_edges (
    user_id TEXT NOT NULL,
    mission_id UUID NOT NULL,
    prerequisite_node_id UUID NOT NULL,
    dependent_node_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (mission_id, prerequisite_node_id, dependent_node_id),
    FOREIGN KEY (user_id, mission_id)
        REFERENCES memory.financial_missions (user_id, id)
        ON DELETE CASCADE,
    FOREIGN KEY (user_id, mission_id, prerequisite_node_id)
        REFERENCES memory.financial_mission_nodes (user_id, mission_id, id)
        ON DELETE CASCADE,
    FOREIGN KEY (user_id, mission_id, dependent_node_id)
        REFERENCES memory.financial_mission_nodes (user_id, mission_id, id)
        ON DELETE CASCADE,
    CHECK (prerequisite_node_id <> dependent_node_id)
);

DO $block$
BEGIN
    IF to_regclass('memory.financial_mission_attempts') IS NOT NULL THEN
        UPDATE memory.financial_mission_nodes
        SET status = 'pending', updated_at = NOW()
        WHERE status = 'running';
        EXECUTE 'DROP TABLE memory.financial_mission_attempts CASCADE';
    END IF;
END
$block$;

CREATE TABLE IF NOT EXISTS memory.financial_mission_resources (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    mission_id UUID NOT NULL,
    node_id UUID,
    kind TEXT NOT NULL CHECK (kind IN (
        'decision', 'finding', 'evidence_link', 'artifact', 'deliverable'
    )),
    resource_key TEXT NOT NULL CHECK (length(resource_key) BETWEEN 1 AND 191),
    payload JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    content_hash TEXT NOT NULL
        CHECK (content_hash ~ '^sha256:[0-9a-f]{64}$'),
    created_version BIGINT NOT NULL CHECK (created_version > 0),
    updated_version BIGINT NOT NULL CHECK (updated_version >= created_version),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (mission_id, kind, resource_key),
    FOREIGN KEY (user_id, mission_id)
        REFERENCES memory.financial_missions (user_id, id)
        ON DELETE CASCADE,
    FOREIGN KEY (user_id, mission_id, node_id)
        REFERENCES memory.financial_mission_nodes (user_id, mission_id, id)
        ON DELETE CASCADE
);

ALTER TABLE memory.financial_mission_resources
    DROP COLUMN IF EXISTS attempt_id;

CREATE TABLE IF NOT EXISTS memory.financial_mission_events (
    global_seq BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL,
    mission_id UUID NOT NULL,
    seq BIGINT NOT NULL CHECK (seq > 0),
    event_type TEXT NOT NULL
        CHECK (event_type ~ '^[a-z][a-z0-9_]{0,95}$'),
    command_id TEXT NOT NULL CHECK (length(command_id) BETWEEN 1 AND 192),
    command_hash TEXT NOT NULL
        CHECK (command_hash ~ '^sha256:[0-9a-f]{64}$'),
    payload JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (mission_id, seq),
    UNIQUE (user_id, mission_id, command_id),
    FOREIGN KEY (user_id, mission_id)
        REFERENCES memory.financial_missions (user_id, id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_financial_missions_owner_status_updated
    ON memory.financial_missions (user_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_financial_missions_origin_session
    ON memory.financial_missions (user_id, origin_session_id, updated_at DESC)
    WHERE origin_session_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_financial_mission_nodes_order
    ON memory.financial_mission_nodes (user_id, mission_id, position, node_key);
CREATE UNIQUE INDEX IF NOT EXISTS idx_financial_mission_nodes_one_running
    ON memory.financial_mission_nodes (mission_id)
    WHERE status = 'running';
CREATE INDEX IF NOT EXISTS idx_financial_mission_edges_dependent
    ON memory.financial_mission_edges (user_id, mission_id, dependent_node_id);
CREATE INDEX IF NOT EXISTS idx_financial_mission_resources_node
    ON memory.financial_mission_resources (
        user_id, mission_id, node_id, kind, resource_key
    );
CREATE INDEX IF NOT EXISTS idx_financial_mission_events_after_seq
    ON memory.financial_mission_events (user_id, mission_id, seq);
CREATE INDEX IF NOT EXISTS idx_financial_mission_events_owner_global
    ON memory.financial_mission_events (user_id, global_seq);

CREATE OR REPLACE FUNCTION memory.enforce_financial_mission_edge_acyclic()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = memory, pg_temp
AS $function$
BEGIN
    IF EXISTS (
        WITH RECURSIVE descendants(node_id) AS (
            SELECT NEW.dependent_node_id
            UNION
            SELECT edge.dependent_node_id
            FROM memory.financial_mission_edges AS edge
            JOIN descendants
              ON edge.prerequisite_node_id = descendants.node_id
            WHERE edge.user_id = NEW.user_id
              AND edge.mission_id = NEW.mission_id
        )
        SELECT 1
        FROM descendants
        WHERE node_id = NEW.prerequisite_node_id
    ) THEN
        RAISE EXCEPTION 'financial mission graph must be acyclic'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$function$;

DROP TRIGGER IF EXISTS financial_mission_edges_acyclic
    ON memory.financial_mission_edges;
CREATE CONSTRAINT TRIGGER financial_mission_edges_acyclic
AFTER INSERT OR UPDATE OF prerequisite_node_id, dependent_node_id, mission_id
ON memory.financial_mission_edges
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION memory.enforce_financial_mission_edge_acyclic();

CREATE OR REPLACE FUNCTION memory.enforce_financial_mission_event_append_only()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $function$
BEGIN
    IF TG_OP = 'DELETE' AND pg_trigger_depth() > 1 THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'financial mission events are append-only';
END
$function$;

DROP TRIGGER IF EXISTS financial_mission_events_append_only
    ON memory.financial_mission_events;
CREATE TRIGGER financial_mission_events_append_only
BEFORE UPDATE OR DELETE ON memory.financial_mission_events
FOR EACH ROW EXECUTE FUNCTION memory.enforce_financial_mission_event_append_only();

DROP TRIGGER IF EXISTS financial_mission_events_notify
    ON memory.financial_mission_events;
DROP FUNCTION IF EXISTS memory.publish_financial_mission_event();

ALTER TABLE memory.financial_missions ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.financial_mission_nodes ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.financial_mission_edges ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.financial_mission_resources ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.financial_mission_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS financial_missions_owner_all
    ON memory.financial_missions;
CREATE POLICY financial_missions_owner_all ON memory.financial_missions
FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));

DROP POLICY IF EXISTS financial_mission_nodes_owner_all
    ON memory.financial_mission_nodes;
CREATE POLICY financial_mission_nodes_owner_all
    ON memory.financial_mission_nodes
FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));

DROP POLICY IF EXISTS financial_mission_edges_owner_all
    ON memory.financial_mission_edges;
CREATE POLICY financial_mission_edges_owner_all
    ON memory.financial_mission_edges
FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));

DROP POLICY IF EXISTS financial_mission_resources_owner_all
    ON memory.financial_mission_resources;
CREATE POLICY financial_mission_resources_owner_all
    ON memory.financial_mission_resources
FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));

DROP POLICY IF EXISTS financial_mission_events_owner_all
    ON memory.financial_mission_events;
CREATE POLICY financial_mission_events_owner_all
    ON memory.financial_mission_events
FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));

DO $block$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vestry_memory') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON
            memory.financial_missions,
            memory.financial_mission_nodes,
            memory.financial_mission_edges,
            memory.financial_mission_resources
            TO vestry_memory;
        REVOKE UPDATE, DELETE ON memory.financial_mission_events
            FROM vestry_memory;
        GRANT SELECT, INSERT ON memory.financial_mission_events
            TO vestry_memory;
        GRANT USAGE, SELECT ON SEQUENCE
            memory.financial_mission_events_global_seq_seq TO vestry_memory;
    END IF;
END
$block$;
"""


async def ensure_financial_mission_schema(conn: Any) -> None:
    """Install the Mission schema during local/desktop bootstrap."""

    await conn.execute(FINANCIAL_MISSION_SCHEMA_SQL)


__all__ = ["FINANCIAL_MISSION_SCHEMA_SQL", "ensure_financial_mission_schema"]
