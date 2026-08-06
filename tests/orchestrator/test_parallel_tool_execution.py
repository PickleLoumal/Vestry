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
async def test_loop_starts_complete_calls_before_provider_completion() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    handler_calls: list[str] = []
    handler_call_ids: list[str] = []
    tool_a_started = asyncio.Event()
    tool_b_started = asyncio.Event()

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
                    await asyncio.wait_for(tool_a_started.wait(), timeout=1)
                    assert handler_calls == ["tool_a"]
                    yield ResponseToolCall(
                        call_id="call_2",
                        tool_name="tool_b",
                        arguments="{}",
                    )
                    await asyncio.wait_for(tool_b_started.wait(), timeout=1)
                    assert set(handler_calls) == {"tool_a", "tool_b"}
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

    async def _tool_a(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        handler_calls.append("tool_a")
        handler_call_ids.append(call_id)
        tool_a_started.set()
        return {"summary": "ran tool_a"}

    async def _tool_b(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        handler_calls.append("tool_b")
        handler_call_ids.append(call_id)
        tool_b_started.set()
        return {"summary": "ran tool_b"}

    loop = ModelToolLoop(
        client=_StreamingClient(),
        custom_tool_handlers={
            "tool_a": _tool_a,
            "tool_b": _tool_b,
        },
    )

    _ = [
        event
        async for event in loop.run(
            model="gemini-test",
            input=[{"role": "user", "content": "Run both tools"}],
        )
    ]

    assert handler_calls == ["tool_a", "tool_b"]
    assert handler_call_ids == ["call_1", "call_2"]


@pytest.mark.asyncio
async def test_tool_result_streams_while_provider_turn_is_still_open() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeToolEnd

    release_provider = asyncio.Event()
    provider_completed = False

    class _GatedClient:
        turn = 0

        async def create(self, **_kwargs: object):
            self.turn += 1

            async def _generator():
                nonlocal provider_completed
                if self.turn == 1:
                    yield ResponseToolCall(
                        call_id="call_fast",
                        tool_name="fast_tool",
                        arguments="{}",
                    )
                    await asyncio.wait_for(release_provider.wait(), timeout=1)
                    provider_completed = True
                    yield ResponseCompleted(
                        response_id="resp_open",
                        usage={},
                        sources=[],
                    )
                    return
                yield ResponseTextDelta(text="done")
                yield ResponseCompleted(
                    response_id="resp_final",
                    usage={},
                    sources=[],
                )

            return _generator()

    async def _fast_tool(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_fast"
        return {"summary": "visible immediately"}

    stream = ModelToolLoop(
        client=_GatedClient(),
        custom_tool_handlers={"fast_tool": _fast_tool},
    ).run(
        model="gemini-test",
        input=[{"role": "user", "content": "run"}],
    )

    async for event in stream:
        if isinstance(event, RuntimeToolEnd):
            assert provider_completed is False
            release_provider.set()
            break
    await stream.aclose()


@pytest.mark.asyncio
async def test_idempotent_run_checkpoint_streams_without_claiming_read_only() -> None:
    from vestry.orchestrator.tool_contract import (
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolPermissionSpec,
        ToolSemanticsSpec,
    )
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime.loop.model_loop import ModelToolLoop

    checkpoint_written = asyncio.Event()

    class _GatedClient:
        turn = 0

        async def create(self, **_kwargs: object):
            self.turn += 1

            async def _generator():
                if self.turn == 1:
                    yield ResponseToolCall(
                        call_id="checkpoint-1",
                        tool_name="submit_checkpoint",
                        arguments='{"row":"r0"}',
                    )
                    await asyncio.wait_for(checkpoint_written.wait(), timeout=1)
                    yield ResponseCompleted(response_id="resp-1", usage={}, sources=[])
                    return
                yield ResponseTextDelta(text="done")
                yield ResponseCompleted(response_id="resp-2", usage={}, sources=[])

            return _generator()

    async def _submit_checkpoint(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "checkpoint-1"
        assert arguments == {"row": "r0"}
        checkpoint_written.set()
        return {"ok": True}

    tool_def = ToolDef(
        name="submit_checkpoint",
        input_schema={
            "type": "object",
            "properties": {"row": {"type": "string"}},
            "required": ["row"],
            "additionalProperties": False,
        },
        handler=_submit_checkpoint,
        description_builder="Materialize one run-owned checkpoint.",
        semantics=ToolSemanticsSpec(
            is_read_only=lambda _arguments: False,
            can_execute_online=lambda _arguments: True,
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=lambda arguments: (
                ResourceClaim("run_checkpoint", str(arguments["row"]), "write"),
            ),
        ),
    )
    registry = ResponseToolRegistry(
        tools=[tool_def.render_tool()],
        custom_tool_handlers={tool_def.name: _submit_checkpoint},
        tool_defs=(tool_def,),
        request_ctx=build_vestry_loop_tool_pool_request(
            provider="gemini", model="gemini-test"
        ),
    )

    client = _GatedClient()
    _ = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=registry,
        ).run(
            model="gemini-test",
            input=[{"role": "user", "content": "checkpoint"}],
            tools=registry.tools,
            tool_goal_complete=checkpoint_written.is_set,
        )
    ]

    assert checkpoint_written.is_set()
    assert client.turn == 1


@pytest.mark.asyncio
async def test_ordinary_write_remains_sealed_until_provider_completion() -> None:
    from vestry.orchestrator.tool_contract import (
        ToolCatalogSpec,
        ToolDef,
        ToolPermissionSpec,
        ToolSemanticsSpec,
    )
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime.loop.model_loop import ModelToolLoop

    provider_completed = False

    class _StreamingClient:
        turn = 0

        async def create(self, **_kwargs: object):
            self.turn += 1

            async def _generator():
                nonlocal provider_completed
                if self.turn == 1:
                    yield ResponseToolCall(
                        call_id="write-1",
                        tool_name="external_write",
                        arguments="{}",
                    )
                    assert provider_completed is False
                    yield ResponseCompleted(
                        response_id="resp-write",
                        usage={},
                        sources=[],
                    )
                    provider_completed = True
                    return
                yield ResponseTextDelta(text="done")
                yield ResponseCompleted(
                    response_id="resp-final",
                    usage={},
                    sources=[],
                )

            return _generator()

    async def external_write(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "write-1"
        assert provider_completed is True
        return {"ok": True}

    tool_def = ToolDef(
        name="external_write",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=external_write,
        description_builder="Perform an external write.",
        semantics=ToolSemanticsSpec(is_read_only=lambda _arguments: False),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        catalog=ToolCatalogSpec(permission_class="write"),
    )
    registry = ResponseToolRegistry(
        tools=[tool_def.render_tool()],
        custom_tool_handlers={tool_def.name: external_write},
        tool_defs=(tool_def,),
        request_ctx=build_vestry_loop_tool_pool_request(
            provider="gemini", model="gemini-test"
        ),
    )

    _ = [
        event
        async for event in ModelToolLoop(
            client=_StreamingClient(),
            tool_registry=registry,
        ).run(
            model="gemini-test",
            input=[{"role": "user", "content": "write"}],
            tools=registry.tools,
        )
    ]


@pytest.mark.asyncio
async def test_model_tool_loop_parallel_tools_emit_deterministic_events() -> None:
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
    )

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

    async def _tool_a(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        nonlocal active, max_active
        del arguments
        assert call_id == "call_1"
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.03)
        active -= 1
        return {"summary": "ran tool_a"}

    async def _tool_b(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        nonlocal active, max_active
        del arguments
        assert call_id == "call_2"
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
                semantics=ToolSemanticsSpec(),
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
                semantics=ToolSemanticsSpec(),
            ),
        ),
        request_ctx=build_vestry_loop_tool_pool_request(
            provider="gemini", model="gemini-test"
        ),
    )

    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
        scheduler_max_concurrency=2,
    )

    events = [
        event
        async for event in loop.run(
            model="gemini-test",
            input=[{"role": "user", "content": "Run both tools"}],
            tools=registry.tools,
        )
    ]
    non_reasoning_events = events

    assert max_active == 2
    assert [type(event).__name__ for event in non_reasoning_events] == [
        "RuntimeWorkUpdate",
        "RuntimeToolStart",
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeToolEnd",
        "RuntimeTextDelta",
        "RuntimeCompleted",
    ]
    assert [event.call_id for event in non_reasoning_events[1:3]] == [
        "call_1",
        "call_2",
    ]
    assert [
        event.call_id
        for event in non_reasoning_events[3:5]
        if isinstance(event, RuntimeToolEnd)
    ] == ["call_2", "call_1"]
    assert non_reasoning_events[5] == RuntimeTextDelta(text="Parallel tools completed.")
    assert non_reasoning_events[6] == RuntimeCompleted(
        response_id="resp_2",
        usage={
            "input_tokens": 14,
            "cached_input_tokens": 0,
            "output_tokens": 11,
            "reasoning_tokens": 0,
        },
    )


