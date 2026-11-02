from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from tests.support.responses import assistant_message_events
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolApprovalResolutionContext,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolRuntimeSpec,
)
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PermissionDecision,
    ToolPermissionResolution,
)
from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.orchestrator.tool_scheduler import BufferedToolCall
from vestry.runtime.durable_intent import NullDurableIntentCheckpointStore
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeToolPermissionRequest,
    _call_with_resolution,
)
from vestry.runtime.turn_coordinator import TurnCoordinator


def _claims(arguments):
    return (ResourceClaim("messages_chat", arguments["chat_guid"], "write"),)


def _tool(handler, resolve_approval=None, check_permissions=None):
    return ToolDef(
        name="messages_send_message",
        input_schema={
            "type": "object",
            "properties": {"chat_guid": {"type": "string"}, "text": {"type": "string"}},
            "required": ["chat_guid", "text"],
            "additionalProperties": False,
        },
        handler=handler,
        permissions=ToolPermissionSpec(
            check_permissions=check_permissions,
            resolve_approval=resolve_approval,
        ),
        catalog=ToolCatalogSpec(permission_class="write", resource_claims=_claims),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        display=ToolDisplaySpec(capability_kind="action"),
    )


def _buffered(tool):
    args = {"chat_guid": "chat-original", "text": "Original draft"}
    return BufferedToolCall(
        index=0,
        call_id="send-call",
        wire_tool_name=tool.name,
        effective_tool_name=tool.name,
        tool_ref=tool.tool_ref,
        arguments=args,
        tool_def=tool,
        handler=tool.handler,
        permission=PermissionDecision.ask(reason="Review message"),
        resource_claims=_claims(args),
    )


def test_approval_callback_is_part_of_the_execution_contract():
    async def handler(args):
        return args

    def first(args, answers, _context):
        return {**args, "text": answers.get("text", "first")}

    def second(args, answers, _context):
        return {**args, "text": answers.get("text", "second")}

    tool = _tool(handler)
    first_tool = replace(tool, permissions=ToolPermissionSpec(resolve_approval=first))
    second_tool = replace(tool, permissions=ToolPermissionSpec(resolve_approval=second))
    assert (
        len(
            {
                tool.contract_digest,
                first_tool.contract_digest,
                second_tool.contract_digest,
            }
        )
        == 3
    )


def test_allow_once_invokes_tool_owned_resolution_without_answer_fields():
    contexts = []

    def resolve(args, answers, context):
        contexts.append((args.copy(), answers.copy(), context))
        return args

    async def handler(args):
        return args

    call = _buffered(_tool(handler, resolve))
    resolved = _call_with_resolution(
        call,
        resolution=ToolPermissionResolution(approved=True),
        actor_id="actor-1",
        session_id="session-1",
    )
    assert resolved.arguments == call.arguments
    assert resolved.permission is None
    assert contexts == [
        (
            call.arguments,
            {},
            ToolApprovalResolutionContext(
                "actor-1", "session-1", "send-call", call.effective_tool_name
            ),
        )
    ]


def test_tool_without_approval_callback_cannot_accept_arbitrary_answers():
    async def handler(args):
        return args

    with pytest.raises(ValueError, match="answers may only"):
        _call_with_resolution(
            _buffered(_tool(handler)),
            resolution=ToolPermissionResolution(
                approved=True, answers={"text": "Injected"}
            ),
            actor_id="actor-1",
            session_id="session-1",
        )


