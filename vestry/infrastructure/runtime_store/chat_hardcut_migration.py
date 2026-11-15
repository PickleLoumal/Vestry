"""One-time local/desktop hard cut into the canonical Codex chat store.

Cloud installations execute ``20260808010000_chat_turn_control.sql`` before
application startup.  Local/desktop installations own their schema through
``RuntimeStore`` instead, so an existing database must execute the exact same
legacy normalization and turn materialization before the old columns are
removed.  The SQL sections are read from that checked-in migration; canonical
records are then produced by :class:`ChatProtocolProjector`, keeping one and
only one runtime-event-to-Codex mapping.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vestry.infrastructure.runtime_store.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
    MIGRATION_STATEMENT_TIMEOUT_SECONDS,
    connection_bound_store,
)
from vestry.logging import get_logger
from vestry.runtime.chat_protocol import ChatProtocolProjector
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.chat_turn_control import (
    TURN_ABORTED_CONTEXT_MARKER,
    ChatTurnControlError,
    PostgresChatTurnControl,
)

if TYPE_CHECKING:
    from vestry.infrastructure.runtime_store.store import RuntimeStore


logger = get_logger(__name__)


_MIGRATION_PATH = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20260808010000_chat_turn_control.sql"
)
_ASSISTANT_PHASE_MIGRATION_PATH = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20260816030000_assistant_phase_hardcut_v2.sql"
)
_LEGACY_COLUMNS = {
    ("rag_conversations", "parent_interaction_id"),
    ("rag_conversations", "branch_id"),
    ("rag_conversations", "branch_origin_id"),
    ("rag_session_meta", "active_branch_id"),
    ("rag_session_meta", "active_tip_interaction_id"),
    ("chat_thread_forks", "session_id"),
}
_HARD_CUT_LOCK_TIMEOUT_SECONDS = 30
_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS = MIGRATION_EXECUTION_TIMEOUT_SECONDS
_REPLAY_ORDER_MIGRATION = "20260810-canonical-replay-terminal-order-v1"
_ASSISTANT_PHASE_MIGRATION = "20260816-assistant-phase-hardcut-v2"


@dataclass(frozen=True, slots=True)
class AssistantPhaseHardcutReport:
    """Persistent audit summary for the assistant lifecycle hard cut."""

    applied: bool
    archived_run_count: int = 0
    archived_row_count: int = 0
    relation_manifest: dict[str, Any] | None = None
    manifest_checksum: str | None = None
    prior_destructive_cutover: bool = False


def _migration_section(source: str, name: str) -> str:
    start_marker = f"-- vestry-chat-hardcut:{name}:start"
    end_marker = f"-- vestry-chat-hardcut:{name}:end"
    start = source.find(start_marker)
    end = source.find(end_marker)
    if start < 0 or end < 0 or end <= start:
        raise RuntimeError(f"chat hard-cut migration section {name!r} is missing")
    return source[start + len(start_marker) : end].strip()


def _legacy_turns_sql() -> str:
    try:
        source = _MIGRATION_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(
            f"required chat hard-cut migration is unavailable: {_MIGRATION_PATH}"
        ) from exc
    return _migration_section(source, "legacy-turns")


def assistant_phase_hardcut_sql() -> str:
    """Return the authoritative phase repair shared with the cloud migration."""

    try:
        source = _ASSISTANT_PHASE_MIGRATION_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(
            "required assistant phase hard-cut migration is unavailable: "
            f"{_ASSISTANT_PHASE_MIGRATION_PATH}"
        ) from exc
    start_marker = "-- vestry-assistant-phase-hardcut:core:start"
    end_marker = "-- vestry-assistant-phase-hardcut:core:end"
    start = source.find(start_marker)
    end = source.find(end_marker)
    if start < 0 or end < 0 or end <= start:
        raise RuntimeError("assistant phase hard-cut migration section is missing")
    return source[start + len(start_marker) : end].strip()


async def _legacy_schema_present(conn: Any) -> bool:
    rows = await conn.fetch(
        """
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND (table_name, column_name) IN (
              ('rag_conversations', 'parent_interaction_id'),
              ('rag_conversations', 'branch_id'),
              ('rag_conversations', 'branch_origin_id'),
              ('rag_session_meta', 'active_branch_id'),
              ('rag_session_meta', 'active_tip_interaction_id'),
              ('chat_thread_forks', 'session_id')
          )
        """
    )
    found = {(str(row["table_name"]), str(row["column_name"])) for row in rows}
    if found & _LEGACY_COLUMNS:
        return True
    return bool(await conn.fetchval("SELECT to_regclass('chat_thread_turn_refs')"))


async def _materialize_legacy_turns(memory: RuntimeStore) -> None:
    legacy_turns_sql = _legacy_turns_sql()
    async with memory._connection() as conn, conn.transaction():
        # Phase archival may already have materialized failed tombstone turns.
        # Complete the same SQL materializer without replacing any existing turn,
        # input, or active-turn state. Only sessions receiving missing turns need
        # their historical order assigned again.
        await conn.execute(
            """CREATE TEMP TABLE chat_hardcut_existing_turns ON COMMIT DROP AS
               SELECT user_id, session_id, turn_id FROM chat_turns"""
        )
        await conn.execute("DROP INDEX IF EXISTS idx_chat_turns_thread_ordinal")
        await conn.execute(
            legacy_turns_sql, timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS
        )
        await conn.execute(
            """
            WITH affected AS (
                SELECT DISTINCT turn.user_id, turn.session_id FROM chat_turns AS turn
                WHERE NOT EXISTS (
                    SELECT 1 FROM chat_hardcut_existing_turns AS previous
                    WHERE previous.user_id = turn.user_id
                      AND previous.session_id = turn.session_id
                      AND previous.turn_id = turn.turn_id
                )
            ), ranked AS (
                SELECT turn.user_id, turn.session_id, turn.turn_id,
                       row_number() OVER (
                           PARTITION BY turn.user_id, turn.session_id
                           ORDER BY turn.started_at, turn.turn_id
                       ) - 1 AS ordinal
                FROM chat_turns AS turn JOIN affected USING (user_id, session_id)
            )
            UPDATE chat_turns AS turn SET ordinal = ranked.ordinal FROM ranked
            WHERE turn.user_id = ranked.user_id AND turn.session_id = ranked.session_id
              AND turn.turn_id = ranked.turn_id AND turn.ordinal <> ranked.ordinal
            """,
            timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
        )
        await conn.execute(
            """CREATE UNIQUE INDEX idx_chat_turns_thread_ordinal
               ON chat_turns (user_id, session_id, ordinal)"""
        )
        await conn.execute(
            """
            INSERT INTO chat_thread_metadata (user_id, thread_id, metadata)
            SELECT user_id, session_id, '{}'::jsonb
            FROM rag_session_meta
            WHERE user_id IS NOT NULL
            ON CONFLICT (user_id, thread_id) DO NOTHING
            """,
            timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
        )


async def _project_canonical_records(memory: RuntimeStore) -> None:
    event_store = ChatRunEventStore(memory=memory)
    turn_control = PostgresChatTurnControl(
        memory=memory,
        event_store=event_store,
    )
    projector = ChatProtocolProjector(turn_control)
    async with memory._connection() as conn:
        rows = await conn.fetch(
            """
            WITH owner_claims AS (
                SELECT session_id, turn_id AS run_id, user_id FROM chat_turns
                UNION
                SELECT session_id, run_id, user_id FROM chat_run_events
                UNION
                SELECT session_id, id AS run_id, user_id FROM rag_conversations
                UNION
                SELECT session_id, run_id, user_id FROM rag_intent_checkpoints
            ), owners AS (
                SELECT claim.session_id, claim.run_id,
                       count(DISTINCT claim.user_id) AS owner_count,
                       min(claim.user_id) AS owner_user_id
                FROM owner_claims AS claim
                GROUP BY claim.session_id, claim.run_id
            )
            SELECT event.*, turn.user_id AS turn_user_id,
                   owners.owner_count, owners.owner_user_id,
                   session.user_id AS session_user_id
            FROM chat_run_events AS event
            JOIN chat_turns AS turn
              ON turn.session_id = event.session_id
             AND turn.turn_id = event.run_id
            JOIN owners ON owners.session_id = event.session_id
                       AND owners.run_id = event.run_id
            LEFT JOIN rag_session_meta AS session
              ON session.session_id = event.session_id
            ORDER BY event.global_seq
            """,
            timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
        )
    for row in rows:
        owner = str(row["turn_user_id"])
        if (
            row["owner_count"] != 1
            or row["owner_user_id"] != owner
            or row["session_user_id"] not in (None, owner)
        ):
            raise ChatTurnControlError(
                "INVALID_FINAL_RESPONSE_IDENTITY",
                "Legacy chat records do not identify one conversation owner",
            )
        record = ChatRunEventStore.record_from_row(row)
        # Only this old-format boundary may resolve a missing event owner. The
        # durable source, attribution graph and live projector remain unchanged.
        if record.user_id is None:
            record = replace(record, user_id=owner)
        await projector.project(
            record,
            user_id=owner,
            thread_id=record.session_id,
        )


async def _materialize_legacy_fork_snapshots(memory: RuntimeStore) -> None:
    """Replace legacy shared refs with thread-owned immutable snapshots."""

    async with memory._connection() as conn, conn.transaction():
        if not await conn.fetchval(
            "SELECT to_regclass('chat_thread_turn_refs') IS NOT NULL"
        ):
            return
        await conn.execute("DROP INDEX IF EXISTS idx_chat_turns_thread_ordinal")
        await conn.execute(
            """
            WITH inherited AS (
                SELECT user_id, thread_id, count(*)::bigint AS turn_count
                FROM chat_thread_turn_refs
                GROUP BY user_id, thread_id
            )
            UPDATE chat_turns AS turn
            SET ordinal = turn.ordinal + inherited.turn_count
            FROM inherited
            WHERE turn.user_id = inherited.user_id
              AND turn.session_id = inherited.thread_id
            """,
            timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
        )
        await conn.execute(
            """
            INSERT INTO chat_turns (
                user_id, session_id, turn_id, ordinal, kind, status,
                client_user_message_id, error, interrupt_requested_at,
                started_at, completed_at, created_at, updated_at
            )
            SELECT
                ref.user_id,
                ref.thread_id,
                ref.turn_id,
                ref.ordinal,
                source.kind,
                CASE terminal.event->>'event'
                    WHEN 'run_completed' THEN 'completed'
                    WHEN 'run_interrupted' THEN 'interrupted'
                    WHEN 'run_failed' THEN 'failed'
                    ELSE CASE
                        WHEN source.completed_at IS NOT NULL
                         AND source.completed_at <= fork.created_at
                            THEN source.status
                        ELSE 'interrupted'
                    END
                END,
                source.client_user_message_id,
                CASE
                    WHEN terminal.event->>'event' = 'run_failed'
                        THEN terminal.event->'error'
                    WHEN source.status = 'failed'
                     AND source.completed_at <= fork.created_at
                        THEN source.error
                    ELSE NULL
                END,
                NULL,
                source.started_at,
                coalesce(
                    terminal.created_at,
                    CASE
                        WHEN source.completed_at <= fork.created_at
                            THEN source.completed_at
                        ELSE fork.created_at
                    END
                ),
                source.created_at,
                fork.created_at
            FROM chat_thread_turn_refs AS ref
            JOIN chat_thread_forks AS fork
              ON fork.user_id = ref.user_id
             AND fork.thread_id = ref.thread_id
            JOIN chat_turns AS source
              ON source.user_id = ref.user_id
             AND source.session_id = ref.source_thread_id
             AND source.turn_id = ref.turn_id
            LEFT JOIN LATERAL (
                SELECT event.event, event.created_at
                FROM chat_run_events AS event
                WHERE event.session_id = ref.source_thread_id
                  AND event.run_id = ref.turn_id
                  AND event.item_kind = 'emitted_event'
                  AND event.event->>'event' IN (
                      'run_completed', 'run_interrupted', 'run_failed'
                  )
                  AND event.created_at <= fork.created_at
                ORDER BY event.global_seq DESC
                LIMIT 1
            ) AS terminal ON TRUE
            ORDER BY ref.user_id, ref.thread_id, ref.ordinal
            """
        )
        await conn.execute(
            """
            INSERT INTO chat_turn_inputs (
                user_id, session_id, turn_id, ordinal,
                client_user_message_id, input, state,
                accepted_at, committed_at
            )
            SELECT
                ref.user_id,
                ref.thread_id,
                input.turn_id,
                input.ordinal,
                input.client_user_message_id,
                input.input,
                CASE
                    WHEN input.state = 'pending' THEN 'cancelled'
                    ELSE input.state
                END,
                input.accepted_at,
                CASE
                    WHEN input.state = 'pending' THEN NULL
                    ELSE input.committed_at
                END
            FROM chat_thread_turn_refs AS ref
            JOIN chat_thread_forks AS fork
              ON fork.user_id = ref.user_id
             AND fork.thread_id = ref.thread_id
            JOIN chat_turn_inputs AS input
              ON input.user_id = ref.user_id
             AND input.session_id = ref.source_thread_id
             AND input.turn_id = ref.turn_id
             AND input.accepted_at <= fork.created_at
            ORDER BY ref.user_id, ref.thread_id, ref.ordinal, input.ordinal
            """
        )
        await conn.execute(
            """
            CREATE TEMP TABLE chat_hardcut_protocol_snapshot
            ON COMMIT DROP AS
            SELECT * FROM chat_protocol_records
            """
        )
        if await conn.fetchval("SELECT to_regclass('chat_turn_history')"):
            await conn.execute("""
                DELETE FROM chat_turn_history AS history USING chat_thread_forks AS fork
                WHERE history.user_id=fork.user_id AND history.thread_id=fork.thread_id
            """)
        await conn.execute(
            """
            DELETE FROM chat_protocol_records AS record
            USING chat_thread_forks AS fork
            WHERE record.user_id = fork.user_id
              AND record.thread_id = fork.thread_id
            """
        )
        await conn.execute(
            """
            WITH inherited AS (
                SELECT
                    ref.user_id,
                    ref.thread_id,
                    ref.turn_id,
                    source.source_key,
                    source.source_sequence,
                    source.record_kind,
                    source.payload,
                    source.context_only,
                    source.created_at,
                    source.sequence AS source_order
                FROM chat_thread_turn_refs AS ref
                JOIN chat_thread_forks AS fork
                  ON fork.user_id = ref.user_id
                 AND fork.thread_id = ref.thread_id
                JOIN chat_hardcut_protocol_snapshot AS source
                  ON source.user_id = ref.user_id
                 AND source.thread_id = ref.source_thread_id
                 AND source.turn_id = ref.turn_id
                 AND source.created_at <= fork.created_at
            ), own AS (
                SELECT
                    source.user_id,
                    source.thread_id,
                    source.turn_id,
                    source.source_key,
                    source.source_sequence,
                    source.record_kind,
                    source.payload,
                    source.context_only,
                    source.created_at,
                    source.sequence AS source_order
                FROM chat_hardcut_protocol_snapshot AS source
                JOIN chat_thread_forks AS fork
                  ON fork.user_id = source.user_id
                 AND fork.thread_id = source.thread_id
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM chat_thread_turn_refs AS ref
                    WHERE ref.user_id = source.user_id
                      AND ref.thread_id = source.thread_id
                      AND ref.turn_id = source.turn_id
                )
            ), markers AS (
                SELECT
                    ref.user_id,
                    ref.thread_id,
                    ref.turn_id,
                    'fork:' || ref.source_thread_id || ':' || ref.thread_id ||
                        ':' || ref.turn_id || ':turn_aborted' AS source_key,
                    0::bigint AS source_sequence,
                    'context_marker'::text AS record_kind,
                    jsonb_build_object(
                        'type', 'turn_aborted',
                        'turnId', ref.turn_id,
                        'text', $1::text
                    ) AS payload,
                    true AS context_only,
                    fork.created_at,
                    9223372036854775807::bigint AS source_order
                FROM chat_thread_turn_refs AS ref
                JOIN chat_thread_forks AS fork
                  ON fork.user_id = ref.user_id
                 AND fork.thread_id = ref.thread_id
                JOIN chat_turns AS source
                  ON source.user_id = ref.user_id
                 AND source.session_id = ref.source_thread_id
                 AND source.turn_id = ref.turn_id
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM chat_run_events AS terminal
                    WHERE terminal.session_id = ref.source_thread_id
                      AND terminal.run_id = ref.turn_id
                      AND terminal.item_kind = 'emitted_event'
                      AND terminal.event->>'event' IN (
                          'run_completed', 'run_interrupted', 'run_failed'
                      )
                      AND terminal.created_at <= fork.created_at
                )
                  AND NOT (
                      source.completed_at IS NOT NULL
                      AND source.completed_at <= fork.created_at
                  )
            ), combined AS (
                SELECT * FROM inherited
                UNION ALL
                SELECT
                    user_id, thread_id, turn_id, source_key,
                    source_sequence, record_kind, payload,
                    context_only, created_at, source_order
                FROM own
                UNION ALL
                SELECT * FROM markers
            ), ranked AS (
                SELECT
                    combined.*,
                    row_number() OVER (
                        PARTITION BY combined.user_id, combined.thread_id
                        ORDER BY turn.ordinal, combined.created_at,
                                 combined.source_order
                    ) AS sequence
                FROM combined
                JOIN chat_turns AS turn
                  ON turn.user_id = combined.user_id
                 AND turn.session_id = combined.thread_id
                 AND turn.turn_id = combined.turn_id
            )
            INSERT INTO chat_protocol_records (
                user_id, thread_id, turn_id, sequence,
                source_key, source_sequence, record_kind,
                payload, context_only, created_at
            )
            SELECT
                user_id, thread_id, turn_id, sequence,
                source_key, source_sequence, record_kind,
                payload, context_only, created_at
            FROM ranked
            ORDER BY user_id, thread_id, sequence
            """,
            TURN_ABORTED_CONTEXT_MARKER,
        )
        await conn.execute(
            """
            DELETE FROM chat_protocol_thread_state AS state
            USING chat_thread_forks AS fork
            WHERE state.user_id = fork.user_id
              AND state.thread_id = fork.thread_id
            """
        )
        await conn.execute(
            """
            INSERT INTO chat_protocol_thread_state (
                user_id, thread_id, next_sequence, updated_at
            )
            SELECT
                fork.user_id,
                fork.thread_id,
                coalesce(max(record.sequence) + 1, 1),
                now()
            FROM chat_thread_forks AS fork
            LEFT JOIN chat_protocol_records AS record
              ON record.user_id = fork.user_id
             AND record.thread_id = fork.thread_id
            GROUP BY fork.user_id, fork.thread_id
            """
        )
        await conn.execute(
            """
            CREATE UNIQUE INDEX idx_chat_turns_thread_ordinal
            ON chat_turns (user_id, session_id, ordinal)
            """
        )


async def _validate_and_drop_legacy_schema(memory: RuntimeStore) -> None:
    async with memory._connection() as conn, conn.transaction():
        unmaterialized = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT event.run_id FROM chat_run_events AS event
                LEFT JOIN chat_turns AS turn
                  ON turn.session_id = event.session_id AND turn.turn_id = event.run_id
                WHERE turn.turn_id IS NULL
                GROUP BY event.run_id
                HAVING NOT (
                    COUNT(*) = 1 AND bool_and(
                        event.item_kind = 'emitted_event' AND event.seq = 0
                        AND event.event->>'event' = 'run_failed'
                    )
                )
            ) OR EXISTS (
                SELECT 1 FROM rag_conversations AS conversation
                WHERE coalesce(conversation.interaction_kind, 'chat_turn') = 'chat_turn'
                  AND NOT EXISTS (
                      SELECT 1 FROM chat_run_events AS event
                      WHERE event.run_id = conversation.id
                  )
            )
            """
        )
        if unmaterialized:
            raise RuntimeError("chat hard-cut could not materialize every legacy turn")
        missing_lifecycle = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM chat_turns AS turn
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM chat_protocol_records AS record
                    WHERE record.user_id = turn.user_id
                      AND record.thread_id = turn.session_id
                      AND record.turn_id = turn.turn_id
                      AND record.record_kind = 'turn_started'
                )
            )
            """
        )
        if missing_lifecycle:
            raise RuntimeError(
                "chat hard-cut could not build a canonical start for every turn"
            )
        await conn.execute("DROP TABLE IF EXISTS chat_thread_turn_refs")
        await conn.execute(
            """
            ALTER TABLE chat_thread_forks
                DROP COLUMN IF EXISTS session_id,
                DROP COLUMN IF EXISTS metadata
            """
        )
        await conn.execute(
            """
            ALTER TABLE rag_conversations
                DROP COLUMN IF EXISTS parent_interaction_id,
                DROP COLUMN IF EXISTS branch_id,
                DROP COLUMN IF EXISTS branch_origin_id
            """
        )
        await conn.execute(
            """
            ALTER TABLE rag_session_meta
                DROP COLUMN IF EXISTS active_branch_id,
                DROP COLUMN IF EXISTS active_tip_interaction_id
            """
        )


async def migrate_chat_schema(conn: Any) -> None:
    """Finish the chat cutover on the schema bootstrap owner's connection."""
    bound = connection_bound_store(conn)
    legacy_materialized = await migrate_legacy_chat_hardcut(bound)
    if legacy_materialized:
        logger.info("canonical_chat_hardcut_prepared")
    if await migrate_canonical_replay_order(
        bound, legacy_materialized=legacy_materialized
    ):
        logger.info("canonical_chat_replay_order_prepared")


