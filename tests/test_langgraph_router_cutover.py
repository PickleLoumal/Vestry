from __future__ import annotations

import json
from pathlib import Path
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
    thaw_json_value,
)
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_langgraph_chat_service
from vestry.presentation.routers import agents
from vestry.presentation.schemas.streaming import FactRow
from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    ArtifactPayload,
    EvidencePayload,
    EvidenceRecord,
    ProvenanceLocator,
    ProvenanceRecord,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RunStartedEvent,
    ToolPermissionRequestEvent,
    ToolResultEvent,
    VerificationEvent,
    VerifiedClaim,
)
from vestry.runtime.chat_service import LangGraphChatService
from vestry.runtime.graph_service import GraphStreamUpdate


def _agents_app() -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id="dev-token",  # type: ignore[arg-type]
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=True,
    )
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
    context: dict[str, object] | None = None,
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
        context=context or {},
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
                    ToolPermissionRequestEvent(
                        run_id=request.run_id,
                        sequence=3,
                        call_id="call-ask-1",
                        tool_name="propose_transaction",
                        arguments={"amount": 88.2},
                        reason="Approval required.",
                        matched_rule="requires-user-interaction",
                    ),
                ),
            ),
            GraphStreamUpdate(
                events=(
                    VerificationEvent(
                        run_id=request.run_id,
                        sequence=4,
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
                        sequence=5,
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
        "tool_permission_request",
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
    assert stored.tool_permissions == [
        {
            "call_id": "call-ask-1",
            "tool_name": "propose_transaction",
            "arguments": {"amount": 88.2},
            "decision": "ask",
            "status": "pending",
            "reason": "Approval required.",
            "matched_rule": "requires-user-interaction",
        }
    ]
    assert stored.interaction_kind == "chat_turn"
    assert stored.interaction_metadata == {"user_id": "dev-token"}
    assert stored.thinking_steps is not None
    assert stored.thinking_steps[0]["event"] == "run_started"
    assert stored.thinking_steps[-1]["event"] == "run_completed"


@pytest.mark.asyncio
async def test_langgraph_chat_service_persists_tool_runtime_state_when_present() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
    runtime_state = {
        "discovered_tool_names": [],
        "permission_overrides": {},
        "content_replacements": [
            {
                "call_id": "call-heavy-1",
                "tool_name": "quant_deep_scan",
                "persisted": True,
                "original_char_count": 16384,
                "model_char_count": 384,
                "reference_id": "tr_123",
                "replacement_reason": "persist_above_chars",
            }
        ],
        "tool_result_refs": [
            {
                "reference_id": "tr_123",
                "session_id": "sess-1",
                "tool_name": "quant_deep_scan",
                "call_id": "call-heavy-1",
                "path": "/tmp/tool-results/tr_123.json",
                "content_hash": "abc123",
                "size_bytes": 2048,
                "created_at": "2026-03-31T00:00:00+00:00",
                "summary": "Heavy ledger export",
                "preview": {
                    "summary": "Heavy ledger export",
                    "key_metrics": {"metrics.runway_months": 7.5},
                },
                "reference_kind": "json_ref",
                "fetch_tool_name": "tool_result_fetch",
            }
        ],
    }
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
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=1,
                        output=RunOutput(
                            answer=AnswerPayload(
                                format="markdown",
                                text="Runway remains healthy.",
                            ),
                            duration_ms=120,
                        ),
                    ),
                ),
                result=_completed_result(
                    request,
                    answer_text="Runway remains healthy.",
                    context={"tool_runtime_state": runtime_state},
                ),
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    _ = [
        event
        async for event in service.stream(
            query="How is my runway?",
            session_id="sess-1",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        )
    ]

    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.interaction_metadata == {
        "user_id": "dev-token",
        "tool_runtime_state": runtime_state,
    }


@pytest.mark.asyncio
async def test_langgraph_chat_service_restores_tool_runtime_state_from_session_history() -> None:
    runtime_state = {
        "discovered_tool_names": ["risk_optimize_allocation"],
        "permission_overrides": {},
        "content_replacements": [],
        "tool_result_refs": [],
    }
    memory = SimpleNamespace(
        store_interaction=AsyncMock(),
        retrieve_session_history=AsyncMock(
            return_value=[
                SimpleNamespace(
                    interaction_metadata={"tool_runtime_state": runtime_state},
                )
            ]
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
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=1,
                        output=RunOutput(
                            answer=AnswerPayload(
                                format="markdown",
                                text="Deferred tool state restored.",
                            ),
                            duration_ms=25,
                        ),
                    ),
                ),
                result=_completed_result(
                    request,
                    answer_text="Deferred tool state restored.",
                ),
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    _ = [
        event
        async for event in service.stream(
            query="Can you optimize my allocation?",
            session_id="sess-restore-1",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        )
    ]

    restored_state = runtime.requests[0].metadata["tool_runtime_state"]
    assert tuple(restored_state["discovered_tool_names"]) == ("risk_optimize_allocation",)
    assert dict(restored_state["permission_overrides"]) == {}
    assert tuple(restored_state["content_replacements"]) == ()
    assert tuple(restored_state["tool_result_refs"]) == ()


@pytest.mark.asyncio
async def test_langgraph_chat_service_merges_tool_runtime_state_across_recent_history() -> None:
    older_runtime_state = {
        "discovered_tool_names": ["risk_optimize_allocation"],
        "permission_overrides": {},
        "content_replacements": [],
        "tool_result_refs": [],
    }
    newer_runtime_state = {
        "discovered_tool_names": [],
        "permission_overrides": {},
        "content_replacements": [
            {
                "call_id": "call_search_1",
                "tool_name": "tool_search",
                "persisted": False,
                "original_char_count": 120,
                "model_char_count": 120,
                "reference_id": None,
                "replacement_reason": None,
            }
        ],
        "tool_result_refs": [],
    }
    memory = SimpleNamespace(
        store_interaction=AsyncMock(),
        retrieve_session_history=AsyncMock(
            return_value=[
                SimpleNamespace(
                    interaction_metadata={"tool_runtime_state": newer_runtime_state},
                ),
                SimpleNamespace(
                    interaction_metadata={"tool_runtime_state": older_runtime_state},
                ),
            ]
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
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=1,
                        output=RunOutput(
                            answer=AnswerPayload(
                                format="markdown",
                                text="Merged tool runtime state restored.",
                            ),
                            duration_ms=25,
                        ),
                    ),
                ),
                result=_completed_result(
                    request,
                    answer_text="Merged tool runtime state restored.",
                ),
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    _ = [
        event
        async for event in service.stream(
            query="Can you optimize my allocation?",
            session_id="sess-restore-merge-1",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        )
    ]

    restored_state = runtime.requests[0].metadata["tool_runtime_state"]
    assert tuple(restored_state["discovered_tool_names"]) == ("risk_optimize_allocation",)
    assert len(tuple(restored_state["content_replacements"])) == 1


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
async def test_langgraph_chat_service_persists_permission_wait_turns_for_history() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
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
                    ToolPermissionRequestEvent(
                        run_id=request.run_id,
                        sequence=1,
                        call_id="call-ask-1",
                        tool_name="ask_user_question",
                        arguments={"questions": []},
                        reason="Need budget assumptions.",
                        matched_rule="requires-user-interaction",
                    ),
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=2,
                        output=RunOutput(
                            answer=AnswerPayload(
                                format="markdown",
                                text="Please review and approve the pending request before we continue.",
                            ),
                            duration_ms=80,
                        ),
                    ),
                ),
                result=_completed_result(
                    request,
                    answer_text="Please review and approve the pending request before we continue.",
                ),
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    events = [
        event
        async for event in service.stream(
            query="Plan my trip",
            session_id="sess-permission",
            provider="gemini",
            provider_model="gemini-test",
            actor="dev-token",
        )
    ]

    assert [event.event for event in events] == [
        "run_started",
        "tool_permission_request",
        "run_completed",
    ]
    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.session_id == "sess-permission"
    assert stored.query == "Plan my trip"
    assert stored.success is True
    assert stored.interaction_kind == "chat_turn"
    assert stored.tool_permissions == [
        {
            "call_id": "call-ask-1",
            "tool_name": "ask_user_question",
            "arguments": {"questions": []},
            "decision": "ask",
            "status": "pending",
            "reason": "Need budget assumptions.",
            "matched_rule": "requires-user-interaction",
        }
    ]
    assert stored.interaction_metadata == {"user_id": "dev-token"}


