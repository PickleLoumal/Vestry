from __future__ import annotations

import importlib.util
from types import SimpleNamespace

import pytest


def _resolved_provider():
    from vestry.orchestrator.langgraph.types import (
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )

    return ResolvedProvider(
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


def _graph_context():
    from vestry.orchestrator.langgraph.types import (
        GraphNodeContext,
        GraphPhase,
        GraphRunRequest,
        GraphRunStatus,
        ProviderName,
    )

    request = GraphRunRequest(
        run_id="run_citation_normalizer",
        query="How much runway remains?",
        provider=ProviderName.XAI,
    )
    return GraphNodeContext(
        request=request,
        provider=_resolved_provider(),
        phase=GraphPhase.SYNTHESIS,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.SYNTHESIS,
        phase_history=(GraphPhase.BOOTSTRAP, GraphPhase.PLANNING, GraphPhase.SYNTHESIS),
        events=(),
        context={},
        provenance=(),
        evidence=(),
        artifacts=(),
        answer_chunks=(),
        final_answer=None,
        usage=None,
        output=None,
        error=None,
    )


def test_citation_normalizer_module_exists() -> None:
    assert importlib.util.find_spec("vestry.orchestrator.citation_normalizer") is not None


def test_citation_normalizer_normalizes_variants_and_buffers_tail() -> None:
    assert importlib.util.find_spec("vestry.orchestrator.citation_normalizer") is not None

    from vestry.orchestrator.citation_normalizer import CitationNormalizer

    normalizer = CitationNormalizer({"q_001", "q_002"})

    first = normalizer.feed("Runway [ref:q_001], hedge ref：q002, tail [ref:q_0")
    second = normalizer.feed("02]")
    final = normalizer.flush()

    assert first == "Runway {{FACT:q_001}}, hedge {{FACT:q_002}}, tail "
    assert second == "{{FACT:q_002}}"
    assert final == ""


@pytest.mark.asyncio
async def test_synthesis_node_service_normalizes_streamed_citations(monkeypatch: pytest.MonkeyPatch) -> None:
    assert importlib.util.find_spec("vestry.orchestrator.citation_normalizer") is not None

    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeTextDelta, RuntimeToolEnd
    from vestry.runtime import AnswerDeltaEvent

    written_events = []

    def _writer(event) -> None:
        written_events.append(event)

    class _FakeResponsesAgentLoop:
        def __init__(self, *, client, custom_tool_handlers):
            del client, custom_tool_handlers

        async def run(self, **kwargs):
            del kwargs
            yield RuntimeToolEnd(
                call_id="call_1",
                tool_name="quant_get_balance",
                is_native=False,
                summary="Balance ready",
                output={},
                duration_ms=5,
                facts=[
                    {
                        "id": "q_001",
                        "source": "quant",
                        "label": "Runway",
                        "display_value": "4.0 months",
                        "numeric_value": 4.0,
                    },
                    {
                        "id": "q_002",
                        "source": "scout",
                        "label": "USDHKD",
                        "display_value": "7.80",
                        "numeric_value": 7.8,
                    },
                ],
            )
            yield RuntimeTextDelta(text="Runway [ref:q_001] and hedge ref：q_002.")
            yield RuntimeCompleted(
                response_id="resp_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    monkeypatch.setattr("vestry.orchestrator.langgraph.nodes.get_stream_writer", lambda: _writer)
    monkeypatch.setattr("vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop", _FakeResponsesAgentLoop)

    service = SynthesisNodeService(
        tool_registry=SimpleNamespace(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    result = await service(_graph_context())

    assert result.answer_chunks == ("Runway {{FACT:q_001}} and hedge {{FACT:q_002}}.",)
    assert result.final_answer is not None
    assert result.final_answer.text == "Runway {{FACT:q_001}} and hedge {{FACT:q_002}}."
    assert [event.delta for event in written_events if isinstance(event, AnswerDeltaEvent)] == [
        "Runway {{FACT:q_001}} and hedge {{FACT:q_002}}."
    ]
