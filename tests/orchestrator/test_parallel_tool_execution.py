from __future__ import annotations

import asyncio

import pytest

from tests.support.responses import assistant_message_events
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)


def _snapshot(handlers, *, tool_defs=None, request=None):
    defs = tool_defs or tuple(
        ToolDef(
            name=name,
            input_schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            handler=handler,
            description_builder=f"Run {name}.",
            display=ToolDisplaySpec(capability_kind="read"),
        )
        for name, handler in handlers.items()
    )
    return compile_tool_execution_snapshot(
        ToolRegistry(tuple(defs)),
        request if isinstance(request, ToolPoolRequest) else None,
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
async def test_loop_commits_complete_calls_then_runs_them_in_parallel() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    handler_calls: list[str] = []
    handler_call_ids: list[str] = []
    tool_a_started = asyncio.Event()
    tool_b_started = asyncio.Event()
    provider_completed = False

    class _StreamingClient:
        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []
            self._turn = 0

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)
            self._turn += 1

            async def _generator():
                nonlocal provider_completed
                if self._turn == 1:
                    yield ResponseToolCall(
                        call_id="call_1",
                        tool_name="tool_a",
                        arguments="{}",
                    )
                    yield ResponseToolCall(
                        call_id="call_2",
                        tool_name="tool_b",
                        arguments="{}",
                    )
                    provider_completed = True
                    yield ResponseCompleted(
                        response_id="resp_1",
                        usage={
                            "input_tokens": 10,
                            "output_tokens": 8,
                            "reasoning_tokens": 0,
                        },
                    )
                    return

                for event in assistant_message_events("Buffered turn executed."):
                    yield event
                yield ResponseCompleted(
                    response_id="resp_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 3,
                        "reasoning_tokens": 0,
                    },
                )

            return _generator()

    async def _tool_a(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        assert provider_completed is True
        handler_calls.append("tool_a")
        handler_call_ids.append(call_id)
        tool_a_started.set()
        await asyncio.wait_for(tool_b_started.wait(), timeout=1)
        return {"summary": "ran tool_a"}

    async def _tool_b(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        assert provider_completed is True
        handler_calls.append("tool_b")
        handler_call_ids.append(call_id)
        tool_b_started.set()
        await asyncio.wait_for(tool_a_started.wait(), timeout=1)
        return {"summary": "ran tool_b"}

    loop = ModelToolLoop(
        client=_StreamingClient(),
        tool_registry=_snapshot({"tool_a": _tool_a, "tool_b": _tool_b}),
    )

    _ = [
        event
        async for event in loop.run(
            model="gemini-test",
            input=[{"role": "user", "content": "Run both tools"}],
        )
    ]

    assert set(handler_calls) == {"tool_a", "tool_b"}
    assert set(handler_call_ids) == {"call_1", "call_2"}


@pytest.mark.asyncio
async def test_tool_result_waits_for_provider_terminal_commit() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeToolEnd

    provider_waiting = asyncio.Event()
    release_provider = asyncio.Event()
    provider_completed = False
    lifecycle: list[str] = []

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
                    provider_waiting.set()
                    await asyncio.wait_for(release_provider.wait(), timeout=1)
                    provider_completed = True
                    lifecycle.append("provider_completed")
                    yield ResponseCompleted(
                        response_id="resp_open",
                        usage={},
                    )
                    return
                for event in assistant_message_events("done"):
                    yield event
                yield ResponseCompleted(
                    response_id="resp_final",
                    usage={},
                )

            return _generator()

    async def _fast_tool(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_fast"
        assert provider_completed is True
        lifecycle.append("handler")
        return {"summary": "visible after terminal commit"}

    stream = ModelToolLoop(
        client=_GatedClient(),
        tool_registry=_snapshot({"fast_tool": _fast_tool}),
    ).run(
        model="gemini-test",
        input=[{"role": "user", "content": "run"}],
    )

    async def _consume() -> list[object]:
        events: list[object] = []
        async for event in stream:
            events.append(event)
            if isinstance(event, RuntimeToolEnd):
                lifecycle.append("tool_end")
        return events

    consumer = asyncio.create_task(_consume())
    await asyncio.wait_for(provider_waiting.wait(), timeout=1)
    assert lifecycle == []
    release_provider.set()
    events = await asyncio.wait_for(consumer, timeout=1)

    assert any(isinstance(event, RuntimeToolEnd) for event in events)
    assert lifecycle == ["provider_completed", "handler", "tool_end"]


@pytest.mark.asyncio
async def test_idempotent_run_checkpoint_waits_for_commit_and_final_answer() -> None:
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolRuntimeSpec,
        ToolSemanticsSpec,
    )
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.runtime.loop.model_loop import ModelToolLoop

    checkpoint_written = asyncio.Event()
    provider_waiting = asyncio.Event()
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
                        call_id="checkpoint-1",
                        tool_name="submit_checkpoint",
                        arguments='{"row":"r0"}',
                    )
                    provider_waiting.set()
                    await asyncio.wait_for(release_provider.wait(), timeout=1)
                    provider_completed = True
                    yield ResponseCompleted(response_id="resp-1", usage={})
                    return
                assert checkpoint_written.is_set()
                for event in assistant_message_events("done"):
                    yield event
                yield ResponseCompleted(response_id="resp-2", usage={})

            return _generator()

    async def _submit_checkpoint(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "checkpoint-1"
        assert arguments == {"row": "r0"}
        assert release_provider.is_set()
        assert provider_completed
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
            can_execute_online=lambda _arguments: True,
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=lambda arguments: (
                ResourceClaim("run_checkpoint", str(arguments["row"]), "write"),
            ),
        ),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        display=ToolDisplaySpec(capability_kind="action"),
    )
    registry = _snapshot(
        {tool_def.name: _submit_checkpoint},
        tool_defs=(tool_def,),
        request=build_vestry_loop_tool_pool_request(
            provider="gemini", model="gemini-test"
        ),
    )

    client = _GatedClient()

    async def _consume() -> list[object]:
        return [
            event
            async for event in ModelToolLoop(
                client=client,
                tool_registry=registry,
            ).run(
                model="gemini-test",
                input=[{"role": "user", "content": "checkpoint"}],
            )
        ]

    consumer = asyncio.create_task(_consume())
    await asyncio.wait_for(provider_waiting.wait(), timeout=1)
    assert checkpoint_written.is_set() is False
    release_provider.set()
    _ = await asyncio.wait_for(consumer, timeout=1)

    assert checkpoint_written.is_set()
    assert client.turn == 2


