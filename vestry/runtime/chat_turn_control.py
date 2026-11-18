"""Durable Chat turn lifecycle and steer-input queue.

This Module is Vestry's single owner for the Codex-style turn Interface:
``turn/start`` admission, ``turn/steer`` pending input, exact interruption,
and terminal status.  The Postgres adapter commits a new turn and its durable
intent fence in one transaction; the in-memory adapter implements the same
Interface for isolated runtime tests.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, Protocol
from uuid import UUID

from vestry.runtime.chat_protocol_error import project_codex_turn_error
from vestry.runtime.chat_run_events import ChatRunEventRecord, ChatRunEventStore
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    RunCompletedEvent,
    RunFailedEvent,
    RunInterruptedEvent,
    WorkActivityEvent,
)
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    DurableIntentLeaseLost,
    IntentFrontierCheckpoint,
    encode_durable_payload,
)
from vestry.runtime.transcript_items import (
    ModelResponseItem,
    ModelRolloutItem,
    provider_message_content_from_chat_input,
    response_item_from_message,
    validate_response_item,
)

TurnKind = Literal["regular", "automation"]
TurnInputState = Literal["pending", "committed", "cancelled"]
PrepareChatInput = Callable[[], AbstractAsyncContextManager[None]]
ProtocolRecordKind = Literal[
    "turn_started",
    "turn_completed",
    "item_started",
    "item_delta",
    "item_completed",
    "error",
    "sidecar",
    "context_marker",
]

TURN_ABORTED_CONTEXT_MARKER = (
    "<turn_aborted>\n"
    "The user interrupted the previous turn on purpose. Any running unified "
    "exec processes may still be running in the background. If any "
    "tools/commands were aborted, they may have partially executed.\n"
    "</turn_aborted>"
)


TURN_FAILED_CONTEXT_MARKER = (
    "<turn_failed>\nThe previous turn failed before delivering a final answer. "
    "Only committed inputs and tool results are retained. Do not assume "
    "unreported operations succeeded or repeat writes without checking their "
    "status.\n</turn_failed>"
)


def unfinished_turn_response_items(
    *,
    run_id: str,
    query: str,
    input_items: tuple[dict[str, Any], ...],
    committed_inputs: Sequence[ChatTurnInput],
    rollout: Sequence[dict[str, Any] | ModelRolloutItem],
    marker: str | None,
) -> list[ModelRolloutItem]:
    """Preserve an unfinished turn without publishing its unaccepted draft."""
    items: list[ModelRolloutItem] = []
    content = provider_message_content_from_chat_input(input_items, fallback_text=query)
    if content:
        items.append(
            response_item_from_message(role="user", content=content, run_id=run_id)
        )
    unlabelled_users: Counter[str] = Counter()
    for raw in rollout:
        item = validate_response_item(raw)
        if isinstance(item, ModelResponseItem) and (
            item.phase == "final_answer" or item.content == marker
        ):
            continue
        items.append(item)
        if (
            isinstance(item, ModelResponseItem)
            and item.role == "user"
            and not item.client_user_message_id
        ):
            unlabelled_users[
                json.dumps(item.model_dump(mode="json")["content"], sort_keys=True)
            ] += 1
    represented = {getattr(item, "client_user_message_id", None) for item in items}
    for committed in committed_inputs:
        if committed.ordinal == 0 or (
            committed.client_user_message_id is not None
            and committed.client_user_message_id in represented
        ):
            continue
        content = provider_message_content_from_chat_input(
            committed.input, fallback_text=""
        )
        content_key = json.dumps(content, sort_keys=True)
        if committed.client_user_message_id is None and unlabelled_users[content_key]:
            unlabelled_users[content_key] -= 1
            continue
        if content:
            items.append(
                response_item_from_message(
                    role="user",
                    content=content,
                    run_id=run_id,
                    client_user_message_id=committed.client_user_message_id,
                )
            )
    if marker is not None:
        items.append(
            response_item_from_message(role="user", content=marker, run_id=run_id)
        )
    return items


def _unfinished_fork_markers(
    run_id: str,
    inputs: Sequence[ChatTurnInput],
    checkpoint: IntentFrontierCheckpoint | None,
) -> list[dict[str, Any]]:
    from vestry.runtime.transcript_items import AttributionFrontierItem

    initial = next((item.input for item in inputs if item.ordinal == 0), ())
    items = unfinished_turn_response_items(
        run_id=run_id,
        query=checkpoint.query if checkpoint else "",
        input_items=initial,
        committed_inputs=inputs,
        rollout=checkpoint.loop_state.response_items
        if checkpoint and checkpoint.loop_state
        else (),
        marker=TURN_ABORTED_CONTEXT_MARKER,
    )
    markers = [
        {
            "markerKind": "response_item",
            "item": item.model_dump(mode="json", exclude_none=True),
        }
        for item in items
    ]
    if checkpoint and checkpoint.attribution_snapshot is not None:
        snapshot = checkpoint.attribution_snapshot
        markers.append(
            {
                "markerKind": "attribution_frontier",
                "item": AttributionFrontierItem(
                    run_id=run_id,
                    snapshot=snapshot,
                ).model_dump(mode="json"),
            }
        )
    markers.append(
        {
            "markerKind": "emitted_event",
            "item": RunInterruptedEvent(
                run_id=run_id,
                sequence=0,
            ).model_dump(mode="json", exclude_none=True),
        }
    )
    return markers


def new_turn_id() -> str:
    """Generate the UUIDv7 submission identity exposed as a turn id."""

    timestamp_ms = time.time_ns() // 1_000_000
    if timestamp_ms >= 1 << 48:
        raise OverflowError("UUIDv7 timestamp exceeds its 48-bit field")
    value = (
        (timestamp_ms << 80)
        | (0x7 << 76)
        | (secrets.randbits(12) << 64)
        | (0b10 << 62)
        | secrets.randbits(62)
    )
    return str(UUID(int=value))


class ChatTurnStatus(StrEnum):
    COMPLETED = "completed"
    INTERRUPTED = "interrupted"
    FAILED = "failed"
    IN_PROGRESS = "inProgress"


@dataclass(frozen=True, slots=True)
class ChatTurn:
    id: str
    thread_id: str
    status: ChatTurnStatus
    kind: TurnKind
    client_user_message_id: str | None
    error: dict[str, Any] | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    interrupt_requested: bool = False

    def wire(
        self,
        *,
        items: Sequence[dict[str, Any]] = (),
        items_view: Literal["notLoaded", "summary", "full"] = "notLoaded",
    ) -> dict[str, Any]:
        started_at = int(self.started_at.timestamp()) if self.started_at else None
        completed_at = int(self.completed_at.timestamp()) if self.completed_at else None
        duration_ms = (
            max(0, int((self.completed_at - self.started_at).total_seconds() * 1000))
            if self.started_at is not None and self.completed_at is not None
            else None
        )
        return {
            "id": self.id,
            "items": [dict(item) for item in items],
            "itemsView": items_view,
            "error": self.error,
            "status": self.status.value,
            "startedAt": started_at,
            "completedAt": completed_at,
            "durationMs": duration_ms,
        }


@dataclass(frozen=True, slots=True)
class ChatTurnInput:
    turn_id: str
    ordinal: int
    client_user_message_id: str | None
    input: tuple[dict[str, Any], ...]
    state: TurnInputState


@dataclass(frozen=True, slots=True)
class ChatTurnInputDrain:
    """One atomic pending-input commit plus its replayable UI records."""

    inputs: tuple[ChatTurnInput, ...]
    records: tuple[ChatRunEventRecord, ...] = ()


@dataclass(frozen=True, slots=True)
class ChatProtocolRecordWrite:
    """Thread-neutral canonical record supplied by the runtime projector."""

    source_key: str
    source_sequence: int
    record_kind: ProtocolRecordKind
    payload: dict[str, Any]
    context_only: bool = False
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ChatProtocolRecord:
    """One thread-owned canonical record used identically by live and replay."""

    user_id: str
    thread_id: str
    turn_id: str
    sequence: int
    source_key: str
    source_sequence: int
    record_kind: ProtocolRecordKind
    payload: dict[str, Any]
    context_only: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ChatReplaySnapshot:
    """Display lifecycle at one canonical publication watermark.

    Raw turn ownership may already be terminal while its canonical publication
    is pending. Never combine that newer raw state with this history prefix.
    """

    through_sequence: int
    visible_turn_ids: tuple[str, ...]
    active_turn_id: str | None
    before_sequence: int | None = None
    has_more: bool = False
    last_revert_sequence: int = 0


@dataclass(frozen=True, slots=True)
class ChatTurnAdmission:
    """A new admission or the receipt of an already accepted input."""

    turn: ChatTurn
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class ChatThreadFork:
    """A Codex thread fork with a stable snapshot of inherited turns."""

    preview: str
    thread_id: str
    session_id: str
    forked_from_id: str
    metadata: dict[str, Any]
    turns: tuple[ChatTurn, ...]
    created_at: datetime

    @property
    def turn_ids(self) -> tuple[str, ...]:
        return tuple(turn.id for turn in self.turns)


class ChatTurnControlError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


class ChatTurnNeedsContinuation(ChatTurnControlError):
    """Atomic finish outcome: accepted input keeps the same turn running."""

    def __init__(self) -> None:
        super().__init__("PENDING_STEER_INPUT", "accepted input continues this turn")


class ChatTerminalCommitParticipant(Protocol):
    """Join domain state to the first canonical Chat terminal transaction."""

    async def __call__(
        self,
        connection: Any,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        terminal: RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
    ) -> dict[str, Any] | None: ...


class ChatTurnControl(Protocol):
    async def input_admission(
        self,
        *,
        user_id: str,
        thread_id: str,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
    ) -> ChatTurnAdmission | None: ...

    async def admit_start(
        self,
        *,
        checkpoint: IntentFrontierCheckpoint,
        lease_id: str,
        kind: TurnKind,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
        thread_metadata: dict[str, Any] | None = None,
        prepare_inputs: PrepareChatInput | None = None,
    ) -> ChatTurnAdmission: ...

    async def has_active_turns(self, *, user_id: str) -> bool: ...

    async def active_turn(self, *, user_id: str, thread_id: str) -> ChatTurn | None: ...

    async def publish_initial_input(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> tuple[ChatRunEventRecord, ...]: ...

    async def initial_input_items(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> tuple[dict[str, Any], ...]: ...

    async def committed_inputs(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> tuple[ChatTurnInput, ...]: ...

    async def get_turn(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurn | None: ...

    async def active_tip_turn_id(
        self,
        *,
        user_id: str,
        thread_id: str,
    ) -> str | None: ...

    async def thread_turn_ids(
        self,
        *,
        user_id: str,
        thread_id: str,
    ) -> tuple[str, ...]: ...

    async def unprojected_events(
        self, *, user_id: str, thread_id: str
    ) -> list[ChatRunEventRecord]: ...

    async def thread_metadata(
        self,
        *,
        user_id: str,
        thread_id: str,
    ) -> dict[str, Any] | None: ...

    async def replace_thread_metadata(
        self,
        *,
        user_id: str,
        thread_id: str,
        metadata: dict[str, Any],
    ) -> dict[str, Any]: ...

    async def append_protocol_records(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        records: Sequence[ChatProtocolRecordWrite],
    ) -> tuple[ChatProtocolRecord, ...]: ...

    async def replay_snapshot(
        self,
        *,
        user_id: str,
        thread_id: str,
        limit: int | None = None,
        before_sequence: int | None = None,
    ) -> ChatReplaySnapshot: ...

    def history_record_pages(
        self,
        *,
        user_id: str,
        thread_id: str,
        after_sequence: int = 0,
        through_sequence: int | None = None,
        turn_ids: Sequence[str] | None = None,
    ): ...

    async def protocol_records(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_ids: Sequence[str] | None = None,
        after_sequence: int | None = None,
        include_context: bool = True,
        record_kinds: Sequence[ProtocolRecordKind] | None = None,
        item_id: str | None = None,
    ) -> tuple[ChatProtocolRecord, ...]: ...

    async def model_context_records(
        self, *, user_id, thread_id, after_sequence=0, exclude_turn_id=None
    ): ...

    async def append_context_window_exceeded(
        self, *, user_id, thread_id, turn_id, provider, model
    ): ...

    async def attribution_snapshots(
        self, *, user_id, frontiers, select_evidence=None
    ): ...

    async def revert_thread(
        self, *, user_id: str, thread_id: str, before_turn_id: str
    ) -> int: ...

    async def fork_thread(
        self,
        *,
        user_id: str,
        source_thread_id: str,
        new_thread_id: str,
        metadata: dict[str, Any],
        last_turn_id: str | None,
        before_turn_id: str | None,
        prepare_inputs: Callable[[tuple[dict[str, Any], ...]], Awaitable[None]]
        | None = None,
    ) -> ChatThreadFork: ...

    async def steer(
        self,
        *,
        user_id: str,
        thread_id: str,
        expected_turn_id: str,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
        thread_metadata: dict[str, Any] | None = None,
        prepare_inputs: PrepareChatInput | None = None,
    ) -> ChatTurnAdmission: ...

    async def drain_pending_inputs(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurnInputDrain: ...

    async def request_interrupt(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurn | None: ...

    async def commit_terminal(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        items: Sequence[ModelRolloutItem],
        terminal: RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
        intent_lease_id: str | None = None,
        preceding_events: Sequence[WorkActivityEvent | AnswerDocumentEvent] = (),
    ) -> list[ChatRunEventRecord]: ...


def _turn_from_row(row: Any) -> ChatTurn:
    return ChatTurn(
        id=str(row["turn_id"]),
        thread_id=str(row["session_id"]),
        status=ChatTurnStatus(str(row["status"])),
        kind=str(row["kind"]),  # type: ignore[arg-type]
        client_user_message_id=row["client_user_message_id"],
        error=(_json_object(row["error"]) if row["error"] is not None else None),
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        interrupt_requested=row["interrupt_requested_at"] is not None,
    )


def _protocol_record_from_row(row: Any) -> ChatProtocolRecord:
    return ChatProtocolRecord(
        user_id=str(row["user_id"]),
        thread_id=str(row["thread_id"]),
        turn_id=str(row["turn_id"]),
        sequence=int(row["sequence"]),
        source_key=str(row["source_key"]),
        source_sequence=int(row["source_sequence"]),
        record_kind=str(row["record_kind"]),  # type: ignore[arg-type]
        payload=_json_object(row["payload"]),
        context_only=bool(row["context_only"]),
        created_at=row["created_at"],
    )


async def decode_protocol_records(
    rows: Sequence[Any],
) -> tuple[ChatProtocolRecord, ...]:
    """Decode bounded batches off-loop after releasing the read connection."""
    records = []
    for offset in range(0, len(rows), 256):
        batch = rows[offset : offset + 256]
        records.extend(
            await asyncio.to_thread(
                lambda batch=batch: tuple(
                    _protocol_record_from_row(row) for row in batch
                )
            )
        )
    return tuple(records)


def _copy_json_object(payload: dict[str, Any]) -> dict[str, Any]:
    copied = json.loads(json.dumps(payload, ensure_ascii=False))
    if not isinstance(copied, dict):
        raise ValueError("value must be a JSON object")
    return copied


def _input_preview(items: Sequence[dict[str, Any]]) -> str:
    return next(
        (item["text"] for item in items if item["type"] == "text" and item["text"]),
        "",
    )


def _check_input_identity(
    accepted: tuple[dict[str, Any], ...], requested: tuple[dict[str, Any], ...]
) -> None:
    def canonical(value: tuple[dict[str, Any], ...]) -> str:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )

    if canonical(accepted) != canonical(requested):
        raise ChatTurnControlError(
            "CLIENT_MESSAGE_CONFLICT",
            "client message id already identifies a different accepted input",
        )


def _json_object(value: Any) -> dict[str, Any]:
    parsed = json.loads(value) if isinstance(value, str) else value
    if not isinstance(parsed, dict):
        raise ValueError("stored JSON value must be an object")
    return _copy_json_object(parsed)


def _json_object_array(value: Any) -> tuple[dict[str, Any], ...]:
    parsed = json.loads(value) if isinstance(value, str) else value
    if not isinstance(parsed, list):
        raise ValueError("stored JSON value must be an array")
    return tuple(_json_object(item) for item in parsed)


def _validate_protocol_record_writes(
    records: Sequence[ChatProtocolRecordWrite],
) -> list[tuple[str, int]]:
    source_ids = [(record.source_key, record.source_sequence) for record in records]
    if any(not source_key for source_key, _ in source_ids):
        raise ValueError("protocol record source_key must not be empty")
    if any(source_sequence < 0 for _, source_sequence in source_ids):
        raise ValueError("protocol record source_sequence must be non-negative")
    if len(set(source_ids)) != len(source_ids):
        raise ValueError("protocol record source identities must be unique")
    if any(
        (record.record_kind == "context_marker") != record.context_only
        for record in records
    ):
        raise ValueError("only context_marker records may be context-only")
    return source_ids


def _terminal_with_financial_mission(
    terminal: RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
    *,
    financial_mission: dict[str, Any] | None,
) -> RunCompletedEvent | RunInterruptedEvent | RunFailedEvent:
    values = {
        field_name: getattr(terminal, field_name)
        for field_name in type(terminal).model_fields
    }
    values["financial_mission"] = financial_mission
    return type(terminal).model_validate(values, strict=True)


async def _read_model_context_records(
    control, *, user_id, thread_id, after_sequence=0, exclude_turn_id=None
):
    """Read the newest valid replacement window and only its proof owners/tail."""
    from vestry.attribution.references import model_references_in
    from vestry.runtime.transcript_items import ContextCheckpointItem

    common = {
        "user_id": user_id,
        "thread_id": thread_id,
        "exclude_turn_id": exclude_turn_id,
    }
    before = None
    proof_records = ()
    boundary = after_sequence
    while True:
        candidates = await control._context_marker_records(
            **common,
            after_sequence=after_sequence,
            before_sequence=before,
            marker_kinds=("context_checkpoint",),
            newest_first=True,
            limit=1,
        )
        if not candidates:
            break
        candidate = candidates[0]
        before = candidate.sequence
        try:
            checkpoint = ContextCheckpointItem.model_validate(
                candidate.payload.get("item")
            )
        except ValueError:
            continue
        if checkpoint.created_for_run_id != candidate.turn_id:
            continue
        needs_frontier = bool(
            (checkpoint.capsule and checkpoint.capsule.evidence_ids)
            or model_references_in(checkpoint.message)
        )
        owners = {
            item.run_id
            for item in checkpoint.replacement_history
            if item.run_id and model_references_in(item.model_dump(mode="json"))
        }
        if needs_frontier:
            owners.add(checkpoint.created_for_run_id)
        proofs = (
            await control._context_marker_records(
                **common, marker_kinds=("attribution_frontier",), turn_ids=tuple(owners)
            )
            if owners
            else ()
        )
        if needs_frontier and not any(
            record.turn_id == checkpoint.created_for_run_id for record in proofs
        ):
            continue
        boundary = max(after_sequence, candidate.sequence - 1)
        proof_records = proofs
        break
    suffix = await control._context_marker_records(**common, after_sequence=boundary)
    return tuple(
        sorted(
            {record.sequence: record for record in (*proof_records, *suffix)}.values(),
            key=lambda record: record.sequence,
        )
    )


async def _append_context_window_exceeded(
    control, *, user_id, thread_id, turn_id, provider, model
):
    return await control.append_protocol_records(
        user_id=user_id,
        thread_id=thread_id,
        turn_id=turn_id,
        records=(
            ChatProtocolRecordWrite(
                source_key=f"context_window_exceeded:{turn_id}",
                source_sequence=0,
                record_kind="context_marker",
                context_only=True,
                payload={
                    "markerKind": "context_window_exceeded",
                    "item": {"provider": provider, "model": model},
                },
            ),
        ),
    )


class PostgresChatTurnControl:
    """Postgres adapter for the Chat turn-control Interface."""

    def __init__(
        self,
        *,
        memory: Any,
        event_store: ChatRunEventStore,
        terminal_commit_participant: ChatTerminalCommitParticipant | None = None,
        lease_seconds: float = 180.0,
    ) -> None:
        self._memory = memory
        self._event_store = event_store
        self._terminal_commit_participant = terminal_commit_participant
        self._lease_seconds = max(10.0, float(lease_seconds))

    @staticmethod
    async def _lock_input_admission(conn: Any, *, user_id: str, thread_id: str) -> None:
        # The first input has no state row to lock. Both start and steer share
        # this admission scope; terminal publication keeps its existing lock
        # order and never needs this lock.
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            "chat-input-admission:" + json.dumps([user_id, thread_id]),
        )

    async def input_admission(
        self,
        *,
        user_id: str,
        thread_id: str,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
    ) -> ChatTurnAdmission | None:
        if client_user_message_id is None:
            return None
        async with self._memory._connection() as conn:
            return await self._input_admission_on_connection(
                conn,
                user_id=user_id,
                thread_id=thread_id,
                client_user_message_id=client_user_message_id,
                input_items=input_items,
            )

    async def _input_admission_on_connection(
        self,
        conn: Any,
        *,
        user_id: str,
        thread_id: str,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
    ) -> ChatTurnAdmission | None:
        if client_user_message_id is None:
            return None
        rows = await conn.fetch(
            """
            SELECT turn.*, input.input AS admitted_input
            FROM chat_turn_inputs AS input
            JOIN chat_turns AS turn
              ON turn.user_id = input.user_id
             AND turn.session_id = input.session_id
             AND turn.turn_id = input.turn_id
            WHERE input.user_id = $1 AND input.session_id = $2
              AND input.client_user_message_id = $3
            ORDER BY turn.ordinal, input.ordinal
            """,
            user_id,
            thread_id,
            client_user_message_id,
        )
        # Existing installations can contain duplicates. Do not rewrite their
        # history or silently choose between different payloads under one id.
        for row in rows:
            _check_input_identity(
                _json_object_array(row["admitted_input"]), input_items
            )
        return (
            ChatTurnAdmission(turn=_turn_from_row(rows[0]), replayed=True)
            if rows
            else None
        )

    async def admit_start(
        self,
        *,
        checkpoint: IntentFrontierCheckpoint,
        lease_id: str,
        kind: TurnKind,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
        thread_metadata: dict[str, Any] | None = None,
        prepare_inputs: PrepareChatInput | None = None,
    ) -> ChatTurnAdmission:
        if checkpoint.phase != "admitted" or checkpoint.frontier_index != 0:
            raise ValueError("turn admission requires admitted frontier zero")
        serialized = checkpoint.storage_payload()
        checkpoint_payload, checkpoint_hash = encode_durable_payload(serialized)
        input_payload = json.dumps(
            input_items,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        async with self._memory._connection() as conn, conn.transaction():
            await self._lock_input_admission(
                conn, user_id=checkpoint.user_id, thread_id=checkpoint.session_id
            )
            existing = await self._input_admission_on_connection(
                conn,
                user_id=checkpoint.user_id,
                thread_id=checkpoint.session_id,
                client_user_message_id=client_user_message_id,
                input_items=input_items,
            )
            if existing is not None:
                return existing
            await self._event_store.lock_run_lifecycle_on_connection(
                conn,
                run_id=checkpoint.run_id,
            )
            state = await conn.fetchrow(
                """
                SELECT active_turn_id
                FROM chat_session_turn_state
                WHERE user_id = $1 AND session_id = $2
                FOR UPDATE
                """,
                checkpoint.user_id,
                checkpoint.session_id,
            )
            active_turn_id = state["active_turn_id"] if state is not None else None
            if active_turn_id is not None:
                raise ChatTurnControlError(
                    "ACTIVE_TURN",
                    "thread already has an active turn",
                    data={"actualTurnId": str(active_turn_id)},
                )
            async with prepare_inputs() if prepare_inputs else nullcontext():
                intent = await conn.fetchrow(
                    """
                    INSERT INTO rag_intent_checkpoints (
                        user_id, session_id, run_id, status, frontier_index,
                        checkpoint, checkpoint_hash, lease_id, lease_expires_at
                    )
                    VALUES ($1, $2, $3, 'claimed', 0, $4::jsonb, $5, $6::uuid,
                            NOW() + make_interval(secs => $7::double precision))
                    ON CONFLICT DO NOTHING
                    RETURNING run_id
                    """,
                    checkpoint.user_id,
                    checkpoint.session_id,
                    checkpoint.run_id,
                    checkpoint_payload,
                    checkpoint_hash,
                    lease_id,
                    self._lease_seconds,
                )
                if intent is None:
                    active = await conn.fetchrow(
                        """
                        SELECT turn_id FROM chat_turns
                        WHERE user_id = $1 AND session_id = $2
                          AND status = 'inProgress'
                        ORDER BY started_at DESC LIMIT 1
                        """,
                        checkpoint.user_id,
                        checkpoint.session_id,
                    )
                    raise ChatTurnControlError(
                        "ACTIVE_TURN",
                        "thread already has an active durable intent",
                        data={
                            "actualTurnId": (
                                str(active["turn_id"]) if active is not None else None
                            )
                        },
                    )

                row = await conn.fetchrow(
                    """
                    INSERT INTO chat_turns (
                        user_id, session_id, turn_id, ordinal, kind, status,
                        client_user_message_id
                    )
                    VALUES (
                        $1, $2, $3,
                        (SELECT COALESCE(MAX(ordinal) + 1, 0) FROM chat_turns
                         WHERE user_id = $1 AND session_id = $2),
                        $4, 'inProgress', $5
                    )
                    RETURNING *
                    """,
                    checkpoint.user_id,
                    checkpoint.session_id,
                    checkpoint.run_id,
                    kind,
                    client_user_message_id,
                )
                await conn.execute(
                    """
                    INSERT INTO chat_turn_inputs (
                        user_id, session_id, turn_id, ordinal,
                        client_user_message_id, input, state, committed_at
                    )
                    VALUES ($1, $2, $3, 0, $4, $5::jsonb, 'committed', NOW())
                    """,
                    checkpoint.user_id,
                    checkpoint.session_id,
                    checkpoint.run_id,
                    client_user_message_id,
                    input_payload,
                )
                await conn.execute(
                    """
                    INSERT INTO chat_session_turn_state (
                        user_id, session_id, active_turn_id
                    )
                    VALUES ($1, $2, $3)
                    ON CONFLICT (user_id, session_id) DO UPDATE
                    SET active_turn_id = EXCLUDED.active_turn_id,
                        interrupt_requested_at = NULL,
                        updated_at = NOW()
                    """,
                    checkpoint.user_id,
                    checkpoint.session_id,
                    checkpoint.run_id,
                )
                if thread_metadata is not None:
                    await self._replace_thread_metadata_on_connection(
                        conn,
                        user_id=checkpoint.user_id,
                        thread_id=checkpoint.session_id,
                        metadata=thread_metadata,
                    )

        assert row is not None
        return ChatTurnAdmission(turn=_turn_from_row(row))

    async def publish_initial_input(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> tuple[ChatRunEventRecord, ...]:
        async with self._memory._connection() as conn, conn.transaction():
            await self._event_store.lock_run_lifecycle_on_connection(
                conn,
                run_id=turn_id,
            )
            row = await conn.fetchrow(
                """
                SELECT client_user_message_id, input
                FROM chat_turn_inputs
                WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
                  AND ordinal = 0 AND state = 'committed'
                """,
                user_id,
                thread_id,
                turn_id,
            )
            if row is None:
                raise ChatTurnControlError(
                    "INITIAL_INPUT_NOT_FOUND",
                    "turn has no committed initial input",
                    data={"turnId": turn_id},
                )
            content = _json_object_array(row["input"])
            if not content:
                return ()
            records = await self._event_store.append_thread_items_on_connection(
                conn,
                run_id=turn_id,
                session_id=thread_id,
                user_id=user_id,
                items=(
                    {
                        "type": "userMessage",
                        "id": f"{turn_id}:user:0",
                        "clientId": row["client_user_message_id"],
                        "content": list(content),
                    },
                ),
                seqs=(0,),
            )
        return tuple(records)

    async def initial_input_items(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> tuple[dict[str, Any], ...]:
        async with self._memory._connection() as conn:
            raw = await conn.fetchval(
                """
                SELECT input FROM chat_turn_inputs
                WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
                  AND ordinal = 0 AND state = 'committed'
                """,
                user_id,
                thread_id,
                turn_id,
            )
        return _json_object_array(raw)

    async def committed_inputs(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> tuple[ChatTurnInput, ...]:
        async with self._memory._connection() as conn:
            return await self._committed_inputs_on_connection(
                conn, user_id=user_id, thread_id=thread_id, turn_id=turn_id
            )

    async def _committed_inputs_on_connection(
        self, conn: Any, *, user_id: str, thread_id: str, turn_id: str
    ) -> tuple[ChatTurnInput, ...]:
        rows = await conn.fetch(
            "SELECT * FROM chat_turn_inputs WHERE user_id = $1 AND session_id = $2 "
            "AND turn_id = $3 AND state = 'committed' ORDER BY ordinal",
            user_id,
            thread_id,
            turn_id,
        )
        return tuple(
            ChatTurnInput(
                turn_id=turn_id,
                ordinal=int(row["ordinal"]),
                client_user_message_id=row["client_user_message_id"],
                input=_json_object_array(row["input"]),
                state="committed",
            )
            for row in rows
        )

    async def has_active_turns(self, *, user_id: str) -> bool:
        """Use the canonical active-turn pointer for background admission."""
        async with self._memory._connection() as conn:
            return bool(
                await conn.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM chat_session_turn_state "
                    "WHERE user_id = $1 AND active_turn_id IS NOT NULL)",
                    user_id,
                )
            )

    async def active_turn(self, *, user_id: str, thread_id: str) -> ChatTurn | None:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT turn.* FROM chat_session_turn_state AS state
                JOIN chat_turns AS turn
                  ON turn.user_id = state.user_id
                 AND turn.session_id = state.session_id
                 AND turn.turn_id = state.active_turn_id
                WHERE state.user_id = $1 AND state.session_id = $2
                """,
                user_id,
                thread_id,
            )
        return _turn_from_row(row) if row is not None else None

    async def get_turn(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurn | None:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT * FROM chat_visible_turns
                WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
                """,
                user_id,
                thread_id,
                turn_id,
            )
        return _turn_from_row(row) if row is not None else None

    async def active_tip_turn_id(
        self,
        *,
        user_id: str,
        thread_id: str,
    ) -> str | None:
        turn_ids = await self.thread_turn_ids(user_id=user_id, thread_id=thread_id)
        return turn_ids[-1] if turn_ids else None

    async def thread_turn_ids(
        self,
        *,
        user_id: str,
        thread_id: str,
    ) -> tuple[str, ...]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT turn_id
                FROM chat_visible_turns
                WHERE user_id = $1 AND session_id = $2
                ORDER BY ordinal
                """,
                user_id,
                thread_id,
            )
        return tuple(str(row["turn_id"]) for row in rows)

    async def thread_metadata(
        self,
        *,
        user_id: str,
        thread_id: str,
    ) -> dict[str, Any] | None:
        async with self._memory._connection() as conn:
            metadata = await conn.fetchval(
                """
                SELECT metadata
                FROM chat_thread_metadata
                WHERE user_id = $1 AND thread_id = $2
                """,
                user_id,
                thread_id,
            )
        return _json_object(metadata) if metadata is not None else None

    async def replace_thread_metadata(
        self,
        *,
        user_id: str,
        thread_id: str,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        async with self._memory._connection() as conn:
            return await self._replace_thread_metadata_on_connection(
                conn, user_id=user_id, thread_id=thread_id, metadata=metadata
            )

    async def _replace_thread_metadata_on_connection(
        self, conn: Any, *, user_id: str, thread_id: str, metadata: dict[str, Any]
    ) -> dict[str, Any]:
        snapshot = _copy_json_object(metadata)
        stored = await conn.fetchval(
            """
                INSERT INTO chat_thread_metadata (
                    user_id, thread_id, metadata, updated_at
                )
                VALUES ($1, $2, $3::jsonb, NOW())
                ON CONFLICT (user_id, thread_id) DO UPDATE
                SET metadata = EXCLUDED.metadata,
                    updated_at = EXCLUDED.updated_at
                RETURNING metadata
                """,
            user_id,
            thread_id,
            json.dumps(
                snapshot,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
        return _json_object(stored)

    async def append_protocol_records(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        records: Sequence[ChatProtocolRecordWrite],
    ) -> tuple[ChatProtocolRecord, ...]:
        if not records:
            return ()
        source_ids = _validate_protocol_record_writes(records)
        async with self._memory._connection() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO chat_protocol_thread_state (
                    user_id, thread_id, next_sequence
                )
                SELECT $1, $2, COALESCE(MAX(sequence) + 1, 1)
                FROM chat_protocol_records
                WHERE user_id = $1 AND thread_id = $2
                ON CONFLICT (user_id, thread_id) DO NOTHING
                """,
                user_id,
                thread_id,
            )
            next_sequence = int(
                await conn.fetchval(
                    """
                    SELECT next_sequence
                    FROM chat_protocol_thread_state
                    WHERE user_id = $1 AND thread_id = $2
                    FOR UPDATE
                    """,
                    user_id,
                    thread_id,
                )
            )
            # Revert reserves its cursor under the same sequence lock. Check
            # visibility after acquiring it so a late projector cannot publish
            # an event for a discarded turn into the current subscription.
            visible = await conn.fetchval(
                """SELECT reverted_at_sequence IS NULL FROM chat_turns
                   WHERE user_id=$1 AND session_id=$2 AND turn_id=$3""",
                user_id,
                thread_id,
                turn_id,
            )
            if visible is None:
                raise ChatTurnControlError(
                    "TURN_NOT_FOUND",
                    "protocol record turn does not exist",
                    data={"turnId": turn_id},
                )
            if not visible:
                return ()
            existing_rows = await conn.fetch(
                """
                SELECT record.*
                FROM chat_protocol_records AS record
                JOIN UNNEST($3::text[], $4::bigint[])
                    AS source(source_key, source_sequence)
                  ON source.source_key = record.source_key
                 AND source.source_sequence = record.source_sequence
                WHERE record.user_id = $1 AND record.thread_id = $2
                """,
                user_id,
                thread_id,
                [source_key for source_key, _ in source_ids],
                [source_sequence for _, source_sequence in source_ids],
            )
            existing = {
                (record.source_key, record.source_sequence): record
                for record in (_protocol_record_from_row(row) for row in existing_rows)
            }
            allocated: dict[tuple[str, int], ChatProtocolRecord] = dict(existing)
            new_rows: list[tuple[Any, ...]] = []
            for expected in records:
                source_id = (expected.source_key, expected.source_sequence)
                stored = existing.get(source_id)
                if stored is not None and (
                    stored.turn_id != turn_id
                    or stored.record_kind != expected.record_kind
                    or stored.payload != expected.payload
                    or stored.context_only != expected.context_only
                ):
                    raise ChatTurnControlError(
                        "PROTOCOL_RECORD_CONFLICT",
                        "protocol record source already owns different content",
                        data={
                            "turnId": turn_id,
                            "sourceKey": expected.source_key,
                            "sourceSequence": expected.source_sequence,
                        },
                    )
                if stored is not None:
                    continue
                sequence = next_sequence + len(new_rows)
                new_rows.append(
                    (
                        user_id,
                        thread_id,
                        turn_id,
                        sequence,
                        expected.source_key,
                        expected.source_sequence,
                        expected.record_kind,
                        json.dumps(
                            expected.payload,
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        ),
                        expected.context_only,
                        expected.created_at,
                    )
                )
            if new_rows:
                rows = await conn.fetch(
                    """
                    INSERT INTO chat_protocol_records (
                        user_id, thread_id, turn_id, sequence,
                        source_key, source_sequence, record_kind,
                        payload, context_only, created_at
                    )
                    SELECT batch.user_id, batch.thread_id, batch.turn_id,
                           batch.sequence, batch.source_key,
                           batch.source_sequence, batch.record_kind,
                           batch.payload::jsonb, batch.context_only,
                           COALESCE(batch.created_at, NOW())
                    FROM UNNEST(
                        $1::text[], $2::text[], $3::text[], $4::bigint[],
                        $5::text[], $6::bigint[], $7::text[], $8::text[],
                        $9::boolean[], $10::timestamptz[]
                    ) AS batch(
                        user_id, thread_id, turn_id, sequence,
                        source_key, source_sequence, record_kind,
                        payload, context_only, created_at
                    )
                    RETURNING *
                    """,
                    *([list(column) for column in zip(*new_rows, strict=True)]),
                )
                for row in rows:
                    record = _protocol_record_from_row(row)
                    allocated[(record.source_key, record.source_sequence)] = record
                await conn.execute(
                    """
                    UPDATE chat_protocol_thread_state
                    SET next_sequence = $3, updated_at = NOW()
                    WHERE user_id = $1 AND thread_id = $2
                    """,
                    user_id,
                    thread_id,
                    next_sequence + len(new_rows),
                )
                if any(row[6] == "turn_completed" for row in new_rows):
                    from vestry.runtime.chat_history_projection import (
                        materialize_turn_history,
                    )

                    await materialize_turn_history(conn, user_id, thread_id, turn_id)
        return tuple(
            sorted(
                (allocated[source_id] for source_id in source_ids),
                key=lambda record: record.sequence,
            )
        )

    async def replay_snapshot(
        self,
        *,
        user_id: str,
        thread_id: str,
        limit: int | None = None,
        before_sequence: int | None = None,
    ) -> ChatReplaySnapshot:
        from vestry.runtime.chat_history_projection import replay_snapshot

        return await replay_snapshot(
            self._memory,
            user_id,
            thread_id,
            limit=limit,
            before_sequence=before_sequence,
        )

    def history_record_pages(
        self,
        *,
        user_id: str,
        thread_id: str,
        after_sequence: int = 0,
        through_sequence: int | None = None,
        turn_ids: Sequence[str] | None = None,
    ):
        from vestry.runtime.chat_history_projection import history_record_pages

        return history_record_pages(
            self._memory,
            user_id,
            thread_id,
            after_sequence=after_sequence,
            through_sequence=through_sequence,
            turn_ids=turn_ids,
        )

    async def protocol_records(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_ids: Sequence[str] | None = None,
        after_sequence: int | None = None,
        include_context: bool = True,
        record_kinds: Sequence[ProtocolRecordKind] | None = None,
        item_id: str | None = None,
    ) -> tuple[ChatProtocolRecord, ...]:
        parameters: list[Any] = [user_id, thread_id]
        filters = ["record.user_id=$1", "record.thread_id=$2"]
        if turn_ids is not None:
            parameters.append(list(turn_ids))
            filters.append(f"record.turn_id=ANY(${len(parameters)}::text[])")
        if after_sequence is not None:
            parameters.append(after_sequence)
            filters.append(f"record.sequence > ${len(parameters)}::bigint")
        if not include_context:
            filters.extend(
                ("NOT record.context_only", "record.record_kind != 'context_marker'")
            )
        if record_kinds is not None:
            parameters.append(list(record_kinds))
            filters.append(f"record.record_kind=ANY(${len(parameters)}::text[])")
        if item_id is not None:
            parameters.append(item_id)
            filters.append(
                f"(record.payload #>> '{{item,id}}' = ${len(parameters)}::text "
                f"OR record.payload ->> 'itemId' = ${len(parameters)}::text)"
            )
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT record.*
                FROM chat_protocol_records AS record
                JOIN chat_visible_turns AS turn
                  ON turn.user_id = record.user_id
                 AND turn.session_id = record.thread_id
                 AND turn.turn_id = record.turn_id
                WHERE """
                + " AND ".join(filters)
                + " ORDER BY record.sequence",
                *parameters,
            )
        return await decode_protocol_records(rows)

    async def model_context_records(
        self, *, user_id, thread_id, after_sequence=0, exclude_turn_id=None
    ):
        return await _read_model_context_records(
            self,
            user_id=user_id,
            thread_id=thread_id,
            after_sequence=after_sequence,
            exclude_turn_id=exclude_turn_id,
        )

    async def append_context_window_exceeded(
        self, *, user_id, thread_id, turn_id, provider, model
    ):
        return await _append_context_window_exceeded(
            self,
            user_id=user_id,
            thread_id=thread_id,
            turn_id=turn_id,
            provider=provider,
            model=model,
        )

    async def _context_marker_records(
        self,
        *,
        user_id,
        thread_id,
        exclude_turn_id=None,
        after_sequence=None,
        before_sequence=None,
        marker_kinds=None,
        turn_ids=None,
        newest_first=False,
        limit=None,
    ):
        parameters = [user_id, thread_id]
        filters = [
            "record.user_id=$1",
            "record.thread_id=$2",
            "record.record_kind='context_marker'",
        ]
        for expression, value in (
            ("record.turn_id != ${}::text", exclude_turn_id),
            ("record.sequence > ${}::bigint", after_sequence),
            ("record.sequence < ${}::bigint", before_sequence),
            (
                "record.payload->>'markerKind' = ANY(${}::text[])",
                list(marker_kinds) if marker_kinds is not None else None,
            ),
            (
                "record.turn_id = ANY(${}::text[])",
                list(turn_ids) if turn_ids is not None else None,
            ),
        ):
            if value is not None:
                parameters.append(value)
                filters.append(expression.format(len(parameters)))
        parameters.append(limit)
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT record.* FROM chat_protocol_records AS record
                JOIN chat_visible_turns AS turn ON turn.user_id = record.user_id
                 AND turn.session_id = record.thread_id
                 AND turn.turn_id = record.turn_id
                WHERE """
                + " AND ".join(filters)
                + " ORDER BY "
                + ("record.sequence DESC" if newest_first else "record.sequence ASC")
                + f" LIMIT ${len(parameters)}",
                *parameters,
            )
        return await decode_protocol_records(rows)

    async def attribution_snapshots(self, *, user_id, frontiers, select_evidence=None):
        from vestry.infrastructure.runtime_store.attribution_records import (
            load_snapshots,
        )

        if not frontiers:
            return ()
        async with self._memory._connection() as conn:
            return await load_snapshots(
                conn, frontiers, user_id=user_id, select_evidence=select_evidence
            )

    async def unprojected_events(
        self, *, user_id: str, thread_id: str
    ) -> list[ChatRunEventRecord]:
        """Recover holes by source identity without rewriting durable history.

        All records for one event are appended atomically. A rollout record for
        its globally unique source sequence proves that event was projected.
        Compare the two sets of identities before reading event payloads. A
        correlated probe by source_sequence cannot use the protocol's sequence
        index and can repeatedly scan an entire turn's projection during cold
        recovery (including turns whose every event is already projected).
        """
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                WITH missing_sources AS MATERIALIZED (
                    SELECT event.run_id, event.global_seq
                    FROM chat_run_events AS event
                    JOIN chat_visible_turns AS turn
                      ON turn.user_id = event.user_id
                     AND turn.session_id = $2 AND turn.turn_id = event.run_id
                    WHERE event.user_id = $1 AND event.session_id = $2
                      AND event.item_kind IN ('emitted_event', 'thread_item')
                    EXCEPT
                    SELECT projected.turn_id, projected.source_sequence
                    FROM chat_protocol_records AS projected
                    WHERE projected.user_id = $1 AND projected.thread_id = $2
                      AND projected.source_key LIKE 'rollout:%'
                )
                SELECT event.*
                FROM missing_sources AS missing
                JOIN chat_run_events AS event
                  ON event.global_seq = missing.global_seq
                 AND event.run_id = missing.run_id
                WHERE event.user_id = $1 AND event.session_id = $2
                ORDER BY event.global_seq
                """,
                user_id,
                thread_id,
            )
        return [self._event_store.record_from_row(row) for row in rows]

    async def revert_thread(
        self, *, user_id: str, thread_id: str, before_turn_id: str
    ) -> int:
        async with self._memory._connection() as conn, conn.transaction():
            await self._lock_input_admission(conn, user_id=user_id, thread_id=thread_id)
            if await conn.fetchval(
                """SELECT active_turn_id FROM chat_session_turn_state
                   WHERE user_id=$1 AND session_id=$2""",
                user_id,
                thread_id,
            ):
                raise ChatTurnControlError(
                    "ACTIVE_TURN", "Cannot edit during an active turn"
                )
            boundary = await conn.fetchval(
                """SELECT ordinal FROM chat_visible_turns
                   WHERE user_id=$1 AND session_id=$2 AND turn_id=$3""",
                user_id,
                thread_id,
                before_turn_id,
            )
            if boundary is None:
                raise ChatTurnControlError(
                    "TURN_NOT_FOUND", "Edit boundary is no longer visible"
                )
            # Reserve a publication cursor even when reverting to an empty thread.
            sequence = await conn.fetchval(
                """INSERT INTO chat_protocol_thread_state
                       (user_id, thread_id, next_sequence)
                   SELECT $1, $2, COALESCE(MAX(sequence), 0) + 2
                   FROM chat_protocol_records
                   WHERE user_id=$1 AND thread_id=$2
                   ON CONFLICT (user_id,thread_id) DO UPDATE
                   SET next_sequence=chat_protocol_thread_state.next_sequence+1
                   RETURNING next_sequence-1""",
                user_id,
                thread_id,
            )
            await conn.execute(
                """UPDATE chat_turns SET reverted_at_sequence=$4
                   WHERE user_id=$1 AND session_id=$2 AND ordinal >= $3
                     AND reverted_at_sequence IS NULL""",
                user_id,
                thread_id,
                boundary,
                sequence,
            )
            return sequence

    async def fork_thread(
        self,
        *,
        user_id: str,
        source_thread_id: str,
        new_thread_id: str,
        metadata: dict[str, Any],
        last_turn_id: str | None,
        before_turn_id: str | None,
        prepare_inputs: Callable[[tuple[dict[str, Any], ...]], Awaitable[None]]
        | None = None,
    ) -> ChatThreadFork:
        metadata_snapshot = _copy_json_object(metadata)
        if last_turn_id is not None and before_turn_id is not None:
            raise ChatTurnControlError(
                "INVALID_REQUEST",
                "`beforeTurnId` cannot be combined with `lastTurnId`",
            )
        async with self._memory._transaction_connection(
            isolation="repeatable_read"
        ) as conn:
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                f"chat-thread-fork:{user_id}:{source_thread_id}",
            )
            source_active = await conn.fetchval(
                """
                SELECT active_turn_id FROM chat_session_turn_state
                WHERE user_id = $1 AND session_id = $2
                """,
                user_id,
                source_thread_id,
            )
            rows = await conn.fetch(
                """
                SELECT * FROM chat_visible_turns
                WHERE user_id = $1 AND session_id = $2
                ORDER BY ordinal
                """,
                user_id,
                source_thread_id,
            )
            boundary_id = before_turn_id or last_turn_id
            if boundary_id is not None:
                boundary_index = next(
                    (
                        index
                        for index, row in enumerate(rows)
                        if str(row["turn_id"]) == boundary_id
                    ),
                    None,
                )
                if boundary_index is None:
                    boundary_name = (
                        "beforeTurnId" if before_turn_id is not None else "lastTurnId"
                    )
                    raise ChatTurnControlError(
                        "TURN_NOT_FOUND",
                        f"{boundary_name} '{boundary_id}' was not found "
                        "in the source thread",
                        data={"turnId": boundary_id},
                    )
                if (
                    last_turn_id is not None
                    and str(rows[boundary_index]["status"]) == "inProgress"
                ):
                    raise ChatTurnControlError(
                        "ACTIVE_TURN",
                        f"lastTurnId '{boundary_id}' identifies an in-progress turn",
                        data={"turnId": boundary_id},
                    )
                end = (
                    boundary_index if before_turn_id is not None else boundary_index + 1
                )
                rows = rows[:end]

            source_exists = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM rag_session_meta
                    WHERE user_id = $1 AND session_id = $2
                )
                """,
                user_id,
                source_thread_id,
            )
            if not source_exists:
                raise ChatTurnControlError(
                    "THREAD_NOT_FOUND",
                    f"no rollout found for thread id {source_thread_id}",
                )
            first_input = (
                await conn.fetchval(
                    "SELECT input FROM chat_turn_inputs "
                    "WHERE user_id=$1 AND session_id=$2 AND turn_id=$3 "
                    "AND state='committed' ORDER BY ordinal LIMIT 1",
                    user_id,
                    source_thread_id,
                    str(rows[0]["turn_id"]),
                )
                if rows
                else None
            )
            preview = _input_preview(
                _json_object_array(first_input) if first_input is not None else ()
            )
            if prepare_inputs is not None:
                input_rows = await conn.fetch(
                    """
                    SELECT input FROM chat_turn_inputs
                    WHERE user_id = $1 AND session_id = $2
                      AND turn_id = ANY($3::text[]) AND state = 'committed'
                    ORDER BY turn_id, ordinal
                    """,
                    user_id,
                    source_thread_id,
                    [str(row["turn_id"]) for row in rows],
                )
                await prepare_inputs(
                    tuple(
                        item
                        for row in input_rows
                        for item in _json_object_array(row["input"])
                    )
                )
            created_at = await conn.fetchval(
                """
                INSERT INTO chat_thread_forks (
                    user_id, thread_id, forked_from_id,
                    last_turn_id, before_turn_id
                )
                VALUES ($1, $2, $3, $4, $5)
                RETURNING created_at
                """,
                user_id,
                new_thread_id,
                source_thread_id,
                last_turn_id,
                before_turn_id,
            )
            await conn.execute(
                """
                INSERT INTO chat_thread_metadata (
                    user_id, thread_id, metadata, created_at, updated_at
                )
                VALUES ($1, $2, $3::jsonb, $4, $4)
                """,
                user_id,
                new_thread_id,
                json.dumps(
                    metadata_snapshot,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                created_at,
            )
            await conn.execute(
                """
                INSERT INTO rag_session_meta (
                    session_id, user_id, title, title_status, title_source,
                    title_updated_at, source_kind, updated_at
                )
                SELECT $3, user_id, title, title_status, title_source,
                       title_updated_at, source_kind, NOW()
                FROM rag_session_meta
                WHERE user_id = $1 AND session_id = $2
                """,
                user_id,
                source_thread_id,
                new_thread_id,
            )
            copied_turns = tuple(
                replace(
                    _turn_from_row(row),
                    thread_id=new_thread_id,
                    status=(
                        ChatTurnStatus.INTERRUPTED
                        if str(row["turn_id"]) == str(source_active)
                        else ChatTurnStatus(str(row["status"]))
                    ),
                    error=None
                    if str(row["turn_id"]) == str(source_active)
                    else (
                        _json_object(row["error"]) if row["error"] is not None else None
                    ),
                    completed_at=(
                        created_at
                        if str(row["turn_id"]) == str(source_active)
                        else row["completed_at"]
                    ),
                    interrupt_requested=False,
                )
                for row in rows
            )
            if copied_turns:
                await conn.executemany(
                    """
                    INSERT INTO chat_turns (
                        user_id, session_id, turn_id, ordinal, kind, status,
                        client_user_message_id, error, interrupt_requested_at,
                        started_at, completed_at, created_at, updated_at
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, NULL,
                            $9, $10, $11, $12)
                    """,
                    [
                        (
                            user_id,
                            new_thread_id,
                            turn.id,
                            index,
                            turn.kind,
                            turn.status.value,
                            turn.client_user_message_id,
                            json.dumps(turn.error) if turn.error is not None else None,
                            turn.started_at,
                            turn.completed_at,
                            row["created_at"],
                            created_at,
                        )
                        for index, (row, turn) in enumerate(
                            zip(rows, copied_turns, strict=True)
                        )
                    ],
                )
                selected_turn_ids = [turn.id for turn in copied_turns]
                await conn.execute(
                    """
                    INSERT INTO chat_turn_inputs (
                        user_id, session_id, turn_id, ordinal,
                        client_user_message_id, input, state,
                        accepted_at, committed_at
                    )
                    SELECT input.user_id, $3, input.turn_id, input.ordinal,
                           input.client_user_message_id, input.input,
                           CASE
                               WHEN input.turn_id = $4 AND input.state = 'pending'
                                   THEN 'cancelled'
                               ELSE input.state
                           END,
                           input.accepted_at,
                           CASE
                               WHEN input.turn_id = $4 AND input.state = 'pending'
                                   THEN NULL
                               ELSE input.committed_at
                           END
                    FROM chat_turn_inputs AS input
                    WHERE input.user_id = $1 AND input.session_id = $2
                      AND input.turn_id = ANY($5::text[])
                    ORDER BY input.turn_id, input.ordinal
                    """,
                    user_id,
                    source_thread_id,
                    new_thread_id,
                    str(source_active) if source_active is not None else None,
                    selected_turn_ids,
                )
                await conn.execute(
                    """
                    INSERT INTO chat_protocol_records (
                        user_id, thread_id, turn_id, sequence,
                        source_key, source_sequence, record_kind,
                        payload, context_only, created_at
                    )
                    SELECT record.user_id, $3, record.turn_id, record.sequence,
                           record.source_key, record.source_sequence,
                           record.record_kind, record.payload,
                           record.context_only, record.created_at
                    FROM chat_visible_records AS record
                    WHERE record.user_id = $1 AND record.thread_id = $2
                      AND record.turn_id = ANY($4::text[])
                    ORDER BY record.sequence
                    """,
                    user_id,
                    source_thread_id,
                    new_thread_id,
                    selected_turn_ids,
                )
                from vestry.runtime.chat_history_projection import (
                    HISTORY_PROJECTOR_VERSION,
                )

                await conn.execute(
                    """INSERT INTO chat_turn_history
                       (user_id,thread_id,turn_id,projector_version,
                        through_sequence,replay_sequences)
                       SELECT history.user_id,$3,history.turn_id,
                              history.projector_version,history.through_sequence,
                              history.replay_sequences
                       FROM chat_turn_history AS history
                       JOIN chat_visible_turns AS turn ON turn.user_id=history.user_id
                        AND turn.session_id=history.thread_id
                        AND turn.turn_id=history.turn_id
                       WHERE history.user_id=$1 AND history.thread_id=$2
                         AND history.turn_id=ANY($4::text[])
                         AND history.projector_version=$5
                         AND turn.status != 'inProgress'
                         AND EXISTS (SELECT 1 FROM chat_visible_records AS record
                           WHERE record.user_id=$1 AND record.thread_id=$3
                             AND record.turn_id=history.turn_id
                             AND record.sequence=history.through_sequence
                             AND record.record_kind='turn_completed')""",
                    user_id,
                    source_thread_id,
                    new_thread_id,
                    selected_turn_ids,
                    HISTORY_PROJECTOR_VERSION,
                )
                if (
                    source_active is not None
                    and str(source_active) in selected_turn_ids
                ):
                    checkpoint_row = await conn.fetchrow(
                        "SELECT checkpoint, checkpoint_hash "
                        "FROM rag_intent_checkpoints "
                        "WHERE user_id = $1 AND session_id = $2 AND run_id = $3",
                        user_id,
                        source_thread_id,
                        str(source_active),
                    )
                    checkpoint = (
                        await DurableIntentCheckpointStore(
                            memory=self._memory
                        )._validate_checkpoint_row(
                            checkpoint_row,
                            user_id=user_id,
                            session_id=source_thread_id,
                            run_id=str(source_active),
                        )
                        if checkpoint_row is not None
                        else None
                    )
                    committed_rows = await conn.fetch(
                        "SELECT * FROM chat_turn_inputs "
                        "WHERE user_id = $1 AND session_id = $2 "
                        "AND turn_id = $3 AND state = 'committed' ORDER BY ordinal",
                        user_id,
                        new_thread_id,
                        str(source_active),
                    )
                    inputs = tuple(
                        ChatTurnInput(
                            turn_id=str(source_active),
                            ordinal=int(row["ordinal"]),
                            client_user_message_id=row["client_user_message_id"],
                            input=_json_object_array(row["input"]),
                            state="committed",
                        )
                        for row in committed_rows
                    )
                    for index, marker in enumerate(
                        _unfinished_fork_markers(str(source_active), inputs, checkpoint)
                    ):
                        await conn.execute(
                            """
                            INSERT INTO chat_protocol_records (
                                user_id, thread_id, turn_id, sequence,
                                source_key, source_sequence,
                                record_kind, payload, context_only, created_at
                            )
                            SELECT $1, $2, $3, COALESCE(MAX(sequence), 0) + 1,
                                   $4, $5, 'context_marker', $6::jsonb, TRUE, $7
                            FROM chat_protocol_records
                            WHERE user_id = $1 AND thread_id = $2
                            """,
                            user_id,
                            new_thread_id,
                            str(source_active),
                            f"fork:{source_thread_id}:{new_thread_id}:{source_active}:turn_aborted",
                            index,
                            json.dumps(marker, separators=(",", ":")),
                            created_at,
                        )
            await conn.execute(
                """
                INSERT INTO chat_protocol_thread_state (
                    user_id, thread_id, next_sequence, updated_at
                )
                SELECT $1, $2, COALESCE(MAX(sequence) + 1, 1), $3
                FROM chat_protocol_records
                WHERE user_id = $1 AND thread_id = $2
                """,
                user_id,
                new_thread_id,
                created_at,
            )
        return ChatThreadFork(
            preview=preview,
            thread_id=new_thread_id,
            session_id=new_thread_id,
            forked_from_id=source_thread_id,
            metadata=_copy_json_object(metadata_snapshot),
            turns=copied_turns,
            created_at=created_at,
        )

    async def steer(
        self,
        *,
        user_id: str,
        thread_id: str,
        expected_turn_id: str,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
        thread_metadata: dict[str, Any] | None = None,
        prepare_inputs: PrepareChatInput | None = None,
    ) -> ChatTurnAdmission:
        if not input_items:
            raise ChatTurnControlError("EMPTY_INPUT", "input must not be empty")
        payload = json.dumps(
            input_items,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        async with self._memory._connection() as conn, conn.transaction():
            await self._lock_input_admission(conn, user_id=user_id, thread_id=thread_id)
            existing = await self._input_admission_on_connection(
                conn,
                user_id=user_id,
                thread_id=thread_id,
                client_user_message_id=client_user_message_id,
                input_items=input_items,
            )
            if existing is not None:
                return existing
            active = await conn.fetchrow(
                """
                SELECT turn.* FROM chat_session_turn_state AS state
                JOIN chat_turns AS turn
                  ON turn.user_id = state.user_id
                 AND turn.session_id = state.session_id
                 AND turn.turn_id = state.active_turn_id
                WHERE state.user_id = $1 AND state.session_id = $2
                FOR UPDATE OF turn
                """,
                user_id,
                thread_id,
            )
            if active is None or str(active["status"]) != "inProgress":
                raise ChatTurnControlError("NO_ACTIVE_TURN", "no active turn to steer")
            actual_turn_id = str(active["turn_id"])
            if actual_turn_id != expected_turn_id:
                raise ChatTurnControlError(
                    "EXPECTED_TURN_MISMATCH",
                    f"expected active turn id `{expected_turn_id}` but found "
                    f"`{actual_turn_id}`",
                    data={"actualTurnId": actual_turn_id},
                )
            if str(active["kind"]) != "regular":
                raise ChatTurnControlError(
                    "ACTIVE_TURN_NOT_STEERABLE",
                    f"cannot steer a {active['kind']} turn",
                    data={"turnKind": str(active["kind"])},
                )
            async with prepare_inputs() if prepare_inputs else nullcontext():
                ordinal = int(
                    await conn.fetchval(
                        """
                        SELECT COALESCE(MAX(ordinal), -1) + 1
                        FROM chat_turn_inputs
                        WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
                        """,
                        user_id,
                        thread_id,
                        actual_turn_id,
                    )
                )
                await conn.execute(
                    """
                    INSERT INTO chat_turn_inputs (
                        user_id, session_id, turn_id, ordinal,
                        client_user_message_id, input, state
                    )
                    VALUES ($1, $2, $3, $4, $5, $6::jsonb, 'pending')
                    """,
                    user_id,
                    thread_id,
                    actual_turn_id,
                    ordinal,
                    client_user_message_id,
                    payload,
                )
                if thread_metadata is not None:
                    await self._replace_thread_metadata_on_connection(
                        conn,
                        user_id=user_id,
                        thread_id=thread_id,
                        metadata=thread_metadata,
                    )

        return ChatTurnAdmission(turn=_turn_from_row(active))

    async def drain_pending_inputs(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurnInputDrain:
        async with self._memory._connection() as conn, conn.transaction():
            return await self._drain_pending_inputs_on_connection(
                conn,
                user_id=user_id,
                thread_id=thread_id,
                turn_id=turn_id,
            )

    async def _drain_pending_inputs_on_connection(
        self,
        conn: Any,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurnInputDrain:
        await self._event_store.lock_run_lifecycle_on_connection(
            conn,
            run_id=turn_id,
        )
        active = await conn.fetchrow(
            """
            SELECT * FROM chat_turns
            WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
              AND status = 'inProgress'
            FOR UPDATE
            """,
            user_id,
            thread_id,
            turn_id,
        )
        if active is None:
            raise ChatTurnControlError(
                "NO_ACTIVE_TURN",
                "no active turn to drain",
            )
        rows = await conn.fetch(
            """
            SELECT turn_id, ordinal, client_user_message_id, input, state
            FROM chat_turn_inputs
            WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
              AND state = 'pending'
            ORDER BY ordinal
            FOR UPDATE
            """,
            user_id,
            thread_id,
            turn_id,
        )
        if rows:
            await conn.execute(
                """
                UPDATE chat_turn_inputs
                SET state = 'committed', committed_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
                  AND state = 'pending'
                """,
                user_id,
                thread_id,
                turn_id,
            )
            records = await self._event_store.append_thread_items_on_connection(
                conn,
                run_id=turn_id,
                session_id=thread_id,
                user_id=user_id,
                items=[
                    {
                        "type": "userMessage",
                        "id": f"{turn_id}:user:{int(row['ordinal'])}",
                        "clientId": row["client_user_message_id"],
                        "content": list(_json_object_array(row["input"])),
                    }
                    for row in rows
                ],
                seqs=[int(row["ordinal"]) for row in rows],
            )
        else:
            records = []
        return ChatTurnInputDrain(
            inputs=tuple(
                ChatTurnInput(
                    turn_id=str(row["turn_id"]),
                    ordinal=int(row["ordinal"]),
                    client_user_message_id=row["client_user_message_id"],
                    input=_json_object_array(row["input"]),
                    state="committed",
                )
                for row in rows
            ),
            records=tuple(records),
        )

    async def request_interrupt(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurn | None:
        async with self._memory._connection() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                SELECT turn.* FROM chat_session_turn_state AS state
                JOIN chat_turns AS turn
                  ON turn.user_id = state.user_id
                 AND turn.session_id = state.session_id
                 AND turn.turn_id = state.active_turn_id
                WHERE state.user_id = $1 AND state.session_id = $2
                FOR UPDATE OF turn
                """,
                user_id,
                thread_id,
            )
            if row is None or row["status"] != "inProgress":
                return None
            actual_turn_id = str(row["turn_id"])
            if turn_id and turn_id != actual_turn_id:
                raise ChatTurnControlError(
                    "EXPECTED_TURN_MISMATCH",
                    f"expected active turn id {turn_id} but found {actual_turn_id}",
                    data={"actualTurnId": actual_turn_id},
                )
            await conn.execute(
                """
                UPDATE chat_turns
                SET interrupt_requested_at = COALESCE(interrupt_requested_at, NOW()),
                    updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
                """,
                user_id,
                thread_id,
                actual_turn_id,
            )
            await conn.execute(
                """
                UPDATE chat_session_turn_state
                SET interrupt_requested_at = COALESCE(interrupt_requested_at, NOW()),
                    updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2
                """,
                user_id,
                thread_id,
            )
            row = dict(row)
            row["interrupt_requested_at"] = datetime.now(UTC)
        return _turn_from_row(row)

    async def commit_terminal(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        items: Sequence[ModelRolloutItem],
        terminal: RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
        intent_lease_id: str | None = None,
        preceding_events: Sequence[WorkActivityEvent | AnswerDocumentEvent] = (),
    ) -> list[ChatRunEventRecord]:
        if terminal.run_id != turn_id:
            raise ValueError("terminal run identity must match the turn identity")
        status: Literal["completed", "interrupted", "failed"]
        error: dict[str, Any] | None
        if isinstance(terminal, RunCompletedEvent):
            status = "completed"
            error = None
        elif isinstance(terminal, RunInterruptedEvent):
            status = "interrupted"
            error = None
        else:
            status = "failed"
            error = project_codex_turn_error(terminal.error)
        async with self._memory._connection() as conn, conn.transaction():
            # Match frontier writes: lock the intent before the event journal.
            # Hold ownership through terminal publication, not a preflight read.
            lease = None
            if intent_lease_id is not None:
                lease = await conn.fetchrow(
                    """
                    SELECT status, lease_id, lease_expires_at
                    FROM rag_intent_checkpoints
                    WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                    FOR UPDATE
                    """,
                    user_id,
                    thread_id,
                    turn_id,
                )
            existing_terminal = await self._event_store.terminal_record_on_connection(
                conn,
                run_id=turn_id,
            )
            if intent_lease_id is not None and existing_terminal is None:
                now = await conn.fetchval("SELECT clock_timestamp()")
                if (
                    lease is None
                    or lease["status"] != "claimed"
                    or str(lease["lease_id"]) != intent_lease_id
                    or lease["lease_expires_at"] is None
                    or lease["lease_expires_at"] <= now
                ):
                    raise DurableIntentLeaseLost(
                        "Terminal publisher no longer owns the intent lease"
                    )
            if existing_terminal is not None:
                stored_projection = existing_terminal.event.get("financial_mission")
                if stored_projection is not None and not isinstance(
                    stored_projection,
                    dict,
                ):
                    raise ChatTurnControlError(
                        "INVALID_TERMINAL_MISSION",
                        "stored terminal Financial Mission projection is invalid",
                        data={"turnId": turn_id},
                    )
                financial_mission = stored_projection
            elif self._terminal_commit_participant is not None:
                financial_mission = await self._terminal_commit_participant(
                    conn,
                    user_id=user_id,
                    thread_id=thread_id,
                    turn_id=turn_id,
                    terminal=terminal,
                )
            else:
                financial_mission = None
            terminal = _terminal_with_financial_mission(
                terminal,
                financial_mission=financial_mission,
            )
            pending_records = ()
            if status == "failed" and existing_terminal is None:
                drained = await self._drain_pending_inputs_on_connection(
                    conn,
                    user_id=user_id,
                    thread_id=thread_id,
                    turn_id=turn_id,
                )
                pending_records = drained.records
            if status != "completed":
                items = unfinished_turn_response_items(
                    run_id=turn_id,
                    query="",
                    input_items=(),
                    committed_inputs=await self._committed_inputs_on_connection(
                        conn, user_id=user_id, thread_id=thread_id, turn_id=turn_id
                    ),
                    rollout=items,
                    marker=next(
                        (
                            item.content
                            for item in items
                            if isinstance(item, ModelResponseItem)
                            and item.content
                            in (TURN_FAILED_CONTEXT_MARKER, TURN_ABORTED_CONTEXT_MARKER)
                        ),
                        None,
                    ),
                )
            records = await self._event_store.commit_terminal_on_connection(
                conn,
                run_id=turn_id,
                session_id=thread_id,
                user_id=user_id,
                items=items,
                terminal=terminal,
                **({"preceding_events": preceding_events} if preceding_events else {}),
            )
            await self._finish_on_connection(
                conn,
                user_id=user_id,
                thread_id=thread_id,
                turn_id=turn_id,
                status=status,
                error=error,
            )
        return [*pending_records, *records]

    async def _finish_on_connection(
        self,
        conn: Any,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        status: Literal["completed", "interrupted", "failed"],
        error: dict[str, Any] | None,
    ) -> ChatTurn:
        if status == "failed" and error is None:
            raise ValueError("failed turn requires error")
        if status != "failed" and error is not None:
            raise ValueError("only failed turns may carry error")
        error_payload = json.dumps(error) if error is not None else None
        locked_turn = await conn.fetchrow(
            """
            SELECT * FROM chat_turns
            WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
            FOR UPDATE
            """,
            user_id,
            thread_id,
            turn_id,
        )
        if locked_turn is None:
            raise ChatTurnControlError(
                "TURN_NOT_FOUND",
                "terminal turn does not exist",
                data={"turnId": turn_id},
            )
        if status == "completed":
            if locked_turn["interrupt_requested_at"] is not None:
                raise ChatTurnControlError(
                    "TURN_INTERRUPTED", "turn was interrupted before final publication"
                )
            pending = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM chat_turn_inputs
                    WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
                      AND state = 'pending'
                )
                """,
                user_id,
                thread_id,
                turn_id,
            )
            if pending:
                raise ChatTurnNeedsContinuation()
        row = await conn.fetchrow(
            """
            UPDATE chat_turns
            SET status = $4, error = $5::jsonb, completed_at = NOW(),
                updated_at = NOW()
            WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
              AND status = 'inProgress'
            RETURNING *
            """,
            user_id,
            thread_id,
            turn_id,
            status,
            error_payload,
        )
        if row is None:
            existing = await conn.fetchrow(
                """
                SELECT * FROM chat_turns
                WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
                """,
                user_id,
                thread_id,
                turn_id,
            )
            if existing is None or str(existing["status"]) != status:
                raise ChatTurnControlError(
                    "TERMINAL_CONFLICT",
                    "turn already owns a different terminal status",
                )
            row = existing
        await conn.execute(
            """
            UPDATE chat_session_turn_state
            SET active_turn_id = NULL,
                interrupt_requested_at = NULL,
                updated_at = NOW()
            WHERE user_id = $1 AND session_id = $2
              AND active_turn_id = $3
            """,
            user_id,
            thread_id,
            turn_id,
        )
        # Stop cancels unconsumed input. Failures have already recorded their
        # remaining input for retry; successful completion cannot have pending input.
        await conn.execute(
            "UPDATE chat_turn_inputs SET state='cancelled' "
            "WHERE user_id=$1 AND session_id=$2 AND turn_id=$3 AND state='pending'",
            user_id,
            thread_id,
            turn_id,
        )
        return _turn_from_row(row)


@dataclass(slots=True)
class InMemoryChatTurnControl:
    """In-memory adapter with the same invariants as the Postgres adapter."""

    intent_store: DurableIntentCheckpointStore | Any
    event_store: ChatRunEventStore | Any
    _turns: dict[tuple[str, str, str], ChatTurn] = field(default_factory=dict)
    _active: dict[tuple[str, str], str] = field(default_factory=dict)
    _thread_turn_ids: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    _hidden_turns: set[tuple[str, str, str]] = field(default_factory=set)
    _reverts: dict[tuple[str, str], int] = field(default_factory=dict)
    _forks: dict[tuple[str, str], ChatThreadFork] = field(default_factory=dict)
    _thread_metadata: dict[tuple[str, str], dict[str, Any]] = field(
        default_factory=dict
    )
    _inputs: dict[tuple[str, str, str], list[ChatTurnInput]] = field(
        default_factory=dict
    )
    _protocol_records: dict[tuple[str, str], dict[int, ChatProtocolRecord]] = field(
        default_factory=dict
    )
    _protocol_sources: dict[tuple[str, str], dict[tuple[str, int], int]] = field(
        default_factory=dict
    )
    _protocol_next_sequence: dict[tuple[str, str], int] = field(default_factory=dict)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def input_admission(
        self,
        *,
        user_id: str,
        thread_id: str,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
    ) -> ChatTurnAdmission | None:
        async with self._lock:
            return self._input_admission_locked(
                user_id=user_id,
                thread_id=thread_id,
                client_user_message_id=client_user_message_id,
                input_items=input_items,
            )

    def _input_admission_locked(
        self,
        *,
        user_id: str,
        thread_id: str,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
    ) -> ChatTurnAdmission | None:
        if client_user_message_id is None:
            return None
        existing = None
        for turn_id in self._thread_turn_ids.get((user_id, thread_id), ()):
            key = (user_id, thread_id, turn_id)
            for item in self._inputs.get(key, ()):
                if item.client_user_message_id == client_user_message_id:
                    _check_input_identity(item.input, input_items)
                    if existing is None:
                        existing = ChatTurnAdmission(
                            turn=self._turns[key], replayed=True
                        )
        return existing

    async def admit_start(
        self,
        *,
        checkpoint: IntentFrontierCheckpoint,
        lease_id: str,
        kind: TurnKind,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
        thread_metadata: dict[str, Any] | None = None,
        prepare_inputs: PrepareChatInput | None = None,
    ) -> ChatTurnAdmission:
        metadata_snapshot = (
            _copy_json_object(thread_metadata) if thread_metadata is not None else None
        )
        async with self._lock:
            existing = self._input_admission_locked(
                user_id=checkpoint.user_id,
                thread_id=checkpoint.session_id,
                client_user_message_id=client_user_message_id,
                input_items=input_items,
            )
            if existing is not None:
                return existing
            thread_key = (checkpoint.user_id, checkpoint.session_id)
            active = self._active.get(thread_key)
            if active is not None:
                raise ChatTurnControlError(
                    "ACTIVE_TURN",
                    "thread already has an active turn",
                    data={"actualTurnId": active},
                )
            async with prepare_inputs() if prepare_inputs else nullcontext():
                admitted = await self.intent_store.admit(checkpoint, lease_id=lease_id)
                if not admitted:
                    raise ChatTurnControlError(
                        "ACTIVE_TURN",
                        "thread already has an active durable intent",
                    )
                turn = ChatTurn(
                    id=checkpoint.run_id,
                    thread_id=checkpoint.session_id,
                    status=ChatTurnStatus.IN_PROGRESS,
                    kind=kind,
                    client_user_message_id=client_user_message_id,
                    started_at=datetime.now(UTC),
                )
                key = (checkpoint.user_id, checkpoint.session_id, checkpoint.run_id)
                self._turns[key] = turn
                self._active[thread_key] = checkpoint.run_id
                self._thread_turn_ids.setdefault(thread_key, []).append(
                    checkpoint.run_id
                )
                self._inputs[key] = [
                    ChatTurnInput(
                        turn_id=checkpoint.run_id,
                        ordinal=0,
                        client_user_message_id=client_user_message_id,
                        input=input_items,
                        state="committed",
                    )
                ]
                if metadata_snapshot is not None:
                    self._thread_metadata[thread_key] = metadata_snapshot
                return ChatTurnAdmission(turn=turn)

    async def publish_initial_input(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> tuple[ChatRunEventRecord, ...]:
        async with self._lock:
            inputs = self._inputs.get((user_id, thread_id, turn_id), ())
            initial = next(
                (
                    item
                    for item in inputs
                    if item.ordinal == 0 and item.state == "committed"
                ),
                None,
            )
            if initial is None:
                raise ChatTurnControlError(
                    "INITIAL_INPUT_NOT_FOUND",
                    "turn has no committed initial input",
                    data={"turnId": turn_id},
                )
            if not initial.input:
                return ()
            records = await self.event_store.append_thread_items(
                run_id=turn_id,
                session_id=thread_id,
                user_id=user_id,
                items=(
                    {
                        "type": "userMessage",
                        "id": f"{turn_id}:user:0",
                        "clientId": initial.client_user_message_id,
                        "content": [dict(item) for item in initial.input],
                    },
                ),
                seqs=(0,),
            )
            return tuple(records)

    async def unprojected_events(
        self, *, user_id: str, thread_id: str
    ) -> list[ChatRunEventRecord]:
        async with self._lock:
            visible = set(self._thread_turn_ids.get((user_id, thread_id), ()))
            projected = {
                (record.turn_id, record.source_sequence)
                for record in self._protocol_records.get(
                    (user_id, thread_id), {}
                ).values()
                if record.source_key.startswith("rollout:")
            }
        events = await self.event_store.list_events(
            session_id=thread_id,
            user_id=user_id,
            item_kinds=("emitted_event", "thread_item"),
        )
        return [
            event
            for event in events
            if event.user_id == user_id
            and event.session_id == thread_id
            and event.run_id in visible
            and (event.run_id, event.global_seq) not in projected
        ]

    async def initial_input_items(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> tuple[dict[str, Any], ...]:
        async with self._lock:
            inputs = self._inputs.get((user_id, thread_id, turn_id), ())
            initial = next(
                (
                    item
                    for item in inputs
                    if item.ordinal == 0 and item.state == "committed"
                ),
                None,
            )
            return tuple(dict(item) for item in initial.input) if initial else ()

    async def committed_inputs(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> tuple[ChatTurnInput, ...]:
        async with self._lock:
            return tuple(
                item
                for item in self._inputs.get((user_id, thread_id, turn_id), ())
                if item.state == "committed"
            )

    async def has_active_turns(self, *, user_id: str) -> bool:
        async with self._lock:
            return any(
                owner == user_id and turn_id is not None
                for (owner, _), turn_id in self._active.items()
            )

    async def active_turn(self, *, user_id: str, thread_id: str) -> ChatTurn | None:
        async with self._lock:
            turn_id = self._active.get((user_id, thread_id))
            return self._turns.get((user_id, thread_id, turn_id)) if turn_id else None

    async def get_turn(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurn | None:
        async with self._lock:
            key = (user_id, thread_id, turn_id)
            return None if key in self._hidden_turns else self._turns.get(key)

    async def active_tip_turn_id(
        self,
        *,
        user_id: str,
        thread_id: str,
    ) -> str | None:
        async with self._lock:
            turn_ids = self._thread_turn_ids.get((user_id, thread_id), ())
            return turn_ids[-1] if turn_ids else None

    async def thread_turn_ids(
        self,
        *,
        user_id: str,
        thread_id: str,
    ) -> tuple[str, ...]:
        async with self._lock:
            return tuple(self._thread_turn_ids.get((user_id, thread_id), ()))

    async def thread_metadata(
        self,
        *,
        user_id: str,
        thread_id: str,
    ) -> dict[str, Any] | None:
        async with self._lock:
            metadata = self._thread_metadata.get((user_id, thread_id))
            return _copy_json_object(metadata) if metadata is not None else None

    async def replace_thread_metadata(
        self,
        *,
        user_id: str,
        thread_id: str,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        snapshot = _copy_json_object(metadata)
        async with self._lock:
            self._thread_metadata[(user_id, thread_id)] = snapshot
            return _copy_json_object(snapshot)

    async def append_protocol_records(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        records: Sequence[ChatProtocolRecordWrite],
    ) -> tuple[ChatProtocolRecord, ...]:
        if not records:
            return ()
        source_ids = _validate_protocol_record_writes(records)
        async with self._lock:
            if (user_id, thread_id, turn_id) in self._hidden_turns:
                return ()
            if (user_id, thread_id, turn_id) not in self._turns:
                raise ChatTurnControlError(
                    "TURN_NOT_FOUND",
                    "protocol record turn does not exist",
                    data={"turnId": turn_id},
                )
            thread_key = (user_id, thread_id)
            target = self._protocol_records.setdefault(thread_key, {})
            sources = self._protocol_sources.setdefault(thread_key, {})
            next_sequence = self._protocol_next_sequence.get(thread_key, 1)
            staged: dict[int, ChatProtocolRecord] = {}
            staged_sources: dict[tuple[str, int], int] = {}
            for record in records:
                source_id = (record.source_key, record.source_sequence)
                existing_sequence = sources.get(source_id)
                existing = (
                    target.get(existing_sequence)
                    if existing_sequence is not None
                    else None
                )
                sequence = (
                    existing_sequence
                    if existing_sequence is not None
                    else next_sequence + len(staged)
                )
                value = ChatProtocolRecord(
                    user_id=user_id,
                    thread_id=thread_id,
                    turn_id=turn_id,
                    sequence=sequence,
                    source_key=record.source_key,
                    source_sequence=record.source_sequence,
                    record_kind=record.record_kind,
                    payload=_copy_json_object(record.payload),
                    context_only=record.context_only,
                    created_at=record.created_at or datetime.now(UTC),
                )
                if existing is not None and (
                    existing.turn_id != turn_id
                    or existing.record_kind != value.record_kind
                    or existing.payload != value.payload
                    or existing.context_only != value.context_only
                ):
                    raise ChatTurnControlError(
                        "PROTOCOL_RECORD_CONFLICT",
                        "protocol record source already owns different content",
                        data={
                            "turnId": turn_id,
                            "sourceKey": record.source_key,
                            "sourceSequence": record.source_sequence,
                        },
                    )
                if existing is None:
                    staged[sequence] = value
                    staged_sources[source_id] = sequence
            target.update(staged)
            sources.update(staged_sources)
            self._protocol_next_sequence[thread_key] = next_sequence + len(staged)
            return tuple(
                replace(record, payload=_copy_json_object(record.payload))
                for record in sorted(
                    (target[sources[source_id]] for source_id in source_ids),
                    key=lambda value: value.sequence,
                )
            )

    async def replay_snapshot(
        self,
        *,
        user_id: str,
        thread_id: str,
        limit: int | None = None,
        before_sequence: int | None = None,
    ) -> ChatReplaySnapshot:
        async with self._lock:
            records = sorted(
                self._protocol_records.get((user_id, thread_id), {}).values(),
                key=lambda record: record.sequence,
            )
            visible: dict[str, tuple[int, str | None]] = {}
            for record in records:
                if (user_id, thread_id, record.turn_id) in self._hidden_turns:
                    continue
                first, state = visible.get(record.turn_id, (record.sequence, None))
                if record.record_kind in {"turn_started", "turn_completed"}:
                    state = record.record_kind
                visible[record.turn_id] = (first, state)
            eligible = [
                turn
                for turn in visible
                if before_sequence is None or visible[turn][0] < before_sequence
            ]
            has_more = limit is not None and len(eligible) > limit
            selected = eligible[-limit:] if limit is not None else eligible
            tip = selected[-1] if selected else None
            fork = self._forks.get((user_id, thread_id))
            return ChatReplaySnapshot(
                through_sequence=max(
                    records[-1].sequence if records else 0,
                    self._reverts.get((user_id, thread_id), 0),
                ),
                last_revert_sequence=self._reverts.get((user_id, thread_id), 0),
                visible_turn_ids=tuple(selected),
                active_turn_id=(
                    tip
                    if tip is not None
                    and visible[tip][1] != "turn_completed"
                    and (fork is None or tip not in fork.turn_ids)
                    else None
                ),
                before_sequence=visible[selected[0]][0] if has_more else None,
                has_more=has_more,
            )

    async def history_record_pages(
        self,
        *,
        user_id: str,
        thread_id: str,
        after_sequence: int = 0,
        through_sequence: int | None = None,
        turn_ids: Sequence[str] | None = None,
    ):
        from vestry.runtime.chat_history_projection import compact_terminal_prefix

        records = await self.protocol_records(
            user_id=user_id,
            thread_id=thread_id,
            after_sequence=after_sequence,
            include_context=False,
            turn_ids=turn_ids,
        )
        if through_sequence is not None:
            records = tuple(r for r in records if r.sequence <= through_sequence)
        if not after_sequence:
            turns: dict[str, list[ChatProtocolRecord]] = {}
            for record in records:
                turns.setdefault(record.turn_id, []).append(record)
            records = tuple(
                sorted(
                    (
                        record
                        for turn in turns.values()
                        for record in compact_terminal_prefix(turn)
                    ),
                    key=lambda record: record.sequence,
                )
            )
        for offset in range(0, len(records), 256):
            yield records[offset : offset + 256]

    async def model_context_records(
        self, *, user_id, thread_id, after_sequence=0, exclude_turn_id=None
    ):
        return await _read_model_context_records(
            self,
            user_id=user_id,
            thread_id=thread_id,
            after_sequence=after_sequence,
            exclude_turn_id=exclude_turn_id,
        )

    async def append_context_window_exceeded(
        self, *, user_id, thread_id, turn_id, provider, model
    ):
        return await _append_context_window_exceeded(
            self,
            user_id=user_id,
            thread_id=thread_id,
            turn_id=turn_id,
            provider=provider,
            model=model,
        )

    async def _context_marker_records(
        self,
        *,
        user_id,
        thread_id,
        exclude_turn_id=None,
        after_sequence=None,
        before_sequence=None,
        marker_kinds=None,
        turn_ids=None,
        newest_first=False,
        limit=None,
    ):
        async with self._lock:
            records = [
                record
                for record in self._protocol_records.get(
                    (user_id, thread_id), {}
                ).values()
                if (user_id, thread_id, record.turn_id) not in self._hidden_turns
                and record.record_kind == "context_marker"
                and record.turn_id != exclude_turn_id
                and (after_sequence is None or record.sequence > after_sequence)
                and (before_sequence is None or record.sequence < before_sequence)
                and (
                    marker_kinds is None
                    or record.payload.get("markerKind") in marker_kinds
                )
                and (turn_ids is None or record.turn_id in turn_ids)
            ]
            records.sort(key=lambda record: record.sequence, reverse=newest_first)
            if limit is not None:
                records = records[:limit]
            return tuple(
                replace(record, payload=_copy_json_object(record.payload))
                for record in records
            )

    async def attribution_snapshots(self, *, user_id, frontiers, select_evidence=None):
        from vestry.infrastructure.runtime_store.attribution_records import (
            load_snapshots,
        )

        return await load_snapshots(
            None, frontiers, user_id=user_id, select_evidence=select_evidence
        )

    async def protocol_records(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_ids: Sequence[str] | None = None,
        after_sequence: int | None = None,
        include_context: bool = True,
        record_kinds: Sequence[ProtocolRecordKind] | None = None,
        item_id: str | None = None,
    ) -> tuple[ChatProtocolRecord, ...]:
        async with self._lock:
            selected = set(turn_ids) if turn_ids is not None else None
            records: list[ChatProtocolRecord] = []
            for sequence, record in sorted(
                self._protocol_records.get((user_id, thread_id), {}).items()
            ):
                if (user_id, thread_id, record.turn_id) in self._hidden_turns:
                    continue
                if selected is not None and record.turn_id not in selected:
                    continue
                if not include_context and (
                    record.context_only or record.record_kind == "context_marker"
                ):
                    continue
                if record_kinds is not None and record.record_kind not in record_kinds:
                    continue
                if item_id is not None and not (
                    (record.payload.get("item") or {}).get("id") == item_id
                    or record.payload.get("itemId") == item_id
                ):
                    continue
                if after_sequence is None or sequence > after_sequence:
                    records.append(
                        replace(
                            record,
                            payload=_copy_json_object(record.payload),
                        )
                    )
            return tuple(records)

    async def revert_thread(
        self, *, user_id: str, thread_id: str, before_turn_id: str
    ) -> int:
        key = (user_id, thread_id)
        async with self._lock:
            if self._active.get(key):
                raise ChatTurnControlError(
                    "ACTIVE_TURN", "Cannot edit during an active turn"
                )
            visible = self._thread_turn_ids.get(key, [])
            if before_turn_id not in visible:
                raise ChatTurnControlError(
                    "TURN_NOT_FOUND", "Edit boundary is no longer visible"
                )
            boundary = visible.index(before_turn_id)
            self._hidden_turns.update(
                (user_id, thread_id, turn) for turn in visible[boundary:]
            )
            del visible[boundary:]
            sequence = self._protocol_next_sequence.get(key, 1)
            self._reverts[key] = sequence
            self._protocol_next_sequence[key] = sequence + 1
            return sequence

    async def fork_thread(
        self,
        *,
        user_id: str,
        source_thread_id: str,
        new_thread_id: str,
        metadata: dict[str, Any],
        last_turn_id: str | None,
        before_turn_id: str | None,
        prepare_inputs: Callable[[tuple[dict[str, Any], ...]], Awaitable[None]]
        | None = None,
    ) -> ChatThreadFork:
        metadata_snapshot = _copy_json_object(metadata)
        if last_turn_id is not None and before_turn_id is not None:
            raise ChatTurnControlError(
                "INVALID_REQUEST",
                "`beforeTurnId` cannot be combined with `lastTurnId`",
            )
        async with self._lock:
            source_turn_ids = list(
                self._thread_turn_ids.get((user_id, source_thread_id), ())
            )
            boundary_id = before_turn_id or last_turn_id
            if boundary_id is not None:
                boundary_index = next(
                    (
                        index
                        for index, turn_id in enumerate(source_turn_ids)
                        if turn_id == boundary_id
                    ),
                    None,
                )
                if boundary_index is None:
                    boundary_name = (
                        "beforeTurnId" if before_turn_id is not None else "lastTurnId"
                    )
                    raise ChatTurnControlError(
                        "TURN_NOT_FOUND",
                        f"{boundary_name} '{boundary_id}' was not found "
                        "in the source thread",
                        data={"turnId": boundary_id},
                    )
                boundary_turn = self._turns[(user_id, source_thread_id, boundary_id)]
                if (
                    last_turn_id is not None
                    and boundary_turn.status is ChatTurnStatus.IN_PROGRESS
                ):
                    raise ChatTurnControlError(
                        "ACTIVE_TURN",
                        f"lastTurnId '{boundary_id}' identifies an in-progress turn",
                        data={"turnId": boundary_id},
                    )
                end = (
                    boundary_index if before_turn_id is not None else boundary_index + 1
                )
                source_turn_ids = source_turn_ids[:end]
            if (
                not source_turn_ids
                and (user_id, source_thread_id) not in self._thread_metadata
            ):
                raise ChatTurnControlError(
                    "THREAD_NOT_FOUND",
                    f"no rollout found for thread id {source_thread_id}",
                )
            first_input = (
                next(
                    (
                        entry.input
                        for entry in self._inputs.get(
                            (user_id, source_thread_id, source_turn_ids[0]), ()
                        )
                        if entry.state == "committed"
                    ),
                    (),
                )
                if source_turn_ids
                else ()
            )
            preview = _input_preview(first_input)
            if prepare_inputs is not None:
                await prepare_inputs(
                    tuple(
                        item
                        for turn_id in source_turn_ids
                        for entry in self._inputs.get(
                            (user_id, source_thread_id, turn_id), ()
                        )
                        if entry.state == "committed"
                        for item in entry.input
                    )
                )
            created_at = datetime.now(UTC)
            source_active = self._active.get((user_id, source_thread_id))
            copied_turns: list[ChatTurn] = []
            for turn_id in source_turn_ids:
                source_turn = self._turns[(user_id, source_thread_id, turn_id)]
                copied_turn = replace(
                    source_turn,
                    thread_id=new_thread_id,
                    status=(
                        ChatTurnStatus.INTERRUPTED
                        if turn_id == source_active
                        else source_turn.status
                    ),
                    error=None if turn_id == source_active else source_turn.error,
                    completed_at=(
                        created_at
                        if turn_id == source_active
                        else source_turn.completed_at
                    ),
                    interrupt_requested=False,
                )
                copied_turns.append(copied_turn)
                child_key = (user_id, new_thread_id, turn_id)
                self._turns[child_key] = copied_turn
                self._inputs[child_key] = [
                    replace(
                        item,
                        state=(
                            "cancelled"
                            if turn_id == source_active and item.state == "pending"
                            else item.state
                        ),
                    )
                    for item in self._inputs.get(
                        (user_id, source_thread_id, turn_id), ()
                    )
                ]
            child_thread_key = (user_id, new_thread_id)
            child_records = {
                sequence: replace(
                    record,
                    thread_id=new_thread_id,
                    payload=_copy_json_object(record.payload),
                )
                for sequence, record in self._protocol_records.get(
                    (user_id, source_thread_id), {}
                ).items()
                if record.turn_id in source_turn_ids
            }
            child_sources = {
                (record.source_key, record.source_sequence): sequence
                for sequence, record in child_records.items()
            }
            if source_active is not None and source_active in source_turn_ids:
                checkpoint = await self.intent_store.read_checkpoint(
                    user_id=user_id,
                    session_id=source_thread_id,
                    run_id=source_active,
                )
                inputs = tuple(
                    item
                    for item in self._inputs[(user_id, new_thread_id, source_active)]
                    if item.state == "committed"
                )
                marker_source_key = (
                    f"fork:{source_thread_id}:{new_thread_id}:"
                    f"{source_active}:turn_aborted"
                )
                for index, marker in enumerate(
                    _unfinished_fork_markers(source_active, inputs, checkpoint)
                ):
                    marker_sequence = max(child_records, default=0) + 1
                    child_records[marker_sequence] = ChatProtocolRecord(
                        user_id=user_id,
                        thread_id=new_thread_id,
                        turn_id=source_active,
                        sequence=marker_sequence,
                        source_key=marker_source_key,
                        source_sequence=index,
                        record_kind="context_marker",
                        payload=marker,
                        context_only=True,
                        created_at=created_at,
                    )
                    child_sources[(marker_source_key, index)] = marker_sequence
            self._protocol_records[child_thread_key] = child_records
            self._protocol_sources[child_thread_key] = child_sources
            self._protocol_next_sequence[child_thread_key] = (
                max(child_records, default=0) + 1
            )
            stored_fork = ChatThreadFork(
                preview=preview,
                thread_id=new_thread_id,
                session_id=new_thread_id,
                forked_from_id=source_thread_id,
                metadata=_copy_json_object(metadata_snapshot),
                turns=tuple(copied_turns),
                created_at=created_at,
            )
            self._thread_turn_ids[(user_id, new_thread_id)] = list(source_turn_ids)
            self._forks[(user_id, new_thread_id)] = stored_fork
            self._thread_metadata[(user_id, new_thread_id)] = _copy_json_object(
                metadata_snapshot
            )
            return replace(
                stored_fork,
                metadata=_copy_json_object(stored_fork.metadata),
            )

    async def steer(
        self,
        *,
        user_id: str,
        thread_id: str,
        expected_turn_id: str,
        client_user_message_id: str | None,
        input_items: tuple[dict[str, Any], ...],
        thread_metadata: dict[str, Any] | None = None,
        prepare_inputs: PrepareChatInput | None = None,
    ) -> ChatTurnAdmission:
        metadata_snapshot = (
            _copy_json_object(thread_metadata) if thread_metadata is not None else None
        )
        async with self._lock:
            existing = self._input_admission_locked(
                user_id=user_id,
                thread_id=thread_id,
                client_user_message_id=client_user_message_id,
                input_items=input_items,
            )
            if existing is not None:
                return existing
            actual = self._active.get((user_id, thread_id))
            if actual is None:
                raise ChatTurnControlError("NO_ACTIVE_TURN", "no active turn to steer")
            if actual != expected_turn_id:
                raise ChatTurnControlError(
                    "EXPECTED_TURN_MISMATCH",
                    f"expected active turn id `{expected_turn_id}` but found "
                    f"`{actual}`",
                    data={"actualTurnId": actual},
                )
            turn = self._turns[(user_id, thread_id, actual)]
            if turn.kind != "regular":
                raise ChatTurnControlError(
                    "ACTIVE_TURN_NOT_STEERABLE",
                    f"cannot steer a {turn.kind} turn",
                    data={"turnKind": turn.kind},
                )
            async with prepare_inputs() if prepare_inputs else nullcontext():
                inputs = self._inputs[(user_id, thread_id, actual)]
                inputs.append(
                    ChatTurnInput(
                        turn_id=actual,
                        ordinal=len(inputs),
                        client_user_message_id=client_user_message_id,
                        input=input_items,
                        state="pending",
                    )
                )
                if metadata_snapshot is not None:
                    self._thread_metadata[(user_id, thread_id)] = metadata_snapshot
                return ChatTurnAdmission(turn=turn)

    async def drain_pending_inputs(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurnInputDrain:
        async with self._lock:
            return await self._drain_pending_inputs_locked(
                user_id=user_id,
                thread_id=thread_id,
                turn_id=turn_id,
            )

    async def _drain_pending_inputs_locked(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurnInputDrain:
        key = (user_id, thread_id, turn_id)
        drained = tuple(
            item for item in self._inputs.get(key, ()) if item.state == "pending"
        )
        if drained:
            self._inputs[key] = [
                ChatTurnInput(
                    turn_id=item.turn_id,
                    ordinal=item.ordinal,
                    client_user_message_id=item.client_user_message_id,
                    input=item.input,
                    state="committed" if item.state == "pending" else item.state,
                )
                for item in self._inputs[key]
            ]
        committed = tuple(
            ChatTurnInput(
                turn_id=item.turn_id,
                ordinal=item.ordinal,
                client_user_message_id=item.client_user_message_id,
                input=item.input,
                state="committed",
            )
            for item in drained
        )
        records = await self.event_store.append_thread_items(
            run_id=turn_id,
            session_id=thread_id,
            user_id=user_id,
            items=tuple(
                {
                    "type": "userMessage",
                    "id": f"{turn_id}:user:{item.ordinal}",
                    "clientId": item.client_user_message_id,
                    "content": [dict(value) for value in item.input],
                }
                for item in committed
            ),
            seqs=tuple(item.ordinal for item in committed),
        )
        return ChatTurnInputDrain(
            inputs=committed,
            records=tuple(records),
        )

    async def request_interrupt(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
    ) -> ChatTurn | None:
        async with self._lock:
            actual = self._active.get((user_id, thread_id))
            if actual is None:
                return None
            if turn_id and turn_id != actual:
                raise ChatTurnControlError(
                    "EXPECTED_TURN_MISMATCH",
                    f"expected active turn id {turn_id} but found {actual}",
                    data={"actualTurnId": actual},
                )
            key = (user_id, thread_id, actual)
            turn = self._turns[key]
            turn = ChatTurn(
                id=turn.id,
                thread_id=turn.thread_id,
                status=turn.status,
                kind=turn.kind,
                client_user_message_id=turn.client_user_message_id,
                error=turn.error,
                started_at=turn.started_at,
                completed_at=turn.completed_at,
                interrupt_requested=True,
            )
            self._turns[key] = turn
            return turn

    async def commit_terminal(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        items: Sequence[ModelRolloutItem],
        terminal: RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
        intent_lease_id: str | None = None,
        preceding_events: Sequence[WorkActivityEvent | AnswerDocumentEvent] = (),
    ) -> list[ChatRunEventRecord]:
        if terminal.run_id != turn_id:
            raise ValueError("terminal run identity must match the turn identity")
        status: Literal["completed", "interrupted", "failed"]
        error: dict[str, Any] | None
        if isinstance(terminal, RunCompletedEvent):
            status = "completed"
            error = None
        elif isinstance(terminal, RunInterruptedEvent):
            status = "interrupted"
            error = None
        else:
            status = "failed"
            error = project_codex_turn_error(terminal.error)
        async with self._lock:
            key = (user_id, thread_id, turn_id)
            turn = self._turns.get(key)
            if turn is None:
                raise ChatTurnControlError(
                    "TURN_NOT_FOUND",
                    "terminal turn does not exist",
                    data={"turnId": turn_id},
                )
            if status == "completed" and turn.interrupt_requested:
                raise ChatTurnControlError(
                    "TURN_INTERRUPTED", "turn was interrupted before final publication"
                )
            if status == "completed" and any(
                item.state == "pending" for item in self._inputs.get(key, ())
            ):
                raise ChatTurnNeedsContinuation()
            if (
                intent_lease_id is not None
                and turn.status
                not in {
                    ChatTurnStatus.COMPLETED,
                    ChatTurnStatus.FAILED,
                    ChatTurnStatus.INTERRUPTED,
                }
                and not await self.intent_store.owns_lease(
                    user_id=user_id,
                    session_id=thread_id,
                    run_id=turn_id,
                    lease_id=intent_lease_id,
                )
            ):
                raise DurableIntentLeaseLost(
                    "Terminal publisher no longer owns the intent lease"
                )
            pending_records = ()
            if status == "failed" and turn.status == ChatTurnStatus.IN_PROGRESS:
                drained = await self._drain_pending_inputs_locked(
                    user_id=user_id,
                    thread_id=thread_id,
                    turn_id=turn_id,
                )
                pending_records = drained.records
            if status != "completed":
                items = unfinished_turn_response_items(
                    run_id=turn_id,
                    query="",
                    input_items=(),
                    committed_inputs=tuple(
                        item
                        for item in self._inputs.get(key, ())
                        if item.state == "committed"
                    ),
                    rollout=items,
                    marker=next(
                        (
                            item.content
                            for item in items
                            if isinstance(item, ModelResponseItem)
                            and item.content
                            in (TURN_FAILED_CONTEXT_MARKER, TURN_ABORTED_CONTEXT_MARKER)
                        ),
                        None,
                    ),
                )
            # Hold the admission lock through journal commit and lifecycle finish.
            # Otherwise steer can be accepted after the pending-input check.
            records = await self.event_store.commit_terminal(
                run_id=turn_id,
                session_id=thread_id,
                user_id=user_id,
                items=items,
                terminal=terminal,
                **({"preceding_events": preceding_events} if preceding_events else {}),
            )
            finished = ChatTurn(
                id=turn.id,
                thread_id=turn.thread_id,
                status=ChatTurnStatus(status),
                kind=turn.kind,
                client_user_message_id=turn.client_user_message_id,
                error=error,
                started_at=turn.started_at,
                completed_at=datetime.now(UTC),
                interrupt_requested=turn.interrupt_requested,
            )
            self._turns[key] = finished
            self._inputs[key] = [
                replace(item, state="cancelled") if item.state == "pending" else item
                for item in self._inputs.get(key, ())
            ]
            self._active.pop((user_id, thread_id), None)
        return [*pending_records, *records]


__all__ = [
    "TURN_ABORTED_CONTEXT_MARKER",
    "ChatProtocolRecord",
    "ChatProtocolRecordWrite",
    "ChatTerminalCommitParticipant",
    "ChatThreadFork",
    "ChatTurn",
    "ChatTurnAdmission",
    "ChatTurnControl",
    "ChatTurnControlError",
    "ChatTurnInput",
    "ChatTurnInputDrain",
    "ChatTurnStatus",
    "InMemoryChatTurnControl",
    "PostgresChatTurnControl",
    "ProtocolRecordKind",
    "TurnKind",
    "new_turn_id",
]