@pytest.mark.asyncio
async def test_langgraph_chat_service_stores_artifacts_in_history_metadata() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
    artifact = ArtifactPayload(
        artifact_id="travel_table",
        kind="table",
        title="Travel budget affordability",
        mime_type="application/vnd.vestry.table+json",
        data={
            "columns": [{"key": "label", "label": "方案"}],
            "rows": [{"scenario_id": "user_budget", "label": "用户预算"}],
        },
        provenance_ids=(),
        metadata={"inline": True},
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
                    ToolResultEvent(
                        run_id=request.run_id,
                        sequence=1,
                        call_id="call-table",
                        tool_name="travel_budget_affordability_table",
                        status="success",
                        summary="Built table.",
                        provenance=(),
                        evidence=(),
                        artifacts=(artifact,),
                        duration_ms=42,
                    ),
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=2,
                        output=RunOutput(
                            answer=AnswerPayload(
                                format="markdown",
                                text="Intro.\n\n{{ARTIFACT:travel_table}}\n\nDone.",
                            ),
                            artifacts=(artifact,),
                            duration_ms=80,
                        ),
                    ),
                ),
                result=_completed_result(
                    request,
                    answer_text="Intro.\n\n{{ARTIFACT:travel_table}}\n\nDone.",
                ),
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    _ = [
        event
        async for event in service.stream(
            query="Plan my trip",
            session_id="sess-artifact",
            provider="gemini",
            provider_model="gemini-test",
            actor="dev-token",
        )
    ]

    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.interaction_metadata["artifacts"] == [artifact.model_dump(mode="json")]
    assert stored.interaction_metadata["user_id"] == "dev-token"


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
            current_route: str | None = None,
            active_ledger_id: str | None = None,
            enable_web_search: bool = False,
            expected_active_tip_interaction_id: str | None = None,
            mentions: list[dict[str, object]] | None = None,
            **_extra: object,
        ):
            self.calls.append(
                {
                    "query": query,
                    "session_id": session_id,
                    "provider": provider,
                    "provider_model": provider_model,
                    "actor": actor,
                    "current_route": current_route,
                    "active_ledger_id": active_ledger_id,
                    "enable_web_search": enable_web_search,
                    "expected_active_tip_interaction_id": expected_active_tip_interaction_id,
                    "mentions": mentions,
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
            "current_route": None,
            "active_ledger_id": None,
            "enable_web_search": False,
            "expected_active_tip_interaction_id": None,
            "mentions": [],
        }
    ]


