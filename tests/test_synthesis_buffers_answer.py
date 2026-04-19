"""Verify that synthesis buffers answer chunks instead of streaming them."""

from __future__ import annotations

from typing import Any

import pytest

from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    PhaseEvent,
    RunCompletedEvent,
)


class _DummyClient:
    enabled = True

    async def close(self) -> None:
        return None

    async def create(self, **_: Any) -> dict[str, Any]:
        return {"label": "dummy"}


@pytest.mark.asyncio
async def test_synthesis_does_not_stream_answer_when_using_pending_chunks() -> None:
    """When synthesis returns pending_answer_chunks (and no answer_chunks),
    the synthesis phase must not emit AnswerDeltaEvent. The chunks are
    buffered and burst-emitted later by `_finalize_node`."""

    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    async def _synthesis(_context):
        return GraphNodeResult(
            pending_answer_chunks=("Runway ", "is ", "8.4 months."),
            final_answer=AnswerPayload(format="markdown", text="Runway is 8.4 months."),
        )

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=_empty_node,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient(),
            gemini_factory=lambda: _DummyClient(),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_buffered_synthesis",
            query="How healthy is my runway?",
            provider=ProviderName.XAI,
        )
    )

    answer_deltas = [e for e in result.events if isinstance(e, AnswerDeltaEvent)]
    completed = [e for e in result.events if isinstance(e, RunCompletedEvent)]

    # All AnswerDeltaEvents must come from the synthesis-buffer burst at finalize.
    assert len(answer_deltas) == 3
    # And each must carry the synthesis node label, not streamed mid-flight.
    assert all(event.node == "synthesis" for event in answer_deltas)
    # Must precede the run_completed event in stream order.
    completed_seq = completed[0].sequence
    assert all(event.sequence < completed_seq for event in answer_deltas)


@pytest.mark.asyncio
async def test_synthesis_no_answer_delta_emitted_during_synthesis_phase() -> None:
    """Stronger guarantee: there must be NO AnswerDeltaEvent produced
    between `synthesis:started` and `synthesis:completed` phase events."""

    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    async def _synthesis(_context):
        return GraphNodeResult(
            pending_answer_chunks=("draft answer",),
            final_answer=AnswerPayload(format="markdown", text="draft answer"),
        )

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=_empty_node,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient(),
            gemini_factory=lambda: _DummyClient(),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_no_mid_flight_stream",
            query="How healthy is my runway?",
            provider=ProviderName.XAI,
        )
    )

    synth_started_seq: int | None = None
    synth_completed_seq: int | None = None
    for event in result.events:
        if isinstance(event, PhaseEvent) and event.phase == "synthesis":
            if event.status == "started":
                synth_started_seq = event.sequence
            elif event.status == "completed":
                synth_completed_seq = event.sequence

    assert synth_started_seq is not None and synth_completed_seq is not None

    mid_flight_deltas = [
        e
        for e in result.events
        if isinstance(e, AnswerDeltaEvent)
        and synth_started_seq < e.sequence < synth_completed_seq
    ]
    assert mid_flight_deltas == []
