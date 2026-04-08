"""
Tests for reasoning event persistence in LangGraphChatService.

Verifies:
- thinking_steps contains ReasoningDeltaEvent and ReasoningEvent entries
- reasoning_text aggregates raw delta text in sequence order
- Zero-token / no-delta runs produce reasoning_text=None
- Mixed event streams preserve ordering and non-reasoning events
"""

from __future__ import annotations

import json
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.infrastructure.rag.models import Interaction
from vestry.runtime import (
    AnswerDeltaEvent,
    ReasoningDeltaEvent,
    ReasoningEvent,
    RunCompletedEvent,
    RunFailedEvent,
    RunOutput,
    AnswerPayload,
    EvidencePayload,
    ToolPermissionRequestEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from vestry.runtime.chat_service import (
    LangGraphChatService,
    _tool_permissions_from_events,
    _reasoning_text_from_events,
)


# ---------------------------------------------------------------------------
# Unit tests for the _reasoning_text_from_events helper
# ---------------------------------------------------------------------------


def _make_run_id() -> str:
    return str(uuid.uuid4())


def test_reasoning_text_from_events_aggregates_deltas_in_order() -> None:
    run_id = _make_run_id()
    events = [
        ReasoningDeltaEvent(run_id=run_id, sequence=0, delta="Hello, "),
        ReasoningDeltaEvent(run_id=run_id, sequence=1, delta="world"),
        ReasoningDeltaEvent(run_id=run_id, sequence=2, delta="!"),
        ReasoningEvent(run_id=run_id, sequence=3, reasoning_tokens=3),
    ]
    result = _reasoning_text_from_events(events)
    assert result == "Hello, world!"


def test_reasoning_text_from_events_returns_none_when_no_deltas() -> None:
    run_id = _make_run_id()
    events = [
        ReasoningEvent(run_id=run_id, sequence=0, reasoning_tokens=0),
        ToolCallEvent(run_id=run_id, sequence=1, call_id="c1", tool_name="search"),
    ]
    result = _reasoning_text_from_events(events)
    assert result is None


def test_reasoning_text_from_events_returns_none_for_empty_stream() -> None:
    assert _reasoning_text_from_events([]) is None


def test_reasoning_text_from_events_ignores_non_reasoning_events() -> None:
    run_id = _make_run_id()
    events = [
        ToolCallEvent(run_id=run_id, sequence=0, call_id="c1", tool_name="search"),
        ReasoningDeltaEvent(run_id=run_id, sequence=1, delta="Think..."),
        AnswerDeltaEvent(run_id=run_id, sequence=2, delta="Answer text"),
        ReasoningDeltaEvent(run_id=run_id, sequence=3, delta=" more"),
    ]
    result = _reasoning_text_from_events(events)
    assert result == "Think... more"


def test_reasoning_text_from_events_handles_whitespace_preservation() -> None:
    """PreservedText must not strip whitespace from deltas."""
    run_id = _make_run_id()
    events = [
        ReasoningDeltaEvent(run_id=run_id, sequence=0, delta="  leading"),
        ReasoningDeltaEvent(run_id=run_id, sequence=1, delta=" and trailing  "),
    ]
    result = _reasoning_text_from_events(events)
    assert result == "  leading and trailing  "


def test_reasoning_text_from_events_multi_turn_concatenates_all_deltas() -> None:
    """Multiple ReasoningEvent turns (multi-step) — all deltas concatenated."""
    run_id = _make_run_id()
    events = [
        ReasoningDeltaEvent(run_id=run_id, sequence=0, delta="Turn 1 "),
        ReasoningEvent(run_id=run_id, sequence=1, reasoning_tokens=2),
        ReasoningDeltaEvent(run_id=run_id, sequence=2, delta="Turn 2"),
        ReasoningEvent(run_id=run_id, sequence=3, reasoning_tokens=2),
    ]
    result = _reasoning_text_from_events(events)
    assert result == "Turn 1 Turn 2"


def test_tool_permissions_from_events_thaws_nested_arguments_for_json_storage() -> None:
    run_id = _make_run_id()
    events = [
        ToolPermissionRequestEvent(
            run_id=run_id,
            sequence=0,
            call_id="call-ask-1",
            tool_name="propose_transactions",
            arguments={
                "items": [
                    {
                        "amount": 88.2,
                        "memo": "Team lunch",
                    }
                ]
            },
            reason="Approval required.",
            matched_rule="requires-user-interaction",
        )
    ]

    result = _tool_permissions_from_events(events)

    assert result == [
        {
            "call_id": "call-ask-1",
            "tool_name": "propose_transactions",
            "arguments": {
                "items": [
                    {
                        "amount": 88.2,
                        "memo": "Team lunch",
                    }
                ]
            },
            "decision": "ask",
            "status": "pending",
            "reason": "Approval required.",
            "matched_rule": "requires-user-interaction",
        }
    ]
    assert json.dumps(result)


# ---------------------------------------------------------------------------
# Integration-style: _persist_interaction stores thinking_steps + reasoning_text
# ---------------------------------------------------------------------------


def _make_completed_event(run_id: str, sequence: int) -> RunCompletedEvent:
    return RunCompletedEvent(
        run_id=run_id,
        sequence=sequence,
        output=RunOutput(
            answer=AnswerPayload(text="The answer."),
            evidence=EvidencePayload(),
        ),
    )


@pytest.mark.asyncio
async def test_persist_interaction_stores_reasoning_events_in_thinking_steps() -> None:
    """thinking_steps must include serialized ReasoningDeltaEvent and ReasoningEvent."""
    run_id = _make_run_id()
    events = (
        ReasoningDeltaEvent(run_id=run_id, sequence=0, delta="I think..."),
        ReasoningEvent(run_id=run_id, sequence=1, reasoning_tokens=2),
        AnswerDeltaEvent(run_id=run_id, sequence=2, delta="The answer."),
        _make_completed_event(run_id, sequence=3),
    )

    stored: list[Interaction] = []

    memory_service = MagicMock()
    memory_service.store_interaction = AsyncMock(side_effect=lambda i: stored.append(i))

    from vestry.orchestrator.langgraph.types import (
        GraphRunResult,
        GraphRunStatus,
        ProviderName,
    )
    from vestry.runtime.contracts import RunOutput, AnswerPayload, EvidencePayload

    mock_request = MagicMock()
    mock_request.run_id = run_id
    mock_request.thread_id = "session-test"
    mock_request.query = "test query"

    mock_result = MagicMock()
    mock_result.status = GraphRunStatus.COMPLETED
    mock_result.collected_facts = None
    mock_result.verified_claims = None
    mock_result.output = RunOutput(
        answer=AnswerPayload(text="The answer."),
        evidence=EvidencePayload(),
    )
    mock_result.error = None
    mock_result.context = {}

    svc = LangGraphChatService(
        runtime_service=MagicMock(),
        memory_service=memory_service,
    )
    await svc._persist_interaction(mock_request, mock_result, events=events)

    assert len(stored) == 1
    interaction = stored[0]

    # thinking_steps must contain all 4 events in order
    assert interaction.thinking_steps is not None
    assert len(interaction.thinking_steps) == 4

    event_types = [step.get("event") for step in interaction.thinking_steps]
    assert event_types == ["reasoning_delta", "reasoning", "answer_delta", "run_completed"]

    # First step must carry the delta text
    assert interaction.thinking_steps[0]["delta"] == "I think..."
    # Second step must carry reasoning_tokens
    assert interaction.thinking_steps[1]["reasoning_tokens"] == 2


@pytest.mark.asyncio
async def test_persist_interaction_populates_reasoning_text_from_deltas() -> None:
    """reasoning_text must be the concatenation of all ReasoningDeltaEvent.delta values."""
    run_id = _make_run_id()
    events = (
        ReasoningDeltaEvent(run_id=run_id, sequence=0, delta="Step one. "),
        ReasoningDeltaEvent(run_id=run_id, sequence=1, delta="Step two."),
        ReasoningEvent(run_id=run_id, sequence=2, reasoning_tokens=4),
        _make_completed_event(run_id, sequence=3),
    )

    stored: list[Interaction] = []
    memory_service = MagicMock()
    memory_service.store_interaction = AsyncMock(side_effect=lambda i: stored.append(i))

    from vestry.runtime.contracts import RunOutput, AnswerPayload, EvidencePayload

    mock_request = MagicMock()
    mock_request.run_id = run_id
    mock_request.thread_id = "session-reasoning"
    mock_request.query = "reasoning query"

    mock_result = MagicMock()
    from vestry.orchestrator.langgraph.types import GraphRunStatus
    mock_result.status = GraphRunStatus.COMPLETED
    mock_result.collected_facts = None
    mock_result.verified_claims = None
    mock_result.output = RunOutput(
        answer=AnswerPayload(text="The answer."),
        evidence=EvidencePayload(),
    )
    mock_result.error = None
    mock_result.context = {}

    svc = LangGraphChatService(
        runtime_service=MagicMock(),
        memory_service=memory_service,
    )
    await svc._persist_interaction(mock_request, mock_result, events=events)

    assert len(stored) == 1
    assert stored[0].reasoning_text == "Step one. Step two."


@pytest.mark.asyncio
async def test_persist_interaction_reasoning_text_is_none_when_no_deltas() -> None:
    """reasoning_text must be None when the run has no reasoning deltas (zero-token turn)."""
    run_id = _make_run_id()
    events = (
        ReasoningEvent(run_id=run_id, sequence=0, reasoning_tokens=0),
        AnswerDeltaEvent(run_id=run_id, sequence=1, delta="Direct answer."),
        _make_completed_event(run_id, sequence=2),
    )

    stored: list[Interaction] = []
    memory_service = MagicMock()
    memory_service.store_interaction = AsyncMock(side_effect=lambda i: stored.append(i))

    from vestry.runtime.contracts import RunOutput, AnswerPayload, EvidencePayload

    mock_request = MagicMock()
    mock_request.run_id = run_id
    mock_request.thread_id = "session-no-reasoning"
    mock_request.query = "no reasoning query"

    mock_result = MagicMock()
    from vestry.orchestrator.langgraph.types import GraphRunStatus
    mock_result.status = GraphRunStatus.COMPLETED
    mock_result.collected_facts = None
    mock_result.verified_claims = None
    mock_result.output = RunOutput(
        answer=AnswerPayload(text="Direct answer."),
        evidence=EvidencePayload(),
    )
    mock_result.error = None
    mock_result.context = {}

    svc = LangGraphChatService(
        runtime_service=MagicMock(),
        memory_service=memory_service,
    )
    await svc._persist_interaction(mock_request, mock_result, events=events)

    assert len(stored) == 1
    assert stored[0].reasoning_text is None


@pytest.mark.asyncio
async def test_persist_interaction_thinking_steps_preserves_full_event_sequence() -> None:
    """Ordering of tool, verification, reasoning, and answer events must be preserved."""
    run_id = _make_run_id()
    events = (
        ReasoningDeltaEvent(run_id=run_id, sequence=0, delta="Pre-tool reasoning. "),
        ToolCallEvent(run_id=run_id, sequence=1, call_id="c1", tool_name="ledger_query"),
        ToolResultEvent(
            run_id=run_id,
            sequence=2,
            call_id="c1",
            tool_name="ledger_query",
            status="success",
        ),
        ReasoningDeltaEvent(run_id=run_id, sequence=3, delta="Post-tool reasoning."),
        ReasoningEvent(run_id=run_id, sequence=4, reasoning_tokens=6),
        _make_completed_event(run_id, sequence=5),
    )

    stored: list[Interaction] = []
    memory_service = MagicMock()
    memory_service.store_interaction = AsyncMock(side_effect=lambda i: stored.append(i))

    from vestry.runtime.contracts import RunOutput, AnswerPayload, EvidencePayload

    mock_request = MagicMock()
    mock_request.run_id = run_id
    mock_request.thread_id = "session-order"
    mock_request.query = "ordering query"

    mock_result = MagicMock()
    from vestry.orchestrator.langgraph.types import GraphRunStatus
    mock_result.status = GraphRunStatus.COMPLETED
    mock_result.collected_facts = None
    mock_result.verified_claims = None
    mock_result.output = RunOutput(
        answer=AnswerPayload(text="The answer."),
        evidence=EvidencePayload(),
    )
    mock_result.error = None
    mock_result.context = {}

    svc = LangGraphChatService(
        runtime_service=MagicMock(),
        memory_service=memory_service,
    )
    await svc._persist_interaction(mock_request, mock_result, events=events)

    assert len(stored) == 1
    interaction = stored[0]
    assert interaction.thinking_steps is not None

    sequences = [step.get("sequence") for step in interaction.thinking_steps]
    assert sequences == [0, 1, 2, 3, 4, 5], "Event sequence order must be preserved"

    event_types = [step.get("event") for step in interaction.thinking_steps]
    assert event_types == [
        "reasoning_delta",
        "tool_call",
        "tool_result",
        "reasoning_delta",
        "reasoning",
        "run_completed",
    ]

    assert interaction.reasoning_text == "Pre-tool reasoning. Post-tool reasoning."
