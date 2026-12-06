"""Reasoning-event streaming and persistence in ``TurnCoordinator``.

Verifies:
- chat streams expose raw reasoning through the dedicated runtime protocol
- denormalized interaction thinking_steps filter reasoning lifecycle entries
- reasoning_text is never populated from raw provider reasoning
- Zero-token / no-delta runs produce reasoning_text=None
- Mixed event streams preserve ordering and non-reasoning events
"""

from __future__ import annotations

import json
import time
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.infrastructure.runtime_store.models import Interaction
from vestry.orchestrator.tool_outcome import ToolOutcome
from vestry.runtime import (
    AnswerDocumentEvent,
    ReasoningDeltaEvent,
    ReasoningWindowCompletedEvent,
    ToolCallEvent,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
    ToolResultEvent,
    WorkActivityEvent,
)
from vestry.runtime.contracts import (
    EvidenceFrontierUpdatedEvent,
    RunCompletedEvent,
    RunOutput,
    ToolDisplayPayload,
)
from vestry.runtime.loop.models import TurnOutcome, TurnRequest, TurnStatus
from vestry.runtime.turn_coordinator import (
    TurnCoordinator,
    _reasoning_text_from_events,
    _tool_permissions_from_events,
)

# ---------------------------------------------------------------------------
# Unit tests for the _reasoning_text_from_events helper
# ---------------------------------------------------------------------------


def _make_run_id() -> str:
    return str(uuid.uuid4())


def _reasoning_delta(
    run_id: str,
    sequence: int,
    delta: str,
    *,
    provider_turn: int = 0,
) -> ReasoningDeltaEvent:
    return ReasoningDeltaEvent(
        run_id=run_id,
        sequence=sequence,
        window_id=f"{run_id}:reasoning:{provider_turn}",
        provider_turn=provider_turn,
        chunk_seq=sequence,
        delta=delta,
    )


def _reasoning_completed(
    run_id: str,
    sequence: int,
    reasoning_tokens: int,
    *,
    provider_turn: int = 0,
) -> ReasoningWindowCompletedEvent:
    return ReasoningWindowCompletedEvent(
        run_id=run_id,
        sequence=sequence,
        window_id=f"{run_id}:reasoning:{provider_turn}",
        provider_turn=provider_turn,
        duration_ms=100,
        reasoning_tokens=reasoning_tokens,
        finish_reason="stop",
        status="completed",
    )


@pytest.fixture(autouse=True)
def _isolate_runtime_identity_lookups(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )


