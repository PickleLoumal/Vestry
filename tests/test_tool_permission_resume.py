from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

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
from vestry.orchestrator.tool_invocation import resolve_effective_tool_call
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    build_vestry_loop_tool_pool_request,
    compile_tool_execution_snapshot,
    tool_pool_request_payload,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime import (
    RunError,
    RunFailedEvent,
    RunStartedEvent,
)
from vestry.runtime.contracts import RunCompletedEvent, RunOutput
from vestry.runtime.durable_intent import NullDurableIntentCheckpointStore
from vestry.runtime.json_types import thaw_json_value
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.execution import compile_tool_snapshot_for_turn
from vestry.runtime.loop.models import TurnOutcome, TurnRequest, TurnStatus
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.permission_session import PermissionSession
from vestry.runtime.turn_coordinator import (
    TurnCoordinator,
    _merge_discovery_grants_from_prepared_outputs,
)


def test_loop_state_v10_rejects_flat_source_checkpoint_without_dual_read() -> None:
    legacy = ResponsesLoopState.create().model_dump(mode="json")
    legacy["schema_version"] = 9
    legacy["emitted_source_urls"] = ["https://example.com/legacy"]

    with pytest.raises(ValidationError):
        ResponsesLoopState.from_payload(legacy)


async def _claim_lease(
    coordinator: TurnCoordinator,
    *,
    session_id: str,
    call_id: str,
    actor: str = "dev-token",
    user_id: str = "tenant-1",
) -> str:
    claim = await coordinator.claim_tool_permission_continuation(
        session_id=session_id,
        call_id=call_id,
        actor=actor,
        user_id=user_id,
    )
    assert claim is not None
    return claim.lease_id


def _request_payload(provider: str, model: str) -> dict[str, object]:
    return tool_pool_request_payload(
        ToolPoolRequest(
            provider=provider,
            model=model,
            route="vestry_loop",
            mode="chat",
        )
    )


def test_prepared_output_discovery_grants_require_matching_tool_search_call() -> None:
    from vestry.orchestrator.tools.spec import _tool_search_def

    async def handler(arguments: dict[str, object]) -> dict[str, object]:
        return dict(arguments)

    allowed = ToolDef(
        name="market_fx_rates",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(exposure="searchable"),
        display=ToolDisplaySpec(capability_kind="read"),
    )
    forged = ToolDef(
        name="budget_history_read",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=handler,
        description_builder="Read complete-month budget category history.",
        catalog=ToolCatalogSpec(exposure="searchable"),
        display=ToolDisplaySpec(capability_kind="read"),
    )
    direct = ToolDef(
        name="ledger_accounts_read",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=handler,
        description_builder="Read ledger accounts.",
        display=ToolDisplaySpec(capability_kind="read"),
    )
    discovery_registry = ToolRegistry((allowed, forged, direct))
    search = _tool_search_def(handler=handler)
    response_registry = compile_tool_execution_snapshot(
        ToolRegistry((*discovery_registry.tool_defs, search)),
    )

    def raw_grant(tool_def: ToolDef) -> dict[str, str]:
        return {
            "tool_ref": tool_def.tool_ref,
            "schema_digest": tool_def.schema_digest,
            "catalog_revision": discovery_registry.catalog_revision,
            "source": "exact",
        }

    state = ToolRuntimeState()
    _merge_discovery_grants_from_prepared_outputs(
        state,
        (
            {
                "type": "function_call_output",
                "call_id": "direct-call",
                "output": json.dumps(
                    {"discovery_grants": [raw_grant(forged)]},
                    separators=(",", ":"),
                ),
            },
            {
                "type": "function_call_output",
                "call_id": "search-call",
                "output": json.dumps(
                    {
                        "discovery_grants": [raw_grant(allowed)],
                        "catalog_revision": (
                            discovery_registry.discovery_catalog_revision
                        ),
                    },
                    separators=(",", ":"),
                ),
            },
        ),
        loop_state=ResponsesLoopState.create(
            response_items=[
                {
                    "type": "function_call",
                    "call_id": "direct-call",
                    "arguments": "{}",
                    "wire_tool_name": direct.name,
                    "effective_tool_name": direct.name,
                    "tool_ref": direct.tool_ref,
                    "provider_turn": 1,
                },
                {
                    "type": "function_call",
                    "call_id": "search-call",
                    "wire_tool_name": search.name,
                    "effective_tool_name": search.name,
                    "tool_ref": search.tool_ref,
                    "arguments": json.dumps(
                        {"exact": allowed.name},
                        separators=(",", ":"),
                    ),
                    "provider_turn": 2,
                },
            ]
        ),
        tool_registry=response_registry,
    )

    restored = ToolRuntimeState.from_dict(state.to_dict())
    assert restored.capability_grant(forged.tool_ref) is None
    allowed_grant = restored.capability_grant(allowed.tool_ref)
    assert allowed_grant is not None
    assert allowed_grant.discovered_at_turn == 2
    resolved = resolve_effective_tool_call(
        call_id="use-after-permission-resume",
        wire_tool_name=allowed.name,
        wire_arguments={},
        snapshot=response_registry,
        advertised_names=response_registry.prepared_provider_tools(
            restored.discovered_capabilities
        ).function_names,
        runtime_state=restored,
    )
    assert resolved.effective_tool_name == allowed.name