def test_agents_analyze_sse_forwards_current_route_and_active_ledger_id() -> None:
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
            current_route: str | None = None,
            active_ledger_id: str | None = None,
            enable_web_search: bool = False,
            expected_active_tip_interaction_id: str | None = None,
            mentions: list[dict[str, object]] | None = None,
            **_extra: object,
        ):
            self.calls.append(
                {
                    "query": query,
                    "session_id": session_id,
                    "provider": provider,
                    "provider_model": provider_model,
                    "actor": actor,
                    "current_route": current_route,
                    "active_ledger_id": active_ledger_id,
                    "enable_web_search": enable_web_search,
                    "expected_active_tip_interaction_id": expected_active_tip_interaction_id,
                    "mentions": mentions,
                }
            )
            yield RunStartedEvent(
                run_id="run_route_with_ctx",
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
            "query": "Travel budget for May?",
            "session_id": "sess-route-ctx",
            "provider": "xai",
            "provider_model": "grok-4-mini",
            "current_route": "/budgets/2026-04",
            "active_ledger_id": "demo",
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert chat_service.calls == [
        {
            "query": "Travel budget for May?",
            "session_id": "sess-route-ctx",
            "provider": "xai",
            "provider_model": "grok-4-mini",
            "actor": "dev-token",
            "current_route": "/budgets/2026-04",
            "active_ledger_id": "demo",
            "enable_web_search": False,
            "expected_active_tip_interaction_id": None,
            "mentions": [],
        }
    ]


def test_agents_analyze_sse_forwards_chat_mentions() -> None:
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
            current_route: str | None = None,
            active_ledger_id: str | None = None,
            enable_web_search: bool = False,
            expected_active_tip_interaction_id: str | None = None,
            mentions: list[dict[str, object]] | None = None,
            **_extra: object,
        ):
            self.calls.append(
                {
                    "query": query,
                    "session_id": session_id,
                    "provider": provider,
                    "provider_model": provider_model,
                    "actor": actor,
                    "current_route": current_route,
                    "active_ledger_id": active_ledger_id,
                    "enable_web_search": enable_web_search,
                    "expected_active_tip_interaction_id": expected_active_tip_interaction_id,
                    "mentions": mentions,
                }
            )
            yield RunStartedEvent(
                run_id="run_route_mentions",
                sequence=0,
                graph="vestry_langgraph",
                input=query,
                thread_id=session_id,
            )

    chat_service = _FakeChatService()
    app = _agents_app()
    app.dependency_overrides[get_langgraph_chat_service] = lambda: chat_service
    client = TestClient(app)

    mention = {
        "type": "account",
        "id": "11111111-1111-4111-8111-111111111111",
        "label_snapshot": "HSBC One",
        "account_type": "asset",
        "subtype": "checking",
        "currency_code": "HKD",
    }
    response = client.post(
        "/agents/analyze/sse",
        json={
            "query": "Review @HSBC One spending",
            "session_id": "sess-route-mentions",
            "provider": "xai",
            "mentions": [mention],
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert chat_service.calls == [
        {
            "query": "Review @HSBC One spending",
            "session_id": "sess-route-mentions",
            "provider": "xai",
            "provider_model": "grok-4.3-latest",
            "actor": "dev-token",
            "current_route": None,
            "active_ledger_id": None,
            "enable_web_search": False,
            "expected_active_tip_interaction_id": None,
            "mentions": [mention],
        }
    ]


def test_agents_analyze_sse_forwards_manual_web_search_toggle() -> None:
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
            current_route: str | None = None,
            active_ledger_id: str | None = None,
            enable_web_search: bool = False,
            expected_active_tip_interaction_id: str | None = None,
            mentions: list[dict[str, object]] | None = None,
            **_extra: object,
        ):
            self.calls.append(
                {
                    "query": query,
                    "session_id": session_id,
                    "provider": provider,
                    "provider_model": provider_model,
                    "actor": actor,
                    "current_route": current_route,
                    "active_ledger_id": active_ledger_id,
                    "enable_web_search": enable_web_search,
                    "expected_active_tip_interaction_id": expected_active_tip_interaction_id,
                    "mentions": mentions,
                }
            )
            yield RunStartedEvent(
                run_id="run_route_web",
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
            "query": "Search current Tokyo hotel prices",
            "session_id": "sess-web-toggle",
            "provider": "gemini",
            "provider_model": "gemini-3-flash-preview",
            "enable_web_search": True,
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert chat_service.calls == [
        {
            "query": "Search current Tokyo hotel prices",
            "session_id": "sess-web-toggle",
            "provider": "gemini",
            "provider_model": "gemini-3-flash-preview",
            "actor": "dev-token",
            "current_route": None,
            "active_ledger_id": None,
            "enable_web_search": True,
            "expected_active_tip_interaction_id": None,
            "mentions": [],
        }
    ]


def test_agents_edit_sse_forwards_expected_active_tip() -> None:
    class _FakeChatService:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def stream_edit(
            self,
            *,
            session_id: str,
            interaction_id: str,
            query: str,
            provider: str | None,
            provider_model: str | None,
            actor: str,
            current_route: str | None = None,
            active_ledger_id: str | None = None,
            enable_web_search: bool = False,
            mentions: list[dict[str, object]] | None = None,
            expected_active_tip_interaction_id: str | None = None,
            **_extra: object,
        ):
            self.calls.append(
                {
                    "session_id": session_id,
                    "interaction_id": interaction_id,
                    "query": query,
                    "provider": provider,
                    "provider_model": provider_model,
                    "actor": actor,
                    "current_route": current_route,
                    "active_ledger_id": active_ledger_id,
                    "enable_web_search": enable_web_search,
                    "mentions": mentions,
                    "expected_active_tip_interaction_id": expected_active_tip_interaction_id,
                }
            )
            yield RunStartedEvent(
                run_id="run_edit_route",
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
        "/agents/sessions/session-1/interactions/turn-1/edit/sse",
        json={
            "query": "Edited question",
            "provider": "xai",
            "provider_model": "grok-4-mini",
            "expected_active_tip_interaction_id": "turn-2",
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert chat_service.calls == [
        {
            "session_id": "session-1",
            "interaction_id": "turn-1",
            "query": "Edited question",
            "provider": "xai",
            "provider_model": "grok-4-mini",
            "actor": "dev-token",
            "current_route": None,
            "active_ledger_id": None,
            "enable_web_search": False,
            "mentions": [],
            "expected_active_tip_interaction_id": "turn-2",
        }
    ]


@pytest.mark.asyncio
async def test_langgraph_chat_service_threads_route_and_ledger_into_request_metadata() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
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
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=1,
                        output=RunOutput(
                            answer=AnswerPayload(format="markdown", text="ok"),
                            duration_ms=1,
                        ),
                    ),
                ),
                result=_completed_result(request, answer_text="ok"),
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    _ = [
        event
        async for event in service.stream(
            query="Plan for vacation",
            session_id="sess-ctx-1",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
            current_route="/budgets/2026-04",
            active_ledger_id="demo",
            enable_web_search=True,
        )
    ]

    assert runtime.requests, "runtime.stream was not invoked"
    metadata = runtime.requests[0].metadata
    assert metadata["current_route"] == "/budgets/2026-04"
    assert metadata["active_ledger_id"] == "demo"
    assert metadata["session_id"] == "sess-ctx-1"
    assert metadata["actor"] == "dev-token"
    assert metadata["native_web_search_enabled"] is True


@pytest.mark.asyncio
async def test_langgraph_chat_service_forwards_mention_metadata() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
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
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=1,
                        output=RunOutput(
                            answer=AnswerPayload(format="markdown", text="ok"),
                            duration_ms=1,
                        ),
                    ),
                ),
                result=_completed_result(request, answer_text="ok"),
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    mentions = [
        {
            "type": "account",
            "id": "11111111-1111-4111-8111-111111111111",
            "label_snapshot": "HSBC One",
            "account_type": "asset",
            "subtype": "checking",
            "currency_code": "HKD",
        }
    ]
    _ = [
        event
        async for event in service.stream(
            query="Review @HSBC One spending",
            session_id="sess-mentions-1",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
            mentions=mentions,
        )
    ]

    assert runtime.requests, "runtime.stream was not invoked"
    metadata = runtime.requests[0].metadata
    assert thaw_json_value(metadata["mentions"]) == mentions
    assert thaw_json_value(metadata["mentioned_account_ids"]) == [
        "11111111-1111-4111-8111-111111111111"
    ]
    stored = memory.store_interaction.call_args.args[0]
    assert stored.interaction_metadata == {
        "user_id": "dev-token",
        "mentions": mentions,
    }


@pytest.mark.asyncio
async def test_langgraph_chat_service_omits_route_metadata_when_blank() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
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
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=1,
                        output=RunOutput(
                            answer=AnswerPayload(format="markdown", text="ok"),
                            duration_ms=1,
                        ),
                    ),
                ),
                result=_completed_result(request, answer_text="ok"),
            ),
        ]
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    _ = [
        event
        async for event in service.stream(
            query="Generic question",
            session_id="sess-ctx-blank",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
            current_route="   ",
            active_ledger_id=None,
        )
    ]

    metadata = runtime.requests[0].metadata
    assert "current_route" not in metadata
    assert "active_ledger_id" not in metadata


@pytest.mark.asyncio
async def test_langgraph_chat_service_resolve_tool_permission_persists_resumed_graph_as_chat_turn() -> None:
    from vestry.orchestrator.tool_policy import (
        InMemoryToolPermissionStore,
        PendingToolPermission,
    )
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    original_query = "Can I afford London and Rome for 10 days?"
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-resume-chat-1",
            actor="dev-token",
            call_id="call_question_1",
            tool_name="ask_user_question",
            arguments={"question": "Confirm trip length"},
            previous_response_id="resp_pending_question",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(
                {
                    "type": "function_call_output",
                    "call_id": "call_question_1",
                    "output": json.dumps({"answer": "10 days"}),
                },
            ),
            original_query=original_query,
        )
    )
    fact = FactRow(
        id="q_001",
        label="Liquid assets",
        source="quant",
        kind="metric",
        display_value="HKD 100,000",
        numeric_value=100000,
        unit="HKD",
        query_timestamp="2026-04-30T00:00:00+00:00",
        fact_scope="user_financial",
    )
    runtime = _FakeRuntimeService(
        lambda request: [
            GraphStreamUpdate(
                events=(
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=1,
                        output=RunOutput(
                            answer=AnswerPayload(
                                format="markdown",
                                text="You have {{FACT:q_001}} available.",
                            ),
                            duration_ms=120,
                        ),
                    ),
                ),
                result=_completed_result(
                    request,
                    answer_text="You have {{FACT:q_001}} available.",
                    collected_facts=(fact,),
                ),
            )
        ]
    )
    memory = SimpleNamespace(store_interaction=AsyncMock())
    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=memory,
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: ResponseToolRegistry(
            tools=[],
            custom_tool_handlers={},
            request_ctx=build_langgraph_tool_pool_request(
                provider="xai",
                model="grok-test",
            ),
        ),
        provider_resolver=lambda *, provider, provider_model: ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=_DummyClient(),
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
    )

    events = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-resume-chat-1",
            call_id="call_question_1",
            approved=True,
            actor="dev-token",
        )
    ]

    assert [event.event for event in events] == [
        "tool_permission_resolved",
        "run_completed",
    ]
    assert runtime.requests[0].query == original_query
    assert runtime.requests[0].metadata["user_id"] == "dev-token"
    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.interaction_kind == "chat_turn"
    assert stored.interaction_metadata["user_id"] == "dev-token"
    assert stored.query == original_query
    assert stored.facts == [fact.model_dump(mode="json")]
    assert stored.parts == [
        {"type": "text", "text": "You have "},
        {"type": "ref", "fact_id": "q_001"},
        {"type": "text", "text": " available."},
    ]


