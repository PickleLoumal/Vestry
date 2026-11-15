-- Complete the DeepSeek V4 reasoning-effort cutover (v2).
--
-- DeepSeek's native Responses catalog exposes low/high/max.  Older Vestry
-- builds persisted none/medium/xhigh profile ids and, before profiles existed,
-- explicit non-thinking provider options.  Normalize durable preferences and
-- immutable history before the runtime stops accepting those spellings.

SET search_path = memory, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '10min';

CREATE TABLE IF NOT EXISTS chat_schema_migrations (
    name TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Existing cloud projects predate the model-preference table that local RAG
-- initialization already creates.  Establish the same canonical surface
-- before rewriting persisted model profiles.
CREATE TABLE IF NOT EXISTS rag_user_model_preferences (
    actor TEXT PRIMARY KEY,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE rag_user_model_preferences ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rag_user_model_preferences_owner_all
ON rag_user_model_preferences;
CREATE POLICY rag_user_model_preferences_owner_all
ON rag_user_model_preferences
FOR ALL USING (actor = current_memory_user_id())
WITH CHECK (actor = current_memory_user_id());

DO $grant$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vestry_memory') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE
        ON rag_user_model_preferences TO vestry_memory;
    END IF;
END;
$grant$;

-- vestry-deepseek-reasoning-cutover:core:start
CREATE OR REPLACE FUNCTION pg_temp.canonical_deepseek_effort(value TEXT)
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

CREATE OR REPLACE FUNCTION pg_temp.canonical_deepseek_mode(value TEXT)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE value
        WHEN 'deepseek-v4-flash-effort-low'
            THEN 'deepseek-v4-flash-effort-low'
        WHEN 'deepseek-v4-flash-effort-high'
            THEN 'deepseek-v4-flash-effort-high'
        WHEN 'deepseek-v4-flash-effort-max'
            THEN 'deepseek-v4-flash-effort-max'
        WHEN 'deepseek-v4-flash-effort-none'
            THEN 'deepseek-v4-flash-effort-low'
        WHEN 'deepseek-v4-flash-effort-minimal'
            THEN 'deepseek-v4-flash-effort-low'
        WHEN 'deepseek-v4-flash-effort-medium'
            THEN 'deepseek-v4-flash-effort-high'
        WHEN 'deepseek-v4-flash-effort-xhigh'
            THEN 'deepseek-v4-flash-effort-high'
        WHEN 'deepseek-v4-pro-effort-none'
            THEN 'deepseek-v4-pro-effort-low'
        WHEN 'deepseek-v4-pro-effort-minimal'
            THEN 'deepseek-v4-pro-effort-low'
        WHEN 'deepseek-v4-pro-effort-low'
            THEN 'deepseek-v4-pro-effort-low'
        WHEN 'deepseek-v4-pro-effort-high'
            THEN 'deepseek-v4-pro-effort-high'
        WHEN 'deepseek-v4-pro-effort-max'
            THEN 'deepseek-v4-pro-effort-max'
        WHEN 'deepseek-v4-pro-effort-medium'
            THEN 'deepseek-v4-pro-effort-high'
        WHEN 'deepseek-v4-pro-effort-xhigh'
            THEN 'deepseek-v4-pro-effort-high'
        ELSE NULL
    END
$$;

CREATE OR REPLACE FUNCTION pg_temp.canonical_deepseek_thread_mode(metadata JSONB)
RETURNS TEXT
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    mode TEXT := pg_temp.canonical_deepseek_mode(metadata->>'modelProfileId');
    model TEXT := metadata->>'model';
    effort TEXT;
BEGIN
    -- A persisted profile is the sole authority when present.  The remaining
    -- fields are projections and are rewritten from it below.
    IF mode IS NOT NULL THEN
        RETURN mode;
    END IF;
    IF metadata->>'modelProvider' = 'deepseek'
       AND model IN ('deepseek-v4-flash', 'deepseek-v4-pro') THEN
        effort := COALESCE(
            pg_temp.canonical_deepseek_effort(metadata->>'reasoningEffort'),
            'high'
        );
        RETURN model || '-effort-' || effort;
    END IF;
    IF metadata->>'modelProvider' IS DISTINCT FROM 'deepseek'
       AND COALESCE(metadata->>'modelProfileId', '') NOT LIKE 'deepseek-%' THEN
        RETURN NULL;
    END IF;
    -- An unresolvable historical DeepSeek selection cannot be allowed back
    -- onto the provider wire.  Fall back to the product's deterministic safe
    -- default and retain an explicit diagnostic in the metadata update.
    RETURN 'deepseek-v4-flash-effort-high';
END;
$$;

CREATE OR REPLACE FUNCTION pg_temp.deepseek_thread_needs_diagnostic(metadata JSONB)
RETURNS BOOLEAN
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT pg_temp.canonical_deepseek_mode(metadata->>'modelProfileId') IS NULL
       AND (
           COALESCE(metadata->>'modelProfileId', '') LIKE 'deepseek-%'
           OR metadata->>'modelProvider' = 'deepseek'
       )
       AND (
           metadata->>'modelProvider' IS DISTINCT FROM 'deepseek'
           OR metadata->>'model' NOT IN (
               'deepseek-v4-flash',
               'deepseek-v4-pro'
           )
           OR (
               metadata ? 'reasoningEffort'
               AND pg_temp.canonical_deepseek_effort(
                   metadata->>'reasoningEffort'
               ) IS NULL
           )
           OR COALESCE(metadata->>'modelProfileId', '') LIKE 'deepseek-%'
       )
$$;

CREATE OR REPLACE FUNCTION pg_temp.deepseek_frontier_requires_retirement(
    payload JSONB
)
RETURNS BOOLEAN
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT
        (
            pg_temp.canonical_deepseek_mode(
                payload #>> '{runtime_metadata,model_profile_id}'
            ) IS NOT NULL
            AND pg_temp.canonical_deepseek_mode(
                payload #>> '{runtime_metadata,model_profile_id}'
            ) IS DISTINCT FROM payload
                    #>> '{runtime_metadata,model_profile_id}'
        )
        OR (
            COALESCE(
                payload->>'provider',
                payload #>> '{runtime_metadata,provider}'
            ) = 'deepseek'
            AND (
                COALESCE(
                    payload #>> '{provider_options,thinking}',
                    payload #>> '{runtime_metadata,provider_options,thinking}'
                ) = 'false'
                OR (
                    COALESCE(
                        payload #>> '{provider_options,thinking}',
                        payload
                            #>> '{runtime_metadata,provider_options,thinking}'
                    ) = 'true'
                    AND COALESCE(
                        payload #>> '{provider_options,reasoning_effort}',
                        payload
                            #>> '{runtime_metadata,provider_options,reasoning_effort}'
                    ) IS NULL
                )
                OR COALESCE(
                    payload #>> '{provider_options,reasoning_effort}',
                    payload
                        #>> '{runtime_metadata,provider_options,reasoning_effort}'
                )
                    IN ('none', 'minimal', 'medium', 'xhigh')
                OR (
                    jsonb_typeof(payload->'continuation_state') = 'object'
                    AND payload #>> '{continuation_state,schema_version}'
                        IS DISTINCT FROM '3'
                )
            )
        )
$$;

UPDATE chat_run_events
SET event = jsonb_set(
        event,
        '{metadata,model_profile_id}',
        to_jsonb(pg_temp.canonical_deepseek_mode(
            event #>> '{metadata,model_profile_id}'
        )),
        FALSE
    )
WHERE pg_temp.canonical_deepseek_mode(
          event #>> '{metadata,model_profile_id}'
      ) IS DISTINCT FROM event #>> '{metadata,model_profile_id}'
  AND pg_temp.canonical_deepseek_mode(
          event #>> '{metadata,model_profile_id}'
      ) IS NOT NULL;

UPDATE chat_thread_metadata
SET metadata = (metadata - 'modelMigrationDiagnostic') || jsonb_build_object(
        'modelProvider', 'deepseek',
        'modelProfileId', pg_temp.canonical_deepseek_thread_mode(metadata),
        'model', split_part(
            pg_temp.canonical_deepseek_thread_mode(metadata),
            '-effort-',
            1
        ),
        'reasoningEffort', split_part(
            pg_temp.canonical_deepseek_thread_mode(metadata),
            '-effort-',
            2
        )
    ) || CASE
        WHEN pg_temp.deepseek_thread_needs_diagnostic(metadata)
            THEN jsonb_build_object(
                'modelMigrationDiagnostic',
                'DEEPSEEK_REASONING_CONFIG_REPAIRED_V2'
            )
        ELSE '{}'::jsonb
    END,
    updated_at = NOW()
WHERE pg_temp.canonical_deepseek_thread_mode(metadata) IS NOT NULL
  AND (
      metadata->>'modelProvider' IS DISTINCT FROM 'deepseek'
      OR metadata->>'modelProfileId' IS DISTINCT FROM
          pg_temp.canonical_deepseek_thread_mode(metadata)
      OR metadata->>'model' IS DISTINCT FROM split_part(
          pg_temp.canonical_deepseek_thread_mode(metadata),
          '-effort-',
          1
      )
      OR metadata->>'reasoningEffort' IS DISTINCT FROM split_part(
          pg_temp.canonical_deepseek_thread_mode(metadata),
          '-effort-',
          2
      )
  );

UPDATE rag_user_model_preferences
SET payload = jsonb_set(
        payload,
        '{slots}',
        (
            SELECT jsonb_object_agg(
                slot_name,
                CASE
                    WHEN pg_temp.canonical_deepseek_mode(slot->>'mode') IS NULL
                        THEN slot
                    ELSE (slot - 'provider' - 'model' - 'mode')
                        || jsonb_build_object(
                            'provider', 'deepseek',
                            'model', split_part(
                                pg_temp.canonical_deepseek_mode(slot->>'mode'),
                                '-effort-',
                                1
                            ),
                            'mode', pg_temp.canonical_deepseek_mode(
                                slot->>'mode'
                            )
                        )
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
      WHERE pg_temp.canonical_deepseek_mode(slot->>'mode') IS NOT NULL
        AND (
            pg_temp.canonical_deepseek_mode(slot->>'mode') <> slot->>'mode'
            OR slot->>'provider' IS DISTINCT FROM 'deepseek'
            OR slot->>'model' IS DISTINCT FROM split_part(
                pg_temp.canonical_deepseek_mode(slot->>'mode'),
                '-effort-',
                1
            )
        )
  );

-- Durable frontiers contain integrity hashes and provider continuation state.
-- They cannot be rewritten safely in SQL.  Retire only frontiers that still
-- depend on the removed DeepSeek contract; canonical frontiers remain intact.
CREATE TEMP TABLE vestry_deepseek_unscoped_continuations
ON COMMIT DROP
AS
SELECT continuation.user_id,
       continuation.session_id,
       continuation.call_id,
       COUNT(DISTINCT request.run_id)::INTEGER AS matched_run_count,
       MIN(request.run_id) AS matched_run_id
FROM rag_tool_continuations AS continuation
LEFT JOIN chat_run_events AS request
  ON request.user_id = continuation.user_id
 AND request.session_id = continuation.session_id
 AND request.item_kind = 'emitted_event'
 AND request.event->>'event' = 'tool_permission_request'
 AND request.event->>'call_id' = continuation.call_id
WHERE continuation.status IN ('pending', 'resolved', 'claimed')
  AND continuation.run_id IS NULL
  AND pg_temp.deepseek_frontier_requires_retirement(continuation.snapshot)
GROUP BY continuation.user_id,
         continuation.session_id,
         continuation.call_id;

-- Only a unique durable permission request is authoritative enough to repair
-- the missing run identity.  Ambiguous/unmatched rows are terminalized in
-- place with an explicit diagnostic instead of guessing a run and replaying a
-- provider frontier behind the user-decision boundary.
UPDATE rag_tool_continuations AS continuation
SET run_id = unscoped.matched_run_id,
    updated_at = NOW()
FROM vestry_deepseek_unscoped_continuations AS unscoped
WHERE continuation.user_id = unscoped.user_id
  AND continuation.session_id = unscoped.session_id
  AND continuation.call_id = unscoped.call_id
  AND unscoped.matched_run_count = 1;

UPDATE rag_tool_continuations AS continuation
SET status = 'completed',
    snapshot = jsonb_set(
        continuation.snapshot,
        '{migration_retirement}',
        jsonb_build_object(
            'code', 'DEEPSEEK_UNSCOPED_CONTINUATION_RETIRED_V2',
            'migration', '20260816-deepseek-reasoning-effort-v2',
            'matched_run_count', unscoped.matched_run_count
        ),
        TRUE
    ),
    version = continuation.version + 1,
    resolved_at = COALESCE(continuation.resolved_at, NOW()),
    lease_id = NULL,
    lease_expires_at = NULL,
    updated_at = NOW()
FROM vestry_deepseek_unscoped_continuations AS unscoped
WHERE continuation.user_id = unscoped.user_id
  AND continuation.session_id = unscoped.session_id
  AND continuation.call_id = unscoped.call_id
  AND unscoped.matched_run_count <> 1;

CREATE TEMP TABLE vestry_chat_failure_runs (
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    PRIMARY KEY (user_id, session_id, run_id)
) ON COMMIT DROP;

INSERT INTO vestry_chat_failure_runs (user_id, session_id, run_id)
SELECT checkpoint.user_id, checkpoint.session_id, checkpoint.run_id
FROM rag_intent_checkpoints AS checkpoint
WHERE checkpoint.status IN ('active', 'claimed')
  AND pg_temp.deepseek_frontier_requires_retirement(checkpoint.checkpoint)

UNION

SELECT continuation.user_id, continuation.session_id, continuation.run_id
FROM rag_tool_continuations AS continuation
WHERE continuation.status IN ('pending', 'resolved', 'claimed')
  AND continuation.run_id IS NOT NULL
  AND pg_temp.deepseek_frontier_requires_retirement(continuation.snapshot)

UNION

-- Multiple same-session request owners are legacy corruption, not an
-- authority for choosing one run.  Retire every matching run fail-closed so
-- none remains protected by an unresolved permission after the unscoped row
-- is completed.
SELECT unscoped.user_id, unscoped.session_id, request.run_id
FROM vestry_deepseek_unscoped_continuations AS unscoped
JOIN chat_run_events AS request
  ON request.user_id = unscoped.user_id
 AND request.session_id = unscoped.session_id
 AND request.item_kind = 'emitted_event'
 AND request.event->>'event' = 'tool_permission_request'
 AND request.event->>'call_id' = unscoped.call_id
WHERE unscoped.matched_run_count > 1;

-- One canonical migration-only closure owns every durable representation of a
-- failed chat run. The caller supplies pg_temp.vestry_chat_failure_runs and
-- provider/domain-specific error semantics; no caller may partially close a
-- frontier or synthesize protocol records independently.
-- vestry-chat-failure-closure:procedure:start
CREATE OR REPLACE PROCEDURE vestry_close_failed_chat_runs_v2(
    failure_code TEXT,
    failure_message TEXT,
    migration_name TEXT,
    failure_reason TEXT
)
LANGUAGE plpgsql
AS $closure$
BEGIN
-- A failed permission frontier is the run-level authority.  Capture every
-- still-unresolved permission before clearing private continuation snapshots,
-- then close the same durable run rather than leaving SessionActor's
-- unresolved-permission guard protecting an unrecoverable turn forever.
CREATE TEMP TABLE vestry_chat_failure_unresolved_permissions
ON COMMIT DROP
AS
SELECT DISTINCT ON (
        retired.user_id,
        retired.session_id,
        retired.run_id,
        request.event->>'call_id'
    )
    retired.user_id,
    retired.session_id,
    retired.run_id,
    request.global_seq AS request_global_seq,
    request.event AS request_event
FROM vestry_chat_failure_runs AS retired
JOIN chat_run_events AS request
  ON request.user_id = retired.user_id
 AND request.session_id = retired.session_id
 AND request.run_id = retired.run_id
 AND request.item_kind = 'emitted_event'
 AND request.event->>'event' = 'tool_permission_request'
WHERE NULLIF(request.event->>'call_id', '') IS NOT NULL
  AND NULLIF(request.event->>'tool_name', '') IS NOT NULL
  AND NOT EXISTS (
      SELECT 1
      FROM chat_run_events AS resolution
      WHERE resolution.user_id = retired.user_id
        AND resolution.session_id = retired.session_id
        AND resolution.run_id = retired.run_id
        AND resolution.item_kind = 'emitted_event'
        AND resolution.event->>'event' = 'tool_permission_resolved'
        AND resolution.event->>'call_id' = request.event->>'call_id'
  )
  AND NOT EXISTS (
      SELECT 1
      FROM chat_run_events AS terminal
      WHERE terminal.user_id = retired.user_id
        AND terminal.session_id = retired.session_id
        AND terminal.run_id = retired.run_id
        AND terminal.item_kind = 'emitted_event'
        AND terminal.event->>'event' IN (
            'run_completed', 'run_interrupted', 'run_failed'
        )
  )
ORDER BY retired.user_id,
         retired.session_id,
         retired.run_id,
         request.event->>'call_id',
         request.global_seq DESC;

CREATE TEMP TABLE vestry_chat_failure_runs_to_fail
ON COMMIT DROP
AS
SELECT retired.user_id, retired.session_id, retired.run_id
FROM vestry_chat_failure_runs AS retired
WHERE EXISTS (
    SELECT 1
    FROM chat_turns AS turn
    WHERE turn.user_id = retired.user_id
      AND turn.turn_id = retired.run_id
      AND turn.status = 'inProgress'
)
AND NOT EXISTS (
    SELECT 1
    FROM chat_run_events AS terminal
    WHERE terminal.user_id = retired.user_id
      AND terminal.run_id = retired.run_id
      AND terminal.item_kind = 'emitted_event'
      AND terminal.event->>'event' IN (
          'run_completed', 'run_interrupted', 'run_failed'
      )
);

CREATE TEMP TABLE vestry_chat_failure_permission_resolution_events
ON COMMIT DROP
AS
WITH prepared AS (
    SELECT permission.*,
           (
               current_seq.max_seq
               + ROW_NUMBER() OVER (
                   PARTITION BY permission.user_id,
                                permission.session_id,
                                permission.run_id
                   ORDER BY permission.request_global_seq,
                            permission.request_event->>'call_id'
               )
           )::INTEGER AS event_seq
    FROM vestry_chat_failure_unresolved_permissions AS permission
    CROSS JOIN LATERAL (
        SELECT COALESCE(MAX(event.seq), -1) AS max_seq
        FROM chat_run_events AS event
        WHERE event.run_id = permission.run_id
          AND event.item_kind = 'emitted_event'
    ) AS current_seq
), inserted AS (
    INSERT INTO chat_run_events (
        run_id, session_id, user_id, seq, item_kind, event, created_at
    )
    SELECT prepared.run_id,
           prepared.session_id,
           prepared.user_id,
           prepared.event_seq,
           'emitted_event',
           jsonb_strip_nulls(jsonb_build_object(
               'event', 'tool_permission_resolved',
               'run_id', prepared.run_id,
               'sequence', prepared.event_seq,
               'call_id', prepared.request_event->>'call_id',
               'tool_name', prepared.request_event->>'tool_name',
               'item_id', prepared.request_event->'item_id',
               'output_index', prepared.request_event->'output_index',
               'provider_turn', prepared.request_event->'provider_turn',
               'decision', 'deny',
               'reason', failure_message,
               'display', prepared.request_event->'display'
           )),
           NOW()
    FROM prepared
    RETURNING global_seq, run_id, session_id, user_id, seq, event, created_at
)
SELECT * FROM inserted;

CREATE TEMP TABLE vestry_chat_failure_failed_events
ON COMMIT DROP
AS
WITH prepared AS (
    SELECT retired.*,
           (current_seq.max_seq + 1)::INTEGER AS event_seq
    FROM vestry_chat_failure_runs_to_fail AS retired
    CROSS JOIN LATERAL (
        SELECT COALESCE(MAX(event.seq), -1) AS max_seq
        FROM chat_run_events AS event
        WHERE event.run_id = retired.run_id
          AND event.item_kind = 'emitted_event'
    ) AS current_seq
), inserted AS (
    INSERT INTO chat_run_events (
        run_id, session_id, user_id, seq, item_kind, event, created_at
    )
    SELECT prepared.run_id,
           prepared.session_id,
           prepared.user_id,
           prepared.event_seq,
           'emitted_event',
           jsonb_build_object(
               'event', 'run_failed',
               'run_id', prepared.run_id,
               'sequence', prepared.event_seq,
               'error', jsonb_build_object(
                   'code', failure_code,
                   'message', failure_message,
                   'retryable', FALSE,
                   'details', jsonb_build_object(
                       'migration', migration_name,
                       'reason', failure_reason
                   )
               )
           ),
           NOW()
    FROM prepared
    RETURNING global_seq, run_id, session_id, user_id, seq, event, created_at
)
SELECT * FROM inserted;

UPDATE rag_intent_tool_executions AS execution
SET status = 'uncertain',
    updated_at = NOW()
FROM vestry_chat_failure_runs AS retired
WHERE execution.status = 'executing'
  AND retired.user_id = execution.user_id
  AND retired.session_id = execution.session_id
  AND retired.run_id = execution.run_id;

UPDATE rag_intent_checkpoints AS checkpoint
SET status = 'abandoned',
    checkpoint = '{}'::jsonb,
    checkpoint_hash =
        'sha256:44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a',
    lease_id = NULL,
    lease_expires_at = NULL,
    updated_at = NOW()
FROM vestry_chat_failure_runs AS retired
WHERE checkpoint.status IN ('active', 'claimed')
  AND retired.user_id = checkpoint.user_id
  AND retired.session_id = checkpoint.session_id
  AND retired.run_id = checkpoint.run_id;

UPDATE rag_tool_continuations AS continuation
SET status = 'completed',
    snapshot = '{}'::jsonb,
    version = version + 1,
    resolved_at = COALESCE(resolved_at, NOW()),
    lease_id = NULL,
    lease_expires_at = NULL,
    updated_at = NOW()
FROM vestry_chat_failure_runs AS retired
WHERE continuation.status IN ('pending', 'resolved', 'claimed')
  AND retired.user_id = continuation.user_id
  AND retired.session_id = continuation.session_id
  AND (
      retired.run_id = continuation.run_id
      OR (
          continuation.run_id IS NULL
          AND EXISTS (
              SELECT 1
              FROM chat_run_events AS request
              WHERE request.user_id = retired.user_id
                AND request.session_id = retired.session_id
                AND request.run_id = retired.run_id
                AND request.item_kind = 'emitted_event'
                AND request.event->>'event' = 'tool_permission_request'
                AND request.event->>'call_id' = continuation.call_id
          )
      )
  );

UPDATE automation_run_attempts AS attempt
SET status = 'failed',
    error = failure_code,
    lease_expires_at = NOW(),
    completed_at = COALESCE(completed_at, NOW()),
    updated_at = NOW()
FROM vestry_chat_failure_runs AS retired
WHERE attempt.chat_run_id = retired.run_id
  AND attempt.user_id = retired.user_id
  AND attempt.status IN ('running', 'needs_approval');

UPDATE automation_runs AS run
SET status = 'failed',
    error = failure_code,
    lease_owner = NULL,
    lease_expires_at = NULL,
    completed_at = COALESCE(completed_at, NOW()),
    updated_at = NOW()
WHERE run.status IN ('running', 'needs_approval')
  AND EXISTS (
      SELECT 1
      FROM automation_run_attempts AS attempt
      JOIN vestry_chat_failure_runs AS retired
        ON retired.run_id = attempt.chat_run_id
       AND retired.user_id = attempt.user_id
      WHERE attempt.run_id = run.id
        AND attempt.user_id = run.user_id
  );

UPDATE chat_turns AS turn
SET status = 'failed',
    error = jsonb_build_object(
        'message',
            failure_message,
        'codexErrorInfo', 'other',
        'additionalDetails',
            jsonb_build_object(
                'migration', migration_name,
                'reason', failure_reason
            )::TEXT
    ),
    interrupt_requested_at = NULL,
    completed_at = COALESCE(turn.completed_at, NOW()),
    updated_at = NOW()
FROM vestry_chat_failure_runs_to_fail AS retired
WHERE turn.user_id = retired.user_id
  AND turn.turn_id = retired.run_id
  AND turn.status = 'inProgress';

UPDATE chat_turn_inputs AS input
SET state = 'cancelled'
FROM vestry_chat_failure_runs_to_fail AS retired
WHERE input.user_id = retired.user_id
  AND input.turn_id = retired.run_id
  AND input.state = 'pending';

UPDATE chat_session_turn_state AS state
SET active_turn_id = NULL,
    interrupt_requested_at = NULL,
    updated_at = NOW()
FROM vestry_chat_failure_runs_to_fail AS retired
WHERE state.user_id = retired.user_id
  AND state.active_turn_id = retired.run_id;

-- Project the migration-authored permission resolution and failed terminal
-- through the same source-key/offset contract as ChatProtocolProjector.  The
-- thread sequence is allocated once under the migration advisory lock, so live
-- replay and restored history observe one identical terminal lifecycle.
CREATE TEMP TABLE vestry_chat_failure_protocol_writes (
    user_id TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    turn_id TEXT NOT NULL,
    source_key TEXT NOT NULL,
    source_sequence BIGINT NOT NULL,
    source_offset INTEGER NOT NULL,
    record_kind TEXT NOT NULL,
    payload JSONB NOT NULL,
    context_only BOOLEAN NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
) ON COMMIT DROP;

INSERT INTO vestry_chat_failure_protocol_writes (
    user_id, thread_id, turn_id, source_key, source_sequence,
    source_offset, record_kind, payload, context_only, created_at
)
SELECT turn.user_id,
       turn.session_id,
       turn.turn_id,
       'rollout:' || resolution.run_id || ':emitted_event:0',
       resolution.global_seq,
       0,
       'sidecar',
       jsonb_build_object(
           'method', 'vestry/toolPermission/resolved',
           'params', resolution.event - 'event'
       ),
       FALSE,
       resolution.created_at
FROM vestry_chat_failure_permission_resolution_events AS resolution
JOIN chat_turns AS turn
  ON turn.user_id = resolution.user_id
 AND turn.turn_id = resolution.run_id;

INSERT INTO vestry_chat_failure_protocol_writes (
    user_id, thread_id, turn_id, source_key, source_sequence,
    source_offset, record_kind, payload, context_only, created_at
)
SELECT turn.user_id,
       turn.session_id,
       turn.turn_id,
       'rollout:' || terminal.run_id || ':emitted_event:0',
       terminal.global_seq,
       0,
       'error',
       jsonb_build_object(
           'error', turn.error,
           'willRetry', FALSE
       ),
       FALSE,
       terminal.created_at
FROM vestry_chat_failure_failed_events AS terminal
JOIN chat_turns AS turn
  ON turn.user_id = terminal.user_id
 AND turn.turn_id = terminal.run_id
WHERE turn.status = 'failed'

UNION ALL

SELECT turn.user_id,
       turn.session_id,
       turn.turn_id,
       'rollout:' || terminal.run_id || ':emitted_event:1',
       terminal.global_seq,
       1,
       'turn_completed',
       jsonb_build_object(
           'turn', jsonb_build_object(
               'id', turn.turn_id,
               'items', '[]'::jsonb,
               'itemsView', 'notLoaded',
               'error', turn.error,
               'status', 'failed',
               'startedAt', CASE
                   WHEN turn.started_at IS NULL THEN NULL
                   ELSE TRUNC(EXTRACT(EPOCH FROM turn.started_at))::BIGINT
               END,
               'completedAt', CASE
                   WHEN turn.completed_at IS NULL THEN NULL
                   ELSE TRUNC(EXTRACT(EPOCH FROM turn.completed_at))::BIGINT
               END,
               'durationMs', CASE
                   WHEN turn.started_at IS NULL OR turn.completed_at IS NULL
                       THEN NULL
                   ELSE GREATEST(
                       0,
                       TRUNC(
                           EXTRACT(EPOCH FROM (
                               turn.completed_at - turn.started_at
                           )) * 1000
                       )::BIGINT
                   )
               END
           )
       ),
       FALSE,
       terminal.created_at
FROM vestry_chat_failure_failed_events AS terminal
JOIN chat_turns AS turn
  ON turn.user_id = terminal.user_id
 AND turn.turn_id = terminal.run_id
WHERE turn.status = 'failed';

INSERT INTO chat_protocol_thread_state (
    user_id, thread_id, next_sequence, updated_at
)
SELECT writes.user_id,
       writes.thread_id,
       COALESCE(MAX(record.sequence) + 1, 1),
       NOW()
FROM vestry_chat_failure_protocol_writes AS writes
LEFT JOIN chat_protocol_records AS record
  ON record.user_id = writes.user_id
 AND record.thread_id = writes.thread_id
GROUP BY writes.user_id, writes.thread_id
ON CONFLICT (user_id, thread_id) DO UPDATE
SET next_sequence = GREATEST(
        chat_protocol_thread_state.next_sequence,
        EXCLUDED.next_sequence
    ),
    updated_at = NOW();

CREATE TEMP TABLE vestry_chat_failure_allocated_protocol
ON COMMIT DROP
AS
SELECT writes.*,
       state.next_sequence
       + ROW_NUMBER() OVER (
           PARTITION BY writes.user_id, writes.thread_id
           ORDER BY writes.source_sequence, writes.source_offset
       ) - 1 AS sequence
FROM vestry_chat_failure_protocol_writes AS writes
JOIN chat_protocol_thread_state AS state
  ON state.user_id = writes.user_id
 AND state.thread_id = writes.thread_id;

INSERT INTO chat_protocol_records (
    user_id, thread_id, turn_id, sequence,
    source_key, source_sequence, record_kind,
    payload, context_only, created_at
)
SELECT allocated.user_id,
       allocated.thread_id,
       allocated.turn_id,
       allocated.sequence,
       allocated.source_key,
       allocated.source_sequence,
       allocated.record_kind,
       allocated.payload,
       allocated.context_only,
       allocated.created_at
FROM vestry_chat_failure_allocated_protocol AS allocated;

UPDATE chat_protocol_thread_state AS state
SET next_sequence = allocated.next_sequence,
    updated_at = NOW()
FROM (
    SELECT user_id, thread_id, MAX(sequence) + 1 AS next_sequence
    FROM vestry_chat_failure_allocated_protocol
    GROUP BY user_id, thread_id
) AS allocated
WHERE state.user_id = allocated.user_id
  AND state.thread_id = allocated.thread_id;

    IF EXISTS (
        SELECT 1
        FROM vestry_chat_failure_runs_to_fail AS retired
        JOIN chat_turns AS turn
          ON turn.user_id = retired.user_id
         AND turn.turn_id = retired.run_id
        WHERE turn.status = 'inProgress'
    ) THEN
        RAISE EXCEPTION
            'chat failure closure left an unrecoverable chat turn active';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM vestry_chat_failure_unresolved_permissions AS permission
        WHERE NOT EXISTS (
            SELECT 1
            FROM chat_run_events AS resolution
            WHERE resolution.user_id = permission.user_id
              AND resolution.run_id = permission.run_id
              AND resolution.item_kind = 'emitted_event'
              AND resolution.event->>'event' = 'tool_permission_resolved'
              AND resolution.event->>'call_id' =
                  permission.request_event->>'call_id'
        )
    ) THEN
        RAISE EXCEPTION
            'chat failure closure left a tool permission unresolved';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM vestry_chat_failure_runs AS retired
        JOIN rag_tool_continuations AS continuation
          ON continuation.user_id = retired.user_id
         AND continuation.session_id = retired.session_id
         AND continuation.status IN ('pending', 'resolved', 'claimed')
         AND (
             continuation.run_id = retired.run_id
             OR (
                 continuation.run_id IS NULL
                 AND EXISTS (
                     SELECT 1
                     FROM chat_run_events AS request
                     WHERE request.user_id = retired.user_id
                       AND request.session_id = retired.session_id
                       AND request.run_id = retired.run_id
                       AND request.item_kind = 'emitted_event'
                       AND request.event->>'event' = 'tool_permission_request'
                       AND request.event->>'call_id' = continuation.call_id
                 )
             )
         )
    ) THEN
        RAISE EXCEPTION
            'chat failure closure left a durable continuation recoverable';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM vestry_chat_failure_runs_to_fail AS retired
        WHERE NOT EXISTS (
            SELECT 1
            FROM chat_run_events AS terminal
            WHERE terminal.user_id = retired.user_id
              AND terminal.run_id = retired.run_id
              AND terminal.item_kind = 'emitted_event'
              AND terminal.event->>'event' = 'run_failed'
        )
    ) THEN
        RAISE EXCEPTION
            'chat failure closure did not persist a canonical run_failed terminal';
    END IF;

    DROP TABLE vestry_chat_failure_allocated_protocol;
    DROP TABLE vestry_chat_failure_protocol_writes;
    DROP TABLE vestry_chat_failure_failed_events;
    DROP TABLE vestry_chat_failure_permission_resolution_events;
    DROP TABLE vestry_chat_failure_runs_to_fail;
    DROP TABLE vestry_chat_failure_unresolved_permissions;
END;
$closure$;
-- vestry-chat-failure-closure:procedure:end

CALL vestry_close_failed_chat_runs_v2(
    'DEEPSEEK_CONTINUATION_SCHEMA_RETIRED_V2',
    'This DeepSeek turn cannot resume because its persisted continuation uses a retired provider contract.',
    '20260816-deepseek-reasoning-effort-v2',
    'continuation_schema_retired'
);
-- The next startup migration shares this caller-owned closure input name.
DROP TABLE vestry_chat_failure_runs;
-- vestry-deepseek-reasoning-cutover:core:end

INSERT INTO chat_schema_migrations (name)
VALUES ('20260816-deepseek-reasoning-effort-v2')
ON CONFLICT (name) DO NOTHING;
