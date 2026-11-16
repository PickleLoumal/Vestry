from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
    tool_pool_request_payload,
)
from vestry.runtime import (
    AnswerDocumentEvent,
    RunStartedEvent,
    ToolPermissionRequestEvent,
    WorkActivityEvent,
)
from vestry.runtime.contracts import RunCompletedEvent, RunOutput
from vestry.runtime.durable_intent import NullDurableIntentCheckpointStore
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.execution import compile_tool_snapshot_for_turn
from vestry.runtime.loop.models import TurnOutcome, TurnRoute, TurnStatus
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.permission_session import PermissionSession
from vestry.runtime.turn_coordinator import TurnCoordinator


class _RouteLoop:
    def __init__(self, route: TurnRoute) -> None:
        self.route = route
        self.requests = []

    async def execute(
        self,
        request,
        *,
        emitter,
        emit_started: bool,
        pending_input_source=None,
    ):
        del pending_input_source
        assert emit_started is False
        self.requests.append(request)
        emitter.emit(
            WorkActivityEvent,
            node="admission",
            item_id=f"work:{request.run_id}:matching-capabilities",
            activity_key="matching_capabilities",
            status="completed",
            metadata={"route": self.route.value},
        )
        answer = AnswerAttributor.compile(
            raw_markdown="完成。",
            evidence=AttributionRun.open(
                run_id=request.run_id,
                session_id=request.session_id or request.run_id,
            ).freeze(),
        )
        output = RunOutput(
            document=answer.document,
            attribution=answer.attribution,
            duration_ms=1,
        )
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
            document=answer.document,
            attribution=answer.attribution,
            final_response_identity=final_identity,
        )
        emitter.emit(
            RunCompletedEvent,
            node="finalize",
            output=output,
            final_response_identity=final_identity,
        )
        return TurnOutcome(
            request=request,
            provider=None,
            status=TurnStatus.COMPLETED,
            events=emitter.events,
            output=output,
            final_response_identity=final_identity,
        )

    def has_shadow_evaluation(self, _outcome) -> bool:
        return False


@pytest.fixture(autouse=True)
def _turn_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="Asia/Hong_Kong"),
    )


async def _collect(
    coordinator: TurnCoordinator,
    **overrides,
):
    kwargs = {
        "query": "你好",
        "session_id": "session-1",
        "provider": "glm",
        "provider_model": "glm-5.2",
        "actor": "user-1",
        "_run_id": "run-1",
    }
    kwargs.update(overrides)
    return [event async for event in coordinator.stream(**kwargs)]


@pytest.mark.asyncio
async def test_new_turn_has_one_owner_and_one_started_event() -> None:
    coordinator = TurnCoordinator(
        loop=_RouteLoop(TurnRoute.AGENTIC),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )

    events = await _collect(coordinator)

    assert sum(isinstance(event, RunStartedEvent) for event in events) == 1
    assert [event.sequence for event in events] == list(range(len(events)))
    assert events[-1].event == "run_completed"


@pytest.mark.asyncio
async def test_resumed_intent_continues_sequence_without_restarting_run() -> None:
    coordinator = TurnCoordinator(
        loop=_RouteLoop(TurnRoute.AGENTIC),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )

    events = await _collect(
        coordinator,
        _sequence_start=9,
        _intent_resume={"restart_from_admission": True},
        _runtime_metadata={
            "turn_resume_schema_version": 2,
            "business_date": "2026-08-05",
            "timezone": "Asia/Shanghai",
        },
    )

    assert not any(isinstance(event, RunStartedEvent) for event in events)
    assert [event.sequence for event in events] == list(range(9, 9 + len(events)))
    assert events[-1].event == "run_completed"


