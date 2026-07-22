-- Dream tool contract v2: immutable snapshot plus structured atomic commit.

BEGIN;

ALTER TABLE public.rag_dream_profile_evaluations
    ADD COLUMN IF NOT EXISTS snapshot_id TEXT,
    ADD COLUMN IF NOT EXISTS change_set_hash TEXT,
    ADD COLUMN IF NOT EXISTS operations JSONB NOT NULL DEFAULT '[]'::jsonb;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'dream_profile_evaluations_operations_array'
          AND conrelid = 'public.rag_dream_profile_evaluations'::regclass
    ) THEN
        ALTER TABLE public.rag_dream_profile_evaluations
            ADD CONSTRAINT dream_profile_evaluations_operations_array
            CHECK (jsonb_typeof(operations) = 'array');
    END IF;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS idx_dream_profile_evaluations_change_set
    ON public.rag_dream_profile_evaluations (user_id, change_set_hash)
    WHERE change_set_hash IS NOT NULL;

CREATE FUNCTION pg_temp.upgrade_dream_tool_config(config JSONB)
RETURNS JSONB
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE
        WHEN EXISTS (
            SELECT 1
            FROM jsonb_array_elements_text(
                COALESCE(config->'enabled_tool_names', '[]'::jsonb)
            ) AS configured(name)
            WHERE name IN (
                'dream_profile_write',
                'dream_profile_read',
                'dream_context_read',
                'dream_profile_plan'
            )
        )
        THEN jsonb_set(
            config,
            '{enabled_tool_names}',
            (
                SELECT COALESCE(
                    jsonb_agg(name ORDER BY first_position),
                    '[]'::jsonb
                )
                FROM (
                    SELECT name, MIN(position) AS first_position
                    FROM jsonb_array_elements_text(
                        COALESCE(config->'enabled_tool_names', '[]'::jsonb)
                        || '[
                            "dream_profile_snapshot_read",
                            "dream_profile_commit"
                        ]'::jsonb
                    ) WITH ORDINALITY AS item(name, position)
                    WHERE name NOT IN (
                        'dream_profile_write',
                        'dream_profile_read',
                        'dream_context_read',
                        'dream_profile_plan'
                    )
                    GROUP BY name
                ) AS deduplicated
            ),
            TRUE
        )
        ELSE config
    END
$$;

CREATE FUNCTION pg_temp.upgrade_dream_tool_grants(grants JSONB)
RETURNS JSONB
LANGUAGE SQL
IMMUTABLE
AS $$
    WITH mapped AS (
        SELECT
            CASE
                WHEN grant_item->>'tool_name' = 'dream_profile_write'
                THEN jsonb_set(
                    grant_item,
                    '{tool_name}',
                    '"dream_profile_commit"'::jsonb,
                    TRUE
                )
                ELSE grant_item
            END AS grant_item,
            position
        FROM jsonb_array_elements(COALESCE(grants, '[]'::jsonb))
             WITH ORDINALITY AS item(grant_item, position)
        WHERE COALESCE(grant_item->>'tool_name', '') NOT IN (
            'dream_profile_read',
            'dream_context_read',
            'dream_profile_plan'
        )
    ), deduplicated AS (
        SELECT grant_item, MIN(position) AS first_position
        FROM mapped
        GROUP BY grant_item
    )
    SELECT COALESCE(
        jsonb_agg(grant_item ORDER BY first_position),
        '[]'::jsonb
    )
    FROM deduplicated
$$;

CREATE FUNCTION pg_temp.contains_retired_dream_tool(snapshot JSONB)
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

-- Old tool contracts are removed, not aliased. Any durable continuation that
-- captured one of them is terminalized so recovery can never execute a retired
-- write contract under v2 semantics.
UPDATE memory.rag_intent_tool_executions AS execution
SET status = 'uncertain',
    updated_at = NOW()
WHERE status = 'executing'
  AND EXISTS (
      SELECT 1
      FROM memory.rag_tool_continuations AS continuation
      WHERE continuation.user_id = execution.user_id
        AND continuation.session_id = execution.session_id
        AND continuation.run_id = execution.run_id
        AND continuation.status IN ('pending', 'resolved', 'claimed')
        AND pg_temp.contains_retired_dream_tool(continuation.snapshot)
  );

UPDATE memory.rag_intent_checkpoints AS checkpoint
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
      FROM memory.rag_tool_continuations AS continuation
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
      FROM memory.rag_tool_continuations AS continuation
      WHERE continuation.user_id = attempt.user_id
        AND (
            continuation.session_id = attempt.session_id
            OR continuation.run_id = attempt.chat_run_id
        )
        AND continuation.status IN ('pending', 'resolved', 'claimed')
        AND pg_temp.contains_retired_dream_tool(continuation.snapshot)
  );

UPDATE memory.rag_tool_continuations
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
              COALESCE(run.config_snapshot->'enabled_tool_names', '[]'::jsonb)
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
              COALESCE(run.config_snapshot->'enabled_tool_names', '[]'::jsonb)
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
          SELECT 1
          FROM jsonb_array_elements_text(
              COALESCE(config_snapshot->'enabled_tool_names', '[]'::jsonb)
          ) AS configured(name)
          WHERE name IN (
              'dream_profile_write',
              'dream_profile_read',
              'dream_context_read',
              'dream_profile_plan'
          )
      )
      OR EXISTS (
          SELECT 1
          FROM jsonb_array_elements(COALESCE(grants_snapshot, '[]'::jsonb))
               AS grant_record
          WHERE grant_record->>'tool_name' IN (
              'dream_profile_write',
              'dream_profile_read',
              'dream_context_read',
              'dream_profile_plan'
          )
      )
  );

UPDATE memory.automations
SET execution_config = pg_temp.upgrade_dream_tool_config(execution_config),
    grants = pg_temp.upgrade_dream_tool_grants(grants),
    version = version + 1,
    updated_at = NOW()
WHERE EXISTS (
        SELECT 1
        FROM jsonb_array_elements_text(
            COALESCE(execution_config->'enabled_tool_names', '[]'::jsonb)
        ) AS configured(name)
        WHERE name IN (
            'dream_profile_write',
            'dream_profile_read',
            'dream_context_read',
            'dream_profile_plan'
        )
    )
    OR EXISTS (
        SELECT 1
        FROM jsonb_array_elements(COALESCE(grants, '[]'::jsonb)) AS grant_record
        WHERE grant_record->>'tool_name' IN (
            'dream_profile_write',
            'dream_profile_read',
            'dream_context_read',
            'dream_profile_plan'
        )
    );

COMMIT;
