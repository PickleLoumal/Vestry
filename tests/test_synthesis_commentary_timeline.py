from __future__ import annotations

from dataclasses import replace

import pytest


def _resolved_provider():
    from vestry.orchestrator.langgraph.types import (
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


def _graph_context():
    from vestry.orchestrator.langgraph.types import (
        GraphNodeContext,
        GraphPhase,
        GraphRunRequest,
        GraphRunStatus,
        ProviderName,
    )

    return GraphNodeContext(
        request=GraphRunRequest(
            run_id="run-commentary-node",
            query="Analyze my finances",
            provider=ProviderName.XAI,
        ),
        provider=_resolved_provider(),
        phase=GraphPhase.SYNTHESIS,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.SYNTHESIS,
        phase_history=(GraphPhase.BOOTSTRAP, GraphPhase.SYNTHESIS),
        events=(),
        context={},
        provenance=(),
        artifacts=(),
        draft_markdown=None,
        draft_visibility="user",
        attribution_snapshot=None,
        attributed_answer=None,
        usage=None,
        output=None,
        error=None,
    )


@pytest.mark.asyncio
async def test_synthesis_ignores_legacy_revision_state_and_runs_one_normal_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeTextDelta
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime import TokenUsage

    captured_run_kwargs: dict[str, object] = {}

    class _FakeResponsesAgentLoop:
        def __init__(self, **_kwargs: object) -> None:
            return None

        async def run(self, **kwargs: object):
            captured_run_kwargs.update(kwargs)
            yield RuntimeTextDelta(text="Lydia appears frequently.")
            yield RuntimeCompleted(
                response_id="resp-revision",
                usage={"input_tokens": 3, "output_tokens": 2},
            )

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: (lambda _event: None),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    snapshot = AttributionRun.open(
        run_id="run-commentary-node",
        session_id="session-commentary-node",
    ).freeze()
    context = replace(
        _graph_context(),
        draft_markdown="Lydia appears in 4 recent transactions.",
        attribution_snapshot=snapshot,
        usage=TokenUsage(input_tokens=5, output_tokens=4, reasoning_tokens=1),
        rollout_response_items=(
            {"type": "function_call", "call_id": "call-ledger"},
        ),
        context={
            "attribution_revision": {
                "required": True,
                "attempts": 1,
                "terminal_codes": ["UNSUPPORTED_GENERATED_QUANTITY"],
                "issues": [
                    {
                        "code": "UNSUPPORTED_GENERATED_QUANTITY",
                        "surface": "4",
                        "start": 17,
                        "end": 18,
                    }
                ],
            }
        },
    )
    service = SynthesisNodeService(
        tool_registry=ResponseToolRegistry(
            tools=[
                {
                    "type": "function",
                    "name": "ledger_recent_spending_read",
                    "description": "Read recent spending.",
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
            custom_tool_handlers={},
        ),
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    result = await service(context)

    assert captured_run_kwargs["tools"] == [
        {
            "type": "function",
            "name": "ledger_recent_spending_read",
            "description": "Read recent spending.",
            "parameters": {"type": "object", "properties": {}},
        }
    ]
    assert "tool_choice" not in captured_run_kwargs
    assert "max_tool_calls" not in captured_run_kwargs
    loop_input = captured_run_kwargs["input"]
    assert isinstance(loop_input, list)
    assert all(
        item.get("content") != "Lydia appears in 4 recent transactions."
        for item in loop_input
    )
    assert all(
        "Do not call tools" not in str(item.get("content"))
        for item in loop_input
    )
    assert result.attribution_snapshot != snapshot
    assert "attribution_revision" not in result.state_updates
    assert result.usage == TokenUsage(
        input_tokens=3,
        output_tokens=2,
    )
    assert result.rollout_response_items == ()


@pytest.mark.asyncio
async def test_synthesis_projects_runtime_work_update_as_distinct_public_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import (
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeWorkUpdate,
    )
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime import WorkUpdateEvent

    written_events: list[object] = []

    class _FakeResponsesAgentLoop:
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
            yield RuntimeCompleted(response_id="resp-final", usage={})

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: written_events.append,
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    await SynthesisNodeService(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(_graph_context())

    update = next(
        event for event in written_events if isinstance(event, WorkUpdateEvent)
    )
    assert update.model_dump(mode="json", exclude_none=True) == {
        "event": "work_update",
        "run_id": "run-commentary-node",
        "sequence": 0,
        "node": "synthesis",
        "item_id": "run-commentary-node:work:provider-turn:0",
        "provider_turn": 0,
        "state": "working",
        "label_key": "working",
        "related_call_ids": ["call-1"],
        "source": "runtime_policy",
    }

@pytest.mark.asyncio
async def test_synthesis_emits_commentary_between_tools_but_buffers_only_final_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import (
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolExecutionGroup,
        RuntimeToolStart,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime import (
        AssistantMessageDeltaEvent,
        AssistantMessageEvent,
        AssistantMessageStartedEvent,
        ToolCallEvent,
        ToolResultEvent,
    )

    written_events: list[object] = []

    class _FakeResponsesAgentLoop:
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
                duration_ms=3,
            )
            yield RuntimeTextDelta(text="Final ")
            yield RuntimeTextDelta(text="verified answer.")
            yield RuntimeCompleted(
                response_id="resp-final",
                usage={"input_tokens": 1, "output_tokens": 2},
            )

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: written_events.append,
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    result = await SynthesisNodeService(
        tool_registry=ResponseToolRegistry(
            tools=[],
            custom_tool_handlers={},
            tool_defs=tuple(
                ToolDef(
                    name=name,
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    handler=None,
                    description_builder=f"Test fixture for {name}.",
                    display=ToolDisplaySpec(
                        user_facing_name=name.replace("_", " ").title(),
                        capability_kind="analysis",
                    ),
                )
                for name in ("first_tool", "second_tool")
            ),
        ),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(_graph_context())

    timeline_events = [
            event
            for event in written_events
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
    assert [event.sequence for event in first_lifecycle] == [0, 1, 2, 3]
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
