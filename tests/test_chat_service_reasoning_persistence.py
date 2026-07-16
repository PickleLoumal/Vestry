"""
Tests for reasoning event persistence in LangGraphChatService.

Verifies:
- chat streams do not expose ReasoningDeltaEvent or ReasoningEvent entries
- thinking_steps filters ReasoningDeltaEvent and ReasoningEvent entries
- reasoning_text is never populated from raw provider reasoning
- Zero-token / no-delta runs produce reasoning_text=None
- Mixed event streams preserve ordering and non-reasoning events
"""

from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.infrastructure.rag.models import Interaction
from vestry.orchestrator.langgraph.types import GraphRunResult, GraphRunStatus
from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    EvidencePayload,
    ReasoningDeltaEvent,
    ReasoningEvent,
    RunCompletedEvent,
    RunOutput,
    ToolCallEvent,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
    ToolResultEvent,
)
from vestry.runtime.chat_service import (
    LangGraphChatService,
    _reasoning_text_from_events,
    _tool_permissions_from_events,
)
from vestry.runtime.graph_service import GraphStreamUpdate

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
    assert result is None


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
    assert result is None


def test_reasoning_text_from_events_handles_whitespace_preservation() -> None:
    """Reasoning deltas must not be persisted even when whitespace is meaningful."""
    run_id = _make_run_id()
    events = [
        ReasoningDeltaEvent(run_id=run_id, sequence=0, delta="  leading"),
        ReasoningDeltaEvent(run_id=run_id, sequence=1, delta=" and trailing  "),
    ]
    result = _reasoning_text_from_events(events)
    assert result is None


def test_reasoning_text_from_events_multi_turn_concatenates_all_deltas() -> None:
    """Multiple ReasoningEvent turns still do not produce stored reasoning_text."""
    run_id = _make_run_id()
    events = [
        ReasoningDeltaEvent(run_id=run_id, sequence=0, delta="Turn 1 "),
        ReasoningEvent(run_id=run_id, sequence=1, reasoning_tokens=2),
        ReasoningDeltaEvent(run_id=run_id, sequence=2, delta="Turn 2"),
        ReasoningEvent(run_id=run_id, sequence=3, reasoning_tokens=2),
    ]
    result = _reasoning_text_from_events(events)
    assert result is None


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


def test_question_permission_snapshot_persists_stable_answer_ids() -> None:
    run_id = _make_run_id()
    question_id = "question_0123456789abcdef"
    events = [
        ToolPermissionRequestEvent(
            run_id=run_id,
            sequence=0,
            call_id="call-question-1",
            tool_name="ask_user_question",
            arguments={
                "request_id": "call-question-1",
                "questions": [
                    {
                        "question_id": question_id,
                        "header": "Account",
                        "question": "Which account?",
                        "multiSelect": False,
                        "options": [
                            {"label": "A", "description": "First"},
                            {"label": "B", "description": "Second"},
                        ],
                    }
                ],
            },
        ),
        ToolPermissionResolvedEvent(
            run_id=run_id,
            sequence=1,
            call_id="call-question-1",
            tool_name="ask_user_question",
            decision="allow",
        ),
        ToolResultEvent(
            run_id=run_id,
            sequence=2,
            call_id="call-question-1",
            tool_name="ask_user_question",
            status="success",
            output={
                "answers": {"Which account?": "A"},
                "answers_by_id": {question_id: "A"},
            },
        ),
    ]

    result = _tool_permissions_from_events(events)

    assert result is not None
    assert result[0]["arguments"]["answers"] == {question_id: "A"}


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
async def test_stream_filters_reasoning_events_before_yielding() -> None:
    run_id_holder: dict[str, str] = {}

    class RuntimeService:
        async def stream(self, request):
            run_id_holder["run_id"] = request.run_id
            completed = _make_completed_event(request.run_id, sequence=3)
            result = GraphRunResult(
                request=request,
                provider=None,
                status=GraphRunStatus.COMPLETED,
                phase_history=(),
                events=(
                    ReasoningDeltaEvent(
                        run_id=request.run_id,
                        sequence=0,
                        delta="private reasoning",
                    ),
                    ReasoningEvent(
                        run_id=request.run_id,
                        sequence=1,
                        reasoning_tokens=12,
                    ),
                    AnswerDeltaEvent(
                        run_id=request.run_id,
                        sequence=2,
                        delta="The answer.",
                    ),
                    completed,
                ),
                context={},
                output=completed.output,
                error=None,
            )
            yield GraphStreamUpdate(
                events=(
                    ReasoningDeltaEvent(
                        run_id=request.run_id,
                        sequence=0,
                        delta="private reasoning",
                    ),
                    ReasoningEvent(
                        run_id=request.run_id,
                        sequence=1,
                        reasoning_tokens=12,
                    ),
                    AnswerDeltaEvent(
                        run_id=request.run_id,
                        sequence=2,
                        delta="The answer.",
                    ),
                )
            )
            yield GraphStreamUpdate(events=(completed,), result=result)

    svc = LangGraphChatService(
        runtime_service=RuntimeService(),  # type: ignore[arg-type]
        memory_service=None,
    )

    events = [
        event
        async for event in svc.stream(
            query="test query",
            session_id="session-stream",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        )
    ]

    assert [event.event for event in events] == ["answer_delta", "run_completed"]
    assert run_id_holder["run_id"]