def _answer_payload(
    text: str,
    *,
    run_id: str,
) -> tuple[AnswerDocument, AttributionGraphSnapshot]:
    document = AnswerDocument.create(
        document_id=f"doc-{run_id}",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text=text,
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id=f"graph-{run_id}",
        run_id=run_id,
        session_id="session-test",
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    return document, attribution


def _answer_document_event(
    text: str,
    *,
    run_id: str,
    sequence: int,
) -> AnswerDocumentEvent:
    document, attribution = _answer_payload(text, run_id=run_id)
    return AnswerDocumentEvent(
        run_id=run_id,
        sequence=sequence,
        document=document,
        attribution=attribution,
        final_response_identity={
            "response_id": None,
            "item_id": f"{run_id}:assistant",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )


def _run_output(text: str, *, run_id: str) -> RunOutput:
    document, attribution = _answer_payload(text, run_id=run_id)
    return RunOutput(document=document, attribution=attribution)


def test_reasoning_text_from_events_aggregates_deltas_in_order() -> None:
    run_id = _make_run_id()
    events = [
        _reasoning_delta(run_id, 0, "Hello, "),
        _reasoning_delta(run_id, 1, "world"),
        _reasoning_delta(run_id, 2, "!"),
        _reasoning_completed(run_id, 3, 3),
    ]
    result = _reasoning_text_from_events(events)
    assert result is None


def test_reasoning_text_from_events_returns_none_when_no_deltas() -> None:
    run_id = _make_run_id()
    events = [
        _reasoning_completed(run_id, 0, 0),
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
        _reasoning_delta(run_id, 1, "Think..."),
        _answer_document_event("Answer text", run_id=run_id, sequence=2),
        _reasoning_delta(run_id, 3, " more"),
    ]
    result = _reasoning_text_from_events(events)
    assert result is None


def test_reasoning_text_from_events_handles_whitespace_preservation() -> None:
    """Reasoning deltas must not be persisted even when whitespace is meaningful."""
    run_id = _make_run_id()
    events = [
        _reasoning_delta(run_id, 0, "  leading"),
        _reasoning_delta(run_id, 1, " and trailing  "),
    ]
    result = _reasoning_text_from_events(events)
    assert result is None


def test_reasoning_text_from_events_multi_turn_concatenates_all_deltas() -> None:
    """Multiple completed windows still do not populate snapshot reasoning_text."""
    run_id = _make_run_id()
    events = [
        _reasoning_delta(run_id, 0, "Turn 1 "),
        _reasoning_completed(run_id, 1, 2),
        _reasoning_delta(run_id, 2, "Turn 2"),
        _reasoning_completed(run_id, 3, 2, provider_turn=1),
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
            display=ToolDisplayPayload(
                user_facing_name="Question",
                group="interaction",
                capability_kind="command",
                interaction_kind="question",
                activity_surface="work",
                result_surface="interaction",
                state="success",
            ),
            outcome=ToolOutcome.succeeded_result(
                tool_name="ask_user_question", output={}
            ).audit_record(),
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
        output=_run_output("The answer.", run_id=run_id),
        final_response_identity={
            "response_id": None,
            "item_id": f"{run_id}:assistant",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )


def _final_identity(run_id: str) -> dict[str, object]:
    return {
        "response_id": None,
        "item_id": f"{run_id}:assistant",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }


def _turn_request(
    run_id: str,
    *,
    query: str = "test query",
    session_id: str = "session-test",
) -> TurnRequest:
    return TurnRequest(
        run_id=run_id,
        query=query,
        provider="xai",
        provider_model="grok-test",
        session_id=session_id,
    )


def _completed_outcome(
    request: TurnRequest,
    *,
    events: tuple[object, ...],
    output: RunOutput,
) -> TurnOutcome:
    return TurnOutcome(
        request=request,
        provider=None,
        status=TurnStatus.COMPLETED,
        events=events,  # type: ignore[arg-type]
        output=output,
        final_response_identity=_final_identity(request.run_id),
    )


@pytest.mark.asyncio
async def test_stream_yields_reasoning_events_for_the_thinking_surface() -> None:
    run_id_holder: dict[str, str] = {}

    class Loop:
        @staticmethod
        def has_shadow_evaluation(_outcome) -> bool:
            return False

        async def execute(
            self,
            request,
            *,
            emitter,
            emit_started,
            pending_input_source=None,
        ):
            del pending_input_source
            assert emit_started is False
            run_id_holder["run_id"] = request.run_id
            emitter.emit(
                WorkActivityEvent,
                node="admission",
                item_id=f"{request.run_id}:matching-capabilities",
                activity_key="matching_capabilities",
                status="completed",
                metadata={"route": "agentic"},
            )
            emitter.emit(
                ReasoningDeltaEvent,
                node="model",
                window_id=f"{request.run_id}:reasoning:0",
                provider_turn=0,
                chunk_seq=0,
                delta="private reasoning",
            )
            emitter.emit(
                ReasoningWindowCompletedEvent,
                node="model",
                window_id=f"{request.run_id}:reasoning:0",
                provider_turn=0,
                duration_ms=100,
                reasoning_tokens=12,
                finish_reason="stop",
                status="completed",
            )
            document, attribution = _answer_payload(
                "The answer.",
                run_id=request.run_id,
            )
            emitter.emit(
                AnswerDocumentEvent,
                node="finalize",
                document=document,
                attribution=attribution,
                final_response_identity=_final_identity(request.run_id),
            )
            output = RunOutput(document=document, attribution=attribution)
            emitter.emit(
                RunCompletedEvent,
                node="turn",
                output=output,
                final_response_identity=_final_identity(request.run_id),
            )
            return TurnOutcome(
                request=request,
                provider=None,
                status=TurnStatus.COMPLETED,
                events=emitter.events,
                output=output,
                final_response_identity=_final_identity(request.run_id),
            )

    svc = TurnCoordinator(
        loop=Loop(),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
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
            _preparation_started_at_ns=time.monotonic_ns() - 50_000_000,
        )
    ]

    assert [event.event for event in events] == [
        "run_started",
        "work_activity",
        "work_activity",
        "reasoning_delta",
        "reasoning_window_completed",
        "answer_document",
        "run_completed",
    ]
    assert [event.sequence for event in events] == list(range(len(events)))
    preparing = events[1]
    assert preparing.event == "work_activity"
    assert preparing.duration_ms is not None
    assert preparing.duration_ms >= 50
    assert run_id_holder["run_id"]


@pytest.mark.asyncio
async def test_persist_interaction_stores_reasoning_events_in_thinking_steps() -> None:
    """thinking_steps must exclude serialized reasoning lifecycle events."""
    run_id = _make_run_id()
    events = (
        _reasoning_delta(run_id, 0, "I think..."),
        _reasoning_completed(run_id, 1, 2),
        _answer_document_event("The answer.", run_id=run_id, sequence=2),
        _make_completed_event(run_id, sequence=3),
    )

    stored: list[Interaction] = []

    memory_service = MagicMock()
    memory_service.store_interaction_history = AsyncMock(
        side_effect=lambda i: stored.append(i)
    )

    request = _turn_request(run_id)
    output = _run_output("The answer.", run_id=run_id)
    result = _completed_outcome(request, events=events, output=output)

    svc = TurnCoordinator(
        loop=MagicMock(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory_service,
    )
    await svc._persist_interaction(request, result, events=events)

    assert len(stored) == 1
    interaction = stored[0]

    assert interaction.thinking_steps is not None
    assert len(interaction.thinking_steps) == 2

    event_types = [step.get("event") for step in interaction.thinking_steps]
    assert event_types == ["answer_document", "run_completed"]
    published, terminal = interaction.thinking_steps
    assert published["document_id"] == events[2].document.document_id
    assert published["revision"] == events[2].document.revision
    assert published["graph_hash"] == events[2].attribution.graph_hash
    assert {"document", "attribution"}.isdisjoint(published)
    assert terminal["output"] == events[3].output.model_dump(
        mode="json", exclude_none=True, exclude={"document", "attribution"},
    )
    assert interaction.document is output.document
    assert interaction.attribution is output.attribution
    assert all(
        "delta" not in step or step.get("event") != "reasoning_delta"
        for step in interaction.thinking_steps
    )
    assert interaction.reasoning_text is None


@pytest.mark.asyncio
async def test_history_does_not_serialize_the_canonical_evidence_frontier(monkeypatch):
    run_id = _make_run_id()
    frontier = EvidenceFrontierUpdatedEvent(
        run_id=run_id,
        sequence=0,
        frontier_version=0,
        frontier_size=0,
        cause_call_id="query",
        proof_status="available",
    )
    events = (frontier, _make_completed_event(run_id, sequence=1))
    request = _turn_request(run_id)
    output = _run_output("The answer.", run_id=run_id)
    outcome = _completed_outcome(request, events=events, output=output)
    memory = MagicMock()
    memory.store_interaction_history = AsyncMock()
    svc = TurnCoordinator(
        loop=MagicMock(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,
    )

    def unused_copy(*_args, **_kwargs):
        pytest.fail("History serialized the separately owned evidence frontier")

    monkeypatch.setattr(EvidenceFrontierUpdatedEvent, "model_dump", unused_copy)
    await svc._persist_interaction(request, outcome, events=events)
    stored = memory.store_interaction_history.call_args.args[0]
    assert [step["event"] for step in stored.thinking_steps] == ["run_completed"]
    assert stored.document is output.document
    assert stored.attribution is output.attribution
    assert outcome.events[0] is frontier


@pytest.mark.asyncio
async def test_persist_interaction_populates_reasoning_text_from_deltas() -> None:
    """reasoning_text must stay empty even when reasoning deltas are present."""
    run_id = _make_run_id()
    events = (
        _reasoning_delta(run_id, 0, "Step one. "),
        _reasoning_delta(run_id, 1, "Step two."),
        _reasoning_completed(run_id, 2, 4),
        _make_completed_event(run_id, sequence=3),
    )

    stored: list[Interaction] = []
    memory_service = MagicMock()
    memory_service.store_interaction_history = AsyncMock(
        side_effect=lambda i: stored.append(i)
    )

    request = _turn_request(
        run_id,
        query="reasoning query",
        session_id="session-reasoning",
    )
    output = _run_output("The answer.", run_id=run_id)
    result = _completed_outcome(request, events=events, output=output)

    svc = TurnCoordinator(
        loop=MagicMock(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory_service,
    )
    await svc._persist_interaction(request, result, events=events)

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
        _reasoning_completed(run_id, 0, 0),
        _answer_document_event("Direct answer.", run_id=run_id, sequence=1),
        _make_completed_event(run_id, sequence=2),
    )

    stored: list[Interaction] = []
    memory_service = MagicMock()
    memory_service.store_interaction_history = AsyncMock(
        side_effect=lambda i: stored.append(i)
    )

    request = _turn_request(
        run_id,
        query="no reasoning query",
        session_id="session-no-reasoning",
    )
    output = _run_output("Direct answer.", run_id=run_id)
    result = _completed_outcome(request, events=events, output=output)

    svc = TurnCoordinator(
        loop=MagicMock(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory_service,
    )
    await svc._persist_interaction(request, result, events=events)

    assert len(stored) == 1
    assert stored[0].reasoning_text is None


@pytest.mark.asyncio
async def test_persist_interaction_thinking_steps_preserves_event_order() -> None:
    """Ordering of non-reasoning events must be preserved."""
    run_id = _make_run_id()
    events = (
        _reasoning_delta(run_id, 0, "Pre-tool reasoning. "),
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
            outcome=ToolOutcome.succeeded_result(
                tool_name="ledger_query", output={}
            ).audit_record(),
        ),
        _reasoning_delta(run_id, 3, "Post-tool reasoning."),
        _reasoning_completed(run_id, 4, 6, provider_turn=1),
        _make_completed_event(run_id, sequence=5),
    )

    stored: list[Interaction] = []
    memory_service = MagicMock()
    memory_service.store_interaction_history = AsyncMock(
        side_effect=lambda i: stored.append(i)
    )

    request = _turn_request(
        run_id,
        query="ordering query",
        session_id="session-order",
    )
    output = _run_output("The answer.", run_id=run_id)
    result = _completed_outcome(request, events=events, output=output)

    svc = TurnCoordinator(
        loop=MagicMock(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory_service,
    )
    await svc._persist_interaction(request, result, events=events)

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
