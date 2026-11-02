from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from tests.support.responses import assistant_message_events
from tests.test_session_actor_rollout_items import _admit_control_turn, _FakeStore
from tests.test_tool_approval_resolution import _buffered, _tool
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.orchestrator.tool_contract import (
    ToolApprovalResolutionContext,
    ToolPermissionSpec,
)
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
    PermissionDecision,
)
from vestry.orchestrator.tool_pool import (
    ToolRegistry,
    compile_tool_execution_snapshot,
    tool_pool_request_payload,
)
from vestry.runtime.contracts import RunInterruptedEvent, ToolPermissionResolvedEvent
from vestry.runtime.durable_intent import NullDurableIntentCheckpointStore
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeToolPermissionRequest
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.permission_session import PermissionSession
from vestry.runtime.session_actor import SessionActor
from vestry.runtime.turn_coordinator import TurnCoordinator


def _pending(tool, snapshot, *, run_id="run-1", call_id="send-call", deferred_calls=()):
    return PendingToolPermission(
        session_id="session-1",
        actor="actor-1",
        call_id=call_id,
        wire_tool_name=tool.name,
        effective_tool_name=tool.name,
        tool_ref=tool.tool_ref,
        tool_snapshot_id=snapshot.snapshot_id,
        tool_pool_request=tool_pool_request_payload(snapshot.request),
        arguments=_buffered(tool).arguments,
        previous_response_id="response-1",
        provider="xai",
        provider_model="grok-test",
        original_query="Review message",
        loop_state=ResponsesLoopState.create(),
        run_id=run_id,
        deferred_calls=deferred_calls,
        attribution_snapshot=AttributionRun.open(
            run_id=run_id, session_id="session-1"
        ).freeze().model_dump(mode="json"),
        runtime_metadata={
            **TurnContextSnapshot(
                run_id=run_id,
                query="Review message",
                provider="xai",
                provider_model="grok-test",
                business_date="2026-11-01",
                actor="actor-1",
                user_id="actor-1",
                session_id="session-1",
                timezone="Asia/Hong_Kong",
            ).to_resume_snapshot(),
            "tool_runtime_state": {},
            "pending_tool_contracts": {tool.tool_ref: tool.contract_digest},
        },
    )