@pytest.mark.asyncio
async def test_ordinary_write_remains_sealed_until_provider_completion() -> None:
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolRuntimeSpec,
        ToolSemanticsSpec,
    )
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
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
                    )
                    provider_completed = True
                    return
                for event in assistant_message_events("done"):
                    yield event
                yield ResponseCompleted(
                    response_id="resp-final",
                    usage={},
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
        semantics=ToolSemanticsSpec(),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("external", "*", "write"),),
        ),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        display=ToolDisplaySpec(capability_kind="action"),
    )
    registry = _snapshot(
        {tool_def.name: external_write},
        tool_defs=(tool_def,),
        request=build_vestry_loop_tool_pool_request(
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
        )
    ]


@pytest.mark.asyncio
async def test_model_tool_loop_parallel_tools_emit_deterministic_events() -> None:
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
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
                ),
            ],
            [
                *assistant_message_events("Parallel tools completed."),
                ResponseCompleted(
                    response_id="resp_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 3,
                        "reasoning_tokens": 0,
                    },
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

    registry = _snapshot(
        {"tool_a": _tool_a, "tool_b": _tool_b},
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
                display=ToolDisplaySpec(capability_kind="read"),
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
                display=ToolDisplaySpec(capability_kind="read"),
            ),
        ),
        request=build_vestry_loop_tool_pool_request(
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
        "RuntimeAssistantMessageStart",
        "RuntimeAssistantMessageDelta",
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
    assert non_reasoning_events[7] == RuntimeTextDelta(text="Parallel tools completed.")
    assert non_reasoning_events[8] == RuntimeCompleted(
        response_id="resp_2",
        usage={
            "input_tokens": 14,
            "cached_input_tokens": 0,
            "output_tokens": 11,
            "reasoning_tokens": 0,
        },
    )


@pytest.mark.parametrize(
    (
        "provider",
        "parallel_tool_calls",
        "execute_online",
        "expected_max_active",
    ),
    [
        ("deepseek", False, True, 1),
        ("deepseek", False, False, 1),
        ("deepseek", True, False, 2),
        ("gemini", False, False, 1),
    ],
)
@pytest.mark.asyncio
async def test_model_tool_loop_projects_parallel_tool_policy_into_scheduler(
    provider: str,
    parallel_tool_calls: bool,
    execute_online: bool,
    expected_max_active: int,
) -> None:
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolPermissionSpec,
        ToolRuntimeSpec,
        ToolSemanticsSpec,
    )
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(call_id="call_1", tool_name="tool_a", arguments="{}"),
                ResponseToolCall(call_id="call_2", tool_name="tool_b", arguments="{}"),
                ResponseCompleted(response_id="resp_1", usage={}),
            ],
            [
                *assistant_message_events("Tools completed."),
                ResponseCompleted(response_id="resp_2", usage={}),
            ],
        ]
    )
    active = 0
    max_active = 0
    starts: list[str] = []

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        nonlocal active, max_active
        del arguments
        starts.append(call_id)
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.02)
        active -= 1
        return {"summary": f"ran {call_id}"}

    tool_defs = tuple(
        ToolDef(
            name=tool_name,
            input_schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            handler=_handler,
            description_builder=f"Run {tool_name}.",
            semantics=ToolSemanticsSpec(),
            permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
            catalog=ToolCatalogSpec(
                permission_class="read" if execute_online else "write",
                resource_claims=(
                    ResourceClaim(
                        "row",
                        tool_name,
                        "read" if execute_online else "write",
                    ),
                ),
            ),
            runtime=ToolRuntimeSpec(
                execution_mode=(
                    ExecutionMode.READ
                    if execute_online
                    else ExecutionMode.EXTERNAL_WRITE
                )
            ),
            display=ToolDisplaySpec(
                capability_kind="read" if execute_online else "action"
            ),
        )
        for tool_name in ("tool_a", "tool_b")
    )
    registry = _snapshot(
        {"tool_a": _handler, "tool_b": _handler},
        tool_defs=tool_defs,
        request=build_vestry_loop_tool_pool_request(
            provider=provider,
            model=f"{provider}-test",
        ),
    )

    _ = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=registry,
            scheduler_max_concurrency=2,
        ).run(
            model=f"{provider}-test",
            input=[{"role": "user", "content": "Run both tools"}],
            parallel_tool_calls=parallel_tool_calls,
        )
    ]

    assert starts == ["call_1", "call_2"]
    assert max_active == expected_max_active
    assert client.create_calls[0]["parallel_tool_calls"] is parallel_tool_calls


@pytest.mark.asyncio
async def test_model_tool_loop_does_not_execute_calls_after_permission_pause() -> None:
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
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

    registry = _snapshot(
        {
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
                display=ToolDisplaySpec(capability_kind="read"),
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
                display=ToolDisplaySpec(
                    capability_kind="action",
                    interaction_kind="permission",
                ),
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
                display=ToolDisplaySpec(capability_kind="read"),
            ),
        ),
        request=build_vestry_loop_tool_pool_request(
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
