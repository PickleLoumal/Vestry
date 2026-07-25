-- One-way upgrade from the removed Dream write tool to the canonical workflow.

BEGIN;

CREATE FUNCTION pg_temp.migrate_dream_tool_config(config JSONB)
RETURNS JSONB
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE
        WHEN COALESCE(config->'enabled_tool_names', '[]'::jsonb)
             ? 'dream_profile_write'
        THEN jsonb_set(
            config,
            '{enabled_tool_names}',
            (
                SELECT COALESCE(jsonb_agg(name ORDER BY first_position), '[]'::jsonb)
                FROM (
                    SELECT name, MIN(position) AS first_position
                    FROM jsonb_array_elements_text(
                        (
                            COALESCE(config->'enabled_tool_names', '[]'::jsonb)
                            - 'dream_profile_write'
                        ) || '[
                            "dream_profile_snapshot_read",
                            "dream_profile_commit"
                        ]'::jsonb
                    ) WITH ORDINALITY AS item(name, position)
                    GROUP BY name
                ) AS deduplicated
            ),
            TRUE
        )
        ELSE config
    END
$$;

CREATE FUNCTION pg_temp.migrate_dream_tool_grants(grants JSONB)
RETURNS JSONB
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT COALESCE(
        jsonb_agg(
            CASE
                WHEN grant_item->>'tool_name' = 'dream_profile_write'
                THEN jsonb_set(
                    grant_item,
                    '{tool_name}',
                    '"dream_profile_commit"'::jsonb,
                    TRUE
                )
                ELSE grant_item
            END
            ORDER BY position
        ),
        '[]'::jsonb
    )
    FROM jsonb_array_elements(COALESCE(grants, '[]'::jsonb))
         WITH ORDINALITY AS item(grant_item, position)
$$;

-- Runs already leased by a worker retain their immutable execution snapshot.
-- Only queued work is safe to upgrade underneath the scheduler.
UPDATE memory.automation_runs
SET config_snapshot = pg_temp.migrate_dream_tool_config(config_snapshot),
    grants_snapshot = pg_temp.migrate_dream_tool_grants(grants_snapshot),
    updated_at = NOW()
WHERE status = 'queued'
  AND (
      COALESCE(config_snapshot->'enabled_tool_names', '[]'::jsonb)
          ? 'dream_profile_write'
      OR EXISTS (
          SELECT 1
          FROM jsonb_array_elements(
              COALESCE(grants_snapshot, '[]'::jsonb)
          ) AS grant_record
          WHERE grant_record->>'tool_name' = 'dream_profile_write'
      )
  );

UPDATE memory.automations
SET execution_config = pg_temp.migrate_dream_tool_config(execution_config),
    grants = pg_temp.migrate_dream_tool_grants(grants),
    version = version + 1,
    updated_at = NOW()
WHERE COALESCE(execution_config->'enabled_tool_names', '[]'::jsonb)
          ? 'dream_profile_write'
   OR EXISTS (
       SELECT 1
       FROM jsonb_array_elements(COALESCE(grants, '[]'::jsonb)) AS grant_record
       WHERE grant_record->>'tool_name' = 'dream_profile_write'
   );

COMMIT;