@pytest.mark.asyncio
async def test_live_approval_executes_user_edits_with_exact_identity():
    executed = []
    preflight_contexts = []
    approval_contexts = []
    permission_ready = asyncio.Event()

    async def handler(args, *, call_id):
        executed.append((args.copy(), call_id))
        return {"summary": "Sent"}

    def check(context):
        preflight_contexts.append(context)
        return PermissionDecision.ask(reason="Review message")

    def resolve(args, answers, context):
        approval_contexts.append(context)
        return {**args, **answers}

    tool = _tool(handler, resolve, check)
    snapshot = compile_tool_execution_snapshot(ToolRegistry((tool,)))
    streams = [
        [
            ResponseToolCall(
                "send-call", tool.name, json.dumps(_buffered(tool).arguments)
            ),
            ResponseCompleted(response_id="response-1", usage={}),
        ],
        [
            *assistant_message_events("Sent", phase="final_answer"),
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

    permission_store = InMemoryToolPermissionStore()
    events = []

    async def collect():
        async for event in ModelToolLoop(
            client=Client(),
            tool_registry=snapshot,
            tool_permission_store=permission_store,
        ).run(
            model="grok-test",
            input=[{"role": "user", "content": "Send this message"}],
            metadata={
                "provider": "xai",
                "run_id": "run-1",
                "session_id": "session-1",
                "actor": "actor-1",
                "original_query": "Send this message",
            },
        ):
            events.append(event)
            if isinstance(event, RuntimeToolPermissionRequest):
                permission_ready.set()

    task = asyncio.create_task(collect())
    try:
        await asyncio.wait_for(permission_ready.wait(), timeout=2)
        assert executed == []
        assert permission_store.resolve(
            session_id="session-1",
            call_id="send-call",
            actor="actor-1",
            approved=True,
            answers={"chat_guid": "chat-reviewed", "text": "Edited by user"},
        )
        await asyncio.wait_for(task, timeout=2)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert executed == [
        ({"chat_guid": "chat-reviewed", "text": "Edited by user"}, "send-call")
    ]
    assert preflight_contexts[0].actor_id == "actor-1"
    assert preflight_contexts[0].session_id == "session-1"
    assert approval_contexts == [
        ToolApprovalResolutionContext("actor-1", "session-1", "send-call", tool.name)
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("with_callback", [False, True])
@pytest.mark.parametrize("execute_current", [False, True])
async def test_durable_approval_only_tool_callback_can_edit_arguments(
    with_callback, execute_current
):
    executed = []
    approved = []

    async def handler(args):
        executed.append(args.copy())
        return {"summary": "Sent"}

    def resolve(args, answers, context):
        approved.append(context)
        return {**args, **answers}

    tool = _tool(handler, resolve if with_callback else None)
    snapshot = compile_tool_execution_snapshot(ToolRegistry((tool,)))
    pending = SimpleNamespace(
        call_id="send-call",
        wire_tool_name=tool.name,
        effective_tool_name=tool.name,
        tool_ref=tool.tool_ref,
        arguments=_buffered(tool).arguments,
        actor="actor-1",
        session_id="session-1",
        item_id="item-1",
        output_index=0,
        provider_turn=1,
        raw_arguments=json.dumps(_buffered(tool).arguments),
        deferred_calls=(),
    )
    coordinator = TurnCoordinator(
        loop=SimpleNamespace(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        intent_checkpoint_store=NullDurableIntentCheckpointStore(),
    )

    async def consume():
        return [
            update
            async for update in coordinator._execute_resumed_tool_call(
                pending=pending,
                tool_registry=snapshot,
                tool_runtime_state=ToolRuntimeState(),
                session_id="session-1",
                answers={"chat_guid": "chat-reviewed", "text": "Edited by user"},
                emitter=RunEventEmitter(run_id="run-1"),
                attribution_run=AttributionRun.open(
                    run_id="run-1", session_id="session-1"
                ),
                intent_actor_id="actor-1",
                intent_user_id="user-1",
                intent_run_id="run-1",
                intent_lease_id="lease-1",
                snapshot_ledger_id=None,
                execute_current=execute_current,
            )
        ]

    if not with_callback:
        with pytest.raises(ValueError, match="answers may only"):
            await consume()
        assert executed == []
        return
    updates = await consume()
    if not execute_current:
        assert executed == []
        assert approved == []
        return
    assert executed == [{"chat_guid": "chat-reviewed", "text": "Edited by user"}]
    assert approved == [
        ToolApprovalResolutionContext("actor-1", "session-1", "send-call", tool.name)
    ]
    starts = [update for update in updates if getattr(update, "arguments", None)]
    assert starts[0].arguments == executed[0]


def test_user_edits_update_the_scheduled_resource_claims():
    async def handler(args):
        return args

    def resolve(args, answers, _context):
        return {**args, **answers}

    call = _buffered(_tool(handler, resolve))
    resolved = _call_with_resolution(
        call,
        resolution=ToolPermissionResolution(
            approved=True, answers={"chat_guid": "reviewed-chat", "text": "Edited"}
        ),
        actor_id="actor-1",
        session_id="session-1",
    )
    assert resolved.resource_claims == (
        ResourceClaim("messages_chat", "reviewed-chat", "write"),
    )
    assert call.arguments == {"chat_guid": "chat-original", "text": "Original draft"}


@pytest.mark.asyncio
async def test_durable_replay_keeps_approval_scope_for_deferred_calls():
    checked = []
    executed = []

    async def current_handler(_args):
        raise AssertionError("The committed call cannot execute again")

    def resolve(_args, _answers, _context):
        raise AssertionError("The committed call cannot grant permission again")

    async def deferred_handler(args):
        executed.append(args)
        return {"summary": "Read"}

    def check(context):
        checked.append(context)
        return PermissionDecision.allow()

    current = _tool(current_handler, resolve)
    deferred = ToolDef(
        name="messages_find_chats",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=deferred_handler,
        permissions=ToolPermissionSpec(check_permissions=check),
        display=ToolDisplaySpec(capability_kind="read"),
    )
    snapshot = compile_tool_execution_snapshot(ToolRegistry((current, deferred)))
    pending = SimpleNamespace(
        **{
            key: getattr(_buffered(current), key)
            for key in (
                "call_id",
                "wire_tool_name",
                "effective_tool_name",
                "tool_ref",
                "arguments",
                "item_id",
                "output_index",
                "provider_turn",
                "raw_arguments",
            )
        },
        actor="actor-1",
        session_id="session-1",
        deferred_calls=(
            SimpleNamespace(
                index=1,
                call_id="deferred-call",
                wire_tool_name=deferred.name,
                effective_tool_name=deferred.name,
                tool_ref=deferred.tool_ref,
                arguments={},
                item_id="item-2",
                output_index=1,
                provider_turn=1,
                raw_arguments="{}",
            ),
        ),
    )
    coordinator = TurnCoordinator(
        loop=SimpleNamespace(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        intent_checkpoint_store=NullDurableIntentCheckpointStore(),
    )
    _updates = [
        update
        async for update in coordinator._execute_resumed_tool_call(
            pending=pending,
            tool_registry=snapshot,
            tool_runtime_state=ToolRuntimeState(),
            session_id="session-1",
            answers={"text": "Already committed edit"},
            emitter=RunEventEmitter(run_id="run-1"),
            attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
            intent_actor_id="actor-1",
            intent_user_id="user-1",
            intent_run_id="run-1",
            intent_lease_id="lease-1",
            snapshot_ledger_id=None,
            execute_current=False,
        )
    ]
    assert executed == [{}]
    assert len(checked) == 1
    assert (checked[0].actor_id, checked[0].session_id, checked[0].call_id) == (
        "actor-1",
        "session-1",
        "deferred-call",
    )