@pytest.mark.asyncio
async def test_preparation_failure_uses_same_emitter_terminal() -> None:
    coordinator = TurnCoordinator(
        loop=_RouteLoop(TurnRoute.AGENTIC),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    coordinator._load_model_preferences = AsyncMock(  # type: ignore[method-assign]
        side_effect=RuntimeError("preparation unavailable")
    )

    events = await _collect(coordinator)

    assert [event.event for event in events] == ["run_started", "run_failed"]
    assert [event.sequence for event in events] == [0, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "route", [TurnRoute.DIRECT, TurnRoute.AGENTIC],
)
async def test_titles_cover_successful_routes_without_legacy_memory_jobs(
    route: TurnRoute,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator = TurnCoordinator(
        loop=_RouteLoop(route),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    title_prepare = AsyncMock(return_value=True)
    dispatch = AsyncMock()
    monkeypatch.setattr(
        coordinator,
        "_prepare_session_title_generation",
        title_prepare,
    )
    monkeypatch.setattr(
        coordinator,
        "_dispatch_post_terminal_jobs",
        dispatch,
    )

    events = await _collect(coordinator, query="hello")

    assert events[-1].event == "run_completed"
    title_prepare.assert_awaited_once()
    dispatch.assert_awaited_once()
    assert dispatch.await_args.kwargs["plans"] == ()


@pytest.mark.asyncio
async def test_post_terminal_llms_do_not_run_when_interaction_persistence_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator = TurnCoordinator(
        loop=_RouteLoop(TurnRoute.AGENTIC),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    title_prepare = AsyncMock(return_value=True)
    dispatch = AsyncMock()
    monkeypatch.setattr(
        coordinator,
        "_persist_interaction",
        AsyncMock(return_value=Mock(persisted=False, interaction=None)),
    )
    monkeypatch.setattr(
        coordinator,
        "_prepare_session_title_generation",
        title_prepare,
    )
    monkeypatch.setattr(
        coordinator,
        "_dispatch_post_terminal_jobs",
        dispatch,
    )

    events = await _collect(coordinator, query="检查我的现金流")

    assert events[-1].event == "run_completed"
    title_prepare.assert_awaited_once()
    dispatch.assert_awaited_once()
    assert dispatch.await_args.kwargs["plans"] == ()


@pytest.mark.asyncio
async def test_title_is_scheduled_before_history_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator = TurnCoordinator(
        loop=_RouteLoop(TurnRoute.AGENTIC),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    order: list[str] = []

    async def _schedule(**_kwargs) -> bool:
        order.append("schedule")
        return True

    async def _persist(*_args, **_kwargs):
        order.append("persist")
        return Mock(persisted=True, interaction=None)

    async def _dispatch(**_kwargs) -> None:
        order.append("dispatch")

    monkeypatch.setattr(coordinator, "_schedule_session_title_generation", _schedule)
    monkeypatch.setattr(coordinator, "_persist_interaction", _persist)
    monkeypatch.setattr(coordinator, "_dispatch_post_terminal_jobs", _dispatch)

    events = await _collect(coordinator, query="分析我的年度预算")

    assert events[-1].event == "run_completed"
    assert order == ["schedule", "persist", "dispatch"]


@pytest.mark.asyncio
async def test_next_permission_checkpoint_commits_before_publication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order: list[str] = []
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="session-permission",
            actor="user-1",
            call_id="call-first",
            wire_tool_name="first_write",
            effective_tool_name="first_write",
            tool_ref="first_write@1",
            tool_snapshot_id=f"sha256:{'0' * 64}",
            tool_pool_request=tool_pool_request_payload(
                ToolPoolRequest(provider="glm", model="glm-5.2")
            ),
            arguments={"value": 1},
            previous_response_id="response-1",
            provider="glm",
            provider_model="glm-5.2",
            deferred_calls=(
                PendingToolInvocation(
                    index=1,
                    call_id="call-second",
                    wire_tool_name="second_write",
                    effective_tool_name="second_write",
                    tool_ref="second_write@1",
                    arguments={"value": 2},
                ),
            ),
            attribution_snapshot=AttributionRun.open(
                run_id="run-permission",
                session_id="session-permission",
            )
            .freeze()
            .model_dump(mode="json"),
            original_query="执行两项操作",
            run_id="run-permission",
            runtime_metadata={
                "turn_resume_schema_version": 2,
                "business_date": "2026-08-05",
                "timezone": "Asia/Shanghai",
                "session_id": "session-permission",
                "actor": "user-1",
                "user_id": "user-1",
            },
            loop_state=ResponsesLoopState.create(),
        )
    )

    async def _first_write(arguments):
        return {"ok": True, "value": arguments["value"]}

    async def _second_write(arguments):
        return {"ok": True, "value": arguments["value"]}

    first_def = ToolDef(
        name="first_write",
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        input_schema={
            "type": "object",
            "properties": {"value": {"type": "integer"}},
            "required": ["value"],
            "additionalProperties": False,
        },
        handler=_first_write,
        description_builder="First write",
        semantics=ToolSemanticsSpec(requires_user_interaction=True),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("test", "*", "write"),),
        ),
        display=ToolDisplaySpec(
            user_facing_name="First write",
            capability_kind="action",
        ),
    )
    second_def = ToolDef(
        name="second_write",
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        input_schema={
            "type": "object",
            "properties": {"value": {"type": "integer"}},
            "required": ["value"],
            "additionalProperties": False,
        },
        handler=_second_write,
        description_builder="Second write",
        semantics=ToolSemanticsSpec(requires_user_interaction=True),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("test", "*", "write"),),
        ),
        display=ToolDisplaySpec(
            user_facing_name="Second write",
            capability_kind="action",
        ),
    )
    registry = compile_tool_execution_snapshot(
        ToolRegistry((first_def, second_def)),
        ToolPoolRequest(provider="glm", model="glm-5.2"),
    )
    pending = permission_store.get(
        session_id="session-permission",
        call_id="call-first",
        actor="user-1",
    )
    resumed_registry = compile_tool_snapshot_for_turn(
        registry,
        request_metadata=pending.runtime_metadata or {},
    )
    permission_store.put(
        replace(
            pending,
            tool_snapshot_id=resumed_registry.snapshot_id,
            tool_pool_request=tool_pool_request_payload(resumed_registry.request),
        )
    )

    async def _persist_tool_continuation(**_kwargs) -> None:
        order.append("checkpoint")

    async def _complete_tool_continuation(**_kwargs) -> bool:
        order.append("complete_previous")
        return True

    async def _claim_tool_continuation(**_kwargs):
        pending = permission_store.get(
            session_id="session-permission",
            call_id="call-first",
            actor="user-1",
        )
        return {
            **PermissionSession.serialize_pending(pending),
            "resolution": {"approved": True, "answers": None},
        }

    memory = Mock()
    memory.get_user_model_preferences = AsyncMock(return_value={})
    memory.persist_tool_continuation = AsyncMock(side_effect=_persist_tool_continuation)
    memory.complete_tool_continuation = AsyncMock(
        side_effect=_complete_tool_continuation
    )
    memory.claim_tool_continuation = AsyncMock(side_effect=_claim_tool_continuation)
    memory.release_tool_continuation = AsyncMock(return_value=True)
    memory.store_interaction = AsyncMock()
    del memory.retrieve_latest_digest_for_session
    del memory.retrieve_session_history

    original_emit = RunEventEmitter.emit

    def _record_emit(self, event_class, /, **payload):
        if event_class is ToolPermissionRequestEvent:
            order.append("publish")
        return original_emit(self, event_class, **payload)

    monkeypatch.setattr(RunEventEmitter, "emit", _record_emit)
    coordinator = TurnCoordinator(
        loop=_RouteLoop(TurnRoute.AGENTIC),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request: registry,
        intent_checkpoint_store=NullDurableIntentCheckpointStore(),
    )

    claim = await coordinator.claim_tool_permission_continuation(
        session_id="session-permission",
        call_id="call-first",
        actor="user-1",
        user_id="user-1",
    )
    assert claim is not None
    events = [
        event
        async for event in coordinator.resolve_tool_permission_stream(
            session_id="session-permission",
            call_id="call-first",
            approved=True,
            actor="user-1",
            _intent_lease_id=claim.lease_id,
            _intent_frontier_index=7,
            _sequence_start=4,
        )
    ]

    assert [event.event for event in events] == [
        "tool_permission_resolved",
        "tool_call",
        "tool_result",
        "tool_permission_request",
    ]
    assert [event.sequence for event in events] == [4, 5, 6, 7]
    assert order == ["checkpoint", "complete_previous", "publish"]
