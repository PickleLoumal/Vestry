from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from vestry.runtime.chat_protocol import ChatProtocolProjector
from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.chat_turn_control import (
    ChatTurn,
    ChatTurnControlError,
    ChatTurnStatus,
)


class _TurnControl:
    def __init__(self) -> None:
        self.writes: tuple[Any, ...] = ()

    async def protocol_records(self, **_kwargs: Any) -> tuple[Any, ...]:
        return ()

    async def append_protocol_records(
        self, *, records: tuple[Any, ...], **_kwargs: Any
    ) -> tuple[Any, ...]:
        self.writes = records
        return ()

    async def get_turn(self, **_kwargs: Any) -> ChatTurn:
        return ChatTurn(
            id="turn-1",
            thread_id="thread-1",
            status=ChatTurnStatus.INTERRUPTED,
            kind="regular",
            client_user_message_id=None,
        )


@pytest.mark.asyncio
async def test_retracted_assistant_preview_projects_same_item_completion() -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    record = ChatRunEventRecord(
        global_seq=2,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=1,
        item_kind="emitted_event",
        event={
            "event": "assistant_message",
            "run_id": "turn-1",
            "sequence": 1,
            "item_id": "assistant-attempt-1",
            "phase": "commentary",
            "status": "retracted",
            "text": "Partial answer",
            "output_index": 0,
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert [write.record_kind for write in turn_control.writes] == ["item_completed"]
    assert turn_control.writes[0].payload["item"] == {
        "type": "agentMessage",
        "id": "assistant-attempt-1",
        "text": "Partial answer",
        "phase": "commentary",
        "status": "retracted",
        "memoryCitation": None,
    }


@pytest.mark.asyncio
async def test_projector_rejects_persisted_assistant_event_without_phase() -> None:
    projector = ChatProtocolProjector(_TurnControl())  # type: ignore[arg-type]
    record = ChatRunEventRecord(
        global_seq=2,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=1,
        item_kind="emitted_event",
        event={
            "event": "assistant_message_started",
            "run_id": "turn-1",
            "sequence": 1,
            "item_id": "assistant-attempt-1",
            "output_index": 0,
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    with pytest.raises(ChatTurnControlError, match="phase") as exc_info:
        await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert exc_info.value.code == "INVALID_ASSISTANT_MESSAGE_PHASE"


@pytest.mark.asyncio
async def test_answer_document_always_projects_a_final_answer_item() -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    final_identity = {
        "response_id": "response-1",
        "item_id": "assistant-final",
        "output_index": 0,
        "provider_turn": 1,
        "phase": "final_answer",
    }
    record = ChatRunEventRecord(
        global_seq=3,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=2,
        item_kind="emitted_event",
        event={
            "event": "answer_document",
            "run_id": "turn-1",
            "sequence": 2,
            "document": {"plain_text": "Verified answer"},
            "attribution": {},
            "final_response_identity": final_identity,
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    await projector.project(record, user_id="user-1", thread_id="thread-1")

    message_items = [
        write.payload["item"]
        for write in turn_control.writes
        if write.record_kind in {"item_started", "item_completed"}
    ]
    assert len(message_items) == 2
    assert {item["phase"] for item in message_items} == {"final_answer"}
    answer_sidecar = next(
        write
        for write in turn_control.writes
        if write.record_kind == "sidecar"
        and write.payload["method"] == "vestry/answer/document"
    )
    assert answer_sidecar.payload["params"]["final_response_identity"] == final_identity


@pytest.mark.asyncio
async def test_answer_document_rejects_an_incomplete_final_identity() -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    record = ChatRunEventRecord(
        global_seq=3,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=2,
        item_kind="emitted_event",
        event={
            "event": "answer_document",
            "run_id": "turn-1",
            "sequence": 2,
            "document": {"plain_text": "Verified answer"},
            "attribution": {},
            "final_response_identity": {
                "item_id": "assistant-final",
                "phase": "final_answer",
            },
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    with pytest.raises(ChatTurnControlError) as exc_info:
        await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert exc_info.value.code == "INVALID_FINAL_RESPONSE_IDENTITY"


@pytest.mark.asyncio
async def test_generic_tool_result_projects_one_canonical_item_and_detail_sidecar() -> (
    None
):
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    record = ChatRunEventRecord(
        global_seq=3,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=2,
        item_kind="emitted_event",
        event={
            "event": "tool_result",
            "run_id": "turn-1",
            "sequence": 2,
            "call_id": "call-ledger-1",
            "item_id": "provider-item-1",
            "tool_name": "ledger_recent_spending_read",
            "status": "success",
            "summary": "Loaded recent spending",
            "output": {"total": 420, "currency": "HKD"},
            "artifacts": [],
            "duration_ms": 18,
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert [write.record_kind for write in turn_control.writes] == [
        "item_completed",
        "sidecar",
    ]
    assert turn_control.writes[0].payload["item"] == {
        "type": "dynamicToolCall",
        "id": "provider-item-1",
        "callId": "call-ledger-1",
        "namespace": None,
        "tool": "ledger_recent_spending_read",
        "arguments": {},
        "status": "completed",
        "contentItems": [{"type": "inputText", "text": "Loaded recent spending"}],
        "success": True,
        "durationMs": 18,
    }
    assert turn_control.writes[1].payload == {
        "method": "vestry/tool/result",
        "params": {
            "run_id": "turn-1",
            "sequence": 2,
            "call_id": "call-ledger-1",
            "item_id": "provider-item-1",
            "tool_name": "ledger_recent_spending_read",
            "status": "success",
            "summary": "Loaded recent spending",
            "output": {"total": 420, "currency": "HKD"},
            "artifacts": [],
            "duration_ms": 18,
        },
    }