async def migrate_legacy_chat_hardcut(memory: RuntimeStore) -> bool:
    """Migrate one local legacy chat store and return whether work was done."""

    # Direct callers must preserve the same ownership order as
    # ``RuntimeStore.initialize``: archive/normalize public assistant
    # lifecycles before any legacy materializer can rewrite their source rows.
    async with memory._connection() as lock_conn, lock_conn.transaction():
        bound = connection_bound_store(lock_conn)
        phase_report = await migrate_assistant_phase_hardcut(bound)
        if phase_report.applied:
            logger.info(
                "assistant_phase_hardcut_prepared",
                archived_run_count=phase_report.archived_run_count,
                archived_row_count=phase_report.archived_row_count,
                prior_destructive_cutover=phase_report.prior_destructive_cutover,
            )
        from vestry.infrastructure.runtime_store import (
            assistant_stream_phase_migration,
        )

        if await assistant_stream_phase_migration.migrate_assistant_stream_phase(bound):
            logger.info("assistant_stream_phase_migration_prepared")
        try:
            await asyncio.wait_for(
                lock_conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                    "vestry:canonical-chat-hardcut:v1",
                ),
                timeout=_HARD_CUT_LOCK_TIMEOUT_SECONDS,
            )
        except TimeoutError as exc:
            raise RuntimeError(
                "timed out waiting for canonical chat migration ownership"
            ) from exc
        if not await _legacy_schema_present(lock_conn):
            return False
        await lock_conn.execute(
            "LOCK TABLE chat_run_events, chat_turns, rag_session_meta, "
            "rag_conversations, rag_intent_checkpoints "
            "IN SHARE ROW EXCLUSIVE MODE"
        )
        await lock_conn.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'chat_thread_forks'
                      AND column_name = 'metadata'
                ) THEN
                    EXECUTE $copy$
                        INSERT INTO chat_thread_metadata (user_id, thread_id, metadata)
                        SELECT user_id, thread_id, metadata FROM chat_thread_forks
                        WHERE metadata IS NOT NULL
                        ON CONFLICT (user_id, thread_id) DO NOTHING
                    $copy$;
                END IF;
            END
            $$
            """
        )
        await _materialize_legacy_turns(bound)
        await _project_canonical_records(bound)
        await _materialize_legacy_fork_snapshots(bound)
        await _validate_and_drop_legacy_schema(bound)
        return True


async def migrate_canonical_replay_order(
    memory: RuntimeStore, *, legacy_materialized: bool = False
) -> bool:
    """Put transcript items before their terminal record exactly once.

    The first hard-cut projected legacy rows in raw persistence order. Some
    legacy user items were committed after ``run_completed`` and therefore
    revived a finished turn when replayed. Rebuild sequence numbers from turn
    ordinal and protocol lifecycle while preserving each user's read cursor.
    """

    async with memory._connection() as conn, conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '30s'")
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            "vestry:canonical-replay-order:v1",
        )
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_schema_migrations (
                name TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        already_applied = await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM chat_schema_migrations WHERE name = $1)",
            _REPLAY_ORDER_MIGRATION,
        )
        if already_applied and not legacy_materialized:
            return False

        await conn.execute(
            """
            CREATE TEMP TABLE chat_replay_order_repair ON COMMIT DROP AS
            WITH turn_starts AS (
                SELECT record.user_id, record.thread_id, turn.ordinal,
                       lag(turn.ordinal) OVER (
                           PARTITION BY record.user_id, record.thread_id
                           ORDER BY record.sequence
                       ) AS previous_ordinal
                FROM chat_protocol_records AS record
                JOIN chat_turns AS turn
                  ON turn.user_id = record.user_id
                 AND turn.session_id = record.thread_id
                 AND turn.turn_id = record.turn_id
                WHERE record.record_kind = 'turn_started'
            ), misordered_threads AS (
                SELECT record.user_id, record.thread_id
                FROM chat_protocol_records AS record
                GROUP BY record.user_id, record.thread_id, record.turn_id
                HAVING
                    min(record.sequence) FILTER (
                        WHERE record.record_kind = 'turn_completed'
                    )
                    < max(record.sequence) FILTER (
                        WHERE record.record_kind IN (
                            'item_started', 'item_delta', 'item_completed', 'error'
                        )
                    )
            ), candidate_threads AS (
                SELECT DISTINCT user_id, thread_id
                FROM misordered_threads
                UNION
                SELECT user_id, thread_id FROM turn_starts
                WHERE ordinal < previous_ordinal
            ), affected AS (
                SELECT candidate.user_id, candidate.thread_id
                FROM candidate_threads AS candidate
                WHERE NOT EXISTS (
                      SELECT 1
                      FROM chat_turns AS active
                      WHERE active.user_id = candidate.user_id
                        AND active.session_id = candidate.thread_id
                        AND active.status = 'inProgress'
                  )
            )
            SELECT
                record.*,
                record.sequence AS old_sequence,
                row_number() OVER (
                    PARTITION BY record.user_id, record.thread_id
                    ORDER BY
                        turn.ordinal,
                        CASE record.record_kind
                            WHEN 'turn_started' THEN 0
                            WHEN 'turn_completed' THEN 2
                            WHEN 'sidecar' THEN 3
                            WHEN 'context_marker' THEN 3
                            ELSE 1
                        END,
                        record.sequence
                ) AS new_sequence
            FROM chat_protocol_records AS record
            JOIN affected
              ON affected.user_id = record.user_id
             AND affected.thread_id = record.thread_id
            JOIN chat_turns AS turn
              ON turn.user_id = record.user_id
             AND turn.session_id = record.thread_id
             AND turn.turn_id = record.turn_id
            """,
            timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
        )
        await conn.execute(
            """
            CREATE INDEX chat_replay_order_repair_thread_idx
            ON chat_replay_order_repair (user_id, thread_id, old_sequence)
            """,
            timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
        )
        affected_count = int(
            await conn.fetchval(
                """
                SELECT COUNT(DISTINCT (user_id, thread_id))
                FROM chat_replay_order_repair
                """
            )
        )
        if affected_count:
            if await conn.fetchval("SELECT to_regclass('chat_turn_history')"):
                await conn.execute("""
                    DELETE FROM chat_turn_history AS history
                    WHERE EXISTS (SELECT 1 FROM chat_replay_order_repair AS repair
                        WHERE repair.user_id=history.user_id
                          AND repair.thread_id=history.thread_id)
                """)
            await conn.execute(
                """
                DELETE FROM chat_protocol_records AS record
                WHERE EXISTS (
                    SELECT 1
                    FROM chat_replay_order_repair AS repair
                    WHERE repair.user_id = record.user_id
                      AND repair.thread_id = record.thread_id
                )
                """,
                timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
            )
            await conn.execute(
                """
                INSERT INTO chat_protocol_records (
                    user_id, thread_id, turn_id, sequence,
                    source_key, source_sequence, record_kind,
                    payload, context_only, created_at
                )
                SELECT
                    user_id, thread_id, turn_id, new_sequence,
                    source_key, source_sequence, record_kind,
                    payload, context_only, created_at
                FROM chat_replay_order_repair
                ORDER BY user_id, thread_id, new_sequence
                """,
                timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
            )
            await conn.execute(
                """
                UPDATE chat_session_read_state AS cursor
                SET last_read_global_seq = coalesce((
                        SELECT max(repair.new_sequence)
                        FROM chat_replay_order_repair AS repair
                        WHERE repair.user_id = cursor.user_id
                          AND repair.thread_id = cursor.session_id
                          AND repair.old_sequence <= cursor.last_read_global_seq
                    ), 0),
                    updated_at = NOW()
                WHERE EXISTS (
                    SELECT 1
                    FROM chat_replay_order_repair AS repair
                    WHERE repair.user_id = cursor.user_id
                      AND repair.thread_id = cursor.session_id
                )
                """,
                timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
            )
            await conn.execute(
                """
                UPDATE chat_protocol_thread_state AS state
                SET next_sequence = repair.next_sequence,
                    updated_at = NOW()
                FROM (
                    SELECT user_id, thread_id, max(new_sequence) + 1 AS next_sequence
                    FROM chat_replay_order_repair
                    GROUP BY user_id, thread_id
                ) AS repair
                WHERE state.user_id = repair.user_id
                  AND state.thread_id = repair.thread_id
                """,
                timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
            )

        await conn.execute(
            "INSERT INTO chat_schema_migrations (name) VALUES ($1) "
            "ON CONFLICT (name) DO NOTHING",
            _REPLAY_ORDER_MIGRATION,
        )
        return bool(affected_count)


async def migrate_assistant_phase_hardcut(
    memory: RuntimeStore,
) -> AssistantPhaseHardcutReport:
    """Repair public phases and archive unauthoritative lifecycles."""

    async with memory._connection() as conn, conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '30s'")
        await conn.execute(
            "SELECT set_config('statement_timeout', $1, true)",
            f"{MIGRATION_STATEMENT_TIMEOUT_SECONDS}s",
            timeout=MIGRATION_EXECUTION_TIMEOUT_SECONDS,
        )
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            "vestry:assistant-phase-hardcut:v2",
        )
        # Desktop/local databases keep chat/RAG tables in the configured
        # schema while Automation owns its durable tables in ``memory``.
        # The cloud migration already runs with ``memory, public``; mirror the
        # split local layout without moving either authority or duplicating
        # schema-specific SQL.
        await conn.execute(
            """
            SELECT set_config(
                'search_path',
                quote_ident(current_schema()) || ', memory, public',
                true
            )
            """
        )
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_schema_migrations (
                name TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        if await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM chat_schema_migrations WHERE name = $1)",
            _ASSISTANT_PHASE_MIGRATION,
        ):
            return AssistantPhaseHardcutReport(applied=False)

        await conn.execute(
            assistant_phase_hardcut_sql(),
            timeout=_DATA_MIGRATION_COMMAND_TIMEOUT_SECONDS,
        )
        audit = await conn.fetchrow(
            """
            SELECT run_count, row_count, relation_manifest,
                   manifest_checksum, prior_destructive_cutover
            FROM chat_hardcut_archive_migrations
            WHERE migration_name = $1
            """,
            _ASSISTANT_PHASE_MIGRATION,
        )
        if audit is None:
            raise RuntimeError("assistant phase hard-cut omitted its audit manifest")
        raw_relation_manifest = audit["relation_manifest"]
        relation_manifest = (
            json.loads(raw_relation_manifest)
            if isinstance(raw_relation_manifest, str)
            else dict(raw_relation_manifest)
        )
        if not isinstance(relation_manifest, dict):
            raise RuntimeError(
                "assistant phase hard-cut emitted a non-object relation manifest"
            )
        await conn.execute(
            "INSERT INTO chat_schema_migrations (name) VALUES ($1)",
            _ASSISTANT_PHASE_MIGRATION,
        )
        return AssistantPhaseHardcutReport(
            applied=True,
            archived_run_count=int(audit["run_count"]),
            archived_row_count=int(audit["row_count"]),
            relation_manifest=relation_manifest,
            manifest_checksum=str(audit["manifest_checksum"]),
            prior_destructive_cutover=bool(audit["prior_destructive_cutover"]),
        )


__all__ = [
    "AssistantPhaseHardcutReport",
    "assistant_phase_hardcut_sql",
    "migrate_assistant_phase_hardcut",
    "migrate_canonical_replay_order",
    "migrate_chat_schema",
    "migrate_legacy_chat_hardcut",
]
