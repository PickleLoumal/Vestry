"""PostgreSQL read-cursor persistence for event-sourced chat sessions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from vestry.application.services.session_read_state import (
    SessionReadState,
)
from vestry.runtime.chat_run_events import ATTENTION_RUNTIME_EVENTS

if TYPE_CHECKING:
    from vestry.infrastructure.rag.memory import MemoryService


_ATTENTION_EVENTS = sorted(ATTENTION_RUNTIME_EVENTS)


def _state_from_row(row: Any) -> SessionReadState:
    return SessionReadState(
        session_id=str(row["session_id"]),
        last_read_global_seq=int(row["last_read_global_seq"] or 0),
        latest_attention_global_seq=int(row["latest_attention_global_seq"] or 0),
    )


class PostgresSessionReadStateRepository:
    """Store a per-owner cursor over persisted attention events."""

    def __init__(self, *, memory: MemoryService) -> None:
        self._memory = memory

    async def get_states(
        self,
        session_ids: list[str],
        *,
        user_id: str,
    ) -> dict[str, SessionReadState]:
        if not session_ids:
            return {}
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                WITH requested AS (
                    SELECT UNNEST($1::text[]) AS session_id
                ),
                latest_attention AS (
                    SELECT e.session_id, MAX(e.global_seq) AS global_seq
                    FROM chat_run_events AS e
                    JOIN requested AS requested_session
                      ON requested_session.session_id = e.session_id
                    WHERE e.user_id = $2
                      AND e.item_kind = 'emitted_event'
                      AND e.event->>'event' = ANY($3::text[])
                    GROUP BY e.session_id
                )
                SELECT
                    requested_session.session_id,
                    COALESCE(cursor.last_read_global_seq, 0)
                        AS last_read_global_seq,
                    COALESCE(latest.global_seq, 0)
                        AS latest_attention_global_seq
                FROM requested AS requested_session
                JOIN rag_session_meta AS meta
                  ON meta.session_id = requested_session.session_id
                 AND meta.user_id = $2
                LEFT JOIN chat_session_read_cursors AS cursor
                  ON cursor.session_id = requested_session.session_id
                 AND cursor.user_id = $2
                LEFT JOIN latest_attention AS latest
                  ON latest.session_id = requested_session.session_id
                """,
                session_ids,
                user_id,
                _ATTENTION_EVENTS,
            )
        return {
            state.session_id: state for state in (_state_from_row(row) for row in rows)
        }

    async def mark_read(
        self,
        session_id: str,
        *,
        user_id: str,
        through_global_seq: int | None = None,
    ) -> SessionReadState | None:
        requested_seq = (
            max(0, int(through_global_seq)) if through_global_seq is not None else None
        )
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                WITH owned_session AS (
                    SELECT session_id
                    FROM rag_session_meta
                    WHERE session_id = $1 AND user_id = $2
                ),
                latest_attention AS (
                    SELECT COALESCE(MAX(global_seq), 0) AS global_seq
                    FROM chat_run_events
                    WHERE session_id = $1
                      AND user_id = $2
                      AND item_kind = 'emitted_event'
                      AND event->>'event' = ANY($4::text[])
                ),
                target AS (
                    SELECT LEAST(
                        latest.global_seq,
                        COALESCE($3::bigint, latest.global_seq)
                    ) AS global_seq
                    FROM owned_session
                    CROSS JOIN latest_attention AS latest
                ),
                upserted AS (
                    INSERT INTO chat_session_read_cursors (
                        user_id, session_id, last_read_global_seq, updated_at
                    )
                    SELECT $2, $1, target.global_seq, NOW()
                    FROM target
                    ON CONFLICT (user_id, session_id) DO UPDATE SET
                        last_read_global_seq = GREATEST(
                            chat_session_read_cursors.last_read_global_seq,
                            EXCLUDED.last_read_global_seq
                        ),
                        updated_at = NOW()
                    RETURNING last_read_global_seq
                )
                SELECT
                    $1::text AS session_id,
                    upserted.last_read_global_seq,
                    latest.global_seq AS latest_attention_global_seq
                FROM upserted
                CROSS JOIN latest_attention AS latest
                """,
                session_id,
                user_id,
                requested_seq,
                _ATTENTION_EVENTS,
            )
        return _state_from_row(row) if row is not None else None

    async def count_unread_automation_sessions(self, *, user_id: str) -> int:
        async with self._memory._connection() as conn:
            count = await conn.fetchval(
                """
                WITH latest_attention AS (
                    SELECT e.session_id, MAX(e.global_seq) AS global_seq
                    FROM chat_run_events AS e
                    JOIN rag_session_meta AS meta
                     ON meta.session_id = e.session_id
                     AND meta.user_id = $1
                     AND meta.source_kind = 'automation'
                     AND meta.archived_at IS NULL
                    WHERE e.user_id = $1
                      AND e.item_kind = 'emitted_event'
                      AND e.event->>'event' = ANY($2::text[])
                    GROUP BY e.session_id
                )
                SELECT COUNT(*)
                FROM latest_attention AS latest
                LEFT JOIN chat_session_read_cursors AS cursor
                  ON cursor.session_id = latest.session_id
                 AND cursor.user_id = $1
                WHERE latest.global_seq > COALESCE(
                    cursor.last_read_global_seq,
                    0
                )
                """,
                user_id,
                _ATTENTION_EVENTS,
            )
        return int(count or 0)
