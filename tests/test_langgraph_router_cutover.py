from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)
from vestry.presentation.schemas.streaming import FactRow
from vestry.presentation.dependencies.providers import get_langgraph_chat_service
from vestry.presentation.routers import agents
from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    EvidencePayload,
    EvidenceRecord,
    ProvenanceLocator,
    ProvenanceRecord,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RunStartedEvent,
    ToolResultEvent,
    VerificationEvent,
    VerifiedClaim,
)
from vestry.runtime.chat_service import LangGraphChatService
from vestry.runtime.graph_service import GraphStreamUpdate


def _agents_app() -> FastAPI:
    app = FastAPI()
    app.include_router(agents.router, prefix="/agents")
    return app


def _parse_sse_stream(payload: str) -> list[tuple[str, dict[str, object]]]:
    frames: list[tuple[str, dict[str, object]]] = []
    for raw_frame in payload.strip().split("\n\n"):
        lines = [line for line in raw_frame.split("\n") if line]
        assert len(lines) == 2
        assert lines[0].startswith("event: ")
        assert lines[1].startswith("data: ")
        frames.append(
            (
                lines[0].removeprefix("event: "),
                json.loads(lines[1].removeprefix("data: ")),
            )
        )
    return frames


class _DummyClient:
    enabled = True

    async def close(self) -> None:
        return None

    async def create(self, **kwargs):
        return kwargs


