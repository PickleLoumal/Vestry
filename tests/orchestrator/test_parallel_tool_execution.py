from __future__ import annotations

import asyncio

import pytest

from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseTextDelta,
    ResponseToolCall,
)


class _FakeResponsesClient:
    def __init__(self, streams: list[list[object]]) -> None:
        self._streams = streams
        self.create_calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object):
        self.create_calls.append(kwargs)
        events = self._streams.pop(0)

        async def _generator():
            for event in events:
                yield event

        return _generator()


@pytest.mark.asyncio
async def test_responses_agent_loop_buffers_full_turn_before_starting_execution() -> (
    None
):
    from vestry.orchestrator.responses_loop import ResponsesAgentLoop

    handler_calls: list[str] = []

    class _StreamingClient:
        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []
            self._turn = 0

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)
            self._turn += 1

            async def _generator():
                if self._turn == 1:
                    yield ResponseToolCall(
                        call_id="call_1",
                        tool_name="tool_a",
                        arguments="{}",
                    )
                    assert handler_calls == []
                    yield ResponseToolCall(
                        call_id="call_2",
                        tool_name="tool_b",
                        arguments="{}",
                    )
                    assert handler_calls == []
                    yield ResponseCompleted(
                        response_id="resp_1",
                        usage={
                            "input_tokens": 10,
                            "output_tokens": 8,
                            "reasoning_tokens": 0,
                        },
                        sources=[],
                    )
                    return

                yield ResponseTextDelta(text="Buffered turn executed.")
                yield ResponseCompleted(
                    response_id="resp_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 3,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                )

            return _generator()

    async def _tool_a(arguments: dict[str, object]) -> dict[str, object]:
        del arguments
        handler_calls.append("tool_a")
        return {"summary": "ran tool_a"}

    async def _tool_b(arguments: dict[str, object]) -> dict[str, object]:
        del arguments
        handler_calls.append("tool_b")
        return {"summary": "ran tool_b"}

    loop = ResponsesAgentLoop(
        client=_StreamingClient(),
        custom_tool_handlers={
            "tool_a": _tool_a,
            "tool_b": _tool_b,
        },
    )

    _ = [
        event
        async for event in loop.run(
            model="grok-test",
            input=[{"role": "user", "content": "Run both tools"}],
        )
    ]

    assert handler_calls == ["tool_a", "tool_b"]


@pytest.mark.asyncio
async def test_responses_loop_parallel_tools_emit_deterministic_events() -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_pool import build_orchestrator_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(call_id="call_1", tool_name="tool_a", arguments="{}"),
                ResponseToolCall(call_id="call_2", tool_name="tool_b", arguments="{}"),
                ResponseCompleted(
                    response_id="resp_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Parallel tools completed."),
                ResponseCompleted(
                    response_id="resp_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 3,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )

    active = 0
    max_active = 0

    async def _tool_a(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal active, max_active
        del arguments
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.03)
        active -= 1
        return {"summary": "ran tool_a"}

    async def _tool_b(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal active, max_active
        del arguments
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.01)
        active -= 1
        return {"summary": "ran tool_b"}

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "tool_a",
                "description": "Run tool a.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                "strict": False,
            },
            {
                "type": "function",
                "name": "tool_b",
                "description": "Run tool b.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                "strict": False,
            },
        ],
        custom_tool_handlers={"tool_a": _tool_a, "tool_b": _tool_b},
        tool_defs=(
            ToolDef(
                name="tool_a",
                input_schema={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                handler=_tool_a,
                description_builder="Run tool a.",
                semantics=ToolSemanticsSpec(is_concurrent_safe=lambda _request: True),
            ),
            ToolDef(
                name="tool_b",
                input_schema={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                handler=_tool_b,
                description_builder="Run tool b.",
                semantics=ToolSemanticsSpec(is_concurrent_safe=lambda _request: True),
            ),
        ),
        request_ctx=build_orchestrator_tool_pool_request(
            provider="xai", model="grok-test"
        ),
    )

    loop = ResponsesAgentLoop(
        client=client,
        tool_registry=registry,
        scheduler_max_concurrency=2,
    )

    events = [
        event
        async for event in loop.run(
            model="grok-test",
            input=[{"role": "user", "content": "Run both tools"}],
            tools=registry.tools,
        )
    ]
    non_reasoning_events = [
        event for event in events if type(event).__name__ != "RuntimeReasoning"
    ]

    assert max_active == 2
    assert [type(event).__name__ for event in non_reasoning_events] == [
        "RuntimeToolStart",
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeToolEnd",
        "RuntimeTextDelta",
        "RuntimeCompleted",
    ]
    assert [event.call_id for event in non_reasoning_events[:2]] == ["call_1", "call_2"]
    assert [
        event.call_id
        for event in non_reasoning_events[2:4]
        if isinstance(event, RuntimeToolEnd)
    ] == ["call_1", "call_2"]
    assert non_reasoning_events[4] == RuntimeTextDelta(text="Parallel tools completed.")
    assert non_reasoning_events[5] == RuntimeCompleted(
        response_id="resp_2",
        usage={"input_tokens": 4, "output_tokens": 3, "reasoning_tokens": 0},
    )


@pytest.mark.asyncio
async def test_responses_agent_loop_does_not_execute_calls_after_permission_pause() -> (
    None
):
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeToolEnd,
        RuntimeToolPermissionRequest,
        RuntimeToolStart,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_orchestrator_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_ready_1", tool_name="tool_a", arguments="{}"
                ),
                ResponseToolCall(
                    call_id="call_ask_1", tool_name="approval_tool", arguments="{}"
                ),
                ResponseToolCall(
                    call_id="call_ready_2", tool_name="tool_b", arguments="{}"
                ),
                ResponseCompleted(
                    response_id="resp_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ]
        ]
    )

    executed: list[str] = []

    async def _tool_a(arguments: dict[str, object]) -> dict[str, object]:
        del arguments
        executed.append("tool_a")
        return {"summary": "ran tool_a"}

    async def _tool_b(arguments: dict[str, object]) -> dict[str, object]:
        del arguments
        executed.append("tool_b")
        return {"summary": "ran tool_b"}

    async def _approval_tool(arguments: dict[str, object]) -> dict[str, object]:
        return {"arguments": arguments}

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "tool_a",
                "description": "Run tool a.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                "strict": False,
            },
            {
                "type": "function",
                "name": "approval_tool",
                "description": "Approval-gated tool.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                "strict": False,
            },
            {
                "type": "function",
                "name": "tool_b",
                "description": "Run tool b.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                "strict": False,
            },
        ],
        custom_tool_handlers={
            "tool_a": _tool_a,
            "approval_tool": _approval_tool,
            "tool_b": _tool_b,
        },
        tool_defs=(
            ToolDef(
                name="tool_a",
                input_schema={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                handler=_tool_a,
                description_builder="Run tool a.",
                semantics=ToolSemanticsSpec(is_concurrent_safe=lambda _request: True),
            ),
            ToolDef(
                name="approval_tool",
                input_schema={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                handler=_approval_tool,
                description_builder="Approval-gated tool.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
            ToolDef(
                name="tool_b",
                input_schema={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                handler=_tool_b,
                description_builder="Run tool b.",
                semantics=ToolSemanticsSpec(is_concurrent_safe=lambda _request: True),
            ),
        ),
        request_ctx=build_orchestrator_tool_pool_request(
            provider="xai", model="grok-test"
        ),
    )

    loop = ResponsesAgentLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=InMemoryToolPermissionStore(),
    )

    stream = loop.run(
        model="grok-test",
        input=[
            {
                "role": "user",
                "content": "Run tool a, then request approval, then tool b",
            }
        ],
        tools=registry.tools,
        metadata={
            "session_id": "sess-1",
            "actor": "tester",
            "provider": "xai",
        },
    )
    non_reasoning_events = []
    try:
        async for event in stream:
            if type(event).__name__ == "RuntimeReasoning":
                continue
            non_reasoning_events.append(event)
            if isinstance(event, RuntimeToolPermissionRequest):
                break
    finally:
        await stream.aclose()

    assert executed == ["tool_a"]
    assert [type(event).__name__ for event in non_reasoning_events] == [
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeToolPermissionRequest",
    ]
    assert non_reasoning_events[0] == RuntimeToolStart(
        call_id="call_ready_1",
        tool_name="tool_a",
        is_native=False,
    )
    assert isinstance(non_reasoning_events[1], RuntimeToolEnd)
    assert non_reasoning_events[2] == RuntimeToolPermissionRequest(
        call_id="call_ask_1",
        tool_name="approval_tool",
        arguments={},
        reason="This tool requires explicit user interaction before it can run.",
        matched_rule="requires-user-interaction",
    )
