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


def _graph_context(*, context: dict[str, object] | None = None):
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
        context=context or {},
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


def test_citation_normalizer_buffers_open_bracket_before_streamed_ref() -> None:
    from vestry.orchestrator.citation_normalizer import CitationNormalizer

    normalizer = CitationNormalizer({"q_001"})

    assert normalizer.feed("Runway [") == "Runway "
    assert normalizer.feed("ref:q_001") == ""
    assert normalizer.feed("] remains short.") == "{{FACT:q_001}} remains short."
    assert normalizer.flush() == ""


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
        def __init__(self, *, client, custom_tool_handlers, tool_registry=None, **kwargs):
            del client, custom_tool_handlers, tool_registry, kwargs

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


@pytest.mark.asyncio
async def test_synthesis_node_service_preserves_fact_contract_in_tool_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import (
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
    )

    class _FakeResponsesAgentLoop:
        def __init__(self, *, client, custom_tool_handlers, tool_registry=None, **kwargs):
            del client, custom_tool_handlers, tool_registry, kwargs

        async def run(self, **kwargs):
            del kwargs
            yield RuntimeToolEnd(
                call_id="call_market_1",
                tool_name="market_snapshot",
                is_native=False,
                summary="Snapshot ready",
                output={},
                duration_ms=8,
                facts=[
                    {
                        "id": "q_028",
                        "source": "scout",
                        "kind": "price",
                        "label": "VTI Price",
                        "display_value": "USD 313.62",
                        "numeric_value": 313.62,
                        "unit": "currency",
                        "currency": "USD",
                        "query_timestamp": "2026-03-31T00:38:00Z",
                        "tool_name": "market_snapshot",
                        "field_path": "prices.VTI",
                        "url": "https://finance.yahoo.com/quote/VTI",
                        "display_order": 1,
                    },
                    {
                        "id": "q_031",
                        "source": "calc",
                        "kind": "simulation",
                        "label": "Runway",
                        "display_value": "2.9个月",
                        "numeric_value": 2.9,
                        "unit": "months",
                        "tool_name": "quant_simulate_spending",
                        "field_path": "simulation.runway_pre_months",
                        "calculation_method": "Cashflow projection",
                        "display_order": 2,
                    },
                ],
            )
            yield RuntimeTextDelta(text="Market snapshot ready.")
            yield RuntimeCompleted(
                response_id="resp_contract_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: (lambda _event: None),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    service = SynthesisNodeService(
        tool_registry=SimpleNamespace(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    result = await service(_graph_context())

    assert len(result.tool_results) == 1
    tool_result = result.tool_results[0]
    assert len(tool_result.evidence) == 2
    assert len(tool_result.provenance) == 2

    price_evidence = tool_result.evidence[0]
    calc_evidence = tool_result.evidence[1]
    price_provenance = tool_result.provenance[0]
    calc_provenance = tool_result.provenance[1]

    assert price_evidence.kind == "metric"
    assert price_evidence.provenance_ids == (price_provenance.provenance_id,)
    assert price_evidence.metadata["source"] == "scout"
    assert price_evidence.metadata["fact_kind"] == "price"
    assert price_evidence.metadata["url"] == "https://finance.yahoo.com/quote/VTI"
    assert price_provenance.source_kind == "market"
    assert price_provenance.locator is not None
    assert price_provenance.locator.uri == "https://finance.yahoo.com/quote/VTI"
    assert price_provenance.locator.path == "prices.VTI"

    assert calc_evidence.kind == "calculation"
    assert calc_evidence.provenance_ids == (calc_provenance.provenance_id,)
    assert calc_evidence.metadata["source"] == "calc"
    assert calc_evidence.metadata["fact_kind"] == "simulation"
    assert calc_provenance.source_kind == "derived"
    assert calc_provenance.locator is not None
    assert calc_provenance.locator.path == "simulation.runway_pre_months"


@pytest.mark.asyncio
async def test_synthesis_node_service_finalizes_late_known_raw_refs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import (
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
    )

    class _FakeResponsesAgentLoop:
        def __init__(self, *, client, custom_tool_handlers, tool_registry=None, **kwargs):
            del client, custom_tool_handlers, tool_registry, kwargs

        async def run(self, **kwargs):
            del kwargs
            yield RuntimeTextDelta(text="Runway remains [ref:q_001].")
            yield RuntimeToolEnd(
                call_id="call_late_fact_1",
                tool_name="quant_get_balance",
                is_native=False,
                summary="Balance ready",
                output={},
                duration_ms=5,
                facts=[
                    {
                        "id": "q_001",
                        "source": "quant",
                        "kind": "metric",
                        "label": "Runway",
                        "display_value": "4.0 months",
                        "numeric_value": 4.0,
                    }
                ],
            )
            yield RuntimeCompleted(
                response_id="resp_late_fact_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: (lambda _event: None),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    service = SynthesisNodeService(
        tool_registry=SimpleNamespace(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    result = await service(_graph_context())

    assert result.final_answer is not None
    assert result.final_answer.text == "Runway remains {{FACT:q_001}}."


@pytest.mark.asyncio
async def test_synthesis_node_service_strips_unknown_raw_refs_from_final_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import (
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
    )

    class _FakeResponsesAgentLoop:
        def __init__(self, *, client, custom_tool_handlers, tool_registry=None, **kwargs):
            del client, custom_tool_handlers, tool_registry, kwargs

        async def run(self, **kwargs):
            del kwargs
            yield RuntimeToolEnd(
                call_id="call_known_fact_1",
                tool_name="quant_get_expenses",
                is_native=False,
                summary="Expenses ready",
                output={},
                duration_ms=5,
                facts=[
                    {
                        "id": "q_001",
                        "source": "quant",
                        "kind": "metric",
                        "label": "Travel",
                        "display_value": "14,981.67 HKD",
                        "numeric_value": 14981.67,
                    }
                ],
            )
            yield RuntimeTextDelta(text="Travel total is [ref:q_013].")
            yield RuntimeCompleted(
                response_id="resp_unknown_fact_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: (lambda _event: None),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    service = SynthesisNodeService(
        tool_registry=SimpleNamespace(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    result = await service(_graph_context())

    assert result.final_answer is not None
    assert "[ref:" not in result.final_answer.text
    assert result.final_answer.text == "Travel total is."


@pytest.mark.asyncio
async def test_synthesis_node_service_rehydrates_tool_runtime_state_from_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeTextDelta

    captured = {}
    persisted_state = {
        "discovered_tool_names": [],
        "permission_overrides": {},
        "content_replacements": [
            {
                "call_id": "call_cached_1",
                "tool_name": "quant_deep_scan",
                "persisted": True,
                "original_char_count": 18000,
                "model_char_count": 500,
                "reference_id": "tr_cached_1",
                "replacement_reason": "persist_above_chars",
            }
        ],
        "tool_result_refs": [
            {
                "reference_id": "tr_cached_1",
                "session_id": "session-1",
                "tool_name": "quant_deep_scan",
                "call_id": "call_cached_1",
                "path": "/tmp/tool-results/session-1/tr_cached_1.json",
                "content_hash": "abc123",
                "size_bytes": 2048,
                "created_at": "2026-03-31T00:00:00Z",
                "summary": "Large deep scan result",
                "preview": {"headline": "cached"},
                "reference_kind": "json_ref",
                "fetch_tool_name": "tool_result_fetch",
            }
        ],
    }

    class _FakeResponsesAgentLoop:
        def __init__(
            self,
            *,
            client,
            custom_tool_handlers,
            tool_registry=None,
            tool_runtime_state=None,
            **kwargs,
        ):
            del client, custom_tool_handlers, tool_registry, kwargs
            captured["tool_runtime_state"] = tool_runtime_state

        async def run(self, **kwargs):
            del kwargs
            yield RuntimeTextDelta(text="Hydrated state reused.")
            yield RuntimeCompleted(
                response_id="resp_runtime_state_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: (lambda _event: None),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    service = SynthesisNodeService(
        tool_registry=SimpleNamespace(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    result = await service(_graph_context(context={"tool_runtime_state": persisted_state}))

    hydrated_state = captured["tool_runtime_state"]
    assert hydrated_state is not None
    assert hydrated_state.reference_for_id("tr_cached_1") is not None
    assert result.state_updates["tool_runtime_state"]["tool_result_refs"][0]["reference_id"] == (
        "tr_cached_1"
    )


@pytest.mark.asyncio
async def test_synthesis_node_service_rehydrates_tool_runtime_state_from_request_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.langgraph.types import (
        GraphNodeContext,
        GraphPhase,
        GraphRunRequest,
        GraphRunStatus,
        ProviderName,
    )
    from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeTextDelta

    captured = {}
    persisted_state = {
        "discovered_tool_names": ["risk_optimize_allocation"],
        "permission_overrides": {},
        "content_replacements": [],
        "tool_result_refs": [],
    }

    class _FakeResponsesAgentLoop:
        def __init__(
            self,
            *,
            client,
            custom_tool_handlers,
            tool_registry=None,
            tool_runtime_state=None,
            **kwargs,
        ):
            del client, custom_tool_handlers, tool_registry, kwargs
            captured["tool_runtime_state"] = tool_runtime_state

        async def run(self, **kwargs):
            del kwargs
            yield RuntimeTextDelta(text="Hydrated state reused from metadata.")
            yield RuntimeCompleted(
                response_id="resp_runtime_state_metadata_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: (lambda _event: None),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    request = GraphRunRequest(
        run_id="run_citation_metadata",
        query="Which deferred tools are available?",
        provider=ProviderName.XAI,
        metadata={"tool_runtime_state": persisted_state},
    )
    context = GraphNodeContext(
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

    service = SynthesisNodeService(
        tool_registry=SimpleNamespace(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    result = await service(context)

    hydrated_state = captured["tool_runtime_state"]
    assert hydrated_state is not None
    assert hydrated_state.discovered_tool_names == {"risk_optimize_allocation"}
    assert tuple(result.state_updates["tool_runtime_state"]["discovered_tool_names"]) == (
        "risk_optimize_allocation",
    )


@pytest.mark.asyncio
async def test_synthesis_node_service_completes_tool_only_proposal_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeToolEnd
    from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
    from vestry.orchestrator.tools import ResponseToolRegistry

    written_events = []

    class _FakeResponsesAgentLoop:
        def __init__(
            self,
            *,
            client,
            custom_tool_handlers,
            tool_registry=None,
            **kwargs,
        ):
            del client, custom_tool_handlers, tool_registry, kwargs

        async def run(self, **kwargs):
            del kwargs
            yield RuntimeToolEnd(
                call_id="call_budget_plan_1",
                tool_name="propose_budget_plan",
                is_native=False,
                summary="Prepared 1 budget plan proposal",
                output={
                    "summary": "Prepared 1 budget plan proposal",
                    "proposal_group": {
                        "group_id": "pg_budget_1",
                        "kind": "budget_plan",
                    },
                },
                duration_ms=12,
                facts=[],
            )
            yield RuntimeCompleted(
                response_id="resp_budget_plan_1",
                usage={
                    "input_tokens": 1,
                    "output_tokens": 0,
                    "reasoning_tokens": 0,
                },
            )

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: (lambda event: written_events.append(event)),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    registry = ResponseToolRegistry(
        tools=[],
        custom_tool_handlers={},
        tool_defs=(
            ToolDef(
                name="propose_budget_plan",
                input_schema={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                handler=None,
                description_builder="Prepare budget plan proposals.",
                display=ToolDisplaySpec(
                    user_facing_name="Propose Budget Plan",
                    group="proposal",
                    result_kind="approval",
                ),
            ),
        ),
    )
    service = SynthesisNodeService(
        tool_registry=registry,
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    result = await service(_graph_context())

    assert result.final_answer is not None
    assert result.final_answer.text == (
        "Please review the proposal below, edit fields there if needed, and approve or "
        "reject using those controls."
    )
    assert result.pending_answer_chunks == (result.final_answer.text,)
    assert [getattr(event, "event", None) for event in written_events] == [
        "tool_result"
    ]


@pytest.mark.asyncio
async def test_synthesis_node_service_emits_structured_display_metadata_for_tool_runtime_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import (
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolPermissionRequest,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
    from vestry.orchestrator.tools import ResponseToolRegistry

    written_events = []

    class _FakeResponsesAgentLoop:
        def __init__(self, *, client, custom_tool_handlers, tool_registry=None, **kwargs):
            del client, custom_tool_handlers, tool_registry, kwargs

        async def run(self, **kwargs):
            del kwargs
            yield RuntimeToolPermissionRequest(
                call_id="call_proposal_1",
                tool_name="propose_transaction",
                arguments={"amount": 88.2},
                reason="Approval required.",
                matched_rule="requires-user-interaction",
            )
            yield RuntimeToolEnd(
                call_id="call_search_1",
                tool_name="tool_search",
                is_native=False,
                summary="Discovered 1 deferred tool.",
                output={
                    "summary": "Discovered 1 deferred tool.",
                    "matches": [],
                    "discovered_tool_names": ["risk_optimize_allocation"],
                },
                duration_ms=7,
                facts=[],
            )
            yield RuntimeTextDelta(text="Display contract ready.")
            yield RuntimeCompleted(
                response_id="resp_display_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: (lambda event: written_events.append(event)),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    registry = ResponseToolRegistry(
        tools=[],
        custom_tool_handlers={},
        tool_defs=(
            ToolDef(
                name="tool_search",
                input_schema={"type": "object", "properties": {}, "additionalProperties": False},
                handler=None,
                description_builder="Search deferred tools.",
                display=ToolDisplaySpec(
                    user_facing_name="Tool Search",
                    group="runtime",
                    collapse_kind="search",
                ),
            ),
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {}, "additionalProperties": False},
                handler=None,
                description_builder="Prepare a transaction proposal.",
                display=ToolDisplaySpec(
                    user_facing_name="Propose Transaction",
                    group="proposal",
                    result_kind="approval",
                ),
            ),
        ),
    )

    service = SynthesisNodeService(
        tool_registry=registry,
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    await service(_graph_context())

    permission_event = next(
        event for event in written_events if getattr(event, "event", None) == "tool_permission_request"
    )
    result_event = next(
        event for event in written_events if getattr(event, "event", None) == "tool_result"
    )

    permission_display = permission_event.model_dump(mode="json")["display"]
    assert permission_display["user_facing_name"] == "Propose Transaction"
    assert permission_display["result_kind"] == "approval"
    assert permission_display["label"] == "Approval required for Propose Transaction"

    result_display = result_event.model_dump(mode="json")["display"]
    assert result_display["user_facing_name"] == "Tool Search"
    assert result_display["group"] == "runtime"
    assert result_display["collapse_kind"] == "search"
    assert result_display["label"] == "Discovered 1 deferred tool."