@pytest.mark.asyncio
async def test_permission_resume_rebuilds_current_call_scheduler_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    captured_calls = []
    captured_requests = []

    def runtime_handlers(**kwargs):
        captured_requests.append(kwargs["request_ctx"])
        return build_runtime_tool_handlers(**kwargs)

    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.build_runtime_tool_handlers", runtime_handlers
    )

    class _Scheduler:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def execute_turn(self, calls, **_kwargs: object):
            captured_calls.extend(calls)
            return SimpleNamespace(
                pending_tool_outputs=(),
                pending_permission_requests=(),
                deferred_calls=(),
            )

    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.ToolSchedulerV2",
        _Scheduler,
    )

    async def handler(_arguments: dict[str, object]) -> dict[str, object]:
        raise AssertionError("fake scheduler must not execute the handler")

    tool_def = ToolDef(
        name="ledger_write",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=handler,
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        semantics=ToolSemanticsSpec(
            interrupt_behavior="cancel",
            deadline_seconds=3.5,
        ),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("ledger", "ledger-1", "write"),),
        ),
        display=ToolDisplaySpec(capability_kind="action"),
    )
    snapshot = compile_tool_execution_snapshot(ToolRegistry((tool_def,)))
    pending = SimpleNamespace(
        call_id="provider-call",
        wire_tool_name=tool_def.name,
        effective_tool_name=tool_def.name,
        tool_ref=tool_def.tool_ref,
        arguments={},
        item_id="item-1",
        output_index=0,
        provider_turn=4,
        raw_arguments="{}",
        deferred_calls=(),
    )
    coordinator = TurnCoordinator(
        loop=SimpleNamespace(),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        intent_checkpoint_store=NullDurableIntentCheckpointStore(),
    )

    updates = [
        update
        async for update in coordinator._execute_resumed_tool_call(
            pending=pending,
            tool_registry=snapshot,
            tool_runtime_state=ToolRuntimeState(),
            session_id="session-1",
            answers=None,
            emitter=RunEventEmitter(run_id="run-1"),
            attribution_run=AttributionRun.open(
                run_id="run-1",
                session_id="session-1",
            ),
            intent_actor_id="actor-1",
            intent_user_id="user-1",
            intent_run_id="run-1",
            intent_lease_id="lease-1",
            snapshot_ledger_id="ledger-1",
        )
    ]

    assert len(updates) == 1
    assert len(captured_calls) == 1
    call = captured_calls[0]
    assert call.permission is None
    assert call.resource_claims == (ResourceClaim("ledger", "ledger-1", "write"),)
    assert call.interrupt_behavior == "cancel"
    assert call.deadline_seconds == 3.5
    assert call.tool_def is snapshot.get_tool_def_by_ref(tool_def.tool_ref)
    assert call.tool_def.execution_mode is ExecutionMode.EXTERNAL_WRITE
    assert call.provider_turn == 4
    assert captured_requests == [snapshot.request]