@pytest.mark.asyncio
async def test_langgraph_chat_service_resolves_pending_tool_permission_via_previous_response_id() -> None:
    from vestry.infrastructure.clients.responses_types import ResponseCompleted, ResponseTextDelta
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore, PendingToolPermission
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    class _FakeResponsesClient:
        enabled = True

        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []

        async def close(self) -> None:
            return None

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)

            async def _gen():
                yield ResponseTextDelta(text="Transaction recorded.")
                yield ResponseCompleted(
                    response_id="resp_resume_1",
                    usage={
                        "input_tokens": 3,
                        "output_tokens": 4,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                )

            return _gen()

    client = _FakeResponsesClient()
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-1",
            actor="dev-token",
            call_id="call_ask_1",
            tool_name="propose_transaction",
            arguments={"amount": 88.2},
            previous_response_id="resp_pending_1",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(),
        )
    )

    handler_calls: list[dict[str, object]] = []

    async def _proposal_handler(arguments: dict[str, object]) -> dict[str, object]:
        handler_calls.append(arguments)
        return {
            "summary": "Recorded transaction",
            "facts": [],
            "transaction_id": "tx_123",
        }

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {"type": "object", "properties": {"amount": {"type": "number"}}},
                "strict": False,
            }
        ],
        custom_tool_handlers={"propose_transaction": _proposal_handler},
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=_proposal_handler,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(provider="xai", model="grok-test"),
    )
    runtime = _FakeRuntimeService(lambda _request: [])
    memory = SimpleNamespace(store_interaction=AsyncMock())
    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=memory,
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=lambda *, provider, provider_model: ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=client,
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
    )

    events = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-1",
            call_id="call_ask_1",
            approved=True,
            actor="dev-token",
        )
    ]

    assert [event.event for event in events] == [
        "tool_permission_resolved",
        "tool_result",
        "answer_delta",
        "run_completed",
    ]
    assert handler_calls == [{"amount": 88.2}]
    assert client.create_calls[0]["previous_response_id"] == "resp_pending_1"
    assert client.create_calls[0]["input"] == [
        {
            "type": "function_call_output",
            "call_id": "call_ask_1",
            "output": json.dumps(
                {
                    "summary": "Recorded transaction",
                    "facts": [],
                    "transaction_id": "tx_123",
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
    ]
    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.session_id == "sess-1"
    assert stored.response_summary == "Transaction recorded."
    assert stored.markdown == "Transaction recorded."
    assert stored.tools_used == ["propose_transaction"]
    assert stored.interaction_kind == "tool_permission_decision"
    metadata = stored.interaction_metadata
    assert metadata["call_id"] == "call_ask_1"
    assert metadata["tool_name"] == "propose_transaction"
    assert metadata["decision"] == "allow"
    assert metadata["approved"] is True
    assert metadata["reason"] == "User approved the action."
    assert metadata["matched_rule"] == "user-decision"
    assert metadata["user_id"] == "dev-token"
    assert metadata["tool_runtime_state"]["content_replacements"] == [
        {
            "call_id": "call_ask_1",
            "tool_name": "propose_transaction",
            "persisted": False,
            "original_char_count": metadata["tool_runtime_state"]["content_replacements"][0]["original_char_count"],
            "model_char_count": metadata["tool_runtime_state"]["content_replacements"][0]["model_char_count"],
            "reference_id": None,
            "replacement_reason": None,
        }
    ]
    assert stored.tool_permissions == [
        {
            "call_id": "call_ask_1",
            "tool_name": "propose_transaction",
            "arguments": {},
            "decision": "allow",
            "status": "allowed",
            "reason": "User approved the action.",
            "matched_rule": "user-decision",
        }
    ]
    assert stored.thinking_steps is not None
    assert [step["event"] for step in stored.thinking_steps] == [
        "tool_permission_resolved",
        "tool_result",
        "answer_delta",
        "run_completed",
    ]


@pytest.mark.asyncio
async def test_langgraph_chat_service_persists_tool_runtime_state_for_heavy_permission_continuations(
    tmp_path: Path,
) -> None:
    from vestry.infrastructure.clients.responses_types import ResponseCompleted, ResponseTextDelta
    from vestry.orchestrator.tool_contract import ToolDef, ToolResultSpec, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore, PendingToolPermission
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tool_result_store import FileToolResultStore
    from vestry.orchestrator.tools import ResponseToolRegistry

    class _FakeResponsesClient:
        enabled = True

        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []

        async def close(self) -> None:
            return None

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)

            async def _gen():
                yield ResponseTextDelta(text="Heavy result resumed.")
                yield ResponseCompleted(
                    response_id="resp_resume_heavy",
                    usage={
                        "input_tokens": 3,
                        "output_tokens": 4,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                )

            return _gen()

    client = _FakeResponsesClient()
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-1",
            actor="dev-token",
            call_id="call_heavy_1",
            tool_name="propose_transaction",
            arguments={"amount": 88.2},
            previous_response_id="resp_pending_heavy",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(),
        )
    )

    async def _proposal_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Recorded transaction",
            "metrics": {"amount": arguments["amount"], "runway_months": 7.5},
            "rows": [
                {"index": index, "value": f"line-{index:02d}"}
                for index in range(32)
            ],
        }

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {"type": "object", "properties": {"amount": {"type": "number"}}},
                "strict": False,
            }
        ],
        custom_tool_handlers={"propose_transaction": _proposal_handler},
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=_proposal_handler,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
                results=ToolResultSpec(
                    persist_above_chars=120,
                    fetch_tool_name="tool_result_fetch",
                ),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(provider="xai", model="grok-test"),
    )
    memory = SimpleNamespace(store_interaction=AsyncMock())
    tool_result_store = FileToolResultStore(base_dir=tmp_path)
    runtime = _FakeRuntimeService(lambda _request: [])
    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=memory,
        tool_permission_store=permission_store,
        tool_result_store=tool_result_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=lambda *, provider, provider_model: ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=client,
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
    )

    _ = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-1",
            call_id="call_heavy_1",
            approved=True,
            actor="dev-token",
        )
    ]

    assert client.create_calls[0]["previous_response_id"] == "resp_pending_heavy"
    resumed_output = json.loads(client.create_calls[0]["input"][0]["output"])
    assert resumed_output["kind"] == "tool_result_reference"
    assert resumed_output["tool_name"] == "propose_transaction"
    assert resumed_output["fetch_tool"] == "tool_result_fetch"

    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.interaction_kind == "tool_permission_decision"
    assert stored.interaction_metadata is not None
    assert stored.interaction_metadata["call_id"] == "call_heavy_1"
    assert stored.interaction_metadata["tool_runtime_state"]["content_replacements"] == [
        {
            "call_id": "call_heavy_1",
            "tool_name": "propose_transaction",
            "persisted": True,
            "original_char_count": stored.interaction_metadata["tool_runtime_state"]["content_replacements"][0]["original_char_count"],
            "model_char_count": stored.interaction_metadata["tool_runtime_state"]["content_replacements"][0]["model_char_count"],
            "reference_id": resumed_output["reference_id"],
            "replacement_reason": "persist_above_chars",
        }
    ]
    assert stored.interaction_metadata["tool_runtime_state"]["tool_result_refs"][0]["reference_id"] == resumed_output["reference_id"]