def _coordinator(tool, *, store, memory=None):
    snapshot = compile_tool_execution_snapshot(ToolRegistry((tool,)))
    return TurnCoordinator(
        loop=SimpleNamespace(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        tool_registry_factory=lambda _request: snapshot,
        tool_permission_store=store,
        memory_service=memory,
        intent_checkpoint_store=NullDurableIntentCheckpointStore(),
    ), snapshot


def test_discard_callback_is_part_of_the_execution_contract():
    async def handler(args):
        return args

    def discard(_args, _context):
        return None

    tool = _tool(handler)
    changed = replace(tool, permissions=ToolPermissionSpec(discard_approval=discard))
    assert changed.contract_digest != tool.contract_digest


@pytest.mark.asyncio
async def test_live_denial_discards_pending_scope_without_grant_or_execution():
    scopes = set()
    discarded = []

    async def handler(_args, *, call_id):
        raise AssertionError(f"Denied call {call_id} cannot execute")

    def check(context):
        scopes.add((context.actor_id, context.session_id, context.call_id))
        return PermissionDecision.ask(reason="Review the message")

    def resolve(_args, _answers, _context):
        raise AssertionError("A rejection cannot grant access")

    def discard(_args, context):
        discarded.append(context)
        scopes.discard((context.actor_id, context.session_id, context.call_id))

    tool = _tool(handler, resolve, check)
    tool = replace(
        tool, permissions=replace(tool.permissions, discard_approval=discard)
    )
    streams = [
        [
            ResponseToolCall(
                "send-call", tool.name, json.dumps(_buffered(tool).arguments)
            ),
            ResponseCompleted(response_id="response-1", usage={}),
        ],
        [
            *assistant_message_events("Cancelled", phase="final_answer"),
            ResponseCompleted(response_id="response-2", usage={}),
        ],
    ]

    class Client:
        async def create(self, **_kwargs):
            events = streams.pop(0)

            async def stream():
                for event in events:
                    yield event

            return stream()

    store = InMemoryToolPermissionStore()
    stream = ModelToolLoop(
        client=Client(),
        tool_registry=compile_tool_execution_snapshot(ToolRegistry((tool,))),
        tool_permission_store=store,
    ).run(
        model="grok-test",
        input=[{"role": "user", "content": "Send a message"}],
        metadata={
            "provider": "xai",
            "run_id": "run-1",
            "session_id": "session-1",
            "actor": "actor-1",
            "original_query": "Send a message",
        },
    )
    try:
        async for event in stream:
            if isinstance(event, RuntimeToolPermissionRequest):
                break
        assert scopes == {("actor-1", "session-1", "send-call")}
        store.resolve(
            session_id="session-1", call_id="send-call", actor="actor-1", approved=False
        )
        _remaining = [event async for event in stream]
    finally:
        await stream.aclose()
    assert scopes == set()
    assert discarded == [
        ToolApprovalResolutionContext("actor-1", "session-1", "send-call", tool.name)
    ]


@pytest.mark.asyncio
async def test_durable_denial_discards_before_publishing_the_resolution(monkeypatch):
    discarded = []

    async def handler(_args):
        raise AssertionError("Denied call cannot execute")

    def resolve(_args, _answers, _context):
        raise AssertionError("Denied call cannot grant access")

    def discard(_args, context):
        discarded.append(context)

    tool = _tool(handler, resolve)
    tool = replace(
        tool, permissions=replace(tool.permissions, discard_approval=discard)
    )
    store = InMemoryToolPermissionStore()
    coordinator, snapshot = _coordinator(tool, store=store)
    store.put(_pending(tool, snapshot))
    monkeypatch.setattr(
        coordinator._permission_session, "claimed_lease_id", lambda **_kwargs: "lease-1"
    )
    stream = coordinator._resolve_tool_permission_stream_impl(
        session_id="session-1",
        call_id="send-call",
        approved=False,
        actor="actor-1",
        user_id="actor-1",
        answers=None,
        model_preferences=await coordinator._load_model_preferences("actor-1"),
        provider_credentials={},
        _intent_lease_id="lease-1",
        _sequence_start=0,
        _resolution_already_published=False,
    )
    try:
        event = await anext(stream)
        assert isinstance(event, ToolPermissionResolvedEvent)
        assert event.decision == "deny"
        assert discarded == [
            ToolApprovalResolutionContext(
                "actor-1", "session-1", "send-call", tool.name
            )
        ]
    finally:
        await stream.aclose()


@pytest.mark.asyncio
async def test_committed_interruption_discards_current_and_deferred_scopes():
    scopes = {"send-call", "deferred-call", "other-run-call"}
    event_store = _FakeStore()

    async def handler(_args):
        raise AssertionError("Cleanup cannot execute an action")

    def discard(_args, context):
        assert isinstance(event_store.batches[-1][2][-1], RunInterruptedEvent)
        scopes.discard(context.call_id)

    tool = _tool(handler)
    tool = replace(tool, permissions=ToolPermissionSpec(discard_approval=discard))
    store = InMemoryToolPermissionStore()
    coordinator, snapshot = _coordinator(tool, store=store)
    deferred = PendingToolInvocation(
        index=1,
        call_id="deferred-call",
        wire_tool_name=tool.name,
        effective_tool_name=tool.name,
        tool_ref=tool.tool_ref,
        arguments=_buffered(tool).arguments,
    )
    store.put(_pending(tool, snapshot, deferred_calls=(deferred,)))
    store.put(_pending(tool, snapshot, run_id="run-2", call_id="other-run-call"))
    actor = SessionActor(
        "session-1",
        owner_user_id="actor-1",
        coordinator=coordinator,
        event_store=event_store,
    )
    await _admit_control_turn(actor, run_id="run-1", query="Review message")
    try:
        await actor._emit_aborted("run-1", reason="interrupted")
        assert scopes == {"other-run-call"}
    finally:
        await actor.close()


@pytest.mark.asyncio
async def test_shutdown_preserves_the_resumable_native_scope():
    discarded = []

    async def handler(args):
        return args

    def discard(_args, context):
        discarded.append(context)

    tool = _tool(handler)
    tool = replace(tool, permissions=ToolPermissionSpec(discard_approval=discard))
    store = InMemoryToolPermissionStore()
    coordinator, snapshot = _coordinator(tool, store=store)
    store.put(_pending(tool, snapshot))
    actor = SessionActor(
        "session-1",
        owner_user_id="actor-1",
        coordinator=coordinator,
        event_store=_FakeStore(),
    )
    await actor.close()
    assert discarded == []
    assert store.get(session_id="session-1", call_id="send-call", actor="actor-1")


@pytest.mark.asyncio
async def test_terminal_repair_loads_existing_durable_scopes_without_claiming():
    scopes = {"send-call", "other-run-call"}

    async def handler(_args):
        raise AssertionError("Repair cannot execute the action")

    def discard(_args, context):
        scopes.discard(context.call_id)

    tool = _tool(handler)
    tool = replace(tool, permissions=ToolPermissionSpec(discard_approval=discard))
    store = InMemoryToolPermissionStore()
    snapshot = compile_tool_execution_snapshot(ToolRegistry((tool,)))
    pending = _pending(tool, snapshot)
    memory = SimpleNamespace(
        list_tool_continuation_states=AsyncMock(
            return_value=[
                {
                    "call_id": "send-call",
                    "run_id": "run-1",
                    "status": "pending",
                    "recoverable": False,
                },
                {
                    "call_id": "other-run-call",
                    "run_id": "run-2",
                    "status": "pending",
                    "recoverable": False,
                },
            ]
        ),
        load_tool_continuation=AsyncMock(
            return_value=PermissionSession.serialize_pending(pending)
        ),
        claim_tool_continuation=AsyncMock(),
        complete_tool_continuation=AsyncMock(return_value=True),
    )
    coordinator, _snapshot = _coordinator(tool, store=store, memory=memory)
    assert store.pending_for_run(session_id="session-1", run_id="run-1") == ()
    assert await coordinator.repair_completed_tool_permission_continuation(
        session_id="session-1",
        call_id="send-call",
        actor="actor-1",
        user_id="actor-1",
        run_id="run-1",
    )
    assert scopes == {"other-run-call"}
    memory.load_tool_continuation.assert_awaited_once_with(
        session_id="session-1", call_id="send-call", user_id="actor-1"
    )
    memory.claim_tool_continuation.assert_not_awaited()
    memory.complete_tool_continuation.assert_awaited_once_with(
        session_id="session-1", call_id="send-call", user_id="actor-1", lease_id=None
    )
