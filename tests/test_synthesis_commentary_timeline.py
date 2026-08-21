from __future__ import annotations

from dataclasses import replace

import pytest

from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_outcome import ToolOutcome
from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot


def _final_identity(response_id: str) -> dict[str, object]:
    return {
        "response_id": response_id,
        "item_id": f"{response_id}:message",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }


async def _unused_handler(_arguments):
    raise AssertionError("timeline fixture must not execute tools")


def _snapshot(*names: str):
    return compile_tool_execution_snapshot(
        ToolRegistry(
            tuple(
                ToolDef(
                    name=name,
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    handler=_unused_handler,
                    description_builder=f"Test fixture for {name}.",
                    display=ToolDisplaySpec(capability_kind="analysis"),
                )
                for name in names
            )
        )
    )


def _resolved_provider():
    from vestry.runtime.providers.contracts import (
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


def _turn_context():
    from vestry.runtime.loop.event_stream import RunEventEmitter
    from vestry.runtime.loop.models import TurnExecutionContext, TurnRequest
    from vestry.runtime.providers.contracts import ProviderName

    return TurnExecutionContext(
        request=TurnRequest(
            run_id="run-commentary-node",
            query="Analyze my finances",
            provider=ProviderName.XAI,
        ),
        provider=_resolved_provider(),
        emitter=RunEventEmitter(run_id="run-commentary-node"),
    )


@pytest.mark.asyncio
async def test_agent_turn_ignores_legacy_revision_state_and_runs_one_normal_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.runtime import TokenUsage
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import RuntimeCompleted, RuntimeTextDelta
    from vestry.runtime.loop.models import AgentOutcome

    captured_run_kwargs: dict[str, object] = {}

    class _FakeModelToolLoop:
        def __init__(self, **_kwargs: object) -> None:
            return None

        async def run(self, **kwargs: object):
            captured_run_kwargs.update(kwargs)
            yield RuntimeTextDelta(text="Lydia appears frequently.")
            yield RuntimeCompleted(
                response_id="resp-revision",
                usage={"input_tokens": 3, "output_tokens": 2},
                final_response_identity=_final_identity("resp-revision"),
            )

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )

    snapshot = AttributionRun.open(
        run_id="run-commentary-node",
        session_id="session-commentary-node",
    ).freeze()
    context = replace(
        _turn_context(),
        rollout_response_items=({"type": "function_call", "call_id": "call-ledger"},),
    )
    service = AgentTurnExecutor(
        tool_registry=_snapshot("ledger_transactions_query"),
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    result = await service(context)

    assert "tools" not in captured_run_kwargs
    assert "tool_choice" not in captured_run_kwargs
    assert "max_tool_calls" not in captured_run_kwargs
    loop_input = captured_run_kwargs["input"]
    assert isinstance(loop_input, list)
    assert all(
        item.get("content") != "Lydia appears in 4 recent transactions."
        for item in loop_input
    )
    assert all(
        "Do not call tools" not in str(item.get("content")) for item in loop_input
    )
    assert isinstance(result, AgentOutcome)
    assert result.attribution_snapshot != snapshot
    assert result.tool_runtime_state is None
    assert result.usage == TokenUsage(
        input_tokens=3,
        output_tokens=2,
    )
    assert result.rollout_response_items == ()


@pytest.mark.asyncio
async def test_agent_turn_projects_runtime_work_update_as_distinct_public_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime import WorkUpdateEvent
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import (
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeWorkUpdate,
    )

    class _FakeModelToolLoop:
        def __init__(self, **_kwargs: object) -> None:
            return None

        async def run(self, **_kwargs: object):
            yield RuntimeWorkUpdate(
                item_id="run-commentary-node:work:provider-turn:0",
                provider_turn=0,
                state="working",
                label_key="working",
                related_call_ids=("call-1",),
            )
            yield RuntimeTextDelta(text="Done.")
            yield RuntimeCompleted(
                response_id="resp-final",
                usage={},
                final_response_identity=_final_identity("resp-final"),
            )

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )

    context = _turn_context()
    await AgentTurnExecutor(
        tool_registry=_snapshot(),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(context)

    update = next(
        event for event in context.emitter.events if isinstance(event, WorkUpdateEvent)
    )
    expected_sequence = context.emitter.events.index(update)
    assert update.sequence == expected_sequence
    assert update.model_dump(mode="json", exclude_none=True) == {
        "event": "work_update",
        "run_id": "run-commentary-node",
        "sequence": expected_sequence,
        "node": "agent",
        "item_id": "run-commentary-node:work:provider-turn:0",
        "provider_turn": 0,
        "state": "working",
        "label_key": "working",
        "related_call_ids": ["call-1"],
        "source": "runtime_policy",
    }


@pytest.mark.asyncio
async def test_agent_turn_emits_commentary_between_tools_but_buffers_only_final_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime import (
        AssistantMessageDeltaEvent,
        AssistantMessageEvent,
        AssistantMessageStartedEvent,
        ToolCallEvent,
        ToolResultEvent,
    )
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import (
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolExecutionGroup,
        RuntimeToolStart,
    )

    class _FakeModelToolLoop:
        def __init__(self, **_kwargs: object) -> None:
            return None

        async def run(self, **_kwargs: object):
            yield RuntimeAssistantMessageStart(
                item_id="resp-1:assistant:commentary",
                phase="commentary",
                output_index=0,
            )
            yield RuntimeAssistantMessageDelta(
                item_id="resp-1:assistant:commentary",
                phase="commentary",
                text="I'll inspect ",
                output_index=0,
            )
            yield RuntimeAssistantMessageDelta(
                item_id="resp-1:assistant:commentary",
                phase="commentary",
                text="the ledger first.",
                output_index=0,
            )
            yield RuntimeAssistantMessage(
                item_id="resp-1:assistant:commentary",
                phase="commentary",
                text="I'll inspect the ledger first.",
                output_index=0,
            )
            yield RuntimeToolStart(
                call_id="call-1",
                tool_name="first_tool",
                is_native=False,
                arguments={},
                execution_group=RuntimeToolExecutionGroup(
                    id="tool-group:call-1",
                    mode="parallel",
                    index=0,
                    size=2,
                ),
            )
            yield RuntimeToolEnd(
                call_id="call-1",
                tool_name="first_tool",
                is_native=False,
                summary="First check complete",
                output={"summary": "First check complete"},
                outcome=ToolOutcome.succeeded_result(
                    tool_name="first_tool",
                    output={"summary": "First check complete"},
                    read_only=True,
                ),
                duration_ms=2,
                execution_group=RuntimeToolExecutionGroup(
                    id="tool-group:call-1",
                    mode="parallel",
                    index=0,
                    size=2,
                ),
            )
            yield RuntimeAssistantMessage(
                item_id="resp-2:assistant:commentary",
                phase="commentary",
                text="That check is complete; I'll verify the forecast.",
            )
            yield RuntimeToolStart(
                call_id="call-2",
                tool_name="second_tool",
                is_native=False,
                arguments={},
            )
            yield RuntimeToolEnd(
                call_id="call-2",
                tool_name="second_tool",
                is_native=False,
                summary="Second check complete",
                output={"summary": "Second check complete"},
                outcome=ToolOutcome.succeeded_result(
                    tool_name="second_tool",
                    output={"summary": "Second check complete"},
                    read_only=True,
                ),
                duration_ms=3,
            )
            yield RuntimeTextDelta(text="Final ")
            yield RuntimeTextDelta(text="verified answer.")
            yield RuntimeCompleted(
                response_id="resp-final",
                usage={"input_tokens": 1, "output_tokens": 2},
                final_response_identity=_final_identity("resp-final"),
            )

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )

    context = _turn_context()
    result = await AgentTurnExecutor(
        tool_registry=_snapshot("first_tool", "second_tool"),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(context)

    timeline_events = [
        event
        for event in context.emitter.events
        if isinstance(
            event,
            (
                AssistantMessageStartedEvent,
                AssistantMessageDeltaEvent,
                AssistantMessageEvent,
                ToolCallEvent,
                ToolResultEvent,
            ),
        )
    ]
    assert [type(event) for event in timeline_events] == [
        AssistantMessageStartedEvent,
        AssistantMessageDeltaEvent,
        AssistantMessageDeltaEvent,
        AssistantMessageEvent,
        ToolCallEvent,
        ToolResultEvent,
        AssistantMessageEvent,
        ToolCallEvent,
        ToolResultEvent,
    ]
    assert [
        event.text
        for event in timeline_events
        if isinstance(event, AssistantMessageEvent)
    ] == [
        "I'll inspect the ledger first.",
        "That check is complete; I'll verify the forecast.",
    ]
    first_lifecycle = timeline_events[:4]
    assert {event.item_id for event in first_lifecycle} == {
        "resp-1:assistant:commentary"
    }
    first_sequence = first_lifecycle[0].sequence
    assert [event.sequence for event in first_lifecycle] == list(
        range(first_sequence, first_sequence + 4)
    )
    first_call = next(
        event
        for event in timeline_events
        if isinstance(event, ToolCallEvent) and event.call_id == "call-1"
    )
    first_result = next(
        event
        for event in timeline_events
        if isinstance(event, ToolResultEvent) and event.call_id == "call-1"
    )
    assert first_call.execution_group == first_result.execution_group
    assert first_call.execution_group is not None
    assert first_call.execution_group.model_dump(mode="json") == {
        "id": "tool-group:call-1",
        "mode": "parallel",
        "index": 0,
        "size": 2,
    }
    assert result.draft_markdown == "Final verified answer."
    assert result.attribution_snapshot is not None
    assert "inspect the ledger" not in result.draft_markdown
