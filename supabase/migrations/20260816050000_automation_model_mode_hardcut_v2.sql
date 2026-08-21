-- Canonicalize every live Automation model selection before strict dispatch.
--
-- Completed definitions and terminal run snapshots are immutable audit
-- history. Definitions that can run again and queued snapshots are rewritten
-- before the strict scheduler starts. In-flight snapshots remain immutable;
-- the exact Automation attempt identity is closed through 040000's canonical
-- failed-chat lifecycle contract when its persisted model contract is invalid
-- or retired.

SET search_path = memory, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '10min';

CREATE TABLE IF NOT EXISTS chat_schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- vestry-automation-model-mode-hardcut:core:start
CREATE TEMP TABLE vestry_automation_model_modes (
    mode TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    effective_effort TEXT NOT NULL,
    is_default BOOLEAN NOT NULL,
    UNIQUE (provider, model, effective_effort)
) ON COMMIT DROP;

INSERT INTO vestry_automation_model_modes (
    mode,
    provider,
    model,
    effective_effort,
    is_default
) VALUES
    ('fast', 'xai', 'grok-4.3-latest', 'none', FALSE),
    ('reasoning', 'xai', 'grok-4.3-latest', 'high', TRUE),
    ('gemini', 'gemini', 'gemini-3.5-flash', 'none', FALSE),
    ('gemini-thinking', 'gemini', 'gemini-3.5-flash', 'high', TRUE),
    ('glm-5.2-effort-none', 'glm', 'glm-5.2', 'none', FALSE),
    ('glm-5.2-effort-high', 'glm', 'glm-5.2', 'high', TRUE),
    ('glm-5.2-effort-max', 'glm', 'glm-5.2', 'max', FALSE),
    ('glm-5.1', 'glm', 'glm-5.1', 'none', FALSE),
    ('glm-5.1-thinking', 'glm', 'glm-5.1', 'high', TRUE),
    ('glm-4.7-flash', 'glm', 'glm-4.7-flash', 'none', TRUE),
    ('glm-4.7-flashx', 'glm', 'glm-4.7-flashx', 'none', TRUE),
    (
        'deepseek-v4-flash-effort-low',
        'deepseek',
        'deepseek-v4-flash',
        'low',
        FALSE
    ),
    (
        'deepseek-v4-flash-effort-high',
        'deepseek',
        'deepseek-v4-flash',
        'high',
        TRUE
    ),
    (
        'deepseek-v4-flash-effort-max',
        'deepseek',
        'deepseek-v4-flash',
        'max',
        FALSE
    ),
    ('qwen3.6-27b', 'qwen', 'Qwen3.6-27B', 'none', FALSE),
    (
        'qwen3.6-27b-thinking',
        'qwen',
        'Qwen3.6-27B',
        'high',
        TRUE
    ),
    (
        'deepseek-v4-pro-effort-low',
        'deepseek',
        'deepseek-v4-pro',
        'low',
        FALSE
    ),
    (
        'deepseek-v4-pro-effort-high',
        'deepseek',
        'deepseek-v4-pro',
        'high',
        TRUE
    ),
    (
        'deepseek-v4-pro-effort-max',
        'deepseek',
        'deepseek-v4-pro',
        'max',
        FALSE
    );

CREATE TEMP TABLE vestry_automation_model_mode_aliases (
    legacy_mode TEXT PRIMARY KEY,
    canonical_mode TEXT NOT NULL REFERENCES vestry_automation_model_modes(mode)
) ON COMMIT DROP;