@pytest.mark.asyncio
async def test_permission_registry_awaits_actor_snapshot_extension(monkeypatch):
    from vestry.runtime.loop.context import TurnContextSnapshot

    context = TurnContextSnapshot.from_turn_request(
        TurnRequest(
            run_id="run-1",
            session_id="session-1",
            query="Continue workspace action",
            provider="openai",
            metadata={"actor": "alice", "active_ledger_id": "workspace-1"},
        )
    )
    request = context.tool_pool_request()
    snapshot = compile_tool_execution_snapshot(ToolRegistry(()), request)
    extend_snapshot = AsyncMock(return_value=snapshot)
    monkeypatch.setattr(
        "vestry.plugins.platform.runtime.get_plugin_platform",
        lambda: SimpleNamespace(extend_snapshot=extend_snapshot),
    )
    coordinator = TurnCoordinator(
        loop=SimpleNamespace(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        tool_registry_factory=lambda _request: snapshot,
        intent_checkpoint_store=NullDurableIntentCheckpointStore(),
    )
    result = await coordinator._tool_registry_for_turn(
        context, context.to_metadata(), request_ctx=request
    )
    extend_snapshot.assert_awaited_once_with(
        snapshot, "alice", scope_id="workspace-1"
    )
    assert result.request == request


class _FakeVestryLoop:
    def __init__(self) -> None:
        self.requests: list[TurnRequest] = []
        self.pending_sources = []

    def has_shadow_evaluation(self, _outcome: TurnOutcome) -> bool:
        return False

    async def execute(
        self,
        request: TurnRequest,
        *,
        emitter: RunEventEmitter,
        emit_started: bool,
        pending_input_source=None,
    ) -> TurnOutcome:
        assert emit_started is False
        self.requests.append(request)
        self.pending_sources.append(pending_input_source)
        answer = AnswerAttributor.compile(
            raw_markdown="已保存这条长期记忆。",
            evidence=AttributionRun.open(
                run_id=request.run_id,
                session_id=request.session_id or request.run_id,
            ).freeze(),
        )
        output = RunOutput(
            document=answer.document,
            attribution=answer.attribution,
            duration_ms=80,
        )
        final_identity = {
            "response_id": None,
            "item_id": f"{request.run_id}:assistant",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        }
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


class _FailThenCompleteVestryLoop(_FakeVestryLoop):
    async def execute(
        self,
        request: TurnRequest,
        *,
        emitter: RunEventEmitter,
        emit_started: bool,
        pending_input_source=None,
    ) -> TurnOutcome:
        if not self.requests:
            assert emit_started is False
            self.requests.append(request)
            error = RunError(
                code="RESUME_PROVIDER_UNAVAILABLE",
                message="Provider unavailable during resumed turn.",
                retryable=True,
            )
            emitter.emit(RunFailedEvent, node="finalize", error=error)
            return TurnOutcome(
                request=request,
                provider=None,
                status=TurnStatus.FAILED,
                events=emitter.events,
                error=error,
            )
        return await super().execute(
            request,
            emitter=emitter,
            emit_started=emit_started,
            pending_input_source=pending_input_source,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "contract_change", ["legacy", "unrelated", "pending", "deferred"]
)
async def test_detached_permission_resume_preserves_blockers_and_deferred_calls(
    monkeypatch: pytest.MonkeyPatch,
    contract_change: str,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="Asia/Hong_Kong"),
    )
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-memory-1",
            actor="dev-token",
            call_id="call_remember_1",
            wire_tool_name="remember",
            effective_tool_name="remember",
            tool_ref="remember@1",
            tool_snapshot_id=f"sha256:{'0' * 64}",
            tool_pool_request=_request_payload("glm", "glm-5.2"),
            arguments={
                "memory_type": "financial_state",
                "title": "花呗逾期",
                "body": "花呗到期日为 2026-04-08, 应还 CNY 3,075.66。",
            },
            item_id="fc-remember",
            output_index=0,
            provider_turn=1,
            raw_arguments='{"memory_type":"financial_state"}',
            previous_response_id="resp_pending_memory",
            provider="glm",
            provider_model="glm-5.2",
            continuation_state={
                "schema_version": 1,
                "provider": "glm",
                "messages": [
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_remember_1",
                                "type": "function",
                                "function": {
                                    "name": "remember",
                                    "arguments": ('{"memory_type":"financial_state"}'),
                                },
                            }
                        ],
                    }
                ],
            },
            prepared_outputs=(),
            deferred_calls=(
                PendingToolInvocation(
                    index=1,
                    call_id="call_second_approval",
                    wire_tool_name="second_approval",
                    effective_tool_name="second_approval",
                    tool_ref="second_approval@1",
                    arguments={"amount": 12.5},
                    item_id="fc-second",
                    output_index=1,
                    provider_turn=1,
                    raw_arguments='{"amount":12.5}',
                ),
                PendingToolInvocation(
                    index=2,
                    call_id="call_read_after_remember",
                    wire_tool_name="read_after_remember",
                    effective_tool_name="read_after_remember",
                    tool_ref="read_after_remember@1",
                    arguments={"scope": "memory"},
                    item_id="fc-read",
                    output_index=2,
                    provider_turn=1,
                    raw_arguments='{"scope":"memory"}',
                ),
            ),
            attribution_snapshot=AttributionRun.open(
                run_id="run-original-memory-1",
                session_id="sess-memory-1",
            )
            .freeze()
            .model_dump(mode="json"),
            original_query="记住我的花呗仍逾期",
            run_id="run-original-memory-1",
            runtime_metadata={
                "turn_resume_schema_version": 2,
                "timezone": "Asia/Shanghai",
                "business_date": "2026-08-05",
                "session_id": "sess-memory-1",
                "actor": "dev-token",
                "user_id": "tenant-1",
                "surface": "agents.ws.edit",
                "provider": "glm",
                "provider_model": "glm-5.2",
                "provider_options": {"reasoning_effort": "high"},
                "current_route": "/accounts",
                "active_ledger_id": "ledger-1",
                "mentions": [
                    {
                        "type": "account",
                        "id": "account-1",
                        "label_snapshot": "Checking",
                    }
                ],
                "mentioned_account_ids": ["account-1"],
                "web_search_enabled": True,
                "original_query": "记住我的花呗仍逾期",
                "tool_runtime_state": {
                    "permission_overrides": {"call-existing": "allow"},
                    "invoked_skills": [{"skill_id": "budget-reallocation"}],
                    "active_skills": ["budget-reallocation"],
                },
            },
            loop_state=ResponsesLoopState.create(
                accumulated_usage={
                    "input_tokens": 20,
                    "cached_input_tokens": 0,
                    "output_tokens": 10,
                    "reasoning_tokens": 5,
                },
                executed_tool_call_count=3,
                turn_index=2,
                resolved_max_tool_calls=8,
                response_items=(
                    {
                        "type": "function_call",
                        "call_id": "call_remember_1",
                        "wire_tool_name": "remember",
                        "effective_tool_name": "remember",
                        "tool_ref": "remember@1",
                        "arguments": '{"memory_type":"financial_state"}',
                        "run_id": "run-original-memory-1",
                        "response_id": "resp_pending_memory",
                        "item_id": "fc-remember",
                        "output_index": 0,
                        "provider_turn": 1,
                    },
                    {
                        "type": "function_call",
                        "call_id": "call_second_approval",
                        "wire_tool_name": "second_approval",
                        "effective_tool_name": "second_approval",
                        "tool_ref": "second_approval@1",
                        "arguments": '{"amount":12.5}',
                        "run_id": "run-original-memory-1",
                        "response_id": "resp_pending_memory",
                        "item_id": "fc-second",
                        "output_index": 1,
                        "provider_turn": 1,
                    },
                    {
                        "type": "function_call",
                        "call_id": "call_read_after_remember",
                        "wire_tool_name": "read_after_remember",
                        "effective_tool_name": "read_after_remember",
                        "tool_ref": "read_after_remember@1",
                        "arguments": '{"scope":"memory"}',
                        "run_id": "run-original-memory-1",
                        "response_id": "resp_pending_memory",
                        "item_id": "fc-read",
                        "output_index": 2,
                        "provider_turn": 1,
                    },
                ),
            ).to_payload(),
        )
    )
    remember_calls: list[dict[str, object]] = []
    second_approval_calls: list[dict[str, object]] = []
    read_calls: list[dict[str, object]] = []
    handler_started = asyncio.Event()
    release_handler = asyncio.Event()
    checkpoint_started = asyncio.Event()
    release_checkpoint = asyncio.Event()

    async def remember_handler(arguments: dict[str, object]) -> dict[str, object]:
        remember_calls.append(arguments)
        handler_started.set()
        await release_handler.wait()
        return {
            "ok": True,
            "op": "create",
            "memory_id": "mem-1",
            "memory_type": "financial_state",
            "title": arguments["title"],
            "message": "Updating Memory",
        }

    async def read_after_remember_handler(
        arguments: dict[str, object],
    ) -> dict[str, object]:
        read_calls.append(arguments)
        return {"summary": "Read after remember", "scope": arguments["scope"]}

    async def second_approval_handler(
        arguments: dict[str, object],
    ) -> dict[str, object]:
        second_approval_calls.append(arguments)
        return {"summary": "Second action complete", "amount": arguments["amount"]}

    registry = compile_tool_execution_snapshot(
        ToolRegistry(
            tool_defs=(
                ToolDef(
                    name="remember",
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": True,
                    },
                    handler=remember_handler,
                    description_builder="Save a long-term curated memory.",
                    catalog=ToolCatalogSpec(open_input_schema_paths=("$",)),
                    semantics=ToolSemanticsSpec(requires_user_interaction=True),
                    display=ToolDisplaySpec(
                        user_facing_name="Remember",
                        capability_kind="action",
                        interaction_kind="permission",
                    ),
                ),
                ToolDef(
                    name="second_approval",
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": True,
                    },
                    handler=second_approval_handler,
                    description_builder="Run a second approved action.",
                    catalog=ToolCatalogSpec(open_input_schema_paths=("$",)),
                    semantics=ToolSemanticsSpec(requires_user_interaction=True),
                    display=ToolDisplaySpec(
                        user_facing_name="Second approval",
                        capability_kind="action",
                        interaction_kind="permission",
                    ),
                ),
                ToolDef(
                    name="read_after_remember",
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": True,
                    },
                    handler=read_after_remember_handler,
                    description_builder="Read after remembering.",
                    catalog=ToolCatalogSpec(open_input_schema_paths=("$",)),
                    display=ToolDisplaySpec(capability_kind="read"),
                ),
            )
        ),
        build_vestry_loop_tool_pool_request(provider="glm", model="glm-5.2"),
    )
    pending = permission_store.get(
        session_id="sess-memory-1",
        call_id="call_remember_1",
        actor="dev-token",
    )
    if contract_change != "legacy":
        contracts = {
            ref: registry.get_tool_def_by_ref(ref).contract_digest
            for ref in {
                pending.tool_ref,
                *(call.tool_ref for call in pending.deferred_calls),
            }
        }
        if contract_change in {"pending", "deferred"}:
            ref = (
                pending.tool_ref
                if contract_change == "pending"
                else pending.deferred_calls[0].tool_ref
            )
            contracts[ref] = "sha256:" + "f" * 64
        pending = replace(
            pending,
            runtime_metadata={
                **pending.runtime_metadata,
                "pending_tool_contracts": contracts,
            },
        )
        # Deliberately keep the different whole-catalog snapshot.
        permission_store.put(pending)
    else:
        permission_store.put(replace(pending, tool_snapshot_id=registry.snapshot_id))
    loop = _FakeVestryLoop()

    async def persist_tool_continuation(**_kwargs: object) -> None:
        checkpoint_started.set()
        await release_checkpoint.wait()

    async def claim_tool_continuation(
        *, call_id: str, **_kwargs: object
    ) -> dict[str, object]:
        claimed_pending = permission_store.get(
            session_id="sess-memory-1",
            call_id=call_id,
            actor="dev-token",
        )
        return {
            **PermissionSession.serialize_pending(claimed_pending),
            "resolution": {"approved": True, "answers": None},
        }

    memory = SimpleNamespace(
        get_user_model_preferences=AsyncMock(return_value={}),
        retrieve_latest_digest_for_session=AsyncMock(
            return_value=SimpleNamespace(
                tool_runtime_state={
                    "discovered_capabilities": [],
                    "permission_overrides": {"old-turn-call": "deny"},
                    "invoked_skills": [{"skill_id": "subscription-editor"}],
                    "content_replacements": [],
                    "tool_result_refs": [],
                }
            )
        ),
        retrieve_session_history=AsyncMock(return_value=[]),
        persist_tool_continuation=AsyncMock(
            side_effect=persist_tool_continuation,
        ),
        claim_tool_continuation=AsyncMock(side_effect=claim_tool_continuation),
        release_tool_continuation=AsyncMock(return_value=True),
        complete_tool_continuation=AsyncMock(return_value=True),
        store_interaction_history=AsyncMock(),
    )
    coordinator = TurnCoordinator(
        loop=loop,  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,  # type: ignore[arg-type]
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        intent_checkpoint_store=NullDurableIntentCheckpointStore(),
    )

    first_lease = await _claim_lease(
        coordinator,
        session_id="sess-memory-1",
        call_id="call_remember_1",
    )
    event_stream = coordinator.resolve_tool_permission_stream(
        session_id="sess-memory-1",
        call_id="call_remember_1",
        approved=True,
        actor="dev-token",
        user_id="tenant-1",
        _intent_lease_id=first_lease,
        _intent_frontier_index=7,
        _sequence_start=37,
    )
    if contract_change in {"pending", "deferred"}:
        with pytest.raises(RuntimeError, match="changed its execution contract"):
            await anext(event_stream)
        assert not handler_started.is_set()
        return
    resolved_event = await anext(event_stream)
    tool_call_event = await asyncio.wait_for(anext(event_stream), timeout=0.5)
    assert resolved_event.event == "tool_permission_resolved"
    assert tool_call_event.event == "tool_call"
    assert resolved_event.item_id == "fc-remember"
    assert resolved_event.output_index == 0
    assert resolved_event.provider_turn == 1
    assert tool_call_event.item_id == "fc-remember"
    tool_result_task = asyncio.create_task(anext(event_stream))
    handler_started_task = asyncio.create_task(handler_started.wait())
    done, _ = await asyncio.wait(
        {handler_started_task, tool_result_task},
        timeout=0.5,
        return_when=asyncio.FIRST_COMPLETED,
    )
    if tool_result_task in done:
        pytest.fail(
            f"tool completed before its handler ran: {tool_result_task.result()!r}"
        )
    assert handler_started_task in done
    assert not release_handler.is_set()

    release_handler.set()
    tool_result_event = await asyncio.wait_for(tool_result_task, timeout=0.5)
    next_permission_task = asyncio.create_task(anext(event_stream))
    await asyncio.wait_for(checkpoint_started.wait(), timeout=0.5)
    # This is the click -> next-blocker crash window.  The public permission
    # event must remain unavailable until its durable checkpoint commits.
    assert not next_permission_task.done()
    release_checkpoint.set()
    next_permission_event = await asyncio.wait_for(
        next_permission_task,
        timeout=0.5,
    )
    first_completion = memory.complete_tool_continuation.await_args_list[0].kwargs
    assert first_completion["call_id"] == "call_remember_1"
    first_events = [
        resolved_event,
        tool_call_event,
        tool_result_event,
        next_permission_event,
    ]
    with pytest.raises(StopAsyncIteration):
        await anext(event_stream)

    assert [event.event for event in first_events] == [
        "tool_permission_resolved",
        "tool_call",
        "tool_result",
        "tool_permission_request",
    ]
    assert {event.run_id for event in first_events} == {"run-original-memory-1"}
    assert tool_result_event.item_id == "fc-remember"
    assert next_permission_event.item_id == "fc-second"
    assert next_permission_event.output_index == 1
    assert next_permission_event.provider_turn == 1
    assert loop.requests == []
    next_pending = permission_store.get(
        session_id="sess-memory-1",
        call_id="call_second_approval",
        actor="dev-token",
    )
    assert [output["call_id"] for output in next_pending.prepared_outputs] == [
        "call_remember_1"
    ]
    assert [call.call_id for call in next_pending.deferred_calls] == [
        "call_read_after_remember"
    ]
    assert next_pending.attribution_snapshot is not None
    assert next_pending.attribution_snapshot["run_id"] == "run-original-memory-1"

    second_lease = await _claim_lease(
        coordinator,
        session_id="sess-memory-1",
        call_id="call_second_approval",
    )
    input_source = AsyncMock(return_value=())

    async def recover_inputs(payload):
        assert "loop_state" in payload
        state = ResponsesLoopState.from_payload(payload["loop_state"])
        return {"loop_state": state.updated(consumed_input_ordinal=7).to_payload()}

    prepare_inputs = AsyncMock(side_effect=recover_inputs)
    second_stream = coordinator.resolve_tool_permission_stream(
        session_id="sess-memory-1",
        call_id="call_second_approval",
        approved=True,
        actor="dev-token",
        user_id="tenant-1",
        _intent_lease_id=second_lease,
        _intent_frontier_index=7,
        _sequence_start=41,
        _pending_input_source=input_source,
        _prepare_input_resume=prepare_inputs,
    )
    second_events = []
    async for event in second_stream:
        second_events.append(event)
        if isinstance(event, RunCompletedEvent):
            assert memory.store_interaction_history.await_count == 2
            stored = memory.store_interaction_history.await_args.args[0]
            assert stored.success
            assert stored.document == event.output.document
            break
    prepare_inputs.assert_awaited_once()
    assert loop.pending_sources[-1] is input_source
    assert (
        thaw_json_value(loop.requests[-1].metadata["tool_permission_resume"])[
            "loop_state"
        ]["consumed_input_ordinal"]
        == 7
    )
    await second_stream.aclose()
    assert [event.event for event in second_events] == [
        "tool_permission_resolved",
        "tool_call",
        "tool_call",
        "tool_result",
        "tool_result",
        "run_completed",
    ]
    all_events = [*first_events, *second_events]
    assert [event.sequence for event in all_events] == list(range(37, 47))
    assert not any(isinstance(event, RunStartedEvent) for event in all_events)
    assert loop.requests[0].run_id == "run-original-memory-1"
    assert remember_calls == [
        {
            "memory_type": "financial_state",
            "title": "花呗逾期",
            "body": "花呗到期日为 2026-04-08, 应还 CNY 3,075.66。",
        }
    ]
    assert second_approval_calls == [{"amount": 12.5}]
    assert read_calls == [{"scope": "memory"}]
    resume = thaw_json_value(loop.requests[0].metadata["tool_permission_resume"])
    assert resume["frontier_index"] == 7
    assert "frontier_revision" not in resume["loop_state"]
    assert resume["previous_response_id"] == "resp_pending_memory"
    assert resume["continuation_state"] == {
        "schema_version": 1,
        "provider": "glm",
        "messages": [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_remember_1",
                        "type": "function",
                        "function": {
                            "name": "remember",
                            "arguments": '{"memory_type":"financial_state"}',
                        },
                    }
                ],
            }
        ],
    }
    assert resume["attribution_snapshot_before_permission"]["run_id"] == (
        "run-original-memory-1"
    )
    assert [
        function_output["call_id"] for function_output in resume["prepared_outputs"]
    ] == [
        "call_remember_1",
        "call_second_approval",
        "call_read_after_remember",
    ]
    assert json.loads(resume["prepared_outputs"][0]["output"])["ok"] is True
    assert resume["loop_state"]["turn_index"] == 2
    assert [item["type"] for item in resume["loop_state"]["response_items"]] == [
        "function_call",
        "function_call",
        "function_call",
        "function_call_output",
        "function_call_output",
        "function_call_output",
    ]
    assert [
        item["call_id"]
        for item in resume["loop_state"]["response_items"]
        if item["type"] == "function_call_output"
    ] == [
        "call_remember_1",
        "call_second_approval",
        "call_read_after_remember",
    ]
    request_metadata = thaw_json_value(loop.requests[0].metadata)
    assert request_metadata["provider_options"] == {"reasoning_effort": "high"}
    assert request_metadata["user_id"] == "tenant-1"
    assert request_metadata["surface"] == "agents.ws.edit"
    assert request_metadata["active_ledger_id"] == "ledger-1"
    assert request_metadata["mentioned_account_ids"] == ["account-1"]
    assert request_metadata["web_search_enabled"] is True
    assert request_metadata["tool_runtime_state"]["permission_overrides"] == {
        "call-existing": "allow"
    }
    assert request_metadata["tool_runtime_state"]["invoked_skills"] == [
        {"skill_id": "budget-reallocation"}
    ]
    assert request_metadata["tool_runtime_state"]["active_skills"] == [
        "budget-reallocation"
    ]
    with pytest.raises(KeyError):
        permission_store.get(
            session_id="sess-memory-1",
            call_id="call_remember_1",
            actor="dev-token",
        )
    assert memory.store_interaction_history.await_count == 2
    stored = memory.store_interaction_history.await_args_list[-1].args[0]
    assert stored.session_id == "sess-memory-1"
    assert stored.query == "记住我的花呗仍逾期"
    assert stored.tools_used == ["second_approval", "read_after_remember"]


