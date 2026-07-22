from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.attribution.contracts import (
    AnswerDocument,
    AttributionGraphSnapshot,
    ParagraphBlock,
    TextInline,
)
from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
    freeze_json_object,
    thaw_json_value,
)
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers import agents
from vestry.runtime import (
    AnswerDocumentEvent,
    ArtifactPayload,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RunStartedEvent,
    ToolPermissionRequestEvent,
    ToolResultEvent,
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


def _output(
    request: GraphRunRequest,
    *,
    text: str = "Typed answer.",
    artifacts: tuple[ArtifactPayload, ...] = (),
) -> RunOutput:
    document = AnswerDocument.create(
        document_id=f"doc-{request.run_id}",
        revision=1,
        visibility="user",
        blocks=(
            ParagraphBlock(
                block_id=f"block-{request.run_id}",
                inlines=(
                    TextInline(node_id=f"text-{request.run_id}", text=text),
                ),
            ),
        ),
        plain_text=text,
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id=f"graph-{request.run_id}",
        run_id=request.run_id,
        session_id=request.thread_id or request.run_id,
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
    return RunOutput(
        document=document,
        attribution=attribution,
        artifacts=artifacts,
        duration_ms=120,
    )


def _completed_result(
    request: GraphRunRequest,
    *,
    output: RunOutput | None = None,
    context: dict[str, object] | None = None,
    prefix_events: tuple[object, ...] = (),
) -> GraphRunResult:
    terminal_output = output or _output(request)
    answer_event = AnswerDocumentEvent(
        run_id=request.run_id,
        sequence=len(prefix_events),
        document=terminal_output.document,
        attribution=terminal_output.attribution,
    )
    completed_event = RunCompletedEvent(
        run_id=request.run_id,
        sequence=len(prefix_events) + 1,
        output=terminal_output,
    )
    return GraphRunResult(
        request=request,
        provider=_resolved_provider(),
        status=GraphRunStatus.COMPLETED,
        phase_history=(),
        events=(*prefix_events, answer_event, completed_event),
        context=context or {},
        output=terminal_output,
        error=None,
    )


def _failed_result(request: GraphRunRequest, *, message: str) -> GraphRunResult:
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
            RunFailedEvent(run_id=request.run_id, sequence=0, error=error),
        ),
        context={},
        output=None,
        error=error,
    )


class _FakeRuntimeService:
    def __init__(self, build_result):
        self._build_result = build_result
        self.requests: list[GraphRunRequest] = []

    async def stream(self, request: GraphRunRequest):
        self.requests.append(request)
        result = self._build_result(request)
        yield GraphStreamUpdate(events=result.events, result=result)


@pytest.fixture(autouse=True)
def _profile_timezone(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _get_timezone(_self, _user_id: str) -> str:
        return "Asia/Hong_Kong"

    async def _provider_credentials(_actor: str) -> dict[str, str]:
        return {}

    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        _get_timezone,
    )
    monkeypatch.setattr(
        "vestry.runtime.chat_service.load_actor_provider_credentials",
        _provider_credentials,
    )


@pytest.mark.asyncio
async def test_chat_service_persists_only_typed_answer_and_attribution() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())

    def _build(request: GraphRunRequest) -> GraphRunResult:
        artifact = ArtifactPayload(
            artifact_id="travel-table",
            kind="table",
            title="Travel scenarios",
            mime_type="application/vnd.vestry.table+json",
            data={"columns": [], "rows": []},
            source_ids=(),
        )
        output = _output(request, text="Your typed answer.", artifacts=(artifact,))
        prefix = (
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
                call_id="call-context",
                tool_name="context_preflight",
                status="success",
                summary="Context ready.",
                artifacts=(artifact,),
                duration_ms=4,
            ),
            ToolPermissionRequestEvent(
                run_id=request.run_id,
                sequence=2,
                call_id="call-proposal",
                tool_name="propose_transaction",
                arguments={"amount": 88.2},
                reason="Approval required.",
                matched_rule="requires-user-interaction",
            ),
        )
        return _completed_result(request, output=output, prefix_events=prefix)

    service = LangGraphChatService(
        runtime_service=_FakeRuntimeService(_build),
        memory_service=memory,
    )
    events = [
        event
        async for event in service.stream(
            query="How is my runway?",
            session_id="sess-persist",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        )
    ]

    assert [event.event for event in events][-2:] == [
        "answer_document",
        "run_completed",
    ]
    stored = memory.store_interaction.await_args.args[0]
    assert stored.document is not None
    assert stored.attribution is not None
    assert stored.response_summary == "Your typed answer."
    assert stored.output_schema == "attributed_answer_v2"
    assert stored.tools_used == ["context_preflight"]
    assert stored.interaction_metadata["artifacts"][0]["artifact_id"] == (
        "travel-table"
    )
    assert stored.tool_permissions == [
        {
            "call_id": "call-proposal",
            "tool_name": "propose_transaction",
            "arguments": {"amount": 88.2},
            "decision": "ask",
            "status": "pending",
            "reason": "Approval required.",
            "matched_rule": "requires-user-interaction",
        }
    ]
    for removed in (
        "facts",
        "formula_fact_ids",
        "markdown",
        "parts",
        "references",
        "verified_claims",
    ):
        assert not hasattr(stored, removed)


