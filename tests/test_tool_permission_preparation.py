from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.clients.responses_types import ResponseToolCall
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolRuntimeSpec,
)
from vestry.orchestrator.tool_outcome import (
    ToolOutcome,
    ToolOutcomeKind,
    ToolPermissionPreparationError,
)
from vestry.orchestrator.tool_policy import (
    PendingToolInvocation,
    PermissionDecision,
    ToolPermissionContext,
    ToolPolicyEngine,
    prepare_tool_permission,
)
from vestry.orchestrator.tool_pool import (
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2
from vestry.runtime.contracts import ToolInvocationOutcomePayload, ToolResultEvent
from vestry.runtime.durable_intent import NullDurableIntentCheckpointStore
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.model_loop import ModelToolLoop
from vestry.runtime.turn_coordinator import TurnCoordinator


def _write_tool(checker) -> ToolDef:
    async def send(_arguments):
        pytest.fail("Permission preparation failure entered the send handler")

    return ToolDef(
        name="test_send_message",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=send,
        description_builder="Send a test message.",
        permissions=ToolPermissionSpec(check_permissions=checker),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("messages", "local", "write"),),
        ),
        display=ToolDisplaySpec(capability_kind="action"),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["allow", "ask", "deny"])
async def test_permission_preparation_keeps_real_policy_decisions(
    decision: str,
) -> None:
    expected = PermissionDecision(decision=decision, reason="Configured policy")
    tool = _write_tool(lambda _: expected)
    snapshot = compile_tool_execution_snapshot(ToolRegistry((tool,)))
    context = ToolPermissionContext(
        call_id="call",
        tool_name=tool.name,
        arguments={},
        tool_def=tool,
        request_ctx=snapshot.request,
    )

    permission, handler = await prepare_tool_permission(
        ToolPolicyEngine(), context, tool.custom_handler
    )

    assert permission == expected
    assert handler is tool.custom_handler


@pytest.mark.asyncio
async def test_permission_preparation_does_not_swallow_unclassified_errors() -> None:
    def broken(_):
        raise TypeError("unexpected policy programming defect")

    tool = _write_tool(broken)
    snapshot = compile_tool_execution_snapshot(ToolRegistry((tool,)))
    with pytest.raises(TypeError, match="programming defect"):
        await prepare_tool_permission(
            ToolPolicyEngine(),
            ToolPermissionContext(
                call_id="call",
                tool_name=tool.name,
                arguments={},
                tool_def=tool,
                request_ctx=snapshot.request,
            ),
            tool.custom_handler,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["initial", "deferred"])
async def test_permission_failure_is_off_loop_before_write_journal(entry: str) -> None:
    entered = threading.Event()
    release = threading.Event()
    event_loop_thread = threading.get_ident()
    error = ToolPermissionPreparationError(
        "Cannot resolve the message destination.", error_code="messages_bridge_failed"
    )

    def broken_scope(_):
        assert threading.get_ident() != event_loop_thread
        entered.set()
        assert release.wait(timeout=3), "Permission preparation blocked the event loop"
        try:
            raise RuntimeError("Native resolve_contacts failed")
        except RuntimeError as cause:
            raise error from cause

    tool = _write_tool(broken_scope)
    snapshot = compile_tool_execution_snapshot(ToolRegistry((tool,)))
    attribution = AttributionRun.open(run_id="run-1", session_id="session-1")
    journal = AsyncMock()
    runtime_state = ToolRuntimeState()
    if entry == "initial":
        handlers = build_runtime_tool_handlers(
            custom_tool_handlers={tool.name: tool.custom_handler},
            tool_defs=(tool,),
            attribution_run=attribution,
            intent_store=journal,
            intent_actor_id="actor-1",
            intent_user_id="user-1",
            intent_session_id="session-1",
            intent_run_id="run-1",
            intent_lease_id="lease-1",
        )
        loop = ModelToolLoop(
            client=object(),
            tool_registry=snapshot.with_runtime_handlers(handlers),
            tool_runtime_state=runtime_state,
        )

        async def run_initial():
            call = await loop._buffer_tool_call(
                ResponseToolCall(
                    call_id="failed-call", tool_name=tool.name, arguments="{}"
                ),
                metadata=None,
                index=0,
                provider_turn=1,
                advertised_names=loop._resolved_tools().function_names,
            )
            assert call.permission is None
            result = await ToolSchedulerV2(
                tool_runtime_state=runtime_state
            ).execute_turn((call,), session_id="session-1")
            assert not result.pending_permission_requests
            return next(
                e.outcome for e in result.events if isinstance(e, SchedulerToolResult)
            )

        task = asyncio.create_task(run_initial())
    else:
        coordinator = TurnCoordinator(
            loop=SimpleNamespace(),
            model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
            intent_checkpoint_store=NullDurableIntentCheckpointStore(),
        )
        coordinator._intent_store = journal
        pending = SimpleNamespace(
            actor="actor-1",
            session_id="session-1",
            call_id="previous-call",
            wire_tool_name=tool.name,
            effective_tool_name=tool.name,
            tool_ref=tool.tool_ref,
            arguments={},
            item_id="item-1",
            output_index=0,
            provider_turn=1,
            raw_arguments="{}",
            deferred_calls=(
                PendingToolInvocation(
                    index=1,
                    call_id="failed-call",
                    wire_tool_name=tool.name,
                    effective_tool_name=tool.name,
                    tool_ref=tool.tool_ref,
                    arguments={},
                ),
            ),
        )

        async def run_deferred():
            events = [
                event
                async for event in coordinator._execute_resumed_tool_call(
                    pending=pending,
                    tool_registry=snapshot,
                    tool_runtime_state=runtime_state,
                    session_id="session-1",
                    answers=None,
                    emitter=RunEventEmitter(run_id="run-1"),
                    attribution_run=attribution,
                    execute_current=False,
                    intent_actor_id="actor-1",
                    intent_user_id="user-1",
                    intent_run_id="run-1",
                    intent_lease_id="lease-1",
                    snapshot_ledger_id=None,
                )
            ]
            result = next(
                event for event in events if isinstance(event, ToolResultEvent)
            )
            assert result.call_id == "failed-call"
            assert result.status == "error"
            return result.outcome

        task = asyncio.create_task(run_deferred())

    try:
        assert await asyncio.wait_for(asyncio.to_thread(entered.wait, 2), timeout=2.5)
        # The loop must run while the native scope preparation is still waiting.
        assert not task.done()
    finally:
        release.set()
    outcome = await asyncio.wait_for(task, timeout=3)
    journal.assert_not_called()
    assert journal.mock_calls == []
    if entry == "initial":
        assert outcome.kind is ToolOutcomeKind.PREPARATION_FAILED
        assert outcome.diagnostic_exception is error
        assert isinstance(error.__cause__, RuntimeError)
        assert outcome.public_payload()["retryable"] is False
        assert ToolOutcome.from_durable_payload(outcome.to_durable_payload()) == outcome
        audit = ToolInvocationOutcomePayload.model_validate(outcome.audit_record())
    else:
        audit = outcome
    assert audit.kind == "preparation_failed"
    assert audit.execution_state == "not_started"
    assert audit.side_effect_state == "none"
    assert audit.response_action == "continue_without_result"
    assert audit.error_code == "messages_bridge_failed"