@pytest.mark.asyncio
async def test_langgraph_chat_service_resolve_tool_permission_uses_proposal_runtime_context() -> None:
    from vestry.agents.ledger.tools import _current_runtime_context
    from vestry.infrastructure.clients.responses_types import ResponseCompleted, ResponseTextDelta
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore, PendingToolPermission
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    class _FakeResponsesClient:
        enabled = True

        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []

        async def close(self) -> None:
            return None

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)

            async def _gen():
                yield ResponseTextDelta(text="Proposal resumed.")
                yield ResponseCompleted(
                    response_id="resp_resume_context",
                    usage={
                        "input_tokens": 3,
                        "output_tokens": 4,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                )

            return _gen()

    client = _FakeResponsesClient()
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-context-1",
            actor="dev-token",
            call_id="call_context_1",
            tool_name="propose_transaction",
            arguments={"amount": 88.2},
            previous_response_id="resp_pending_context",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(),
        )
    )

    async def _proposal_handler(_arguments: dict[str, object]) -> dict[str, object]:
        runtime_context = _current_runtime_context()
        return {
            "summary": "Recorded transaction",
            "session_id": runtime_context.session_id,
            "actor": runtime_context.actor,
        }

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {"type": "object", "properties": {"amount": {"type": "number"}}},
                "strict": False,
            }
        ],
        custom_tool_handlers={"propose_transaction": _proposal_handler},
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=_proposal_handler,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(provider="xai", model="grok-test"),
    )
    runtime = _FakeRuntimeService(lambda _request: [])
    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=SimpleNamespace(store_interaction=AsyncMock()),
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=lambda *, provider, provider_model: ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=client,
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
    )

    _ = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-context-1",
            call_id="call_context_1",
            approved=True,
            actor="dev-token",
        )
    ]

    resumed_output = json.loads(client.create_calls[0]["input"][0]["output"])
    assert resumed_output == {
        "summary": "Recorded transaction",
        "session_id": "sess-context-1",
        "actor": "dev-token",
    }


@pytest.mark.asyncio
async def test_langgraph_chat_service_resolve_tool_permission_keeps_runtime_metadata_when_provider_flag_is_false() -> None:
    from vestry.infrastructure.clients.responses_types import ResponseCompleted, ResponseTextDelta
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore, PendingToolPermission
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    class _FakeResponsesClient:
        enabled = True

        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []

        async def close(self) -> None:
            return None

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)

            async def _gen():
                yield ResponseTextDelta(text="Metadata preserved.")
                yield ResponseCompleted(
                    response_id="resp_resume_metadata",
                    usage={
                        "input_tokens": 3,
                        "output_tokens": 4,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                )

            return _gen()

    client = _FakeResponsesClient()
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-meta-1",
            actor="dev-token",
            call_id="call_meta_1",
            tool_name="propose_transaction",
            arguments={"amount": 88.2},
            previous_response_id="resp_pending_meta",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(),
        )
    )

    async def _proposal_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Recorded transaction",
            "facts": [],
            "transaction_id": "tx_123",
            "amount": arguments["amount"],
        }

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {"type": "object", "properties": {"amount": {"type": "number"}}},
                "strict": False,
            }
        ],
        custom_tool_handlers={"propose_transaction": _proposal_handler},
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=_proposal_handler,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(provider="xai", model="grok-test"),
    )
    runtime = _FakeRuntimeService(lambda _request: [])
    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=SimpleNamespace(store_interaction=AsyncMock()),
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=lambda *, provider, provider_model: ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=client,
            capabilities=ProviderCapabilities(
                supports_request_metadata=False,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
    )

    _ = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-meta-1",
            call_id="call_meta_1",
            approved=True,
            actor="dev-token",
        )
    ]

    assert client.create_calls[0]["metadata"] == {
        "session_id": "sess-meta-1",
        "actor": "dev-token",
        "user_id": "dev-token",
        "surface": "agents.tool-permissions.resolve.sse",
        "provider": "xai",
    }


@pytest.mark.asyncio
async def test_langgraph_chat_service_resolve_tool_permission_restores_discovered_tools() -> None:
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseTextDelta,
        ResponseToolCall,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore, PendingToolPermission
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    class _FakeResponsesClient:
        enabled = True

        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []
            self._streams = [
                [
                    ResponseToolCall(
                        call_id="call_risk_resume_1",
                        tool_name="risk_optimize_allocation",
                        arguments='{"target_return":0.1}',
                    ),
                    ResponseCompleted(
                        response_id="resp_risk_resume_1",
                        usage={
                            "input_tokens": 4,
                            "output_tokens": 5,
                            "reasoning_tokens": 0,
                        },
                        sources=[],
                    ),
                ],
                [
                    ResponseTextDelta(
                        text="Deferred tool stayed available after approval."
                    ),
                    ResponseCompleted(
                        response_id="resp_risk_resume_2",
                        usage={
                            "input_tokens": 3,
                            "output_tokens": 4,
                            "reasoning_tokens": 0,
                        },
                        sources=[],
                    ),
                ],
            ]

        async def close(self) -> None:
            return None

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)
            events = self._streams.pop(0)

            async def _gen():
                for event in events:
                    yield event

            return _gen()

    client = _FakeResponsesClient()
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-discovered-resume-1",
            actor="dev-token",
            call_id="call_ask_resume_1",
            tool_name="propose_transaction",
            arguments={"amount": 88.2},
            previous_response_id="resp_pending_discovered",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(),
        )
    )

    async def _proposal_handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Recorded transaction"}

    async def _risk_handler(arguments: dict[str, object]) -> dict[str, object]:
        assert arguments == {"target_return": 0.1}
        return {"summary": "Optimized allocation."}

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {
                    "type": "object",
                    "properties": {"amount": {"type": "number"}},
                },
                "strict": False,
            }
        ],
        custom_tool_handlers={
            "propose_transaction": _proposal_handler,
            "risk_optimize_allocation": _risk_handler,
        },
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=_proposal_handler,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
            ToolDef(
                name="risk_optimize_allocation",
                input_schema={
                    "type": "object",
                    "properties": {"target_return": {"type": "number"}},
                    "required": ["target_return"],
                    "additionalProperties": False,
                },
                handler=_risk_handler,
                description_builder="Optimize a portfolio allocation for a target return.",
                semantics=ToolSemanticsSpec(should_defer=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(provider="xai", model="grok-test"),
    )
    memory = SimpleNamespace(
        store_interaction=AsyncMock(),
        retrieve_session_history=AsyncMock(
            return_value=[
                SimpleNamespace(
                    interaction_metadata={
                        "tool_runtime_state": {
                            "discovered_tool_names": ["risk_optimize_allocation"],
                            "permission_overrides": {},
                            "content_replacements": [],
                            "tool_result_refs": [],
                        }
                    }
                )
            ]
        ),
    )
    runtime = _FakeRuntimeService(lambda _request: [])
    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=memory,
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=lambda *, provider, provider_model: ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=client,
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
    )

    _ = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-discovered-resume-1",
            call_id="call_ask_resume_1",
            approved=True,
            actor="dev-token",
        )
    ]

    assert any(
        tool["name"] == "risk_optimize_allocation"
        for tool in client.create_calls[0]["tools"]
    )