@pytest.mark.asyncio
async def test_chat_service_persists_failures_without_fabricating_an_answer() -> None:
    memory = SimpleNamespace(store_interaction=AsyncMock())
    runtime = _FakeRuntimeService(
        lambda request: _failed_result(request, message="Provider unavailable.")
    )
    service = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    events = [
        event
        async for event in service.stream(
            query="Question",
            session_id="sess-failed",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        )
    ]

    assert [event.event for event in events] == ["run_failed"]
    stored = memory.store_interaction.await_args.args[0]
    assert stored.success is False
    assert stored.document is None
    assert stored.attribution is None
    assert stored.response_summary == "Run failed: Provider unavailable."


@pytest.mark.asyncio
async def test_chat_service_threads_route_mentions_and_ledger_into_metadata() -> None:
    runtime = _FakeRuntimeService(_completed_result)
    service = LangGraphChatService(runtime_service=runtime, memory_service=None)
    mentions = [
        {
            "type": "account",
            "id": "11111111-1111-4111-8111-111111111111",
            "label_snapshot": "HSBC One",
            "account_type": "asset",
            "currency_code": "HKD",
        }
    ]

    _ = [
        event
        async for event in service.stream(
            query="Review @HSBC One spending",
            session_id="sess-context",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
            current_route="/budgets/2026-04",
            active_ledger_id="demo",
            enable_web_search=True,
            mentions=mentions,
        )
    ]

    metadata = runtime.requests[0].metadata
    assert metadata["current_route"] == "/budgets/2026-04"
    assert metadata["active_ledger_id"] == "demo"
    assert metadata["session_id"] == "sess-context"
    assert metadata["actor"] == "dev-token"
    assert metadata["native_web_search_enabled"] is True
    assert thaw_json_value(metadata["mentions"]) == mentions
    assert thaw_json_value(metadata["mentioned_account_ids"]) == [
        "11111111-1111-4111-8111-111111111111"
    ]


@pytest.mark.asyncio
async def test_chat_service_thaws_durable_automation_metadata_for_run_started() -> None:
    service = LangGraphChatService(
        runtime_service=_FakeRuntimeService(_completed_result),
        memory_service=None,
    )
    frozen_metadata = freeze_json_object(
        {
            "automation_skill_ids": [],
            "automation_enabled_tool_names": ["quant_get_balance"],
            "automation_grants": [
                {
                    "tool_name": "quant_get_balance",
                    "resource_scope": {"scope": "user_financial"},
                }
            ],
            "automation_trigger_evidence": [],
        }
    )

    stream = service.stream(
        query="生成每日财务简报。",
        session_id="automation-session",
        provider="xai",
        provider_model="grok-test",
        actor="tenant-1",
        _runtime_metadata=frozen_metadata,
        _intent_resume={"restart_from_admission": True},
    )
    started = await anext(stream)
    await stream.aclose()

    assert isinstance(started, RunStartedEvent)
    assert started.model_dump(mode="json")["metadata"] == {
        "automation_skill_ids": [],
        "automation_enabled_tool_names": ["quant_get_balance"],
        "automation_grants": [
            {
                "tool_name": "quant_get_balance",
                "resource_scope": {"scope": "user_financial"},
            }
        ],
        "automation_trigger_evidence": [],
    }


@pytest.mark.asyncio
async def test_chat_service_omits_blank_route_metadata() -> None:
    runtime = _FakeRuntimeService(_completed_result)
    service = LangGraphChatService(runtime_service=runtime, memory_service=None)

    _ = [
        event
        async for event in service.stream(
            query="Generic question",
            session_id="sess-context-blank",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
            current_route="   ",
            active_ledger_id=None,
        )
    ]

    assert "current_route" not in runtime.requests[0].metadata
    assert "active_ledger_id" not in runtime.requests[0].metadata


def test_agents_analyze_and_edit_sse_routes_are_removed() -> None:
    client = TestClient(_agents_app())

    analyze = client.post(
        "/agents/analyze/sse",
        json={"query": "How is my runway?"},
        headers={"Authorization": "Bearer dev-token"},
    )
    edit = client.post(
        "/agents/sessions/session-1/interactions/turn-1/edit/sse",
        json={"query": "Edited question"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert analyze.status_code == 404
    assert edit.status_code == 404


def test_agents_provider_endpoint_uses_provider_model_semantics() -> None:
    client = TestClient(_agents_app())

    response = client.post(
        "/agents/provider",
        json={"provider": "gemini", "provider_model": "gemini-2.5-pro"},
        headers={"Authorization": "Bearer dev-token"},
    )
    unsupported = client.post(
        "/agents/provider",
        json={"provider": "deepseek"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "provider": "gemini",
        "provider_model": "gemini-2.5-pro",
        "status": "ok",
    }
    assert unsupported.status_code == 422


def test_agents_provider_endpoint_defaults_to_xai(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agents.settings, "llm_provider", "deepseek")
    monkeypatch.setattr(agents.settings, "xai_reasoning_model", "grok-runtime-default")

    response = TestClient(_agents_app()).post(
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


def test_agents_provider_endpoint_keeps_explicit_xai_model_override() -> None:
    response = TestClient(_agents_app()).post(
        "/agents/provider",
        json={"provider": None, "provider_model": "grok-explicit-override"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "provider": "xai",
        "provider_model": "grok-explicit-override",
        "status": "ok",
    }
