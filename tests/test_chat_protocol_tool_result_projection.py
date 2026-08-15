from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from vestry.runtime.chat_protocol import ChatProtocolProjector
from vestry.runtime.chat_run_events import ChatRunEventRecord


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
            "phase": None,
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
        "phase": None,
        "status": "retracted",
        "memoryCitation": None,
    }


@pytest.mark.asyncio
async def test_generic_tool_result_projects_one_canonical_item_and_detail_sidecar(
) -> None:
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
