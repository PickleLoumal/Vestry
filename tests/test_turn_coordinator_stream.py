from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.attribution.contracts import (
    AnswerDocument,
    AttributionGraphSnapshot,
    ParagraphBlock,
    TextInline,
)
from vestry.orchestrator.tool_outcome import ToolOutcome
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers import agents
from vestry.runtime import (
    AnswerDocumentEvent,
    ArtifactPayload,
    RunError,
    RunFailedEvent,
    RunStartedEvent,
    ToolPermissionRequestEvent,
    ToolResultEvent,
)
from vestry.runtime.contracts import RunCompletedEvent, RunOutput
from vestry.runtime.json_types import freeze_json_object, thaw_json_value
from vestry.runtime.loop.engine import VestryLoop
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import TurnOutcome, TurnRequest, TurnStatus
from vestry.runtime.providers.contracts import (
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)
from vestry.runtime.turn_coordinator import (
    InteractionPersistenceReceipt,
    TurnCoordinator,
    _artifacts_from_events,
)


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
    request: TurnRequest,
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
                inlines=(TextInline(node_id=f"text-{request.run_id}", text=text),),
            ),
        ),
        plain_text=text,
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id=f"graph-{request.run_id}",
        run_id=request.run_id,
        session_id=request.session_id or request.run_id,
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


def _completed_outcome(
    request: TurnRequest,
    emitter: RunEventEmitter,
    *,
    output: RunOutput | None = None,
) -> TurnOutcome:
    terminal_output = output or _output(request)
    final_identity = {
        "response_id": None,
        "item_id": f"{request.run_id}:assistant",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }
    emitter.emit(
        AnswerDocumentEvent,
        node="finalize",
        document=terminal_output.document,
        attribution=terminal_output.attribution,
        final_response_identity=final_identity,
    )
    emitter.emit(
        RunCompletedEvent,
        node="finalize",
        output=terminal_output,
        final_response_identity=final_identity,
    )
    return TurnOutcome(
        request=request,
        provider=_resolved_provider(),
        status=TurnStatus.COMPLETED,
        events=emitter.events,
        output=terminal_output,
        final_response_identity=final_identity,
    )


def _failed_outcome(
    request: TurnRequest,
    emitter: RunEventEmitter,
    *,
    message: str,
) -> TurnOutcome:
    error = RunError(
        code="TURN_PROVIDER_FAILED",
        message=message,
        retryable=False,
    )
    emitter.emit(RunFailedEvent, node="provider", error=error)
    return TurnOutcome(
        request=request,
        provider=_resolved_provider(),
        status=TurnStatus.FAILED,
        events=emitter.events,
        error=error,
    )


class _FakeLoop(VestryLoop):
    def __init__(self, build_outcome):
        self._build_outcome = build_outcome
        self.requests: list[TurnRequest] = []
        self._shadow_evaluation_runner = None

    async def execute(
        self,
        request: TurnRequest,
        *,
        emitter: RunEventEmitter,
        emit_started: bool,
        pending_input_source=None,
    ) -> TurnOutcome:
        assert emit_started is False
        assert pending_input_source is None
        self.requests.append(request)
        return self._build_outcome(request, emitter)


@pytest.mark.asyncio
@pytest.mark.parametrize("work", ["provider", "tool"])
@pytest.mark.parametrize("stalled_cleanup", [False, True])
async def test_stop_cancels_work_and_joins_before_consumer_finishes(
    work, stalled_cleanup
):
    from tests.orchestrator.test_tool_scheduler import _buffered_call
    from vestry.orchestrator.tool_policy import PermissionDecision
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.orchestrator.tool_scheduler import ToolSchedulerV2

    started = asyncio.Event()
    stopped = asyncio.Event()
    owned_tasks = []
    cancellations = 0

    async def pending_work(*_args, **_kwargs):
        nonlocal cancellations
        owned_tasks.append(asyncio.current_task())
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancellations += 1
            if stalled_cleanup:
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancellations += 1
                    raise
            raise
        finally:
            stopped.set()

    class PendingLoop(_FakeLoop):
        async def execute(self, request, **_kwargs):
            owned_tasks.append(asyncio.current_task())
            if work == "provider":
                await pending_work()
            else:
                scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
                await scheduler.execute_turn(
                    (
                        _buffered_call(
                            index=0,
                            call_id="pending-tool",
                            tool_name="pending_read",
                            handler=pending_work,
                            permission=PermissionDecision.allow(),
                        ),
                    ),
                    session_id=request.session_id,
                )
            raise AssertionError("Stopped work must not complete successfully")

    coordinator = TurnCoordinator(
        loop=PendingLoop(_completed_outcome),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    observed = []

    async def consume():
        async for event in coordinator.stream(
            query="Run pending work",
            session_id="stop-test",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        ):
            observed.append(event)

    consumer = asyncio.create_task(consume())
    try:
        await asyncio.wait_for(started.wait(), 2)
        consumer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(consumer, 2)
        assert stopped.is_set()
        assert all(task.done() for task in owned_tasks)
        assert cancellations == (2 if stalled_cleanup else 1)
        assert not any(isinstance(event, RunCompletedEvent) for event in observed)
    finally:
        consumer.cancel()
        await asyncio.gather(consumer, return_exceptions=True)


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
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        _provider_credentials,
    )