@pytest.mark.asyncio
async def test_langgraph_chat_service_resolve_tool_permission_restores_discovered_tools_from_pending_outputs() -> None:
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseTextDelta,
        ResponseToolCall,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore, PendingToolPermission
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    class _FakeResponsesClient:
        enabled = True

        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []
            self._streams = [
                [
                    ResponseToolCall(
                        call_id="call_risk_resume_pending_1",
                        tool_name="risk_optimize_allocation",
                        arguments='{"target_return":0.1}',
                    ),
                    ResponseCompleted(
                        response_id="resp_risk_resume_pending_1",
                        usage={
                            "input_tokens": 4,
                            "output_tokens": 5,
                            "reasoning_tokens": 0,
                        },
                        sources=[],
                    ),
                ],
                [
                    ResponseTextDelta(
                        text="Deferred tool stayed available from pending outputs."
                    ),
                    ResponseCompleted(
                        response_id="resp_risk_resume_pending_2",
                        usage={
                            "input_tokens": 3,
                            "output_tokens": 4,
                            "reasoning_tokens": 0,
                        },
                        sources=[],
                    ),
                ],
            ]

        async def close(self) -> None:
            return None

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)
            events = self._streams.pop(0)

            async def _gen():
                for event in events:
                    yield event

            return _gen()

    client = _FakeResponsesClient()
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-discovered-pending-1",
            actor="dev-token",
            call_id="call_ask_pending_1",
            tool_name="propose_transaction",
            arguments={"amount": 88.2},
            previous_response_id="resp_pending_outputs",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(
                {
                    "type": "function_call_output",
                    "call_id": "call_search_pending_1",
                    "output": json.dumps(
                        {
                            "summary": "Discovered 1 deferred tool.",
                            "discovered_tool_names": ["risk_optimize_allocation"],
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                },
            ),
        )
    )

    async def _proposal_handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Recorded transaction"}

    async def _risk_handler(arguments: dict[str, object]) -> dict[str, object]:
        assert arguments == {"target_return": 0.1}
        return {"summary": "Optimized allocation."}

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {
                    "type": "object",
                    "properties": {"amount": {"type": "number"}},
                },
                "strict": False,
            }
        ],
        custom_tool_handlers={
            "propose_transaction": _proposal_handler,
            "risk_optimize_allocation": _risk_handler,
        },
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=_proposal_handler,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
            ToolDef(
                name="risk_optimize_allocation",
                input_schema={
                    "type": "object",
                    "properties": {"target_return": {"type": "number"}},
                    "required": ["target_return"],
                    "additionalProperties": False,
                },
                handler=_risk_handler,
                description_builder="Optimize a portfolio allocation for a target return.",
                semantics=ToolSemanticsSpec(should_defer=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(provider="xai", model="grok-test"),
    )
    memory = SimpleNamespace(
        store_interaction=AsyncMock(),
        retrieve_session_history=AsyncMock(return_value=[]),
    )
    runtime = _FakeRuntimeService(lambda _request: [])
    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=memory,
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=lambda *, provider, provider_model: ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=client,
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
    )

    _ = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-discovered-pending-1",
            call_id="call_ask_pending_1",
            approved=True,
            actor="dev-token",
        )
    ]

    assert any(
        tool["name"] == "risk_optimize_allocation"
        for tool in client.create_calls[0]["tools"]
    )


@pytest.mark.asyncio
async def test_langgraph_chat_service_resolve_tool_permission_retry_reuses_prepared_output_after_resume_failure() -> None:
    from vestry.infrastructure.clients.responses_types import ResponseCompleted, ResponseTextDelta
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore, PendingToolPermission
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    class _FlakyResponsesClient:
        enabled = True

        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []

        async def close(self) -> None:
            return None

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)
            if len(self.create_calls) == 1:
                raise RuntimeError("transport down")

            async def _gen():
                yield ResponseTextDelta(text="Retry succeeded.")
                yield ResponseCompleted(
                    response_id="resp_retry_ok",
                    usage={
                        "input_tokens": 3,
                        "output_tokens": 4,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                )

            return _gen()

    client = _FlakyResponsesClient()
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-retry-1",
            actor="dev-token",
            call_id="call_retry_1",
            tool_name="propose_transaction",
            arguments={"amount": 88.2},
            previous_response_id="resp_pending_retry",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(),
        )
    )

    handler_calls: list[dict[str, object]] = []

    async def _proposal_handler(arguments: dict[str, object]) -> dict[str, object]:
        handler_calls.append(arguments)
        return {
            "summary": "Recorded transaction",
            "facts": [],
            "transaction_id": "tx_retry_123",
        }

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {"type": "object", "properties": {"amount": {"type": "number"}}},
                "strict": False,
            }
        ],
        custom_tool_handlers={"propose_transaction": _proposal_handler},
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=_proposal_handler,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(provider="xai", model="grok-test"),
    )
    service = LangGraphChatService(
        runtime_service=_FakeRuntimeService(lambda _request: []),
        memory_service=SimpleNamespace(store_interaction=AsyncMock()),
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=lambda *, provider, provider_model: ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=client,
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
    )

    with pytest.raises(RuntimeError, match="transport down"):
        _ = [
            event
            async for event in service.resolve_tool_permission_stream(
                session_id="sess-retry-1",
                call_id="call_retry_1",
                approved=True,
                actor="dev-token",
            )
        ]

    pending = permission_store.get(
        session_id="sess-retry-1",
        call_id="call_retry_1",
        actor="dev-token",
    )
    assert len(pending.prepared_outputs) == 1
    assert handler_calls == [{"amount": 88.2}]

    _ = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-retry-1",
            call_id="call_retry_1",
            approved=True,
            actor="dev-token",
        )
    ]

    assert handler_calls == [{"amount": 88.2}]
    with pytest.raises(KeyError):
        permission_store.get(
            session_id="sess-retry-1",
            call_id="call_retry_1",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_keep_pending_question_after_graph_resume_failure() -> None:
    from vestry.orchestrator.ask_user_question import ask_user_question_handler
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import (
        InMemoryToolPermissionStore,
        PendingToolPermission,
    )
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    questions = [
        {
            "header": "预算目标",
            "question": "您制定这份严格预算的首要目标是什么？",
            "multiSelect": False,
            "options": [
                {
                    "label": "提升储蓄率",
                    "description": "优先积累现金缓冲。",
                },
                {"label": "降低波动性", "description": "让现金流更平稳。"},
            ],
        }
    ]
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-ask-resume-fails-1",
            actor="dev-token",
            call_id="call_ask_budget_1",
            tool_name="ask_user_question",
            arguments={"questions": questions},
            previous_response_id="resp_pending_ask_budget",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(),
        )
    )
    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "ask_user_question",
                "description": "Ask the user a structured clarification question.",
                "parameters": {
                    "type": "object",
                    "properties": {"questions": {"type": "array"}},
                },
                "strict": False,
            }
        ],
        custom_tool_handlers={"ask_user_question": ask_user_question_handler},
        tool_defs=(
            ToolDef(
                name="ask_user_question",
                input_schema={
                    "type": "object",
                    "properties": {"questions": {"type": "array"}},
                },
                handler=ask_user_question_handler,
                description_builder="Ask the user a structured clarification question.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(
            provider="xai",
            model="grok-test",
        ),
    )
    runtime = _FakeRuntimeService(
        lambda request: [
            GraphStreamUpdate(
                events=(
                    RunFailedEvent(
                        run_id=request.run_id,
                        sequence=2,
                        error=RunError(
                            code="GRAPH_RUNTIME_FAILED",
                            message="budget proposal crashed",
                            retryable=True,
                        ),
                    ),
                ),
                result=_failed_result(request, message="budget proposal crashed"),
            )
        ]
    )

    def _resolve_provider(
        *,
        provider: str,
        provider_model: str | None,
    ) -> ResolvedProvider:
        assert provider == "xai"
        return ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=_DummyClient(),
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        )

    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=SimpleNamespace(
            store_interaction=AsyncMock(),
            retrieve_session_history=AsyncMock(return_value=[]),
        ),
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=_resolve_provider,
    )

    events = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-ask-resume-fails-1",
            call_id="call_ask_budget_1",
            approved=True,
            actor="dev-token",
            answers={
                questions[0]["question"]: "提升储蓄率",
            },
        )
    ]

    assert [event.event for event in events] == [
        "tool_permission_resolved",
        "tool_result",
        "run_failed",
    ]
    pending_after_failure = permission_store.get(
        session_id="sess-ask-resume-fails-1",
        call_id="call_ask_budget_1",
        actor="dev-token",
    )
    assert len(pending_after_failure.prepared_outputs) == 1