@pytest.mark.asyncio
async def test_model_tool_loop_does_not_execute_calls_after_permission_pause() -> None:
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeToolEnd,
        RuntimeToolPermissionRequest,
        RuntimeToolStart,
    )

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

    async def _tool_a(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        assert call_id == "call_ready_1"
        executed.append("tool_a")
        return {"summary": "ran tool_a"}

    async def _tool_b(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        assert call_id == "call_ready_2"
        executed.append("tool_b")
        return {"summary": "ran tool_b"}

    async def _approval_tool(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_ask_1"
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
                semantics=ToolSemanticsSpec(),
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
                semantics=ToolSemanticsSpec(),
            ),
        ),
        request_ctx=build_vestry_loop_tool_pool_request(
            provider="gemini", model="gemini-test"
        ),
    )

    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=InMemoryToolPermissionStore(),
    )

    stream = loop.run(
        model="gemini-test",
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
            "provider": "gemini",
            "original_query": "Run tool a, then request approval, then tool b",
        },
    )
    non_reasoning_events = []
    try:
        async for event in stream:
            non_reasoning_events.append(event)
            if isinstance(event, RuntimeToolPermissionRequest):
                break
    finally:
        await stream.aclose()

    assert executed == ["tool_a"]
    assert [type(event).__name__ for event in non_reasoning_events] == [
        "RuntimeWorkUpdate",
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeToolPermissionRequest",
    ]
    assert non_reasoning_events[1] == RuntimeToolStart(
        call_id="call_ready_1",
        tool_name="tool_a",
        is_native=False,
    )
    assert isinstance(non_reasoning_events[2], RuntimeToolEnd)
    assert non_reasoning_events[3] == RuntimeToolPermissionRequest(
        call_id="call_ask_1",
        tool_name="approval_tool",
        arguments={},
        reason="This tool requires explicit user interaction before it can run.",
        matched_rule="requires-user-interaction",
    )