INSERT INTO vestry_automation_model_mode_aliases (
    legacy_mode,
    canonical_mode
) VALUES
    ('glm', 'glm-5.2-effort-none'),
    ('glm-thinking', 'glm-5.2-effort-high'),
    ('glm-thinking-max', 'glm-5.2-effort-max'),
    ('glm-effort-none', 'glm-5.2-effort-none'),
    ('glm-effort-minimal', 'glm-5.2-effort-none'),
    ('glm-effort-low', 'glm-5.2-effort-high'),
    ('glm-effort-medium', 'glm-5.2-effort-high'),
    ('glm-effort-high', 'glm-5.2-effort-high'),
    ('glm-effort-xhigh', 'glm-5.2-effort-max'),
    ('glm-effort-max', 'glm-5.2-effort-max'),
    ('glm-5.2-effort-minimal', 'glm-5.2-effort-none'),
    ('glm-5.2-effort-low', 'glm-5.2-effort-high'),
    ('glm-5.2-effort-medium', 'glm-5.2-effort-high'),
    ('glm-5.2-effort-xhigh', 'glm-5.2-effort-max'),
    (
        'deepseek-v4-flash-effort-none',
        'deepseek-v4-flash-effort-low'
    ),
    (
        'deepseek-v4-flash-effort-minimal',
        'deepseek-v4-flash-effort-low'
    ),
    (
        'deepseek-v4-flash-effort-medium',
        'deepseek-v4-flash-effort-high'
    ),
    (
        'deepseek-v4-flash-effort-xhigh',
        'deepseek-v4-flash-effort-high'
    ),
    ('deepseek-v4-pro-effort-none', 'deepseek-v4-pro-effort-low'),
    ('deepseek-v4-pro-effort-minimal', 'deepseek-v4-pro-effort-low'),
    ('deepseek-v4-pro-effort-medium', 'deepseek-v4-pro-effort-high'),
    ('deepseek-v4-pro-effort-xhigh', 'deepseek-v4-pro-effort-high');

DO $defaults$
BEGIN
    IF EXISTS (
        SELECT provider, model
        FROM vestry_automation_model_modes
        GROUP BY provider, model
        HAVING COUNT(*) FILTER (WHERE is_default) <> 1
    ) THEN
        RAISE EXCEPTION
            'automation model manifest must define one default per provider/model';
    END IF;
END
$defaults$;

