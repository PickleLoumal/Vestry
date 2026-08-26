-- Hard-cut the removed quant_get_goals Automation capability to the canonical
-- Goal V2 portfolio read. There is intentionally no runtime alias or fallback.

SET search_path = memory, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '10min';

CREATE TABLE IF NOT EXISTS chat_schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- vestry-goal-automation-capability-hardcut:core:start
CREATE FUNCTION pg_temp.hardcut_goal_automation_config(config JSONB)
RETURNS JSONB
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE
        WHEN COALESCE(config->'enabled_tool_names', '[]'::jsonb)
             ? 'quant_get_goals'
        THEN jsonb_set(
            config,
            '{enabled_tool_names}',
            (
                SELECT COALESCE(
                    jsonb_agg(to_jsonb(name) ORDER BY first_position),
                    '[]'::jsonb
                )
                FROM (
                    SELECT
                        CASE
                            WHEN item.name = 'quant_get_goals'
                            THEN 'goal_portfolio_read'
                            ELSE item.name
                        END AS name,
                        MIN(item.position) AS first_position
                    FROM jsonb_array_elements_text(
                        COALESCE(config->'enabled_tool_names', '[]'::jsonb)
                    ) WITH ORDINALITY AS item(name, position)
                    GROUP BY CASE
                        WHEN item.name = 'quant_get_goals'
                        THEN 'goal_portfolio_read'
                        ELSE item.name
                    END
                ) AS canonical
            ),
            TRUE
        )
        ELSE config
    END
$$;

CREATE FUNCTION pg_temp.drop_retired_goal_read_grant(grants JSONB)
RETURNS JSONB
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT COALESCE(jsonb_agg(grant_item ORDER BY position), '[]'::jsonb)
    FROM jsonb_array_elements(COALESCE(grants, '[]'::jsonb))
         WITH ORDINALITY AS item(grant_item, position)
    WHERE grant_item->>'tool_name' IS DISTINCT FROM 'quant_get_goals'
$$;

-- A queued run has not acquired a worker lease, so its immutable execution
-- snapshot can be upgraded safely. Running or approval-blocked runs retain the
-- exact frontier they started with.
UPDATE memory.automation_runs
SET config_snapshot = pg_temp.hardcut_goal_automation_config(config_snapshot),
    grants_snapshot = pg_temp.drop_retired_goal_read_grant(grants_snapshot),
    updated_at = NOW()
WHERE status = 'queued'
  AND (
      COALESCE(config_snapshot->'enabled_tool_names', '[]'::jsonb)
          ? 'quant_get_goals'
      OR EXISTS (
          SELECT 1
          FROM jsonb_array_elements(
              COALESCE(grants_snapshot, '[]'::jsonb)
          ) AS grant_record
          WHERE grant_record->>'tool_name' = 'quant_get_goals'
      )
  );

UPDATE memory.automations
SET execution_config = pg_temp.hardcut_goal_automation_config(execution_config),
    grants = pg_temp.drop_retired_goal_read_grant(grants),
    version = version + 1,
    updated_at = NOW()
WHERE COALESCE(execution_config->'enabled_tool_names', '[]'::jsonb)
          ? 'quant_get_goals'
   OR EXISTS (
       SELECT 1
       FROM jsonb_array_elements(COALESCE(grants, '[]'::jsonb)) AS grant_record
       WHERE grant_record->>'tool_name' = 'quant_get_goals'
   );
-- vestry-goal-automation-capability-hardcut:core:end

INSERT INTO chat_schema_migrations (name)
VALUES ('20260822-goal-automation-capability-hardcut-v1')
ON CONFLICT (name) DO NOTHING;
