from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.runtime.chat_protocol import ChatProtocolProjector, fold_protocol_items
from vestry.runtime.chat_turn_control import ChatProtocolRecord


def record(seq, kind, payload, turn_id="turn-1"):
    return ChatProtocolRecord(
        user_id="owner",
        thread_id="thread",
        turn_id=turn_id,
        sequence=seq,
        source_key=str(seq),
        source_sequence=seq,
        record_kind=kind,
        payload=payload,
        context_only=False,
        created_at=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_cold_replay_uses_complete_items_and_retains_interrupted_content():
    records = (
        record(
            1,
            "item_started",
            {"item": {"id": "answer", "type": "agentMessage", "text": ""}},
        ),
        record(
            2,
            "item_delta",
            {"itemId": "answer", "method": "item/agentMessage/delta", "delta": "Hello"},
        ),
        record(
            3,
            "sidecar",
            {"method": "vestry/tool/result", "params": {"output": "unchanged"}},
        ),
        record(
            4,
            "item_completed",
            {"item": {"id": "answer", "type": "agentMessage", "text": "Hello"}},
        ),
        record(
            5,
            "item_started",
            {"item": {"id": "partial", "type": "reasoning", "content": []}},
        ),
        record(
            6,
            "item_delta",
            {
                "itemId": "partial",
                "method": "item/reasoning/textDelta",
                "delta": "Partial",
            },
        ),
        # Item IDs may be reused in a different turn. Its partial tail survives.
        record(
            7,
            "item_started",
            {"item": {"id": "answer", "type": "agentMessage", "text": ""}},
            "turn-2",
        ),
        record(
            8,
            "item_delta",
            {
                "itemId": "answer",
                "method": "item/agentMessage/delta",
                "delta": "Still live",
            },
            "turn-2",
        ),
    )
    control = SimpleNamespace(protocol_records=AsyncMock(return_value=records))
    result = await ChatProtocolProjector(control).replay(
        user_id="owner", thread_id="thread"
    )
    assert [r.sequence for r in result] == [1, 3, 4, 5, 6, 7, 8]
    assert fold_protocol_items(result) == fold_protocol_items(records)
    assert result[-1].sequence == records[-1].sequence


@pytest.mark.asyncio
async def test_warm_reconnect_keeps_every_delta_after_cursor():
    records = (
        record(12, "item_delta", {"itemId": "answer", "delta": " tail"}),
        record(13, "item_completed", {"item": {"id": "answer", "text": "prefix tail"}}),
    )
    control = SimpleNamespace(protocol_records=AsyncMock(return_value=records))
    result = await ChatProtocolProjector(control).replay(
        user_id="owner", thread_id="thread", after_sequence=11
    )
    assert result == records
    control.protocol_records.assert_awaited_once_with(
        user_id="owner", thread_id="thread", after_sequence=11, include_context=False
    )


@pytest.mark.asyncio
async def test_old_terminal_text_disagreement_preserves_streamed_content():
    records = (
        record(
            1,
            "item_started",
            {"item": {"id": "answer", "type": "agentMessage", "text": "Prefix "}},
        ),
        record(
            2,
            "item_delta",
            {"itemId": "answer", "method": "item/agentMessage/delta", "delta": "tail"},
        ),
        record(
            3,
            "item_completed",
            {
                "item": {
                    "id": "answer",
                    "type": "agentMessage",
                    "text": "Different terminal",
                }
            },
        ),
    )
    control = SimpleNamespace(protocol_records=AsyncMock(return_value=records))
    assert (
        await ChatProtocolProjector(control).replay(user_id="owner", thread_id="thread")
        == records
    )


@pytest.mark.asyncio
async def test_completed_reasoning_compacts_but_later_unfinished_delta_survives():
    records = (
        record(
            1,
            "item_started",
            {"item": {"id": "reasoning", "type": "reasoning", "content": []}},
        ),
        record(
            2,
            "item_delta",
            {
                "itemId": "reasoning",
                "method": "item/reasoning/textDelta",
                "delta": "Done",
            },
        ),
        record(
            3,
            "item_completed",
            {"item": {"id": "reasoning", "type": "reasoning", "content": ["Done"]}},
        ),
        record(
            4,
            "item_delta",
            {
                "itemId": "reasoning",
                "method": "item/reasoning/textDelta",
                "delta": " later",
            },
        ),
    )
    control = SimpleNamespace(protocol_records=AsyncMock(return_value=records))
    result = await ChatProtocolProjector(control).replay(
        user_id="owner", thread_id="thread"
    )
    assert [r.sequence for r in result] == [1, 3, 4]
    assert fold_protocol_items(result) == fold_protocol_items(records)


@pytest.mark.asyncio
async def test_replay_query_excludes_only_non_ui_context_records():
    from vestry.runtime.chat_turn_control import InMemoryChatTurnControl

    control = InMemoryChatTurnControl(intent_store=None, event_store=None)
    records = (
        record(
            1,
            "item_started",
            {"item": {"id": "answer", "type": "agentMessage", "text": ""}},
        ),
        record(2, "context_marker", {"large_model_context": "not sent to UI"}),
        record(3, "sidecar", {"method": "vestry/tool/result", "params": {}}),
    )
    control._protocol_records[("owner", "thread")] = {r.sequence: r for r in records}
    assert (
        await control.protocol_records(user_id="owner", thread_id="thread") == records
    )
    ui_records = await control.protocol_records(
        user_id="owner", thread_id="thread", include_context=False
    )
    assert [r.sequence for r in ui_records] == [1, 3]
    assert (
        await control.protocol_records(
            user_id="other", thread_id="thread", include_context=False
        )
        == ()
    )