CREATE OR REPLACE FUNCTION pg_temp.canonical_automation_model_config(
    config JSONB
)
RETURNS JSONB
LANGUAGE plpgsql
STABLE
AS $canonical$
DECLARE
    options JSONB := CASE
        WHEN jsonb_typeof(config->'options') = 'object' THEN config->'options'
        ELSE '{}'::jsonb
    END;
    requested_provider TEXT := NULLIF(btrim(config->>'provider'), '');
    requested_model TEXT := NULLIF(btrim(config->>'model'), '');
    requested_mode TEXT := NULLIF(btrim(config #>> '{options,mode}'), '');
    requested_effort TEXT;
    selected vestry_automation_model_modes%ROWTYPE;
BEGIN
    IF jsonb_typeof(config) IS DISTINCT FROM 'object' THEN
        RETURN NULL;
    END IF;
    IF config ? 'options'
       AND jsonb_typeof(config->'options') IS DISTINCT FROM 'object' THEN
        RETURN NULL;
    END IF;
    IF options ? 'mode' THEN
        IF jsonb_typeof(options->'mode') IS DISTINCT FROM 'string'
           OR requested_mode IS NULL THEN
            RETURN NULL;
        END IF;
        -- A persisted mode is the sole authority. Historical non-string
        -- duplicate bindings are discarded; string bindings must still agree.
        IF config ? 'provider'
           AND jsonb_typeof(config->'provider') IS DISTINCT FROM 'string' THEN
            requested_provider := NULL;
        END IF;
        IF config ? 'model'
           AND jsonb_typeof(config->'model') IS DISTINCT FROM 'string' THEN
            requested_model := NULL;
        END IF;
        requested_mode := COALESCE(
            (
                SELECT canonical_mode
                FROM vestry_automation_model_mode_aliases
                WHERE legacy_mode = requested_mode
            ),
            requested_mode
        );
        SELECT * INTO selected
        FROM vestry_automation_model_modes
        WHERE mode = requested_mode;
    ELSE
        IF config ? 'provider'
           AND jsonb_typeof(config->'provider') NOT IN ('string', 'null') THEN
            RETURN NULL;
        END IF;
        IF config ? 'model'
           AND jsonb_typeof(config->'model') NOT IN ('string', 'null') THEN
            RETURN NULL;
        END IF;
        IF options ? 'reasoning_effort'
           AND jsonb_typeof(options->'reasoning_effort')
                NOT IN ('string', 'null') THEN
            RETURN NULL;
        END IF;
        IF options ? 'thinking'
           AND jsonb_typeof(options->'thinking') NOT IN ('boolean', 'null') THEN
            RETURN NULL;
        END IF;

        IF requested_provider IS NULL AND requested_model IS NULL THEN
            requested_provider := 'glm';
            requested_model := 'glm-5.2';
        ELSIF requested_provider IS NULL THEN
            SELECT MIN(provider) INTO requested_provider
            FROM vestry_automation_model_modes
            WHERE model = requested_model
            HAVING COUNT(DISTINCT provider) = 1;
            IF requested_provider IS NULL THEN
                RETURN NULL;
            END IF;
        ELSIF requested_model IS NULL THEN
            SELECT MIN(model) INTO requested_model
            FROM vestry_automation_model_modes
            WHERE provider = requested_provider
            HAVING COUNT(DISTINCT model) = 1;
            IF requested_model IS NULL THEN
                RETURN NULL;
            END IF;
        END IF;

        IF requested_provider IS NULL THEN
            RETURN NULL;
        END IF;

        IF options ? 'reasoning_effort' THEN
            requested_effort := NULLIF(
                lower(btrim(options->>'reasoning_effort')),
                ''
            );
        ELSIF options->'thinking' = 'false'::jsonb THEN
            requested_effort := 'none';
        ELSIF options->'thinking' = 'true'::jsonb THEN
            requested_effort := 'high';
        ELSE
            SELECT * INTO selected
            FROM vestry_automation_model_modes
            WHERE provider = requested_provider
              AND model = requested_model
              AND is_default;
        END IF;

        IF selected.mode IS NULL AND requested_effort IS NULL THEN
            SELECT * INTO selected
            FROM vestry_automation_model_modes
            WHERE provider = requested_provider
              AND model = requested_model
              AND is_default;
        ELSIF selected.mode IS NULL THEN
            IF requested_provider = 'glm' THEN
                requested_effort := CASE requested_effort
                    WHEN 'minimal' THEN 'none'
                    WHEN 'low' THEN 'high'
                    WHEN 'medium' THEN 'high'
                    WHEN 'xhigh' THEN 'max'
                    ELSE requested_effort
                END;
            ELSIF requested_provider = 'deepseek' THEN
                requested_effort := CASE requested_effort
                    WHEN 'none' THEN 'low'
                    WHEN 'minimal' THEN 'low'
                    WHEN 'medium' THEN 'high'
                    WHEN 'xhigh' THEN 'high'
                    ELSE requested_effort
                END;
            END IF;
            SELECT * INTO selected
            FROM vestry_automation_model_modes
            WHERE provider = requested_provider
              AND model = requested_model
              AND effective_effort = requested_effort;
        END IF;
    END IF;

    IF selected.mode IS NULL
       OR (
           requested_provider IS NOT NULL
           AND requested_provider <> selected.provider
       )
       OR (
           requested_model IS NOT NULL
           AND requested_model <> selected.model
       ) THEN
        RETURN NULL;
    END IF;

    options := (options - 'thinking' - 'reasoning_effort')
        || jsonb_build_object('mode', selected.mode);
    RETURN (config - 'provider' - 'model' - 'options')
        || jsonb_build_object(
            'provider', selected.provider,
            'model', selected.model,
            'options', options
        );
END
$canonical$;

CREATE TEMP TABLE vestry_invalid_automation_model_definitions (
    id UUID PRIMARY KEY
) ON COMMIT DROP;

INSERT INTO vestry_invalid_automation_model_definitions (id)
SELECT id
FROM automations
WHERE status IN ('active', 'paused')
  AND pg_temp.canonical_automation_model_config(execution_config) IS NULL;

CREATE TEMP TABLE vestry_invalid_automation_model_runs (
    id UUID PRIMARY KEY
) ON COMMIT DROP;

INSERT INTO vestry_invalid_automation_model_runs (id)
SELECT id
FROM automation_runs
WHERE status IN ('queued', 'running', 'needs_approval')
  AND pg_temp.canonical_automation_model_config(config_snapshot) IS NULL;

UPDATE automations
SET execution_config = pg_temp.canonical_automation_model_config(execution_config),
    updated_at = NOW()
WHERE status IN ('active', 'paused')
  AND pg_temp.canonical_automation_model_config(execution_config) IS NOT NULL
  AND pg_temp.canonical_automation_model_config(execution_config)
        IS DISTINCT FROM execution_config;

UPDATE automation_runs
SET config_snapshot = pg_temp.canonical_automation_model_config(config_snapshot),
    updated_at = NOW()
WHERE status = 'queued'
  AND pg_temp.canonical_automation_model_config(config_snapshot) IS NOT NULL
  AND pg_temp.canonical_automation_model_config(config_snapshot)
        IS DISTINCT FROM config_snapshot;

UPDATE automations AS definition
SET status = 'paused',
    pause_reason = 'AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2',
    updated_at = NOW()
FROM vestry_invalid_automation_model_definitions AS invalid
WHERE definition.id = invalid.id;

CREATE TEMP TABLE vestry_retired_automation_model_mode_runs (
    id UUID PRIMARY KEY
) ON COMMIT DROP;

INSERT INTO vestry_retired_automation_model_mode_runs (id)
SELECT id
FROM automation_runs
WHERE status IN ('running', 'needs_approval')
  AND pg_temp.canonical_automation_model_config(config_snapshot) IS NOT NULL
  AND pg_temp.canonical_automation_model_config(config_snapshot)
        IS DISTINCT FROM config_snapshot;

-- The 040000 provider cutover installs the one migration-only closure for a
-- failed durable chat run.  This migration owns only the Automation-specific
-- authority selection and failure semantics; the shared procedure atomically
-- retires every private frontier, permission, chat turn, protocol record and
-- Automation attempt represented by these exact identities.
CREATE TEMP TABLE vestry_chat_failure_runs (
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    PRIMARY KEY (user_id, session_id, run_id)
) ON COMMIT DROP;

INSERT INTO vestry_chat_failure_runs (user_id, session_id, run_id)
SELECT DISTINCT attempt.user_id, attempt.session_id, attempt.chat_run_id
FROM vestry_invalid_automation_model_runs AS invalid
JOIN automation_runs AS run
  ON run.id = invalid.id
JOIN automation_run_attempts AS attempt
  ON attempt.run_id = run.id
 AND attempt.user_id = run.user_id
WHERE run.status IN ('running', 'needs_approval')
  AND attempt.status IN ('running', 'needs_approval');

CALL vestry_close_failed_chat_runs_v2(
    'AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2',
    'This Automation turn cannot resume because its persisted model configuration is invalid.',
    '20260816-automation-model-mode-hardcut-v2',
    'invalid_model_configuration'
);

-- Queued runs have no chat lifecycle.  This also fails a corrupted live run
-- that has no active attempt identity for the shared closure to own.
UPDATE automation_runs AS run
SET status = 'failed',
    error = 'AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2',
    lease_owner = NULL,
    lease_expires_at = NULL,
    completed_at = COALESCE(completed_at, NOW()),
    updated_at = NOW()
FROM vestry_invalid_automation_model_runs AS invalid
WHERE run.id = invalid.id
  AND run.status IN ('queued', 'running', 'needs_approval');

TRUNCATE vestry_chat_failure_runs;

INSERT INTO vestry_chat_failure_runs (user_id, session_id, run_id)
SELECT DISTINCT attempt.user_id, attempt.session_id, attempt.chat_run_id
FROM vestry_retired_automation_model_mode_runs AS retired
JOIN automation_runs AS run
  ON run.id = retired.id
JOIN automation_run_attempts AS attempt
  ON attempt.run_id = run.id
 AND attempt.user_id = run.user_id
WHERE run.status IN ('running', 'needs_approval')
  AND attempt.status IN ('running', 'needs_approval');

CALL vestry_close_failed_chat_runs_v2(
    'AUTOMATION_MODEL_MODE_CONTRACT_RETIRED_V2',
    'This Automation turn cannot resume because its persisted model configuration uses a retired model contract.',
    '20260816-automation-model-mode-hardcut-v2',
    'model_mode_contract_retired'
);

UPDATE automation_runs AS run
SET status = 'failed',
    error = 'AUTOMATION_MODEL_MODE_CONTRACT_RETIRED_V2',
    lease_owner = NULL,
    lease_expires_at = NULL,
    completed_at = COALESCE(completed_at, NOW()),
    updated_at = NOW()
FROM vestry_retired_automation_model_mode_runs AS retired
WHERE run.id = retired.id
  AND run.status IN ('running', 'needs_approval');

DROP TABLE vestry_chat_failure_runs;
DROP PROCEDURE vestry_close_failed_chat_runs_v2(TEXT, TEXT, TEXT, TEXT);
-- vestry-automation-model-mode-hardcut:core:end

INSERT INTO chat_schema_migrations (name)
VALUES ('20260816-automation-model-mode-hardcut-v2')
ON CONFLICT (name) DO NOTHING;