@pytest.mark.asyncio
async def test_turn_prepares_workspace_skills_before_installing_scope(monkeypatch):
    prepared = []

    async def prepare_skills(actor, base, *, scope_id):
        prepared.append((actor, base, scope_id))

    def skill_registry(actor, base, *, scope_id):
        assert prepared == [(actor, base, scope_id)]
        return base

    platform = SimpleNamespace(
        prepare_skills=AsyncMock(side_effect=prepare_skills),
        skill_registry=skill_registry,
    )
    monkeypatch.setattr(
        "vestry.plugins.platform.runtime.get_plugin_platform", lambda: platform
    )
    coordinator = TurnCoordinator(
        loop=_FakeLoop(_completed_outcome),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    events = [
        event
        async for event in coordinator.stream(
            query="Read workspace context",
            session_id="workspace-chat",
            provider="xai",
            provider_model="grok-test",
            actor="alice",
            active_ledger_id="workspace-1",
        )
    ]
    assert any(isinstance(event, RunCompletedEvent) for event in events)
    platform.prepare_skills.assert_awaited_once()
    assert prepared[0][0] == "alice"
    assert prepared[0][2] == "workspace-1"


@pytest.mark.asyncio
async def test_turn_coordinator_persists_only_typed_answer_and_attribution() -> None:
    memory = SimpleNamespace(
        register_session=AsyncMock(), store_interaction_history=AsyncMock()
    )

    def _build(
        request: TurnRequest,
        emitter: RunEventEmitter,
    ) -> TurnOutcome:
        artifact = ArtifactPayload(
            schema_version=2,
            artifact_id="analysis-table",
            kind="table",
            name="analysis-table.json",
            mime="application/json",
            sha256="5021a18642f0f17c1bfce9b758550e34b4cc89b286b179e6dd71a5a4d6194c95",
            byte_length=24,
            content={"kind": "inline", "data": {"columns": [], "rows": []}},
            source_ids=(),
            evidence_ids=(),
            derivation_ids=(),
        )
        output = _output(request, text="Your typed answer.", artifacts=(artifact,))
        emitter.emit(
            ToolResultEvent,
            node="tools",
            call_id="call-context",
            tool_name="context_preflight",
            status="success",
            summary="Context ready.",
            outcome=ToolOutcome.succeeded_result(
                tool_name="context_preflight", output={}
            ).audit_record(),
            artifacts=(artifact,),
            duration_ms=4,
        )
        emitter.emit(
            ToolPermissionRequestEvent,
            node="tools",
            call_id="call-proposal",
            tool_name="propose_transaction",
            arguments={"amount": 88.2},
            reason="Approval required.",
            matched_rule="requires-user-interaction",
        )
        return _completed_outcome(request, emitter, output=output)

    coordinator = TurnCoordinator(
        loop=_FakeLoop(_build),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,
    )
    events = [
        event
        async for event in coordinator.stream(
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
    stored = memory.store_interaction_history.await_args.args[0]
    assert stored.document is not None
    assert stored.attribution is not None
    assert stored.response_summary == "Your typed answer."
    assert stored.output_schema == "attributed_answer_v3"
    assert stored.tools_used == ["context_preflight"]
    assert stored.interaction_metadata["artifacts"][0]["artifact_id"] == (
        "analysis-table"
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


def test_turn_coordinator_rejects_conflicting_artifacts_before_persistence() -> None:
    request = TurnRequest(
        run_id="run-conflicting-artifact-history",
        query="Show the analysis.",
        provider=ProviderName.XAI,
        session_id="sess-conflicting-artifact-history",
    )
    emitter = RunEventEmitter(run_id=request.run_id)
    artifact = ArtifactPayload(
        schema_version=2,
        artifact_id="analysis-table",
        kind="table",
        name="analysis-table.json",
        mime="application/json",
        sha256="5021a18642f0f17c1bfce9b758550e34b4cc89b286b179e6dd71a5a4d6194c95",
        byte_length=24,
        content={"kind": "inline", "data": {"columns": [], "rows": []}},
        source_ids=(),
        evidence_ids=(),
        derivation_ids=(),
    )
    emitter.emit(
        ToolResultEvent,
        node="tools",
        call_id="call-analysis",
        tool_name="analysis_exec",
        status="success",
        outcome=ToolOutcome.succeeded_result(
            tool_name="analysis_exec", output={}
        ).audit_record(),
        artifacts=(artifact,),
    )
    output = _output(
        request,
        text="Your typed answer.",
        artifacts=(artifact.model_copy(update={"name": "different-name.json"}),),
    )
    result = _completed_outcome(request, emitter, output=output)

    with pytest.raises(ValueError, match="conflicting artifact payloads"):
        _artifacts_from_events(emitter.events, result)


@pytest.mark.asyncio
async def test_completion_is_persisted_before_consumer_closes_at_terminal() -> None:
    memory = SimpleNamespace(
        register_session=AsyncMock(), store_interaction_history=AsyncMock()
    )
    coordinator = TurnCoordinator(
        loop=_FakeLoop(_completed_outcome),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,
    )
    stream = coordinator.stream(
        query="Record dinner",
        session_id="sess-terminal-close",
        provider="xai",
        provider_model="grok-test",
        actor="dev-token",
    )
    async for event in stream:
        if isinstance(event, RunCompletedEvent):
            memory.store_interaction_history.assert_awaited_once()
            stored = memory.store_interaction_history.await_args.args[0]
            assert stored.success
            assert stored.document == event.output.document
            assert stored.attribution == event.output.attribution
            break
    await stream.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("repair_error", [None, OSError("history store unavailable")])
async def test_pending_history_row_does_not_count_as_completed_persistence(
    repair_error, monkeypatch
) -> None:
    log = Mock()
    monkeypatch.setattr("vestry.runtime.turn_coordinator.logger", log)
    memory = SimpleNamespace(
        has_completed_interaction=AsyncMock(return_value=False),
        recover_completed_interaction_from_events=AsyncMock(side_effect=repair_error),
    )
    coordinator = TurnCoordinator(
        loop=_FakeLoop(_completed_outcome),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,
    )
    persisted = await coordinator.ensure_completed_interaction_persisted(
        session_id="session",
        interaction_id="turn",
        user_id="owner",
    )
    assert persisted is (repair_error is None)
    assert log.exception.call_count == int(repair_error is not None)
    memory.recover_completed_interaction_from_events.assert_awaited_once_with(
        session_id="session",
        interaction_id="turn",
        user_id="owner",
    )


@pytest.mark.asyncio
async def test_turn_coordinator_persists_failure_terminal_without_answer() -> None:
    memory = SimpleNamespace(
        register_session=AsyncMock(), store_interaction_history=AsyncMock()
    )
    loop = _FakeLoop(
        lambda request, emitter: _failed_outcome(
            request,
            emitter,
            message="Provider unavailable.",
        )
    )
    coordinator = TurnCoordinator(
        loop=loop,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,
    )

    events = [
        event
        async for event in coordinator.stream(
            query="Question",
            session_id="sess-failed",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
        )
    ]

    assert events[-1].event == "run_failed"
    assert sum(event.event == "run_started" for event in events) == 1
    assert sum(event.event in {"run_completed", "run_failed"} for event in events) == 1
    assert [event.sequence for event in events] == list(range(len(events)))
    stored = memory.store_interaction_history.await_args.args[0]
    assert stored.success is False
    assert stored.document is None
    assert stored.attribution is None
    assert stored.response_summary == "Run failed: Provider unavailable."


@pytest.mark.asyncio
async def test_turn_coordinator_preserves_request_metadata() -> None:
    loop = _FakeLoop(_completed_outcome)
    coordinator = TurnCoordinator(
        loop=loop,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=None,
    )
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
        async for event in coordinator.stream(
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

    metadata = loop.requests[0].metadata
    assert metadata["current_route"] == "/budgets/2026-04"
    assert metadata["active_ledger_id"] == "demo"
    assert metadata["session_id"] == "sess-context"
    assert metadata["actor"] == "dev-token"
    assert metadata["web_search_enabled"] is True
    assert thaw_json_value(metadata["mentions"]) == [
        {**mentions[0], "is_system": False}
    ]
    assert thaw_json_value(metadata["mentioned_account_ids"]) == [
        "11111111-1111-4111-8111-111111111111"
    ]


@pytest.mark.asyncio
async def test_turn_coordinator_thaws_automation_metadata_for_admission() -> None:
    coordinator = TurnCoordinator(
        loop=_FakeLoop(_completed_outcome),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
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

    stream = coordinator.stream(
        query="生成每日财务简报。",
        session_id="automation-session",
        provider="xai",
        provider_model="grok-test",
        actor="tenant-1",
        _runtime_metadata=frozen_metadata,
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
async def test_turn_coordinator_omits_blank_route_metadata() -> None:
    loop = _FakeLoop(_completed_outcome)
    coordinator = TurnCoordinator(
        loop=loop,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=None,
    )

    _ = [
        event
        async for event in coordinator.stream(
            query="Generic question",
            session_id="sess-context-blank",
            provider="xai",
            provider_model="grok-test",
            actor="dev-token",
            current_route="   ",
            active_ledger_id=None,
        )
    ]

    assert "current_route" not in loop.requests[0].metadata
    assert "active_ledger_id" not in loop.requests[0].metadata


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


def test_agents_provider_endpoint_uses_provider_model_semantics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agents.settings, "deepseek_model", "deepseek-runtime-default")
    client = TestClient(_agents_app())

    response = client.post(
        "/agents/provider",
        json={"provider": "gemini", "provider_model": "gemini-2.5-pro"},
        headers={"Authorization": "Bearer dev-token"},
    )
    deepseek_default = client.post(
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
    assert deepseek_default.status_code == 200
    assert deepseek_default.json() == {
        "provider": "deepseek",
        "provider_model": "deepseek-runtime-default",
        "status": "ok",
    }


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


@pytest.mark.asyncio
@pytest.mark.parametrize("write_succeeds", [True, False])
async def test_completed_history_receipt_is_available_at_terminal(write_succeeds):
    memory = SimpleNamespace(
        register_session=AsyncMock(),
        retrieve_session_tool_runtime_states=AsyncMock(return_value=[]),
        store_interaction_history=AsyncMock(
            side_effect=None if write_succeeds else RuntimeError("write unavailable")
        ),
    )
    coordinator = TurnCoordinator(
        loop=_FakeLoop(_completed_outcome),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,
    )
    receipt = InteractionPersistenceReceipt()
    stream = coordinator.stream(
        query="Record dinner",
        session_id="sess-receipt",
        provider="openai",
        provider_model="test-model",
        actor="dev-token",
        _persistence_receipt=receipt,
    )
    terminal_seen = False
    async for event in stream:
        if isinstance(event, RunCompletedEvent):
            terminal_seen = True
            assert receipt.persisted is write_succeeds
            memory.store_interaction_history.assert_awaited_once()
    assert terminal_seen


@pytest.mark.asyncio
async def test_completed_history_confirmation_uses_status_projection():
    memory = SimpleNamespace(
        has_completed_interaction=AsyncMock(return_value=True),
        get_interaction=AsyncMock(side_effect=AssertionError("full answer read")),
        recover_completed_interaction_from_events=AsyncMock(),
    )
    coordinator = TurnCoordinator(
        loop=_FakeLoop(_completed_outcome),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,
    )
    assert await coordinator.ensure_completed_interaction_persisted(
        session_id="session", interaction_id="turn", user_id="owner"
    )
    memory.get_interaction.assert_not_called()
    memory.recover_completed_interaction_from_events.assert_not_awaited()
