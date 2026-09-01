-- Hard-cut the DeepSeek Flash product profile to the multimodal Vision model.
--
-- Retired ids appear only as migration inputs. Runtime catalogs do not retain
-- aliases, and immutable or in-flight execution history is left untouched.

SET search_path = memory, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '10min';

CREATE TABLE IF NOT EXISTS chat_schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- vestry-deepseek-flash-vision-hardcut:core:start
CREATE OR REPLACE FUNCTION pg_temp.deepseek_flash_vision_mode(value TEXT)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE value
        WHEN 'deepseek-v4-flash-effort-none'
            THEN 'deepseek-v4-flash-vision-exp-effort-low'
        WHEN 'deepseek-v4-flash-effort-minimal'
            THEN 'deepseek-v4-flash-vision-exp-effort-low'
        WHEN 'deepseek-v4-flash-effort-low'
            THEN 'deepseek-v4-flash-vision-exp-effort-low'
        WHEN 'deepseek-v4-flash-effort-medium'
            THEN 'deepseek-v4-flash-vision-exp-effort-high'
        WHEN 'deepseek-v4-flash-effort-high'
            THEN 'deepseek-v4-flash-vision-exp-effort-high'
        WHEN 'deepseek-v4-flash-effort-xhigh'
            THEN 'deepseek-v4-flash-vision-exp-effort-high'
        WHEN 'deepseek-v4-flash-effort-max'
            THEN 'deepseek-v4-flash-vision-exp-effort-max'
        ELSE NULL
    END
$$;

CREATE OR REPLACE FUNCTION pg_temp.deepseek_flash_vision_effort(value TEXT)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE lower(btrim(value))
        WHEN 'none' THEN 'low'
        WHEN 'minimal' THEN 'low'
        WHEN 'low' THEN 'low'
        WHEN 'medium' THEN 'high'
        WHEN 'high' THEN 'high'
        WHEN 'xhigh' THEN 'high'
        WHEN 'max' THEN 'max'
        ELSE NULL
    END
$$;

CREATE OR REPLACE FUNCTION pg_temp.deepseek_flash_vision_config(config JSONB)
RETURNS JSONB
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    options JSONB := CASE
        WHEN jsonb_typeof(config->'options') = 'object' THEN config->'options'
        ELSE '{}'::jsonb
    END;
    mode TEXT := pg_temp.deepseek_flash_vision_mode(
        config #>> '{options,mode}'
    );
    effort TEXT;
BEGIN
    IF jsonb_typeof(config) IS DISTINCT FROM 'object' THEN
        RETURN NULL;
    END IF;
    IF mode IS NULL
       AND config->>'provider' = 'deepseek'
       AND config->>'model' = 'deepseek-v4-flash' THEN
        effort := COALESCE(
            pg_temp.deepseek_flash_vision_effort(
                options->>'reasoning_effort'
            ),
            'high'
        );
        mode := 'deepseek-v4-flash-vision-exp-effort-' || effort;
    END IF;
    IF mode IS NULL THEN
        RETURN NULL;
    END IF;
    RETURN (config - 'provider' - 'model' - 'options')
        || jsonb_build_object(
            'provider', 'deepseek',
            'model', 'deepseek-v4-flash-vision-exp',
            'options', (options - 'thinking' - 'reasoning_effort' - 'mode')
                || jsonb_build_object('mode', mode)
        );
END
$$;

UPDATE chat_thread_metadata
SET metadata = metadata || jsonb_build_object(
        'modelProvider', 'deepseek',
        'model', 'deepseek-v4-flash-vision-exp',
        'modelProfileId', COALESCE(
            pg_temp.deepseek_flash_vision_mode(metadata->>'modelProfileId'),
            'deepseek-v4-flash-vision-exp-effort-' || COALESCE(
                pg_temp.deepseek_flash_vision_effort(
                    metadata->>'reasoningEffort'
                ),
                'high'
            )
        ),
        'reasoningEffort', split_part(
            COALESCE(
                pg_temp.deepseek_flash_vision_mode(
                    metadata->>'modelProfileId'
                ),
                'deepseek-v4-flash-vision-exp-effort-' || COALESCE(
                    pg_temp.deepseek_flash_vision_effort(
                        metadata->>'reasoningEffort'
                    ),
                    'high'
                )
            ),
            '-effort-',
            2
        )
    ),
    updated_at = NOW()
WHERE pg_temp.deepseek_flash_vision_mode(metadata->>'modelProfileId') IS NOT NULL
   OR (
       metadata->>'modelProvider' = 'deepseek'
       AND metadata->>'model' = 'deepseek-v4-flash'
   );

UPDATE rag_user_model_preferences
SET payload = jsonb_set(
        payload,
        '{slots}',
        (
            SELECT jsonb_object_agg(
                slot_name,
                CASE
                    WHEN pg_temp.deepseek_flash_vision_mode(slot->>'mode')
                            IS NOT NULL
                      OR (
                          slot->>'provider' = 'deepseek'
                          AND slot->>'model' = 'deepseek-v4-flash'
                      )
                        THEN (slot - 'provider' - 'model' - 'mode')
                            || jsonb_build_object(
                                'provider', 'deepseek',
                                'model', 'deepseek-v4-flash-vision-exp',
                                'mode', COALESCE(
                                    pg_temp.deepseek_flash_vision_mode(
                                        slot->>'mode'
                                    ),
                                    'deepseek-v4-flash-vision-exp-effort-high'
                                )
                            )
                    ELSE slot
                END
            )
            FROM jsonb_each(payload->'slots') AS entry(slot_name, slot)
        ),
        FALSE
    ),
    updated_at = NOW()
WHERE jsonb_typeof(payload->'slots') = 'object'
  AND EXISTS (
      SELECT 1
      FROM jsonb_each(payload->'slots') AS entry(slot_name, slot)
      WHERE pg_temp.deepseek_flash_vision_mode(slot->>'mode') IS NOT NULL
         OR (
             slot->>'provider' = 'deepseek'
             AND slot->>'model' = 'deepseek-v4-flash'
         )
  );

UPDATE automations
SET execution_config = pg_temp.deepseek_flash_vision_config(execution_config),
    updated_at = NOW()
WHERE status IN ('active', 'paused')
  AND pg_temp.deepseek_flash_vision_config(execution_config) IS NOT NULL
  AND pg_temp.deepseek_flash_vision_config(execution_config)
        IS DISTINCT FROM execution_config;

UPDATE automation_runs
SET config_snapshot = pg_temp.deepseek_flash_vision_config(config_snapshot),
    updated_at = NOW()
WHERE status = 'queued'
  AND pg_temp.deepseek_flash_vision_config(config_snapshot) IS NOT NULL
  AND pg_temp.deepseek_flash_vision_config(config_snapshot)
        IS DISTINCT FROM config_snapshot;
-- vestry-deepseek-flash-vision-hardcut:core:end

INSERT INTO chat_schema_migrations (name)
VALUES ('20260901-deepseek-flash-vision-hardcut-v1')
ON CONFLICT (name) DO NOTHING;