@pytest.mark.asyncio
async def test_persist_interaction_stores_reasoning_events_in_thinking_steps() -> None:
    """thinking_steps must exclude serialized ReasoningDeltaEvent and ReasoningEvent."""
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

    assert interaction.thinking_steps is not None
    assert len(interaction.thinking_steps) == 2

    event_types = [step.get("event") for step in interaction.thinking_steps]
    assert event_types == ["answer_delta", "run_completed"]
    assert all(
        "delta" not in step or step.get("event") != "reasoning_delta"
        for step in interaction.thinking_steps
    )
    assert interaction.reasoning_text is None


@pytest.mark.asyncio
async def test_persist_interaction_populates_reasoning_text_from_deltas() -> None:
    """reasoning_text must stay empty even when reasoning deltas are present."""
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

    mock_request = MagicMock()
    mock_request.run_id = run_id
    mock_request.thread_id = "session-reasoning"
    mock_request.query = "reasoning query"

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
    assert stored[0].reasoning_text is None
    assert [step.get("event") for step in stored[0].thinking_steps or []] == [
        "run_completed"
    ]


@pytest.mark.asyncio
async def test_persist_interaction_reasoning_text_is_none_when_no_deltas() -> None:
    """reasoning_text must be None without reasoning deltas."""
    run_id = _make_run_id()
    events = (
        ReasoningEvent(run_id=run_id, sequence=0, reasoning_tokens=0),
        AnswerDeltaEvent(run_id=run_id, sequence=1, delta="Direct answer."),
        _make_completed_event(run_id, sequence=2),
    )

    stored: list[Interaction] = []
    memory_service = MagicMock()
    memory_service.store_interaction = AsyncMock(side_effect=lambda i: stored.append(i))

    mock_request = MagicMock()
    mock_request.run_id = run_id
    mock_request.thread_id = "session-no-reasoning"
    mock_request.query = "no reasoning query"

    mock_result = MagicMock()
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
async def test_persist_interaction_thinking_steps_preserves_event_order() -> None:
    """Ordering of non-reasoning events must be preserved."""
    run_id = _make_run_id()
    events = (
        ReasoningDeltaEvent(run_id=run_id, sequence=0, delta="Pre-tool reasoning. "),
        ToolCallEvent(
            run_id=run_id,
            sequence=1,
            call_id="c1",
            tool_name="ledger_query",
        ),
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

    mock_request = MagicMock()
    mock_request.run_id = run_id
    mock_request.thread_id = "session-order"
    mock_request.query = "ordering query"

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
    assert interaction.thinking_steps is not None

    sequences = [step.get("sequence") for step in interaction.thinking_steps]
    assert sequences == [1, 2, 5], "Non-reasoning event order must be preserved"

    event_types = [step.get("event") for step in interaction.thinking_steps]
    assert event_types == [
        "tool_call",
        "tool_result",
        "run_completed",
    ]

    assert interaction.reasoning_text is None