@pytest.mark.asyncio
async def test_resolve_tool_permission_restores_pending_question_from_history() -> None:
    from vestry.orchestrator.ask_user_question import ask_user_question_handler
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    questions = [
        {
            "header": "预算目标",
            "question": "您制定这份严格预算的首要目标是什么？",
            "multiSelect": False,
            "options": [
                {
                    "label": "提升储蓄率",
                    "description": "优先积累现金缓冲。",
                },
                {"label": "降低波动性", "description": "让现金流更平稳。"},
            ],
        }
    ]
    pending_snapshot = {
        "session_id": "sess-restore-pending-1",
        "actor": "dev-token",
        "call_id": "call_ask_restore_1",
        "tool_name": "ask_user_question",
        "arguments": {"questions": questions},
        "previous_response_id": "resp_pending_restore",
        "provider": "xai",
        "provider_model": "grok-test",
        "prepared_outputs": [],
        "collected_facts": [],
        "original_query": "严格帮我制定预算",
    }

    async def _retrieve_session_history(
        session_id: str,
        limit: int = 10,
        *,
        user_id: str | None = None,
    ) -> list[object]:
        assert session_id == "sess-restore-pending-1"
        assert limit in {10, 25}
        assert user_id == "dev-token"
        return [
            SimpleNamespace(
                interaction_metadata={
                    "pending_tool_permissions": [pending_snapshot],
                }
            )
        ]

    memory = SimpleNamespace(
        store_interaction=AsyncMock(),
        retrieve_session_history=AsyncMock(side_effect=_retrieve_session_history),
    )
    runtime = _FakeRuntimeService(
        lambda request: [
            GraphStreamUpdate(
                events=(
                    RunCompletedEvent(
                        run_id=request.run_id,
                        sequence=2,
                        output=RunOutput(
                            answer=AnswerPayload(
                                format="markdown",
                                text="Budget continued.",
                            ),
                            duration_ms=80,
                        ),
                    ),
                ),
                result=_completed_result(request, answer_text="Budget continued."),
            )
        ]
    )
    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "ask_user_question",
                "description": "Ask the user a structured clarification question.",
                "parameters": {
                    "type": "object",
                    "properties": {"questions": {"type": "array"}},
                },
                "strict": False,
            }
        ],
        custom_tool_handlers={"ask_user_question": ask_user_question_handler},
        tool_defs=(
            ToolDef(
                name="ask_user_question",
                input_schema={
                    "type": "object",
                    "properties": {"questions": {"type": "array"}},
                },
                handler=ask_user_question_handler,
                description_builder="Ask the user a structured clarification question.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(
            provider="xai",
            model="grok-test",
        ),
    )

    def _resolve_provider(
        *,
        provider: str,
        provider_model: str | None,
    ) -> ResolvedProvider:
        assert provider == "xai"
        return ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=_DummyClient(),
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        )

    permission_store = InMemoryToolPermissionStore()
    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=memory,
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=_resolve_provider,
    )

    events = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-restore-pending-1",
            call_id="call_ask_restore_1",
            approved=True,
            actor="dev-token",
            answers={questions[0]["question"]: "提升储蓄率"},
        )
    ]

    assert [event.event for event in events] == [
        "tool_permission_resolved",
        "tool_result",
        "run_completed",
    ]
    assert runtime.requests[0].query == "严格帮我制定预算"
    resume = runtime.requests[0].metadata["tool_permission_resume"]
    assert resume["previous_response_id"] == "resp_pending_restore"
    with pytest.raises(KeyError):
        permission_store.get(
            session_id="sess-restore-pending-1",
            call_id="call_ask_restore_1",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_langgraph_chat_service_resolve_tool_permission_emits_follow_up_permission_request() -> None:
    from vestry.infrastructure.clients.responses_types import ResponseCompleted, ResponseToolCall
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore, PendingToolPermission
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    class _FakeResponsesClient:
        enabled = True

        async def close(self) -> None:
            return None

        async def create(self, **kwargs: object):
            del kwargs

            async def _gen():
                yield ResponseToolCall(
                    call_id="call_follow_up_2",
                    tool_name="propose_budget_plan",
                    arguments=(
                        '{"month":"2026-05","scenarios":[{"title":"Raise cap",'
                        '"total_amount":1200,"allocations":[],"tag_allocations":[]}]}'
                    ),
                )
                yield ResponseCompleted(
                    response_id="resp_follow_up_2",
                    usage={
                        "input_tokens": 3,
                        "output_tokens": 4,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                )

            return _gen()

    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-follow-up-1",
            actor="dev-token",
            call_id="call_follow_up_1",
            tool_name="propose_transaction",
            arguments={"amount": 88.2},
            previous_response_id="resp_pending_follow_up",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(),
        )
    )

    async def _proposal_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Recorded transaction",
            "facts": [],
            "transaction_id": f"tx_{arguments['amount']}",
        }

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {"type": "object", "properties": {"amount": {"type": "number"}}},
                "strict": False,
            },
            {
                "type": "function",
                "name": "propose_budget_plan",
                "description": "Prepare budget plan proposals.",
                "parameters": {"type": "object", "properties": {"month": {"type": "string"}}},
                "strict": False,
            },
        ],
        custom_tool_handlers={
            "propose_transaction": _proposal_handler,
            "propose_budget_plan": _proposal_handler,
        },
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=_proposal_handler,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
            ToolDef(
                name="propose_budget_plan",
                input_schema={"type": "object", "properties": {"month": {"type": "string"}}},
                handler=_proposal_handler,
                description_builder="Prepare budget plan proposals.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(provider="xai", model="grok-test"),
    )
    client = _FakeResponsesClient()
    service = LangGraphChatService(
        runtime_service=_FakeRuntimeService(lambda _request: []),
        memory_service=SimpleNamespace(store_interaction=AsyncMock()),
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=lambda *, provider, provider_model: ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=client,
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
    )

    events = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-follow-up-1",
            call_id="call_follow_up_1",
            approved=True,
            actor="dev-token",
        )
    ]

    assert [event.event for event in events] == [
        "tool_permission_resolved",
        "tool_result",
        "tool_permission_request",
        "answer_delta",
        "run_completed",
    ]
    follow_up_pending = permission_store.get(
        session_id="sess-follow-up-1",
        call_id="call_follow_up_2",
        actor="dev-token",
    )
    assert follow_up_pending.tool_name == "propose_budget_plan"