@pytest.mark.asyncio
async def test_detached_denial_retires_claim_after_durable_failed_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="Asia/Hong_Kong"),
    )
    pending = PendingToolPermission(
        session_id="sess-denied-retry",
        actor="dev-token",
        call_id="call-denied-write",
        wire_tool_name="denied_write",
        effective_tool_name="denied_write",
        tool_ref="denied_write@1",
        tool_snapshot_id=f"sha256:{'0' * 64}",
        tool_pool_request=_request_payload("glm", "glm-5.2"),
        arguments={"amount": 99},
        previous_response_id="resp-denied-write",
        provider="glm",
        provider_model="glm-5.2",
        continuation_state={
            "schema_version": 1,
            "provider": "glm",
            "messages": [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call-denied-write",
                            "type": "function",
                            "function": {
                                "name": "denied_write",
                                "arguments": '{"amount":99}',
                            },
                        }
                    ],
                }
            ],
        },
        attribution_snapshot=AttributionRun.open(
            run_id="run-denied-retry",
            session_id="sess-denied-retry",
        )
        .freeze()
        .model_dump(mode="json"),
        original_query="Do not apply this write.",
        run_id="run-denied-retry",
        runtime_metadata={
            "turn_resume_schema_version": 2,
            "business_date": "2026-08-05",
            "timezone": "Asia/Shanghai",
            "session_id": "sess-denied-retry",
            "actor": "dev-token",
            "user_id": "tenant-1",
            "surface": "agents.ws.edit",
        },
        loop_state=ResponsesLoopState.create(
            turn_index=4,
            executed_tool_call_count=2,
            resolved_max_tool_calls=8,
            response_items=(
                {
                    "type": "function_call",
                    "call_id": "call-denied-write",
                    "wire_tool_name": "denied_write",
                    "effective_tool_name": "denied_write",
                    "tool_ref": "denied_write@1",
                    "arguments": '{"amount":99}',
                    "response_id": "resp-denied-write",
                },
            ),
        ).to_payload(),
    )
    durable_snapshot = {
        **PermissionSession.serialize_pending(pending),
        "resolution": {"approved": False, "answers": None},
    }
    handler = AsyncMock(return_value={"ok": True})
    tool_def = ToolDef(
        name="denied_write",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=handler,
        description_builder="A user-gated write.",
        semantics=ToolSemanticsSpec(requires_user_interaction=True),
        display=ToolDisplaySpec(
            user_facing_name="Denied write",
            capability_kind="action",
            interaction_kind="permission",
        ),
    )
    registry = compile_tool_execution_snapshot(
        ToolRegistry((tool_def,)),
        build_vestry_loop_tool_pool_request(
            provider="glm",
            model="glm-5.2",
        ),
    )
    durable_snapshot["tool_snapshot_id"] = compile_tool_snapshot_for_turn(
        registry,
        request_metadata=pending.runtime_metadata or {},
    ).snapshot_id
    memory = SimpleNamespace(
        get_user_model_preferences=AsyncMock(return_value={}),
        claim_tool_continuation=AsyncMock(return_value=durable_snapshot),
        release_tool_continuation=AsyncMock(return_value=True),
        complete_tool_continuation=AsyncMock(return_value=True),
        store_interaction=AsyncMock(),
    )
    permission_store = InMemoryToolPermissionStore()
    loop = _FailThenCompleteVestryLoop()
    coordinator = TurnCoordinator(
        loop=loop,  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,  # type: ignore[arg-type]
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        intent_checkpoint_store=NullDurableIntentCheckpointStore(),
    )

    failed_lease = await _claim_lease(
        coordinator,
        session_id="sess-denied-retry",
        call_id="call-denied-write",
    )
    failed_events = [
        event
        async for event in coordinator.resolve_tool_permission_stream(
            session_id="sess-denied-retry",
            call_id="call-denied-write",
            approved=True,
            actor="dev-token",
            user_id="tenant-1",
            _intent_lease_id=failed_lease,
            _intent_frontier_index=7,
            _sequence_start=80,
        )
    ]

    assert [event.event for event in failed_events] == [
        "tool_permission_resolved",
        "tool_result",
        "run_failed",
    ]
    assert failed_events[0].decision == "deny"
    assert failed_events[1].outcome.kind == "blocked"
    assert failed_events[1].outcome.execution_state == "not_started"
    assert failed_events[1].outcome.side_effect_state == "none"
    assert [event.sequence for event in failed_events] == [80, 81, 82]
    handler.assert_not_awaited()
    memory.release_tool_continuation.assert_not_awaited()
    memory.complete_tool_continuation.assert_awaited_once()
    failed_request = loop.requests[0]
    failed_resume = thaw_json_value(failed_request.metadata["tool_permission_resume"])
    assert failed_resume["approved"] is False
    assert failed_resume["continuation_state"] == pending.continuation_state
    assert failed_resume["attribution_snapshot_before_permission"]["run_id"] == (
        "run-denied-retry"
    )
    assert failed_resume["loop_state"]["turn_index"] == 4
    assert (
        json.loads(failed_resume["prepared_outputs"][0]["output"])["decision"] == "deny"
    )
    with pytest.raises(KeyError):
        permission_store.get(
            session_id="sess-denied-retry",
            call_id="call-denied-write",
            actor="dev-token",
        )
    assert memory.claim_tool_continuation.await_count == 1
    handler.assert_not_awaited()


