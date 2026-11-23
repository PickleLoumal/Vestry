"""Unified event-sourced store for chat runs (VES-168 + VES-160 Phase 1.5).

This is the shared persistence substrate referenced by both VES-168 (WS
session actor process-replay) and VES-160 (ContextAssembler transcript, via
its Phase 1.5 rollout). The table is a **Codex ``RolloutItem`` superset**:
the ``item_kind`` column discriminates the record kinds that make up a
rollout (see :data:`CODEX_ROLLOUT_ITEM_KINDS`):

* ``emitted_event``     → Codex ``EventMsg``    — already-emitted UI runtime
  events.
* ``response_item``     → Codex ``ResponseItem`` — model-visible transcript
  items written after completed SessionActor turns.
* ``thread_item``       → Codex ``ThreadItem`` — user-input commitment
  notifications used by the UI to retire pending steers.
* ``context_checkpoint`` → Codex ``Compacted``  — token-budget compaction
  markers written by synthesis before a provider call crosses its threshold.

Durable item/lifecycle facts are committed before delivery. As in Codex's
rollout policy, active text/reasoning deltas are transient notifications;
the resident actor supplies their current item text on reconnect. Completion
stores the full item, and interruption stores one partial-text snapshot.
Durable ``after_seq`` cursors therefore track facts, not animation chunks.

Two read shapes are exposed:

* :meth:`read_session_transcript` — ``emitted_event`` only, used by the
  VES-168 WS ``after_seq`` replay path (process re-delivery).
* :meth:`read_session_rollout` — the full RolloutItem superset, used by the
  VES-160 Phase 1.5 ContextAssembler transcript adapter (rollout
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

    from vestry.infrastructure.runtime_store.store import RuntimeStore
    from vestry.runtime.contracts import (
        AnswerDocumentEvent,
        RunCompletedEvent,
        RunFailedEvent,
        RunInterruptedEvent,
        RuntimeStreamEvent,
        WorkActivityEvent,
    )
    from vestry.runtime.transcript_items import (
        ContextCheckpointItem,
        ModelRolloutItem,
    )

logger = get_logger(__name__)

# Codex RolloutItem superset discriminators (``chat_run_events.item_kind``).
ITEM_KIND_EMITTED_EVENT = "emitted_event"
# Model-visible response items and compaction checkpoints share this rollout.
ITEM_KIND_RESPONSE_ITEM = "response_item"
ITEM_KIND_THREAD_ITEM = "thread_item"
ITEM_KIND_CONTEXT_CHECKPOINT = "context_checkpoint"
# Private Evidence state paired atomically with a successful terminal. It is
# consumed by ContextAssembler but never projected into provider input or UI replay.
ITEM_KIND_ATTRIBUTION_FRONTIER = "attribution_frontier"

# Documentation/typing aid: maps the local ``item_kind`` discriminator onto
# the Codex ``RolloutItem`` variant it mirrors. Keeps the superset contract
# explicit so future kinds stay aligned with Codex semantics.
CODEX_ROLLOUT_ITEM_KINDS: Final[dict[str, str]] = {
    ITEM_KIND_EMITTED_EVENT: "EventMsg",
    ITEM_KIND_RESPONSE_ITEM: "ResponseItem",
    ITEM_KIND_THREAD_ITEM: "ThreadItem",
    ITEM_KIND_CONTEXT_CHECKPOINT: "Compacted",
    ITEM_KIND_ATTRIBUTION_FRONTIER: "CrossTurnEvidence",
}

# Kinds that participate in transcript / rollout reconstruction, in the order
# a forward replay should consider them. The reconstruction reverse-scans for
# the newest ``context_checkpoint`` then forward-replays the suffix.
TRANSCRIPT_ITEM_KINDS: Final[tuple[str, ...]] = (
    ITEM_KIND_EMITTED_EVENT,
    ITEM_KIND_RESPONSE_ITEM,
    ITEM_KIND_CONTEXT_CHECKPOINT,
    ITEM_KIND_ATTRIBUTION_FRONTIER,
)

# Terminal runtime event names used by cold-recovery to detect whether a run
# reached a terminal state (otherwise it is marked aborted on restart).
TERMINAL_RUNTIME_EVENTS = frozenset({"run_completed", "run_interrupted", "run_failed"})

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


class ChatRunEventInvariantError(RuntimeError):
    """The durable run log would violate its append-only lifecycle."""


class ChatRunTerminalInvariantError(ChatRunEventInvariantError):
    """A run already owns a different canonical terminal envelope."""


class ChatRunPostTerminalAppendError(ChatRunEventInvariantError):
    """New rollout state was submitted after the run became terminal."""


def is_invalid_event_value(exc: BaseException) -> bool:
    """The same payload cannot succeed after a Python or SQL data/size rejection."""
    import asyncpg

    if isinstance(exc, (ValueError, TypeError, OverflowError)):
        return True
    return isinstance(exc, asyncpg.PostgresError) and (exc.sqlstate or "")[:2] in {
        "22",
        "54",
    }


def is_permanent_event_write_failure(exc: BaseException) -> bool:
    """A rejected value/contract cannot succeed by resending the same event.

    Connection loss and cancellation do not establish a commit outcome. Keep
    those records for identity-based replay, as well as transient SQL failures
    such as serialization conflicts and resource contention.
    """
    if isinstance(exc, ChatRunEventInvariantError) or is_invalid_event_value(exc):
        return True
    import asyncpg

    return isinstance(exc, asyncpg.PostgresError) and (exc.sqlstate or "")[:2] in {
        "0A",
        "21",
        "23",
        "42",
        "44",
    }


class ChatRunEventStore:
    """Append/replay store for chat-run runtime events.

    Keyed on text ``run_id``/``session_id`` to match the Chat runtime's
    identifiers and expose a session-level replay cursor shared by interactive
    and Automation-originated turns.
    """

    def __init__(self, *, memory: RuntimeStore) -> None:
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
        payloads = [self._event_payload(event) for event in events]
        if any(payload.get("event") in TERMINAL_RUNTIME_EVENTS for payload in payloads):
            raise ValueError(
                "append_batch does not accept terminal events; use commit_terminal"
            )
        if any(str(getattr(event, "run_id", "")) != run_id for event in events):
            raise ValueError("every appended event must belong to append_batch.run_id")
        return await self._append_nonterminal_payloads(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            item_kind=item_kind,
            payloads=payloads,
            seqs=[int(getattr(event, "sequence", 0) or 0) for event in events],
            attribution_snapshots=tuple(
                event.evidence_records
                for event in events
                if getattr(event, "evidence_records", None) is not None
            ),
        )

    async def resolve_evidence(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        frontier_version: int,
        references: Sequence[str],
    ):
        """Resolve an owner-authorized visible turn's immutable claim check."""
        from vestry.infrastructure.runtime_store.attribution_records import (
            read_presentation_evidence,
        )

        async with self._memory._connection() as conn:
            raw = await conn.fetchval(
                "SELECT e.event->'frontier' FROM chat_run_events e "
                "JOIN chat_turns t ON t.user_id=e.user_id AND t.turn_id=e.run_id "
                "WHERE t.user_id=$1 AND t.session_id=$2 AND t.turn_id=$3 "
                "AND e.item_kind='emitted_event' AND e.seq=$4 "
                "AND e.event->>'event'='evidence_frontier_updated'",
                user_id,
                session_id,
                run_id,
                frontier_version,
            )
            if raw is None:
                raise KeyError(run_id)
            frontier = self._memory._parse_jsonb(raw)
            return await read_presentation_evidence(
                conn,
                frontier,
                user_id=user_id,
                references=references,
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
        async with self._memory._connection() as conn, conn.transaction():
            await self._lock_run_lifecycle(conn, run_id=run_id)
            await self._raise_if_terminal(
                conn,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                operation="append response items",
            )
            start = await self._next_item_kind_seq_on_connection(
                conn,
                run_id=run_id,
                item_kind=ITEM_KIND_RESPONSE_ITEM,
            )
            records = await self._append_payloads_on_connection(
                conn,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                item_kind=ITEM_KIND_RESPONSE_ITEM,
                payloads=[self._event_payload(item) for item in items],
                seqs=list(range(start, start + len(items))),
            )
            if len(records) != len(items):
                raise ChatRunEventInvariantError(
                    "response-item append did not commit its complete batch"
                )
        return sorted(records, key=lambda record: record.global_seq)

    async def append_thread_items_on_connection(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
        session_id: str,
        user_id: str,
        items: Sequence[dict[str, Any]],
        seqs: Sequence[int],
    ) -> list[ChatRunEventRecord]:
        """Append committed Codex ``ThreadItem`` payloads transactionally.

        The caller owns the run lifecycle lock. Repeating the same kind-scoped
        sequence is an idempotent no-op; a conflicting payload is an invariant
        violation.
        """

        if len(items) != len(seqs):
            raise ValueError("thread items and seqs must have equal length")
        if not items:
            return []
        await self._raise_if_terminal(
            conn,
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            operation="append a committed thread item",
        )
        records = await self._append_payloads_on_connection(
            conn,
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            item_kind=ITEM_KIND_THREAD_ITEM,
            payloads=items,
            seqs=seqs,
        )
        if len(records) != len(items):
            stored = await self._records_for_kind_on_connection(
                conn,
                run_id=run_id,
                item_kind=ITEM_KIND_THREAD_ITEM,
            )
            stored_by_seq = {record.seq: record for record in stored}
            for seq, item in zip(seqs, items, strict=True):
                existing = stored_by_seq.get(int(seq))
                if (
                    existing is None
                    or existing.session_id != session_id
                    or existing.user_id != user_id
                    or existing.event != item
                ):
                    raise ChatRunEventInvariantError(
                        "thread-item sequence already owns a different payload"
                    )
        return sorted(records, key=lambda record: record.global_seq)

    async def lock_run_lifecycle_on_connection(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
    ) -> None:
        """Acquire the canonical run lock before another lifecycle row lock."""

        await self._lock_run_lifecycle(conn, run_id=run_id)

    async def terminal_record_on_connection(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
    ) -> ChatRunEventRecord | None:
        """Return the canonical terminal while holding the run lifecycle lock."""

        await self._lock_run_lifecycle(conn, run_id=run_id)
        terminals = await self._terminal_records_on_connection(conn, run_id=run_id)
        if len(terminals) > 1:
            raise ChatRunTerminalInvariantError(
                f"run {run_id!r} already has multiple durable terminals"
            )
        return terminals[0] if terminals else None

    async def latest_financial_mission_update_on_connection(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
        session_id: str,
        user_id: str,
    ) -> ChatRunEventRecord | None:
        """Read the accepted Mission projection from the locked original run.

        ``PostgresChatTurnControl`` acquires the run lifecycle lock before its
        terminal participant calls this helper. Therefore the returned event
        belongs to the immutable pre-terminal prefix being committed.
        """

        rows = await conn.fetch(
            """
            SELECT global_seq, run_id, session_id, user_id, seq, item_kind,
                   event, created_at
            FROM chat_run_events
            WHERE run_id = $1
              AND item_kind = $2
              AND event->>'event' = ANY($3::text[])
              AND session_id = $4
              AND user_id = $5
            ORDER BY global_seq DESC
            LIMIT 1
            """,
            run_id,
            ITEM_KIND_EMITTED_EVENT,
            ["financial_mission_updated"],
            session_id,
            user_id,
        )
        return self.record_from_row(rows[0]) if rows else None

    async def commit_terminal(
        self,
        *,
        run_id: str,
        session_id: str,
        items: Sequence[ModelRolloutItem],
        terminal: RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
        user_id: str | None = None,
        preceding_events: Sequence[WorkActivityEvent | AnswerDocumentEvent] = (),
    ) -> list[ChatRunEventRecord]:
        """CAS-commit exactly one terminal and its optional typed rollout.

        Response items are inserted first so their ``global_seq`` values
        precede ``run_completed`` during reconstruction. The run-scoped
        transaction lock serializes terminal publication with every other
        append. An exact retry is idempotent; a different terminal envelope or
        rollout is a typed invariant failure.
        """

        async with self._memory._connection() as conn, conn.transaction():
            return await self.commit_terminal_on_connection(
                conn,
                run_id=run_id,
                session_id=session_id,
                items=items,
                terminal=terminal,
                **({"preceding_events": preceding_events} if preceding_events else {}),
                user_id=user_id,
            )

    async def commit_terminal_on_connection(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
        session_id: str,
        items: Sequence[ModelRolloutItem],
        terminal: RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
        user_id: str | None = None,
        preceding_events: Sequence[WorkActivityEvent | AnswerDocumentEvent] = (),
    ) -> list[ChatRunEventRecord]:
        """Commit a terminal inside the caller's lifecycle transaction."""

        if terminal.run_id != run_id:
            raise ValueError("terminal.run_id must match commit_terminal.run_id")
        terminal_payload = self._event_payload(terminal)
        terminal_name = terminal_payload.get("event")
        if terminal_name not in TERMINAL_RUNTIME_EVENTS:
            raise ValueError("commit_terminal requires a terminal runtime event")
        from vestry.runtime.contracts import (
            AnswerDocumentEvent,
            RunCompletedEvent,
            WorkActivityEvent,
        )

        for event in preceding_events:
            if event.run_id != run_id:
                raise ValueError("terminal events must belong to the same run")
            if isinstance(event, AnswerDocumentEvent):
                if (
                    not isinstance(terminal, RunCompletedEvent)
                    or len(preceding_events) != 1
                    or event.document != terminal.output.document
                    or event.attribution != terminal.output.attribution
                    or event.final_response_identity != terminal.final_response_identity
                ):
                    raise ValueError("final document must match its completed terminal")
            elif not isinstance(event, WorkActivityEvent) or event.status != "failed":
                raise ValueError(
                    "terminal activities must close the same run in sequence"
                )
        if [event.sequence for event in preceding_events] != list(
            range(terminal.sequence - len(preceding_events), terminal.sequence)
        ):
            raise ValueError("terminal events must precede their terminal in sequence")
        preceding_payloads = [self._event_payload(event) for event in preceding_events]
        item_payloads = [self._event_payload(item) for item in items]
        attribution_frontier = getattr(
            terminal,
            "attribution_frontier",
            None,
        )
        await self._lock_run_lifecycle(conn, run_id=run_id)
        frontier_payload = None
        if attribution_frontier is not None:
            from vestry.attribution.contracts import AttributionRunSnapshot
            from vestry.infrastructure.runtime_store.attribution_records import (
                append_snapshot,
                snapshot_frontier,
            )

            if isinstance(attribution_frontier, AttributionRunSnapshot):
                await append_snapshot(conn, attribution_frontier, user_id=user_id)
                attribution_frontier = snapshot_frontier(attribution_frontier)
            frontier_payload = {
                "type": "attribution_frontier",
                "run_id": run_id,
                "snapshot": attribution_frontier,
            }
        existing_terminals = await self._terminal_records_on_connection(
            conn,
            run_id=run_id,
        )
        if len(existing_terminals) > 1:
            raise ChatRunTerminalInvariantError(
                f"run {run_id!r} already has multiple durable terminals"
            )
        if existing_terminals:
            existing = existing_terminals[0]
            existing_items = await self._records_for_kind_on_connection(
                conn,
                run_id=run_id,
                item_kind=ITEM_KIND_RESPONSE_ITEM,
            )
            existing_frontiers = await self._records_for_kind_on_connection(
                conn,
                run_id=run_id,
                item_kind=ITEM_KIND_ATTRIBUTION_FRONTIER,
            )
            if (
                existing.session_id != session_id
                or existing.user_id != user_id
                or existing.event != terminal_payload
                or any(
                    record.session_id != session_id or record.user_id != user_id
                    for record in existing_items
                )
                or [record.event for record in existing_items] != item_payloads
                or [record.event for record in existing_frontiers]
                != ([frontier_payload] if frontier_payload is not None else [])
            ):
                raise ChatRunTerminalInvariantError(
                    f"run {run_id!r} already owns a different terminal commit"
                )
            if preceding_payloads:
                existing_events = await self._records_for_kind_on_connection(
                    conn, run_id=run_id, item_kind=ITEM_KIND_EMITTED_EVENT
                )
                expected = {
                    event.sequence: payload
                    for event, payload in zip(
                        preceding_events, preceding_payloads, strict=True
                    )
                }
                if {
                    record.seq: record.event
                    for record in existing_events
                    if record.seq in expected
                } != expected:
                    raise ChatRunTerminalInvariantError(
                        "terminal event retry differs from its durable commit"
                    )
            return []

        records: list[ChatRunEventRecord] = []
        if item_payloads:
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
                payloads=item_payloads,
                seqs=list(range(response_start, response_start + len(item_payloads))),
            )
            if len(response_records) != len(item_payloads):
                raise ChatRunEventInvariantError(
                    "terminal rollout response-item insert was incomplete"
                )
            records.extend(response_records)

        if frontier_payload is not None:
            frontier_records = await self._append_payloads_on_connection(
                conn,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                item_kind=ITEM_KIND_ATTRIBUTION_FRONTIER,
                payloads=[frontier_payload],
                seqs=[0],
            )
            if len(frontier_records) != 1:
                raise ChatRunEventInvariantError(
                    "terminal attribution-frontier insert was incomplete"
                )
            records.extend(frontier_records)

        terminal_records = await self._append_payloads_on_connection(
            conn,
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            item_kind=ITEM_KIND_EMITTED_EVENT,
            payloads=[*preceding_payloads, terminal_payload],
            seqs=[
                *(event.sequence for event in preceding_events),
                int(terminal.sequence),
            ],
        )
        if len(terminal_records) != len(preceding_events) + 1:
            raise ChatRunTerminalInvariantError(
                "terminal sequence is already occupied by another event"
            )
        records.extend(terminal_records)
        return sorted(records, key=lambda record: record.global_seq)

    async def append_context_checkpoint(
        self,
        *,
        run_id: str,
        session_id: str,
        checkpoint: ContextCheckpointItem,
        user_id: str,
    ) -> list[ChatRunEventRecord]:
        """Persist a compaction checkpoint with replacement history."""

        async with self._memory._connection() as conn, conn.transaction():
            records = await self.append_context_checkpoint_on_connection(
                conn,
                run_id=run_id,
                session_id=session_id,
                checkpoint=checkpoint,
                user_id=user_id,
            )
        return records

    async def append_context_checkpoint_on_connection(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
        session_id: str,
        checkpoint: ContextCheckpointItem,
        user_id: str,
    ) -> list[ChatRunEventRecord]:
        """Append a checkpoint inside the caller's existing transaction."""

        if checkpoint.created_for_run_id != run_id:
            raise ValueError(
                "checkpoint.created_for_run_id must match "
                "append_context_checkpoint.run_id"
            )

        await self._lock_run_lifecycle(conn, run_id=run_id)
        await self._raise_if_terminal(
            conn,
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            operation="append a context checkpoint",
        )
        payload = self._event_payload(checkpoint)
        existing_records = await self._records_for_kind_on_connection(
            conn,
            run_id=run_id,
            item_kind=ITEM_KIND_CONTEXT_CHECKPOINT,
        )
        existing = next(
            (
                record
                for record in reversed(existing_records)
                if record.event == payload
            ),
            None,
        )
        if existing is not None:
            records = [existing]
        else:
            start = await self._next_item_kind_seq_on_connection(
                conn,
                run_id=run_id,
                item_kind=ITEM_KIND_CONTEXT_CHECKPOINT,
            )
            records = await self._append_payloads_on_connection(
                conn,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                item_kind=ITEM_KIND_CONTEXT_CHECKPOINT,
                payloads=[payload],
                seqs=[start],
            )
            if len(records) != 1:
                raise ChatRunEventInvariantError(
                    "context-checkpoint append did not commit exactly once"
                )
        from vestry.runtime.chat_protocol import model_context_marker
        from vestry.runtime.chat_turn_control import (
            append_protocol_records_on_connection,
        )

        await append_protocol_records_on_connection(
            conn,
            user_id=user_id,
            thread_id=session_id,
            turn_id=run_id,
            records=[model_context_marker(records[0])],
        )
        return records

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

    async def _append_nonterminal_payloads(
        self,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None,
        item_kind: str,
        payloads: Sequence[dict[str, Any]],
        seqs: Sequence[int],
        attribution_snapshots: Sequence[Any] = (),
    ) -> list[ChatRunEventRecord]:
        if len(payloads) != len(seqs):
            raise ValueError("payloads and seqs must have the same length")
        if len(set(seqs)) != len(seqs):
            raise ValueError("one append batch cannot contain duplicate sequences")
        async with self._memory._connection() as conn, conn.transaction():
            await self._lock_run_lifecycle(conn, run_id=run_id)
            terminals = await self._terminal_records_on_connection(
                conn,
                run_id=run_id,
            )
            existing = await self._records_for_sequences_on_connection(
                conn,
                run_id=run_id,
                item_kind=item_kind,
                seqs=seqs,
            )
            existing_by_seq = {record.seq: record for record in existing}
            new_payloads: list[dict[str, Any]] = []
            new_seqs: list[int] = []
            for seq, payload in zip(seqs, payloads, strict=True):
                record = existing_by_seq.get(int(seq))
                if record is None:
                    new_seqs.append(int(seq))
                    new_payloads.append(payload)
                    continue
                if (
                    record.session_id != session_id
                    or record.user_id != user_id
                    or record.event != payload
                ):
                    raise ChatRunEventInvariantError(
                        f"run {run_id!r} sequence {seq} already owns different "
                        f"{item_kind!r} state"
                    )

            if terminals:
                if not new_seqs:
                    return existing
                raise ChatRunPostTerminalAppendError(
                    f"run {run_id!r} rejected {item_kind!r} state after terminal"
                )
            if not new_seqs:
                return existing
            if attribution_snapshots:
                from vestry.infrastructure.runtime_store.attribution_records import (
                    append_snapshot,
                )

                for snapshot in attribution_snapshots:
                    await append_snapshot(conn, snapshot, user_id=user_id)
            records = await self._append_payloads_on_connection(
                conn,
                run_id=run_id,
                session_id=session_id,
                user_id=user_id,
                item_kind=item_kind,
                payloads=new_payloads,
                seqs=new_seqs,
            )
            if len(records) != len(new_seqs):
                raise ChatRunEventInvariantError(
                    f"run {run_id!r} {item_kind!r} append lost its sequence CAS"
                )
            return sorted([*existing, *records], key=lambda record: record.seq)

    @staticmethod
    async def _lock_run_lifecycle(conn: asyncpg.Connection, *, run_id: str) -> None:
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            f"chat-run-lifecycle:{run_id}",
        )

    async def _raise_if_terminal(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None,
        operation: str,
    ) -> None:
        terminals = await self._terminal_records_on_connection(conn, run_id=run_id)
        if not terminals:
            return
        terminal = terminals[0]
        identity = f"{session_id!r}/{user_id!r}"
        raise ChatRunPostTerminalAppendError(
            f"cannot {operation} for terminal run {run_id!r} ({identity}); "
            f"terminal global_seq={terminal.global_seq}"
        )

    async def _terminal_records_on_connection(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
    ) -> list[ChatRunEventRecord]:
        rows = await conn.fetch(
            """
            SELECT global_seq, run_id, session_id, user_id, seq, item_kind,
                   event, created_at
            FROM chat_run_events
            WHERE run_id = $1
              AND item_kind = $2
              AND event->>'event' = ANY($3::text[])
            ORDER BY global_seq ASC
            """,
            run_id,
            ITEM_KIND_EMITTED_EVENT,
            sorted(TERMINAL_RUNTIME_EVENTS),
        )
        return [self.record_from_row(row) for row in rows]

    async def _records_for_kind_on_connection(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
        item_kind: str,
    ) -> list[ChatRunEventRecord]:
        rows = await conn.fetch(
            """
            SELECT global_seq, run_id, session_id, user_id, seq, item_kind,
                   event, created_at
            FROM chat_run_events
            WHERE run_id = $1 AND item_kind = $2
            ORDER BY seq ASC
            """,
            run_id,
            item_kind,
        )
        return [self.record_from_row(row) for row in rows]

    async def _records_for_sequences_on_connection(
        self,
        conn: asyncpg.Connection,
        *,
        run_id: str,
        item_kind: str,
        seqs: Sequence[int],
    ) -> list[ChatRunEventRecord]:
        rows = await conn.fetch(
            """
            SELECT global_seq, run_id, session_id, user_id, seq, item_kind,
                   event, created_at
            FROM chat_run_events
            WHERE run_id = $1 AND item_kind = $2 AND seq = ANY($3::int[])
            ORDER BY seq ASC
            """,
            run_id,
            item_kind,
            list(seqs),
        )
        return [self.record_from_row(row) for row in rows]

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
        return [self.record_from_row(row) for row in rows]

    async def next_event_sequence(self, *, run_id: str, user_id: str) -> int:
        async with self._memory._connection() as conn:
            return await conn.fetchval(
                """SELECT COALESCE(MAX(seq), -1) + 1 FROM chat_run_events
                   WHERE run_id=$1 AND user_id=$2 AND item_kind='emitted_event'""",
                run_id,
                user_id,
            )

    async def terminal_event_name(self, *, run_id: str, user_id: str) -> str | None:
        async with self._memory._connection() as conn:
            return await conn.fetchval(
                """SELECT event->>'event' FROM chat_run_events
                   WHERE run_id=$1 AND user_id=$2 AND item_kind='emitted_event'
                     AND event->>'event' = ANY($3::text[])
                   ORDER BY global_seq DESC LIMIT 1""",
                run_id,
                user_id,
                list(TERMINAL_RUNTIME_EVENTS),
            )

    async def has_permission_resolution(
        self, *, run_id: str, session_id: str, user_id: str, call_id: str
    ) -> bool:
        async with self._memory._connection() as conn:
            return await conn.fetchval(
                """SELECT EXISTS (SELECT 1 FROM chat_run_events
                   WHERE run_id=$1 AND session_id=$2 AND user_id=$3
                     AND item_kind='emitted_event'
                     AND event->>'event' = 'tool_permission_resolved'
                     AND event->>'call_id' = $4)""",
                run_id,
                session_id,
                user_id,
                call_id,
            )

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
        event_names: Sequence[str] | None = None,
    ) -> list[ChatRunEventRecord]:
        """List events ordered by the session-monotonic ``global_seq``.

        ``after_seq`` is matched against ``global_seq`` so a reconnecting WS
        client can pass back the highest cursor it has already rendered. Pass
        ``run_id`` for run-scoped reads, ``session_id`` for session-scoped
        replay (the session actor's fan-out path).

        ``run_ids`` reads an exact set of rollout rows and may be used without a
        ``session_id``. Canonical thread forks no longer query this store: they
        copy immutable, thread-owned protocol records. An empty sequence matches
        nothing.

        Filter by a single ``item_kind`` (default ``emitted_event``) or, for
        rollout reads spanning the superset, pass ``item_kinds`` (an
        ``item_kind IN (...)`` match) which takes precedence. Pass
        ``item_kind=None`` and no ``item_kinds`` to read every kind.
        """
        if run_id is None and session_id is None and run_ids is None:
            raise ValueError("list_events requires run_id, run_ids, or session_id")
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
        if event_names is not None:
            params.append(list(event_names))
            conditions.append(f"event->>'event' = ANY(${len(params)}::text[])")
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
            records = [self.record_from_row(row) for row in rows]
        return records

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
            # Fold the journal once per run. Probing for a terminal for every
            # token event repeats the same turn scan during session recovery.
            # Keep the legacy NULL-owner rule: any owner's terminal settles a
            # NULL-owned run, while owned runs only see their own terminal.
            rows = await conn.fetch(
                f"""
                WITH runs AS MATERIALIZED (
                    SELECT user_id, run_id,
                           BOOL_OR(COALESCE(
                               event->>'event' = ANY(${terminal_param}::text[]),
                               FALSE
                           )) AS has_terminal
                    FROM chat_run_events
                    WHERE {" AND ".join(conditions)}
                    GROUP BY user_id, run_id
                )
                SELECT DISTINCT e.run_id
                FROM runs AS e
                WHERE NOT e.has_terminal
                  AND (e.user_id IS NOT NULL OR NOT EXISTS (
                      SELECT 1 FROM runs AS t
                      WHERE t.run_id = e.run_id AND t.has_terminal
                  ))
                """,
                *params,
                list(TERMINAL_RUNTIME_EVENTS),
            )
        return [str(row["run_id"]) for row in rows]

    # ------------------------------------------------------------------
    # TranscriptStore-compatible read interface (VES-160 Phase 1.5 seam).
    #
    # VES-160's ContextAssembler programs against a ``TranscriptStore`` port and
    # ships an interim RAG adapter. In Phase 1.5 it swaps that adapter to read
    # from this table without changing ContextAssembler itself.
    # ------------------------------------------------------------------

    async def read_session_transcript(
        self,
        session_id: str,
        *,
        after_seq: int = 0,
        run_ids: Sequence[str] | None = None,
        user_id: str | None = None,
    ) -> list[ChatRunEventRecord]:
        """VES-168 WS replay: ordered UI lifecycle rows for a session.

        Includes emitted runtime events and committed thread items. This is
        distinct from the full rollout used to rebuild model context.
        """
        return await self.list_events(
            session_id=None if run_ids is not None else session_id,
            after_seq=after_seq,
            item_kind=None,
            item_kinds=(ITEM_KIND_EMITTED_EVENT, ITEM_KIND_THREAD_ITEM),
            run_ids=run_ids,
            user_id=user_id,
        )

    async def read_session_rollout(
        self,
        session_id: str,
        *,
        after_seq: int = 0,
        item_kinds: Sequence[str] = TRANSCRIPT_ITEM_KINDS,
        run_ids: Sequence[str] | None = None,
        user_id: str | None = None,
    ) -> list[ChatRunEventRecord]:
        """VES-160 Phase 1.5: ordered rollout records (RolloutItem superset).

        Unlike :meth:`read_session_transcript` (``emitted_event`` only), this
        returns the full superset — emitted events plus the reserved
        ``response_item`` / ``context_checkpoint`` kinds — so ContextAssembler
        transcript adapter can run rollout reconstruction (reverse-scan the
        newest checkpoint, then forward-replay the suffix). Ordered by
        ``global_seq`` and matched against ``after_seq``, aligning the cursor
        with the VES-168 resume endpoint. Pass ``run_ids`` to read the exact
        Turns visible in a thread, including inherited source Turns.
        """
        return await self.list_events(
            session_id=None if run_ids is not None else session_id,
            after_seq=after_seq,
            item_kinds=item_kinds,
            run_ids=run_ids,
            user_id=user_id,
        )

    @staticmethod
    def _event_payload(event: RuntimeStreamEvent | Any) -> dict[str, Any]:
        if hasattr(event, "model_dump"):
            payload = event.model_dump(mode="json", exclude_none=True)
            if payload.get("event") in {
                "assistant_message_started",
                "assistant_message_delta",
                "assistant_message",
            }:
                # null is a deliberate unresolved phase, distinct from a
                # malformed legacy record that omitted the phase contract.
                payload["phase"] = event.phase
            return payload
        if isinstance(event, dict):
            return event
        raise TypeError(f"Unsupported chat run event payload: {type(event)!r}")

    @staticmethod
    def record_from_row(row: Any) -> ChatRunEventRecord:
        from vestry.infrastructure.runtime_store.store import RuntimeStore

        data = dict(row)
        raw_event = RuntimeStore._parse_jsonb(data.get("event"))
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
    "ITEM_KIND_ATTRIBUTION_FRONTIER",
    "ITEM_KIND_CONTEXT_CHECKPOINT",
    "ITEM_KIND_EMITTED_EVENT",
    "ITEM_KIND_RESPONSE_ITEM",
    "TERMINAL_RUNTIME_EVENTS",
    "TRANSCRIPT_ITEM_KINDS",
    "ChatRunEventInvariantError",
    "ChatRunEventRecord",
    "ChatRunEventStore",
    "ChatRunPostTerminalAppendError",
    "ChatRunTerminalInvariantError",
]