def _resolved_provider() -> ResolvedProvider:
    return ResolvedProvider(
        name=ProviderName.XAI,
        model="grok-test",
        client=_DummyClient(),
        capabilities=ProviderCapabilities(
            supports_request_metadata=False,
            supports_reasoning_encryption=True,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )


def _completed_result(
    request: GraphRunRequest,
    *,
    answer_text: str,
    evidence: EvidencePayload | None = None,
    collected_facts: tuple[FactRow, ...] = (),
    verified_claims: tuple[VerifiedClaim, ...] = (),
) -> GraphRunResult:
    return GraphRunResult(
        request=request,
        provider=_resolved_provider(),
        status=GraphRunStatus.COMPLETED,
        phase_history=(),
        events=(
            RunCompletedEvent(
                run_id=request.run_id,
                sequence=2,
                output=RunOutput(
                    answer=AnswerPayload(format="markdown", text=answer_text),
                    evidence=evidence or EvidencePayload(),
                    duration_ms=120,
                ),
            ),
        ),
        context={},
        collected_facts=collected_facts,
        verified_claims=verified_claims,
        output=RunOutput(
            answer=AnswerPayload(format="markdown", text=answer_text),
            evidence=evidence or EvidencePayload(),
            duration_ms=120,
        ),
        error=None,
    )


def _failed_result(
    request: GraphRunRequest,
    *,
    message: str,
) -> GraphRunResult:
    error = RunError(
        code="GRAPH_RUNTIME_FAILED",
        message=message,
        retryable=False,
    )
    return GraphRunResult(
        request=request,
        provider=_resolved_provider(),
        status=GraphRunStatus.FAILED,
        phase_history=(),
        events=(
            RunFailedEvent(
                run_id=request.run_id,
                sequence=1,
                error=error,
            ),
        ),
        context={},
        output=None,
        error=error,
    )


class _FakeRuntimeService:
    def __init__(self, build_updates):
        self._build_updates = build_updates
        self.requests: list[GraphRunRequest] = []

    async def stream(self, request: GraphRunRequest):
        self.requests.append(request)
        for update in self._build_updates(request):
            yield update


def _sample_evidence() -> EvidencePayload:
    return EvidencePayload(
        records=(
            EvidenceRecord(
                record_id="evidence-1",
                kind="metric",
                label="Runway",
                summary="Runway remains healthy.",
                value={"months": 7.5},
                confidence=0.95,
                provenance_ids=("prov-1",),
                metadata={"unit": "months", "display_order": 0},
            ),
        ),
        provenance=(
            ProvenanceRecord(
                provenance_id="prov-1",
                source_kind="web",
                title="Runway report",
                snippet="Cash balance divided by burn rate.",
                locator=ProvenanceLocator(
                    uri="https://example.com/runway-report",
                    path="body",
                    record_key="runway",
                    start_char=0,
                    end_char=24,
                ),
            ),
        ),
    )


@pytest.mark.asyncio
async def test_langgraph_chat_service_persists_completed_runs_with_tokenized_parts_and_verified_claims() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
    fact = FactRow(
        id="q_001",
        source="calc",
        kind="metric",
        label="Runway",
        numeric_value=7.5,
        display_value="7.5 months",
        unit="months",
        currency=None,
        query_timestamp="2026-03-30T00:00:00Z",
        tool_name="context_preflight",
        api_endpoint="quant://deep_scan",
        field_path="metrics.survival_runway.months",
        raw_fields=["metrics.survival_runway.months"],
        url="https://example.com/runway-report",
        calculation_method="cash balance / burn rate",
        confidence=1.0,
        fact_scope="user_financial",
        group="summary",
        display_order=1,
    )
    claim = VerifiedClaim(
        fact_id="q_001",
        label="Runway",
        source="calc",
        display_value="7.5 months",
        numeric_value=7.5,
        unit="months",
        match_type="exact",
        confidence=1.0,
        tooltip="Source: Calc | 7.5 months",
    )
    runtime = _FakeRuntimeService(
        lambda request: [
            GraphStreamUpdate(
                events=(
                    RunStartedEvent(
                        run_id=request.run_id,
                        sequence=0,
                        graph="vestry_langgraph",
                        input=request.query,
                        thread_id=request.thread_id,
                    ),
                    AnswerDeltaEvent(
                        run_id=request.run_id,
                        sequence=1,
                        delta="Runway remains {{FACT:q_001}}.",
                    ),
                    ToolResultEvent(
                        run_id=request.run_id,
                        sequence=2,
                        call_id="call-1",
                        tool_name="context_preflight",
                        status="success",
                        summary="Prepared retrieved context for synthesis.",
                        provenance=(),
                        evidence=(),
                        artifacts=(),
                        duration_ms=42,
                    ),
                ),
            ),
            GraphStreamUpdate(
                events=(
                    VerificationEvent(
                        run_id=request.run_id,
                        sequence=3,
                        verifier="guardian",
                        status="passed",
                        summary="Verified runway",
                        provenance=(),
                        claims=(claim,),
                        issues=(),
                        evidence=(),
                    ),
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=4,
                        output=RunOutput(
                            answer=AnswerPayload(
                                format="markdown",
                                text="Runway remains {{FACT:q_001}}.",
                            ),
                            duration_ms=120,
                        ),
                    ),
                ),
                result=_completed_result(
                    request,
                    answer_text="Runway remains {{FACT:q_001}}.",
                    collected_facts=(fact,),
                    verified_claims=(claim,),
                )
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    events = [
        event
        async for event in service.stream(
            query="How is my runway?",
            session_id="sess-1",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        )
    ]

    assert [event.event for event in events] == [
        "run_started",
        "answer_delta",
        "tool_result",
        "verification",
        "run_completed",
    ]
    assert runtime.requests[0].thread_id == "sess-1"
    assert runtime.requests[0].provider_model == "grok-test"
    assert runtime.requests[0].metadata["session_id"] == "sess-1"
    assert runtime.requests[0].metadata["actor"] == "dev-token"

    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.session_id == "sess-1"
    assert stored.query == "How is my runway?"
    assert stored.markdown == "Runway remains {{FACT:q_001}}."
    assert stored.response_summary == "Runway remains 7.5 months."
    assert stored.tools_used == ["context_preflight"]
    assert stored.stream_version == "langgraph_runtime_v1"
    assert stored.success is True
    assert stored.references is None
    assert stored.parts == [
        {"type": "text", "text": "Runway remains "},
        {"type": "ref", "fact_id": "q_001"},
        {"type": "text", "text": "."},
    ]
    assert stored.facts == [fact.model_dump(mode="json")]
    assert stored.verified_claims == [claim.model_dump(mode="json")]
    assert stored.approvals is None
    assert stored.thinking_steps is not None
    assert stored.thinking_steps[0]["event"] == "run_started"
    assert stored.thinking_steps[-1]["event"] == "run_completed"


@pytest.mark.asyncio
async def test_langgraph_chat_service_persists_failed_runs_as_readable_history() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
    evidence = _sample_evidence()
    runtime = _FakeRuntimeService(
        lambda request: [
            GraphStreamUpdate(
                events=(
                    RunStartedEvent(
                        run_id=request.run_id,
                        sequence=0,
                        graph="vestry_langgraph",
                        input=request.query,
                        thread_id=request.thread_id,
                    ),
                    ToolResultEvent(
                        run_id=request.run_id,
                        sequence=1,
                        call_id="call-1",
                        tool_name="context_preflight",
                        status="success",
                        summary="Prepared retrieved context for synthesis.",
                        provenance=evidence.provenance,
                        evidence=evidence.records,
                        artifacts=(),
                        duration_ms=42,
                    ),
                ),
            ),
            GraphStreamUpdate(
                events=(
                    RunFailedEvent(
                        run_id=request.run_id,
                        sequence=2,
                        error=RunError(
                            code="GRAPH_RUNTIME_FAILED",
                            message="Provider is unavailable.",
                            retryable=False,
                        ),
                    ),
                ),
                result=_failed_result(
                    request,
                    message="Provider is unavailable.",
                )
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    events = [
        event
        async for event in service.stream(
            query="How is my runway?",
            session_id="sess-2",
            provider="xai",
            provider_model=None,
            actor="dev-token",
        )
    ]

    assert [event.event for event in events] == [
        "run_started",
        "tool_result",
        "run_failed",
    ]

    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.session_id == "sess-2"
    assert stored.query == "How is my runway?"
    assert stored.success is False
    assert "Provider is unavailable." in (stored.markdown or "")
    assert "Provider is unavailable." in stored.response_summary
    assert stored.source_urls == []
    assert stored.references is None
    assert stored.parts is None
    assert stored.facts is None
    assert stored.approvals is None


@pytest.mark.asyncio
async def test_langgraph_chat_service_persists_terminal_only_sources_for_history_replay() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
    evidence = _sample_evidence()
    runtime = _FakeRuntimeService(
        lambda request: [
            GraphStreamUpdate(
                events=(
                    RunStartedEvent(
                        run_id=request.run_id,
                        sequence=0,
                        graph="vestry_langgraph",
                        input=request.query,
                        thread_id=request.thread_id,
                    ),
                ),
            ),
            GraphStreamUpdate(
                events=(
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=1,
                        output=RunOutput(
                            answer=AnswerPayload(
                                format="markdown",
                                text="Runway remains healthy.",
                            ),
                            evidence=evidence,
                            duration_ms=120,
                        ),
                    ),
                ),
                result=_completed_result(
                    request,
                    answer_text="Runway remains healthy.",
                    evidence=evidence,
                ),
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    _ = [
        event
        async for event in service.stream(
            query="How is my runway?",
            session_id="sess-3",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        )
    ]

    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.source_urls == ["https://example.com/runway-report"]


@pytest.mark.asyncio
async def test_langgraph_chat_service_replays_preserved_fact_source_and_kind_from_runtime_evidence() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
    evidence = EvidencePayload(
        records=(
            EvidenceRecord(
                record_id="evidence-fx-1",
                kind="metric",
                label="FX USD_HKD",
                summary="Live FX quote",
                value=7.8361,
                confidence=1.0,
                provenance_ids=("prov-market-fx-1",),
                metadata={
                    "display_value": "7.836100",
                    "unit": "rate",
                    "source": "scout",
                    "fact_kind": "metric",
                    "fact_scope": "external_market",
                    "tool_name": "market_fx_rates",
                    "field_path": "rates.USD_HKD",
                    "url": "https://example.com/fx/usd-hkd",
                    "display_order": 1,
                },
            ),
        ),
        provenance=(
            ProvenanceRecord(
                provenance_id="prov-market-fx-1",
                source_kind="market",
                title="FX USD_HKD",
                locator=ProvenanceLocator(
                    uri="https://example.com/fx/usd-hkd",
                    path="rates.USD_HKD",
                    record_key="usd-hkd",
                ),
                metadata={},
            ),
        ),
    )
    runtime = _FakeRuntimeService(
        lambda request: [
            GraphStreamUpdate(
                events=(
                    RunStartedEvent(
                        run_id=request.run_id,
                        sequence=0,
                        graph="vestry_langgraph",
                        input=request.query,
                        thread_id=request.thread_id,
                    ),
                ),
            ),
            GraphStreamUpdate(
                events=(
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=1,
                        output=RunOutput(
                            answer=AnswerPayload(
                                format="markdown",
                                text="USD/HKD is stable.",
                            ),
                            evidence=evidence,
                            duration_ms=120,
                        ),
                    ),
                ),
                result=_completed_result(
                    request,
                    answer_text="USD/HKD is stable.",
                    evidence=evidence,
                ),
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    _ = [
        event
        async for event in service.stream(
            query="Show me FX context",
            session_id="sess-market-kind",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        )
    ]

    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.facts is not None
    assert stored.facts[0]["source"] == "scout"
    assert stored.facts[0]["kind"] == "metric"
    assert stored.facts[0]["fact_scope"] == "external_market"
    assert stored.facts[0]["tool_name"] == "market_fx_rates"
    assert stored.facts[0]["url"] == "https://example.com/fx/usd-hkd"


def test_upsert_fact_row_preserves_fact_identity_fields_when_duplicate_rows_arrive() -> None:
    from vestry.runtime.chat_service import _upsert_fact_row

    exact = {
        "id": "fact-1",
        "source": "scout",
        "kind": "metric",
        "label": "FX USD_HKD",
        "numeric_value": 7.8361,
        "display_value": "7.836100",
        "unit": "rate",
        "currency": None,
        "query_timestamp": "2026-03-31T00:38:00Z",
        "tool_name": "market_fx_rates",
        "api_endpoint": None,
        "field_path": "rates.USD_HKD",
        "raw_fields": None,
        "url": "https://example.com/fx/usd-hkd",
        "calculation_method": None,
        "confidence": 1.0,
        "fact_scope": "external_market",
        "group": None,
        "display_order": 1,
    }
    weaker = {
        **exact,
        "source": "quant",
        "kind": "price",
        "fact_scope": "derived",
        "tool_name": None,
        "url": None,
    }

    merged = _upsert_fact_row([exact], weaker)

    assert merged == [
        {
            **exact,
            "source": "scout",
            "kind": "metric",
            "fact_scope": "external_market",
            "tool_name": "market_fx_rates",
            "url": "https://example.com/fx/usd-hkd",
        }
    ]


def test_agents_analyze_sse_route_streams_runtime_events_from_chat_service() -> None:
    class _FakeChatService:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def stream(
            self,
            *,
            query: str,
            session_id: str,
            provider: str | None,
            provider_model: str | None,
            actor: str,
        ):
            self.calls.append(
                {
                    "query": query,
                    "session_id": session_id,
                    "provider": provider,
                    "provider_model": provider_model,
                    "actor": actor,
                }
            )
            yield RunStartedEvent(
                run_id="run_route_1",
                sequence=0,
                graph="vestry_langgraph",
                input=query,
                thread_id=session_id,
            )
            yield AnswerDeltaEvent(
                run_id="run_route_1",
                sequence=1,
                delta="Runway remains healthy.",
            )
            yield RunCompletedEvent(
                run_id="run_route_1",
                sequence=2,
                output=RunOutput(
                    answer=AnswerPayload(
                        format="markdown",
                        text="Runway remains healthy.",
                    ),
                    evidence=EvidencePayload(),
                    duration_ms=120,
                ),
            )

    chat_service = _FakeChatService()
    app = _agents_app()
    app.dependency_overrides[get_langgraph_chat_service] = lambda: chat_service
    client = TestClient(app)

    response = client.post(
        "/agents/analyze/sse",
        json={
            "query": "How is my runway?",
            "session_id": "sess-route-1",
            "provider": "xai",
            "provider_model": "grok-4-mini",
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    frames = _parse_sse_stream(response.text)
    assert [event for event, _payload in frames] == [
        "run_started",
        "answer_delta",
        "run_completed",
    ]
    assert frames[0][1]["event"] == "run_started"
    assert frames[1][1]["delta"] == "Runway remains healthy."
    assert frames[2][1]["output"]["answer"]["text"] == "Runway remains healthy."
    assert chat_service.calls == [
        {
            "query": "How is my runway?",
            "session_id": "sess-route-1",
            "provider": "xai",
            "provider_model": "grok-4-mini",
            "actor": "dev-token",
        }
    ]


def test_agents_analyze_sse_route_streams_run_failed_terminal_events() -> None:
    class _FakeChatService:
        async def stream(
            self,
            *,
            query: str,
            session_id: str,
            provider: str | None,
            provider_model: str | None,
            actor: str,
        ):
            yield RunStartedEvent(
                run_id="run_route_fail_1",
                sequence=0,
                graph="vestry_langgraph",
                input=query,
                thread_id=session_id,
            )
            yield RunFailedEvent(
                run_id="run_route_fail_1",
                sequence=1,
                error=RunError(
                    code="GRAPH_RUNTIME_FAILED",
                    message="Provider is unavailable.",
                    retryable=False,
                ),
            )

    app = _agents_app()
    app.dependency_overrides[get_langgraph_chat_service] = lambda: _FakeChatService()
    client = TestClient(app)

    response = client.post(
        "/agents/analyze/sse",
        json={
            "query": "How is my runway?",
            "session_id": "sess-route-fail-1",
            "provider": "xai",
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    frames = _parse_sse_stream(response.text)
    assert [event for event, _payload in frames] == [
        "run_started",
        "run_failed",
    ]
    assert frames[1][1] == {
        "event": "run_failed",
        "run_id": "run_route_fail_1",
        "sequence": 1,
        "error": {
            "code": "GRAPH_RUNTIME_FAILED",
            "message": "Provider is unavailable.",
            "retryable": False,
            "details": {},
        },
    }


def test_agents_analyze_sse_rejects_legacy_model_lanes_and_deepseek() -> None:
    app = _agents_app()
    app.dependency_overrides[get_langgraph_chat_service] = lambda: SimpleNamespace()
    client = TestClient(app)

    legacy_model_response = client.post(
        "/agents/analyze/sse",
        json={"query": "How is my runway?", "model": "reasoning"},
        headers={"Authorization": "Bearer dev-token"},
    )
    assert legacy_model_response.status_code == 422

    deepseek_response = client.post(
        "/agents/analyze/sse",
        json={"query": "How is my runway?", "provider": "deepseek"},
        headers={"Authorization": "Bearer dev-token"},
    )
    assert deepseek_response.status_code == 422


def test_agents_analyze_sse_defaults_to_supported_xai_provider_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FakeChatService:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def stream(
            self,
            *,
            query: str,
            session_id: str,
            provider: str | None,
            provider_model: str | None,
            actor: str,
        ):
            self.calls.append(
                {
                    "query": query,
                    "session_id": session_id,
                    "provider": provider,
                    "provider_model": provider_model,
                    "actor": actor,
                }
            )
            yield RunStartedEvent(
                run_id="run_route_default",
                sequence=0,
                graph="vestry_langgraph",
                input=query,
                thread_id=session_id,
            )

    monkeypatch.setattr(agents.settings, "llm_provider", "deepseek")
    monkeypatch.setattr(agents.settings, "xai_reasoning_model", "grok-runtime-default")

    chat_service = _FakeChatService()
    app = _agents_app()
    app.dependency_overrides[get_langgraph_chat_service] = lambda: chat_service
    client = TestClient(app)

    response = client.post(
        "/agents/analyze/sse",
        json={
            "query": "How is my runway?",
            "session_id": "sess-route-default",
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert chat_service.calls == [
        {
            "query": "How is my runway?",
            "session_id": "sess-route-default",
            "provider": "xai",
            "provider_model": "grok-runtime-default",
            "actor": "dev-token",
        }
    ]


def test_agents_analyze_sse_treats_null_provider_as_xai_and_keeps_model_override() -> None:
    class _FakeChatService:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def stream(
            self,
            *,
            query: str,
            session_id: str,
            provider: str | None,
            provider_model: str | None,
            actor: str,
        ):
            self.calls.append(
                {
                    "query": query,
                    "session_id": session_id,
                    "provider": provider,
                    "provider_model": provider_model,
                    "actor": actor,
                }
            )
            yield RunStartedEvent(
                run_id="run_route_default_null",
                sequence=0,
                graph="vestry_langgraph",
                input=query,
                thread_id=session_id,
            )

    chat_service = _FakeChatService()
    app = _agents_app()
    app.dependency_overrides[get_langgraph_chat_service] = lambda: chat_service
    client = TestClient(app)

    response = client.post(
        "/agents/analyze/sse",
        json={
            "query": "How is my runway?",
            "session_id": "sess-route-default-null",
            "provider": None,
            "provider_model": "grok-explicit-override",
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert chat_service.calls == [
        {
            "query": "How is my runway?",
            "session_id": "sess-route-default-null",
            "provider": "xai",
            "provider_model": "grok-explicit-override",
            "actor": "dev-token",
        }
    ]


def test_agents_provider_endpoint_uses_provider_model_semantics() -> None:
    client = TestClient(_agents_app())

    response = client.post(
        "/agents/provider",
        json={"provider": "gemini", "provider_model": "gemini-2.5-pro"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "provider": "gemini",
        "provider_model": "gemini-2.5-pro",
        "status": "ok",
    }

    unsupported_provider_response = client.post(
        "/agents/provider",
        json={"provider": "deepseek"},
        headers={"Authorization": "Bearer dev-token"},
    )
    assert unsupported_provider_response.status_code == 422


def test_agents_provider_endpoint_defaults_to_supported_xai_when_provider_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agents.settings, "llm_provider", "deepseek")
    monkeypatch.setattr(agents.settings, "xai_reasoning_model", "grok-runtime-default")

    client = TestClient(_agents_app())
    response = client.post(
        "/agents/provider",
        json={},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "provider": "xai",
        "provider_model": "grok-runtime-default",
        "status": "ok",
    }


def test_agents_provider_endpoint_treats_null_provider_as_xai_and_keeps_model_override() -> None:
    client = TestClient(_agents_app())
    response = client.post(
        "/agents/provider",
        json={
            "provider": None,
            "provider_model": "grok-explicit-override",
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "provider": "xai",
        "provider_model": "grok-explicit-override",
        "status": "ok",
    }
