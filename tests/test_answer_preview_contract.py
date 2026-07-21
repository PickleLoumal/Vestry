from __future__ import annotations

import pytest
from pydantic import TypeAdapter


def _graph_context():
    from vestry.orchestrator.langgraph.types import (
        GraphNodeContext,
        GraphPhase,
        GraphRunRequest,
        GraphRunStatus,
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )

    provider = ResolvedProvider(
        name=ProviderName.XAI,
        model="grok-test",
        client=object(),
        capabilities=ProviderCapabilities(
            supports_request_metadata=False,
            supports_reasoning_encryption=True,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )
    return GraphNodeContext(
        request=GraphRunRequest(
            run_id="run-preview",
            query="Say hello",
            provider=ProviderName.XAI,
        ),
        provider=provider,
        phase=GraphPhase.SYNTHESIS,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.SYNTHESIS,
        phase_history=(GraphPhase.BOOTSTRAP, GraphPhase.SYNTHESIS),
        events=(),
        context={},
        provenance=(),
        artifacts=(),
        draft_markdown=None,
        draft_visibility="user",
        attribution_snapshot=None,
        attributed_answer=None,
        usage=None,
        output=None,
        error=None,
    )


def test_answer_preview_delta_is_a_typed_runtime_event() -> None:
    from vestry.runtime import AnswerPreviewDeltaEvent, RuntimeStreamEvent

    event = TypeAdapter(RuntimeStreamEvent).validate_python(
        {
            "event": "answer_preview_delta",
            "run_id": "run-preview",
            "sequence": 3,
            "node": "synthesis",
            "delta": "Hello",
        }
    )

    assert event == AnswerPreviewDeltaEvent(
        run_id="run-preview",
        sequence=3,
        node="synthesis",
        delta="Hello",
    )


def test_answer_preview_is_excluded_from_interaction_snapshots() -> None:
    from vestry.runtime import AnswerPreviewDeltaEvent, RunStartedEvent
    from vestry.runtime.chat_service import _public_runtime_events

    started = RunStartedEvent(
        run_id="run-preview",
        sequence=0,
        input="Say hello",
    )
    preview = AnswerPreviewDeltaEvent(
        run_id="run-preview",
        sequence=1,
        node="synthesis",
        delta="Hello",
    )

    assert _public_runtime_events((started, preview)) == (started,)


def test_answer_preview_lifecycle_controls_are_typed_runtime_events() -> None:
    from vestry.runtime import (
        AnswerPreviewResetEvent,
        AnswerPreviewRetractEvent,
        RuntimeStreamEvent,
    )

    adapter = TypeAdapter(RuntimeStreamEvent)

    retract = adapter.validate_python(
        {
            "event": "answer_preview_retract",
            "run_id": "run-preview",
            "sequence": 4,
            "node": "synthesis",
            "chars": 5,
        }
    )
    reset = adapter.validate_python(
        {
            "event": "answer_preview_reset",
            "run_id": "run-preview",
            "sequence": 5,
            "node": "synthesis",
        }
    )

    assert retract == AnswerPreviewRetractEvent(
        run_id="run-preview",
        sequence=4,
        node="synthesis",
        chars=5,
    )
    assert reset == AnswerPreviewResetEvent(
        run_id="run-preview",
        sequence=5,
        node="synthesis",
    )


@pytest.mark.asyncio
async def test_synthesis_publishes_each_model_text_delta_as_answer_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeTextDelta
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime import AnswerPreviewDeltaEvent

    written_events: list[object] = []

    class _FakeResponsesAgentLoop:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def run(self, **_kwargs: object):
            yield RuntimeTextDelta(text="Hel")
            yield RuntimeTextDelta(text="lo")
            yield RuntimeCompleted(response_id="resp-preview", usage={})

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: written_events.append,
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    result = await SynthesisNodeService(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(_graph_context())

    preview_events = [
        event for event in written_events if isinstance(event, AnswerPreviewDeltaEvent)
    ]
    assert [event.delta for event in preview_events] == ["Hel", "lo"]
    assert [event.sequence for event in preview_events] == [0, 1]
    assert result.draft_markdown == "Hello"


@pytest.mark.asyncio
async def test_synthesis_retracts_preview_when_candidate_text_becomes_commentary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import (
        RuntimeAnswerDraftRetract,
        RuntimeCompleted,
        RuntimeTextDelta,
    )
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime import (
        AnswerPreviewDeltaEvent,
        AnswerPreviewRetractEvent,
    )

    written_events: list[object] = []

    class _FakeResponsesAgentLoop:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def run(self, **_kwargs: object):
            yield RuntimeTextDelta(text="Checking", visibility="transient")
            yield RuntimeAnswerDraftRetract(chars=8)
            yield RuntimeTextDelta(text="Final answer.")
            yield RuntimeCompleted(response_id="resp-preview", usage={})

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: written_events.append,
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    result = await SynthesisNodeService(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(_graph_context())

    preview_events = [
        event
        for event in written_events
        if isinstance(event, AnswerPreviewDeltaEvent | AnswerPreviewRetractEvent)
    ]
    assert [event.event for event in preview_events] == [
        "answer_preview_delta",
        "answer_preview_retract",
        "answer_preview_delta",
    ]
    assert isinstance(preview_events[1], AnswerPreviewRetractEvent)
    assert preview_events[1].chars == 8
    assert result.draft_markdown == "Final answer."


@pytest.mark.asyncio
async def test_synthesis_projects_attribution_markers_without_leaking_aliases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decimal import Decimal

    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeTextDelta
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime import AnswerPreviewDeltaEvent, AnswerPreviewRetractEvent

    written_events: list[object] = []
    attribution_run = AttributionRun.open(
        run_id="run-preview",
        session_id="run-preview",
    )
    handle = attribution_run.ingest_tool_result(
        call_id="call-preview",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="本月支出",
                display_value="HKD 500.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("500.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-preview-v1",
                locator="transactions/current-month/total",
            )
        ],
    )[0]

    class _FakeResponsesAgentLoop:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def run(self, **_kwargs: object):
            yield RuntimeTextDelta(text="## Spotify — HKD **[val")
            yield RuntimeTextDelta(
                text=(
                    f"ue:{handle.alias}]**\n\n"
                    f"交通 — **[value:{handle.alias}]** HKD。 [ci"
                )
            )
            yield RuntimeTextDelta(text=f"te:{handle.alias}]")
            yield RuntimeCompleted(response_id="resp-preview", usage={})

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: written_events.append,
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.AttributionRun.open",
        lambda **_kwargs: attribution_run,
    )

    result = await SynthesisNodeService(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(_graph_context())

    preview_events = [
        event
        for event in written_events
        if isinstance(event, AnswerPreviewDeltaEvent | AnswerPreviewRetractEvent)
    ]
    projected = ""
    for event in preview_events:
        if isinstance(event, AnswerPreviewDeltaEvent):
            projected += event.delta
        else:
            projected = projected[: -event.chars]
    assert projected == (
        "## Spotify — **HKD 500.00**\n\n"
        "交通 — **HKD 500.00**。 "
    )
    assert "[value:" not in projected
    assert "[cite:" not in projected
    assert handle.alias not in projected
    assert result.draft_markdown == (
        f"## Spotify — HKD **[value:{handle.alias}]**\n\n"
        f"交通 — **[value:{handle.alias}]** HKD。 [cite:{handle.alias}]"
    )