@pytest.mark.asyncio
async def test_onboarding_user_answer_starts_a_fresh_tool_call_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="Asia/Hong_Kong"),
    )
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-onboarding-1",
            actor="dev-token",
            call_id="call-risk-question",
            wire_tool_name="ask_user_question",
            effective_tool_name="ask_user_question",
            tool_ref="ask_user_question@1",
            tool_snapshot_id=f"sha256:{'0' * 64}",
            tool_pool_request=_request_payload("glm", "glm-5.2"),
            arguments={
                "request_id": "call-risk-question",
                "questions": [
                    {
                        "question_id": "risk_posture",
                        "header": "风险偏好",
                        "question": "哪种态度最符合您的风险偏好?",
                        "multiSelect": False,
                        "options": [
                            {"label": "保守型", "description": "优先控制波动"},
                            {"label": "平衡型", "description": "平衡风险和增长"},
                        ],
                    }
                ],
            },
            previous_response_id="resp-risk-question",
            provider="glm",
            provider_model="glm-5.2",
            attribution_snapshot=AttributionRun.open(
                run_id="run-onboarding-1",
                session_id="sess-onboarding-1",
            )
            .freeze()
            .model_dump(mode="json"),
            original_query="18-24岁",
            run_id="run-onboarding-1",
            runtime_metadata={
                "turn_resume_schema_version": 2,
                "business_date": "2026-08-05",
                "timezone": "Asia/Shanghai",
                "session_id": "sess-onboarding-1",
                "actor": "dev-token",
                "user_id": "tenant-1",
                "provider": "glm",
                "provider_model": "glm-5.2",
                "current_route": "/onboarding",
            },
            loop_state=ResponsesLoopState.create(
                accumulated_usage={
                    "input_tokens": 20,
                    "cached_input_tokens": 0,
                    "output_tokens": 10,
                    "reasoning_tokens": 5,
                },
                executed_tool_call_count=6,
                turn_index=6,
                resolved_max_tool_calls=6,
                response_items=(
                    {
                        "type": "function_call",
                        "call_id": "call-risk-question",
                        "wire_tool_name": "ask_user_question",
                        "effective_tool_name": "ask_user_question",
                        "tool_ref": "ask_user_question@1",
                        "arguments": "{}",
                        "response_id": "resp-risk-question",
                    },
                ),
            ).to_payload(),
        )
    )
    received_arguments: list[dict[str, object]] = []

    async def ask_user_question(arguments: dict[str, object]) -> dict[str, object]:
        received_arguments.append(arguments)
        return {"kind": "ask_user_question_result", "status": "answered"}

    registry = compile_tool_execution_snapshot(
        ToolRegistry(
            tool_defs=(
                ToolDef(
                    name="ask_user_question",
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    handler=ask_user_question,
                    description_builder="Ask an onboarding question.",
                    semantics=ToolSemanticsSpec(requires_user_interaction=True),
                    display=ToolDisplaySpec(
                        user_facing_name="Onboarding question",
                        capability_kind="action",
                        interaction_kind="question",
                        result_surface="interaction",
                    ),
                ),
            )
        ),
        build_vestry_loop_tool_pool_request(
            provider="glm",
            model="glm-5.2",
        ),
    )
    pending = permission_store.get(
        session_id="sess-onboarding-1",
        call_id="call-risk-question",
        actor="dev-token",
    )
    resumed_snapshot = compile_tool_snapshot_for_turn(
        registry,
        request_metadata=pending.runtime_metadata or {},
    )
    permission_store.put(
        replace(pending, tool_snapshot_id=resumed_snapshot.snapshot_id)
    )
    loop = _FakeVestryLoop()

    async def claim_onboarding_continuation(
        **_kwargs: object,
    ) -> dict[str, object]:
        claimed_pending = permission_store.get(
            session_id="sess-onboarding-1",
            call_id="call-risk-question",
            actor="dev-token",
        )
        return {
            **PermissionSession.serialize_pending(claimed_pending),
            "resolution": {
                "approved": True,
                "answers": {"哪种态度最符合您的风险偏好?": "保守型"},
            },
        }

    memory = SimpleNamespace(
        get_user_model_preferences=AsyncMock(return_value={}),
        claim_tool_continuation=AsyncMock(side_effect=claim_onboarding_continuation),
        release_tool_continuation=AsyncMock(return_value=True),
        complete_tool_continuation=AsyncMock(return_value=True),
        store_interaction=AsyncMock(),
    )
    coordinator = TurnCoordinator(
        loop=loop,  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,  # type: ignore[arg-type]
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
        intent_checkpoint_store=NullDurableIntentCheckpointStore(),
    )

    onboarding_lease = await _claim_lease(
        coordinator,
        session_id="sess-onboarding-1",
        call_id="call-risk-question",
    )
    events = [
        event
        async for event in coordinator.resolve_tool_permission_stream(
            session_id="sess-onboarding-1",
            call_id="call-risk-question",
            approved=True,
            actor="dev-token",
            user_id="tenant-1",
            answers={"哪种态度最符合您的风险偏好?": "保守型"},
            _intent_lease_id=onboarding_lease,
            _intent_frontier_index=7,
        )
    ]

    assert events[-1].event == "run_completed"
    assert list(received_arguments[0]["answers"].values()) == ["保守型"]
    resume = thaw_json_value(loop.requests[0].metadata["tool_permission_resume"])
    assert resume["loop_state"]["executed_tool_call_count"] == 0