@pytest.mark.asyncio
async def test_langgraph_chat_service_resolve_ask_user_question_can_emit_follow_up_installment_proposal() -> None:
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseToolCall,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore, PendingToolPermission
    from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    class _FakeResponsesClient:
        enabled = True

        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []

        async def close(self) -> None:
            return None

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)

            async def _gen():
                yield ResponseToolCall(
                    call_id="call_installment_follow_up_2",
                    tool_name="propose_installment",
                    arguments=json.dumps(
                        {
                            "name": "索尼相机分期",
                            "total_amount": 3068.06,
                            "currency": "CNY",
                            "frequency": "monthly",
                            "installments_total": 12,
                            "installment_amount": 255.67,
                            "start_date": "2026-04-08",
                            "account_id": "acct_huabei",
                            "category_id": "cat_shopping",
                            "fee_total": 248.15,
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                )
                yield ResponseCompleted(
                    response_id="resp_installment_follow_up_2",
                    usage={
                        "input_tokens": 8,
                        "output_tokens": 6,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                )

            return _gen()

    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-installment-follow-up-1",
            actor="dev-token",
            call_id="call_installment_ask_1",
            tool_name="ask_user_question",
            arguments={
                "questions": [
                    {
                        "header": "账户",
                        "question": "这个索尼相机分期计划应该关联到哪个账户？",
                        "multiSelect": False,
                        "options": [
                            {"label": "花呗", "description": ""},
                            {"label": "招商银行", "description": ""},
                        ],
                    }
                ]
            },
            previous_response_id="resp_installment_pending_1",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(),
        )
    )

    async def _ask_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {
            "kind": "ask_user_question_result",
            "questions": arguments["questions"],
            "answers": arguments["answers"],
            "summary": "Processed answer",
        }

    async def _proposal_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Installment proposal prepared.", "arguments": arguments}

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "ask_user_question",
                "description": "Ask the user a follow-up question.",
                "parameters": {"type": "object", "properties": {"questions": {"type": "array"}}},
                "strict": False,
            },
            {
                "type": "function",
                "name": "propose_installment",
                "description": "Prepare an installment proposal.",
                "parameters": {"type": "object", "properties": {"name": {"type": "string"}}},
                "strict": False,
            },
        ],
        custom_tool_handlers={
            "ask_user_question": _ask_handler,
            "propose_installment": _proposal_handler,
        },
        tool_defs=(
            ToolDef(
                name="ask_user_question",
                input_schema={"type": "object", "properties": {"questions": {"type": "array"}}},
                handler=_ask_handler,
                description_builder="Ask the user a follow-up question.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
            ToolDef(
                name="propose_installment",
                input_schema={"type": "object", "properties": {"name": {"type": "string"}}},
                handler=_proposal_handler,
                description_builder="Prepare an installment proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(provider="xai", model="grok-test"),
    )
    client = _FakeResponsesClient()
    service = LangGraphChatService(
        runtime_service=_FakeRuntimeService(lambda _request: []),
        memory_service=SimpleNamespace(store_interaction=AsyncMock()),
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        provider_resolver=lambda *, provider, provider_model: ResolvedProvider(
            name=ProviderName.XAI,
            model=provider_model or "grok-test",
            client=client,
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
    )

    events = [
        event
        async for event in service.resolve_tool_permission_stream(
            session_id="sess-installment-follow-up-1",
            call_id="call_installment_ask_1",
            approved=True,
            actor="dev-token",
            answers={"这个索尼相机分期计划应该关联到哪个账户？": "花呗"},
        )
    ]

    assert [event.event for event in events] == [
        "tool_permission_resolved",
        "tool_result",
        "tool_permission_request",
        "answer_delta",
        "run_completed",
    ]
    follow_up_pending = permission_store.get(
        session_id="sess-installment-follow-up-1",
        call_id="call_installment_follow_up_2",
        actor="dev-token",
    )
    assert follow_up_pending.tool_name == "propose_installment"
    assert json.loads(client.create_calls[0]["input"][0]["output"])["answers"] == {
        "这个索尼相机分期计划应该关联到哪个账户？": "花呗"
    }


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
            current_route: str | None = None,
            active_ledger_id: str | None = None,
            enable_web_search: bool = False,
            expected_active_tip_interaction_id: str | None = None,
            mentions: list[dict[str, object]] | None = None,
            **_extra: object,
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
            current_route: str | None = None,
            active_ledger_id: str | None = None,
            enable_web_search: bool = False,
            expected_active_tip_interaction_id: str | None = None,
            mentions: list[dict[str, object]] | None = None,
            **_extra: object,
        ):
            self.calls.append(
                {
                    "query": query,
                    "session_id": session_id,
                    "provider": provider,
                    "provider_model": provider_model,
                    "actor": actor,
                    "current_route": current_route,
                    "active_ledger_id": active_ledger_id,
                    "enable_web_search": enable_web_search,
                    "expected_active_tip_interaction_id": expected_active_tip_interaction_id,
                    "mentions": mentions,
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
            "current_route": None,
            "active_ledger_id": None,
            "enable_web_search": False,
            "expected_active_tip_interaction_id": None,
            "mentions": [],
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
            current_route: str | None = None,
            active_ledger_id: str | None = None,
            enable_web_search: bool = False,
            expected_active_tip_interaction_id: str | None = None,
            mentions: list[dict[str, object]] | None = None,
            **_extra: object,
        ):
            self.calls.append(
                {
                    "query": query,
                    "session_id": session_id,
                    "provider": provider,
                    "provider_model": provider_model,
                    "actor": actor,
                    "current_route": current_route,
                    "active_ledger_id": active_ledger_id,
                    "enable_web_search": enable_web_search,
                    "expected_active_tip_interaction_id": expected_active_tip_interaction_id,
                    "mentions": mentions,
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
            "current_route": None,
            "active_ledger_id": None,
            "enable_web_search": False,
            "expected_active_tip_interaction_id": None,
            "mentions": [],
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
