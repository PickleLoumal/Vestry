"""Unified event-sourced store for chat runs (VES-168).

This is the shared persistence substrate referenced by both VES-168 (WS
session actor process-replay) and VES-160 (ContextManager transcript, via
its Phase 1.5 rollout). The table is a superset (Codex ``RolloutItem``
superset): ``item_kind`` distinguishes record kinds. This module only ever
writes/reads ``emitted_event`` (already-emitted UI runtime events). The
``response_item`` / ``context_checkpoint`` kinds are reserved for VES-160
Phase 1.5 and are intentionally neither written nor read here.

Persist-before-deliver: the session actor calls :meth:`append_batch` before
fanning an event out to subscribers, mirroring Codex ``send_event_raw`` so a
reconnecting client can replay from ``after_seq`` without gaps.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.infrastructure.rag.memory import MemoryService
    from vestry.runtime.contracts import RuntimeStreamEvent

logger = get_logger(__name__)

ITEM_KIND_EMITTED_EVENT = "emitted_event"
# Reserved for VES-160 Phase 1.5 — not written or read by this module.
ITEM_KIND_RESPONSE_ITEM = "response_item"
ITEM_KIND_CONTEXT_CHECKPOINT = "context_checkpoint"

# Terminal runtime event names used by cold-recovery to detect whether a run
# reached a terminal state (otherwise it is marked aborted on restart).
TERMINAL_RUNTIME_EVENTS = frozenset({"run_completed", "run_failed"})


@dataclass(frozen=True, slots=True)
class ChatRunEventRecord:
    """One persisted chat-run event row.

    ``global_seq`` is the session-monotonic cursor used for ``after_seq``
    replay; ``seq`` mirrors the run-scoped ``RuntimeEventBase.sequence``.
    """

    global_seq: int
    run_id: str
    session_id: str
    seq: int
    item_kind: str
    event: dict[str, Any]
    created_at: datetime | None = None


class ChatRunEventStore:
    """Append/replay store for chat-run runtime events.

    Mirrors the shape of :class:`vestry.runtime.dream_jobs.DreamJobService`'s
    event log, but keyed on text ``run_id``/``session_id`` to match the chat
    runtime's identifiers and to expose a session-level replay cursor.
    """

    def __init__(self, *, memory: MemoryService) -> None:
        self._memory = memory

    async def append_batch(
        self,
        *,
        run_id: str,
        session_id: str,
        events: Sequence[RuntimeStreamEvent],
        item_kind: str = ITEM_KIND_EMITTED_EVENT,
    ) -> list[ChatRunEventRecord]:
        """Persist a batch of runtime events, returning their global cursors.

        Each event's run-scoped ``sequence`` becomes the ``seq`` column; the
        database assigns the session-monotonic ``global_seq``. Re-appending an
        already-stored ``(run_id, seq)`` is a no-op (``ON CONFLICT``), so a
        retried flush cannot duplicate rows.
        """
        if not events:
            return []
        payloads = [self._event_payload(event) for event in events]
        seqs = [int(getattr(event, "sequence", 0) or 0) for event in events]
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                INSERT INTO chat_run_events (run_id, session_id, seq, item_kind, event)
                SELECT $1, $2, batch.seq, $3, batch.event::jsonb
                FROM UNNEST($4::int[], $5::text[]) AS batch(seq, event)
                ON CONFLICT (run_id, seq) DO NOTHING
                RETURNING
                    global_seq, run_id, session_id, seq, item_kind, event, created_at
                """,
                run_id,
                session_id,
                item_kind,
                seqs,
                [json.dumps(payload) for payload in payloads],
            )
        return [self._record_from_row(row) for row in rows]

    async def list_events(
        self,
        *,
        run_id: str | None = None,
        session_id: str | None = None,
        after_seq: int = 0,
        item_kind: str | None = ITEM_KIND_EMITTED_EVENT,
        limit: int | None = None,
    ) -> list[ChatRunEventRecord]:
        """List events ordered by the session-monotonic ``global_seq``.

        ``after_seq`` is matched against ``global_seq`` so a reconnecting WS
        client can pass back the highest cursor it has already rendered. Pass
        ``run_id`` for run-scoped reads, ``session_id`` for session-scoped
        replay (the session actor's fan-out path).
        """
        if run_id is None and session_id is None:
            raise ValueError("list_events requires run_id or session_id")
        conditions = ["global_seq > $1"]
        params: list[Any] = [max(0, int(after_seq))]
        if run_id is not None:
            params.append(run_id)
            conditions.append(f"run_id = ${len(params)}")
        if session_id is not None:
            params.append(session_id)
            conditions.append(f"session_id = ${len(params)}")
        if item_kind is not None:
            params.append(item_kind)
            conditions.append(f"item_kind = ${len(params)}")
        sql = (
            "SELECT global_seq, run_id, session_id, seq, item_kind, event, created_at "
            "FROM chat_run_events WHERE "
            + " AND ".join(conditions)
            + " ORDER BY global_seq ASC"
        )
        if limit is not None:
            params.append(max(1, int(limit)))
            sql += f" LIMIT ${len(params)}"
        async with self._memory._connection() as conn:
            rows = await conn.fetch(sql, *params)
        return [self._record_from_row(row) for row in rows]

    async def latest_session_seq(self, session_id: str) -> int:
        """Return the highest ``global_seq`` persisted for a session (0 if none)."""
        async with self._memory._connection() as conn:
            value = await conn.fetchval(
                "SELECT COALESCE(MAX(global_seq), 0) FROM chat_run_events "
                "WHERE session_id = $1",
                session_id,
            )
        return int(value or 0)

    async def running_run_ids(self, session_id: str) -> list[str]:
        """Return run_ids in a session that never reached a terminal event.

        Used by cold recovery / restart to flag RUNNING turns as aborted
        (mirrors Dream's ``_claim_for_execution`` reconciliation).
        """
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT DISTINCT run_id
                FROM chat_run_events AS e
                WHERE session_id = $1
                  AND item_kind = 'emitted_event'
                  AND NOT EXISTS (
                      SELECT 1 FROM chat_run_events AS t
                      WHERE t.run_id = e.run_id
                        AND t.event->>'event' = ANY($2::text[])
                  )
                """,
                session_id,
                list(TERMINAL_RUNTIME_EVENTS),
            )
        return [str(row["run_id"]) for row in rows]

    # ------------------------------------------------------------------
    # TranscriptStore-compatible read interface (VES-160 Phase 1.5 seam).
    #
    # VES-160's ContextManager programs against a ``TranscriptStore`` port and
    # ships an interim RAG adapter. In Phase 1.5 it swaps that adapter to read
    # from this table without changing ContextManager itself. We provide the
    # read shape now (``emitted_event`` only); checkpoint/response-item reads
    # land with Phase 1.5.
    # ------------------------------------------------------------------

    async def read_session_transcript(
        self,
        session_id: str,
        *,
        after_seq: int = 0,
    ) -> list[ChatRunEventRecord]:
        """TranscriptStore-compatible: ordered transcript events for a session."""
        return await self.list_events(
            session_id=session_id,
            after_seq=after_seq,
            item_kind=ITEM_KIND_EMITTED_EVENT,
        )

    @staticmethod
    def _event_payload(event: RuntimeStreamEvent | Any) -> dict[str, Any]:
        if hasattr(event, "model_dump"):
            return event.model_dump(mode="json", exclude_none=True)
        if isinstance(event, dict):
            return event
        raise TypeError(f"Unsupported chat run event payload: {type(event)!r}")

    @staticmethod
    def _record_from_row(row: Any) -> ChatRunEventRecord:
        from vestry.infrastructure.rag.memory import MemoryService

        data = dict(row)
        raw_event = MemoryService._parse_jsonb(data.get("event"))
        event = raw_event if isinstance(raw_event, dict) else {}
        return ChatRunEventRecord(
            global_seq=int(data["global_seq"]),
            run_id=str(data["run_id"]),
            session_id=str(data["session_id"]),
            seq=int(data["seq"]),
            item_kind=str(data["item_kind"]),
            event=event,
            created_at=data.get("created_at"),
        )

    @staticmethod
    def event_names(records: Iterable[ChatRunEventRecord]) -> list[str]:
        return [str(record.event.get("event", "")) for record in records]


__all__ = [
    "ITEM_KIND_CONTEXT_CHECKPOINT",
    "ITEM_KIND_EMITTED_EVENT",
    "ITEM_KIND_RESPONSE_ITEM",
    "TERMINAL_RUNTIME_EVENTS",
    "ChatRunEventRecord",
    "ChatRunEventStore",
]
