"""Unified event-sourced store for chat runs (VES-168 + VES-160 Phase 1.5).

This is the shared persistence substrate referenced by both VES-168 (WS
session actor process-replay) and VES-160 (ContextManager transcript, via
its Phase 1.5 rollout). The table is a **Codex ``RolloutItem`` superset**:
the ``item_kind`` column discriminates the record kinds that make up a
rollout (see :data:`CODEX_ROLLOUT_ITEM_KINDS`):

* ``emitted_event``     → Codex ``EventMsg``    — already-emitted UI runtime
  events.
* ``response_item``     → Codex ``ResponseItem`` — model-visible transcript
  items written after completed SessionActor turns.
* ``context_checkpoint`` → Codex ``Compacted``  — token-budget compaction
  markers written by synthesis before a provider call crosses its threshold.

Persist-before-deliver: the session actor calls :meth:`append_batch` before
fanning an event out to subscribers, mirroring Codex ``send_event_raw`` so a
reconnecting client can replay from ``after_seq`` without gaps.

Two read shapes are exposed:

* :meth:`read_session_transcript` — ``emitted_event`` only, used by the
  VES-168 WS ``after_seq`` replay path (process re-delivery).
* :meth:`read_session_rollout` — the full RolloutItem superset, used by the
  VES-160 Phase 1.5 ContextManager transcript adapter (rollout
  reconstruction). Both order by the session-monotonic ``global_seq`` so the
  cursor semantics match the resume endpoint.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final

from vestry.logging import get_logger

if TYPE_CHECKING:
    import asyncpg

    from vestry.infrastructure.rag.memory import MemoryService
    from vestry.runtime.contracts import RunCompletedEvent, RuntimeStreamEvent
    from vestry.runtime.transcript_items import (
        ContextCheckpointItem,
        ModelRolloutItem,
    )

logger = get_logger(__name__)

# Codex RolloutItem superset discriminators (``chat_run_events.item_kind``).
ITEM_KIND_EMITTED_EVENT = "emitted_event"
# Model-visible response items and compaction checkpoints share this rollout.
ITEM_KIND_RESPONSE_ITEM = "response_item"
ITEM_KIND_CONTEXT_CHECKPOINT = "context_checkpoint"

# Documentation/typing aid: maps the local ``item_kind`` discriminator onto
# the Codex ``RolloutItem`` variant it mirrors. Keeps the superset contract
# explicit so future kinds stay aligned with Codex semantics.
CODEX_ROLLOUT_ITEM_KINDS: Final[dict[str, str]] = {
    ITEM_KIND_EMITTED_EVENT: "EventMsg",
    ITEM_KIND_RESPONSE_ITEM: "ResponseItem",
    ITEM_KIND_CONTEXT_CHECKPOINT: "Compacted",
}

# Kinds that participate in transcript / rollout reconstruction, in the order
# a forward replay should consider them. The reconstruction reverse-scans for
# the newest ``context_checkpoint`` then forward-replays the suffix.
TRANSCRIPT_ITEM_KINDS: Final[tuple[str, ...]] = (
    ITEM_KIND_EMITTED_EVENT,
    ITEM_KIND_RESPONSE_ITEM,
    ITEM_KIND_CONTEXT_CHECKPOINT,
)

# Terminal runtime event names used by cold-recovery to detect whether a run
# reached a terminal state (otherwise it is marked aborted on restart).
TERMINAL_RUNTIME_EVENTS = frozenset({"run_completed", "run_failed"})

# Persisted events that represent new user-visible work or a decision waiting
# on the user. Consumers use this shared contract for lifecycle projection and
# durable session read cursors; streaming deltas never make a session unread.
ATTENTION_RUNTIME_EVENTS = frozenset(
    {*TERMINAL_RUNTIME_EVENTS, "tool_permission_request"}
)


@dataclass(frozen=True, slots=True)
class ChatRunEventRecord:
    """One persisted chat-run event row.

    ``global_seq`` is the session-monotonic cursor used for ``after_seq``
    replay; ``seq`` mirrors the run-scoped ``RuntimeEventBase.sequence``.
    """

    global_seq: int
    run_id: str
    session_id: str
    user_id: str | None
    seq: int
    item_kind: str
    event: dict[str, Any]
    created_at: datetime | None = None


class ChatRunEventStore:
    """Append/replay store for chat-run runtime events.

    Keyed on text ``run_id``/``session_id`` to match the Chat runtime's
    identifiers and expose a session-level replay cursor shared by interactive
    and Automation-originated turns.
    """

    def __init__(self, *, memory: MemoryService) -> None:
        self._memory = memory

    async def append_batch(
        self,
        *,
        run_id: str,
        session_id: str,
        events: Sequence[RuntimeStreamEvent],
        user_id: str | None = None,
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
        return await self._append_payloads(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            item_kind=item_kind,
            payloads=[self._event_payload(event) for event in events],
            seqs=[int(getattr(event, "sequence", 0) or 0) for event in events],
        )

    async def append_response_items(
        self,
        *,
        run_id: str,
        session_id: str,
        items: Sequence[ModelRolloutItem],
        user_id: str | None = None,
    ) -> list[ChatRunEventRecord]:
        """Persist model-visible response items in a kind-scoped seq namespace."""

        if not items:
            return []
        start = await self._next_item_kind_seq(
            run_id=run_id,
            item_kind=ITEM_KIND_RESPONSE_ITEM,
        )
        seqs = list(range(start, start + len(items)))
        return await self._append_payloads(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            item_kind=ITEM_KIND_RESPONSE_ITEM,
            payloads=[self._event_payload(item) for item in items],
            seqs=seqs,
        )

    async def append_completed_rollout(
        self,
        *,
        run_id: str,
        session_id: str,
        items: Sequence[ModelRolloutItem],
        terminal: RunCompletedEvent,
        user_id: str | None = None,
    ) -> list[ChatRunEventRecord]:
        """Atomically persist a typed rollout and its public terminal event.

        Response items are inserted first so their ``global_seq`` values
        precede ``run_completed`` during full-rollout reconstruction.  The
        transaction-scoped advisory lock makes a repeated/concurrent commit
        for the same run idempotent: once a terminal exists, no additional
        response items are appended and no event is re-delivered.
        """

        if terminal.run_id != run_id:
            raise ValueError(
                "terminal.run_id must match append_completed_rollout.run_id"
            )
        if terminal.event != "run_completed":
            raise ValueError("append_completed_rollout requires run_completed")

        async with self._memory._connection() as conn, conn.transaction():
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                f"chat-run-rollout:{run_id}",
            )
            terminal_exists = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM chat_run_events
                    WHERE run_id = $1
                      AND session_id = $2
                      AND item_kind = $3
                      AND event->>'event' = 'run_completed'
                )
                """,
                run_id,
                session_id,
                ITEM_KIND_EMITTED_EVENT,
            )
            if bool(terminal_exists):
                return []

            records: list[ChatRunEventRecord] = []
            if items:
                response_start = await self._next_item_kind_seq_on_connection(
                    conn,
                    run_id=run_id,
                    item_kind=ITEM_KIND_RESPONSE_ITEM,
                )
                response_records = await self._append_payloads_on_connection(
                    conn,
                    run_id=run_id,
                    session_id=session_id,
                    user_id=user_id,
                    item_kind=ITEM_KIND_RESPONSE_ITEM,
                    payloads=[self._event_payload(item) for item in items],
                    seqs=list(
                        range(response_start, response_start + len(items))
                    ),
                )
                if len(response_records) != len(items):
                    raise RuntimeError(
                        "completed rollout response-item insert was incomplete"
                    )
                records.extend(response_records)

            terminal_records = await self._append_payloads_on_connection(
                conn,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                item_kind=ITEM_KIND_EMITTED_EVENT,
                payloads=[self._event_payload(terminal)],
                seqs=[int(terminal.sequence)],
            )
            if len(terminal_records) != 1:
                raise RuntimeError("completed rollout terminal insert was incomplete")
            records.extend(terminal_records)
        return sorted(records, key=lambda record: record.global_seq)

    async def append_context_checkpoint(
        self,
        *,
        run_id: str,
        session_id: str,
        checkpoint: ContextCheckpointItem,
        user_id: str | None = None,
    ) -> list[ChatRunEventRecord]:
        """Persist a compaction checkpoint with replacement history."""

        start = await self._next_item_kind_seq(
            run_id=run_id,
            item_kind=ITEM_KIND_CONTEXT_CHECKPOINT,
        )
        return await self._append_payloads(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            item_kind=ITEM_KIND_CONTEXT_CHECKPOINT,
            payloads=[self._event_payload(checkpoint)],
            seqs=[start],
        )

    async def _next_item_kind_seq(self, *, run_id: str, item_kind: str) -> int:
        async with self._memory._connection() as conn:
            return await self._next_item_kind_seq_on_connection(
                conn,
                run_id=run_id,
                item_kind=item_kind,
            )

    @staticmethod
    async def _next_item_kind_seq_on_connection(
        conn: asyncpg.Connection,
        *,
        run_id: str,
        item_kind: str,
    ) -> int:
        value = await conn.fetchval(
            "SELECT COALESCE(MAX(seq), -1) FROM chat_run_events "
            "WHERE run_id = $1 AND item_kind = $2",
            run_id,
            item_kind,
        )
        return int(value or 0) + 1

    async def _append_payloads(
        self,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None,
        item_kind: str,
        payloads: Sequence[dict[str, Any]],
        seqs: Sequence[int],
    ) -> list[ChatRunEventRecord]:
        async with self._memory._connection() as conn:
            return await self._append_payloads_on_connection(
                conn,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                item_kind=item_kind,
                payloads=payloads,
                seqs=seqs,
            )

    async def _append_payloads_on_connection(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None,
        item_kind: str,
        payloads: Sequence[dict[str, Any]],
        seqs: Sequence[int],
    ) -> list[ChatRunEventRecord]:
        rows = await conn.fetch(
            """
            INSERT INTO chat_run_events (
                run_id, session_id, user_id, seq, item_kind, event
            )
            SELECT $1, $2, $3, batch.seq, $4, batch.event::jsonb
            FROM UNNEST($5::int[], $6::text[]) AS batch(seq, event)
            ON CONFLICT (run_id, item_kind, seq) DO NOTHING
            RETURNING
                global_seq, run_id, session_id, user_id, seq, item_kind,
                event, created_at
            """,
            run_id,
            session_id,
            user_id,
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
        item_kinds: Sequence[str] | None = None,
        run_ids: Sequence[str] | None = None,
        user_id: str | None = None,
        limit: int | None = None,
    ) -> list[ChatRunEventRecord]:
        """List events ordered by the session-monotonic ``global_seq``.

        ``after_seq`` is matched against ``global_seq`` so a reconnecting WS
        client can pass back the highest cursor it has already rendered. Pass
        ``run_id`` for run-scoped reads, ``session_id`` for session-scoped
        replay (the session actor's fan-out path).

        ``run_ids`` (VES-168 active-chain filter) restricts a session-scoped
        replay to a set of runs (``run_id IN (...)``) so reconnects only see
        the active branch plus in-flight runs. An empty sequence matches nothing.

        Filter by a single ``item_kind`` (default ``emitted_event``) or, for
        rollout reads spanning the superset, pass ``item_kinds`` (an
        ``item_kind IN (...)`` match) which takes precedence. Pass
        ``item_kind=None`` and no ``item_kinds`` to read every kind.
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
        if user_id is not None:
            params.append(user_id)
            conditions.append(f"user_id = ${len(params)}")
        if run_ids is not None:
            params.append(list(run_ids))
            conditions.append(f"run_id = ANY(${len(params)}::text[])")
        if item_kinds is not None:
            params.append(list(item_kinds))
            conditions.append(f"item_kind = ANY(${len(params)}::text[])")
        elif item_kind is not None:
            params.append(item_kind)
            conditions.append(f"item_kind = ${len(params)}")
        sql = (
            "SELECT global_seq, run_id, session_id, user_id, seq, item_kind, "
            "event, created_at "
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

    async def latest_session_seq(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> int:
        """Return the highest ``global_seq`` persisted for a session (0 if none)."""
        conditions = ["session_id = $1"]
        params: list[Any] = [session_id]
        if user_id is not None:
            params.append(user_id)
            conditions.append(f"user_id = ${len(params)}")
        async with self._memory._connection() as conn:
            value = await conn.fetchval(
                "SELECT COALESCE(MAX(global_seq), 0) FROM chat_run_events "
                "WHERE " + " AND ".join(conditions),
                *params,
            )
        return int(value or 0)

    async def running_run_ids(
        self, session_id: str, *, user_id: str | None = None
    ) -> list[str]:
        """Return run_ids in a session that never reached a terminal event.

        Used by cold recovery / restart to flag RUNNING turns as aborted
        (mirrors Dream's ``_claim_for_execution`` reconciliation).
        """
        async with self._memory._connection() as conn:
            conditions = ["session_id = $1", "item_kind = 'emitted_event'"]
            params: list[Any] = [session_id]
            if user_id is not None:
                params.append(user_id)
                conditions.append(f"user_id = ${len(params)}")
            terminal_param = len(params) + 1
            rows = await conn.fetch(
                f"""
                SELECT DISTINCT run_id
                FROM chat_run_events AS e
                WHERE {" AND ".join(conditions)}
                  AND NOT EXISTS (
                      SELECT 1 FROM chat_run_events AS t
                      WHERE t.run_id = e.run_id
                        AND t.session_id = e.session_id
                        AND t.item_kind = e.item_kind
                        AND (e.user_id IS NULL OR t.user_id = e.user_id)
                        AND t.event->>'event' = ANY(${terminal_param}::text[])
                  )
                """,
                *params,
                list(TERMINAL_RUNTIME_EVENTS),
            )
        return [str(row["run_id"]) for row in rows]

    # ------------------------------------------------------------------
    # TranscriptStore-compatible read interface (VES-160 Phase 1.5 seam).
    #
    # VES-160's ContextManager programs against a ``TranscriptStore`` port and
    # ships an interim RAG adapter. In Phase 1.5 it swaps that adapter to read
    # from this table without changing ContextManager itself.
    # ------------------------------------------------------------------

    async def read_session_transcript(
        self,
        session_id: str,
        *,
        after_seq: int = 0,
        run_ids: Sequence[str] | None = None,
        user_id: str | None = None,
    ) -> list[ChatRunEventRecord]:
        """VES-168 WS replay: ordered ``emitted_event`` rows for a session.

        Used by the session actor's ``after_seq`` re-delivery path. This is
        the *process replay* shape (emitted UI events only), distinct from the
        rollout shape used to rebuild the model transcript. Pass ``run_ids`` to
        restrict the replay to the active branch plus in-flight runs.
        """
        return await self.list_events(
            session_id=session_id,
            after_seq=after_seq,
            item_kind=ITEM_KIND_EMITTED_EVENT,
            run_ids=run_ids,
            user_id=user_id,
        )

    async def read_session_rollout(
        self,
        session_id: str,
        *,
        after_seq: int = 0,
        item_kinds: Sequence[str] = TRANSCRIPT_ITEM_KINDS,
        user_id: str | None = None,
    ) -> list[ChatRunEventRecord]:
        """VES-160 Phase 1.5: ordered rollout records (RolloutItem superset).

        Unlike :meth:`read_session_transcript` (``emitted_event`` only), this
        returns the full superset — emitted events plus the reserved
        ``response_item`` / ``context_checkpoint`` kinds — so the ContextManager
        transcript adapter can run rollout reconstruction (reverse-scan the
        newest checkpoint, then forward-replay the suffix). Ordered by
        ``global_seq`` and matched against ``after_seq``, aligning the cursor
        with the VES-168 resume endpoint.
        """
        return await self.list_events(
            session_id=session_id,
            after_seq=after_seq,
            item_kinds=item_kinds,
            user_id=user_id,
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
            user_id=str(data["user_id"]) if data.get("user_id") is not None else None,
            seq=int(data["seq"]),
            item_kind=str(data["item_kind"]),
            event=event,
            created_at=data.get("created_at"),
        )

    @staticmethod
    def event_names(records: Iterable[ChatRunEventRecord]) -> list[str]:
        return [str(record.event.get("event", "")) for record in records]


__all__ = [
    "CODEX_ROLLOUT_ITEM_KINDS",
    "ITEM_KIND_CONTEXT_CHECKPOINT",
    "ITEM_KIND_EMITTED_EVENT",
    "ITEM_KIND_RESPONSE_ITEM",
    "TERMINAL_RUNTIME_EVENTS",
    "TRANSCRIPT_ITEM_KINDS",
    "ChatRunEventRecord",
    "ChatRunEventStore",
]
