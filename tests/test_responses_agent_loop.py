from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest

from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningUpdate,
    ResponseSource,
    ResponseTextDelta,
    ResponseToolCall,
)


class _FakeResponsesClient:
    def __init__(self, streams: list[list[object]]) -> None:
        self._streams = streams
        self.create_calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> AsyncGenerator[object, None]:
        self.create_calls.append(kwargs)
        events = self._streams.pop(0)

        async def _generator() -> AsyncGenerator[object, None]:
            for event in events:
                yield event

        return _generator()


@pytest.mark.asyncio
async def test_onboarding_route_closes_out_gracefully_at_total_tool_limit() -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    streams = [
        [
            ResponseToolCall(
                call_id=f"call_{index}",
                tool_name="onboarding_stage_review",
                arguments="{}",
            ),
            ResponseCompleted(
                response_id=f"resp_{index}",
                usage={
                    "input_tokens": 1,
                    "output_tokens": 1,
                    "reasoning_tokens": 0,
                },
                sources=[],
            ),
        ]
        for index in range(7)
    ]
    streams.append(
        [
            ResponseTextDelta(
                text="I saved the progress from this turn. Please continue."
            ),
            ResponseCompleted(
                response_id="resp_closeout",
                usage={
                    "input_tokens": 1,
                    "output_tokens": 8,
                    "reasoning_tokens": 0,
                },
                sources=[],
            ),
        ]
    )
    client = _FakeResponsesClient(streams)
    executed = 0

    async def review(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal executed
        executed += 1
        return {"error": True, "summary": "invalid draft"}

    loop = ResponsesAgentLoop(
        client=client,
        custom_tool_handlers={"onboarding_stage_review": review},
    )

    events = [
        event
        async for event in loop.run(
            model="gemini-test",
            input=[{"role": "user", "content": "30/50/20"}],
            tools=[
                {
                    "type": "function",
                    "name": "onboarding_stage_review",
                    "description": "Review the current onboarding stage.",
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
            metadata={"current_route": "/onboarding"},
        )
    ]

    assert executed == 6
    assert len(client.create_calls) == 8
    closeout_call = client.create_calls[-1]
    assert closeout_call["tools"] is None
    assert closeout_call["tool_choice"] is None
    assert closeout_call["max_tool_calls"] is None
    assert closeout_call["parallel_tool_calls"] is None
    assert closeout_call["previous_response_id"] == "resp_6"
    assert isinstance(closeout_call["input"], list)
    synthetic_output = closeout_call["input"][0]
    assert synthetic_output["type"] == "function_call_output"
    assert synthetic_output["call_id"] == "call_6"
    assert json.loads(synthetic_output["output"]) == {
        "kind": "onboarding_tool_limit_reached",
        "status": "not_executed",
        "summary": "No further onboarding actions were executed in this turn.",
        "instruction": (
            "Give the user a concise progress update and ask them to continue "
            "in a new message. Do not call any more tools in this turn."
        ),
    }
    assert RuntimeTextDelta(
        text="I saved the progress from this turn. Please continue."
    ) in events
    assert isinstance(events[-1], RuntimeCompleted)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool_name", "tool_output"),
    [
        (
            "onboarding_stage_review",
            {"kind": "onboarding_stage_review", "reviewed_step": "baseline"},
        ),
        (
            "onboarding_complete",
            {"kind": "onboarding_completion", "state": {"status": "completed"}},
        ),
    ],
)
async def test_successful_onboarding_transition_forces_text_only_closeout(
    tool_name: str,
    tool_output: dict[str, object],
) -> None:
    from vestry.orchestrator.responses_loop import ResponsesAgentLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_transition",
                    tool_name=tool_name,
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp_transition",
                    usage={
                        "input_tokens": 1,
                        "output_tokens": 1,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="The stage is ready. Here is what comes next."),
                ResponseCompleted(
                    response_id="resp_closeout",
                    usage={
                        "input_tokens": 1,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )
    executed = 0

    async def handler(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal executed
        executed += 1
        return tool_output

    loop = ResponsesAgentLoop(
        client=client,
        custom_tool_handlers={tool_name: handler},
    )

    _ = [
        event
        async for event in loop.run(
            model="gemini-test",
            input=[{"role": "user", "content": "Looks good"}],
            tools=[
                {
                    "type": "function",
                    "name": tool_name,
                    "description": "Advance onboarding.",
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
            metadata={"current_route": "/onboarding"},
        )
    ]

    assert executed == 1
    assert len(client.create_calls) == 2
    assert client.create_calls[1]["tools"] is None
    assert client.create_calls[1]["tool_choice"] is None
    assert client.create_calls[1]["max_tool_calls"] is None
    assert client.create_calls[1]["parallel_tool_calls"] is None
    assert client.create_calls[1]["previous_response_id"] == "resp_transition"


@pytest.mark.asyncio
async def test_onboarding_review_validation_result_keeps_tools_available() -> None:
    from vestry.orchestrator.responses_loop import ResponsesAgentLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_validation",
                    tool_name="onboarding_stage_review",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp_validation",
                    usage={"input_tokens": 1, "output_tokens": 1},
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="One detail is still missing."),
                ResponseCompleted(
                    response_id="resp_followup",
                    usage={"input_tokens": 1, "output_tokens": 5},
                    sources=[],
                ),
            ],
        ]
    )

    async def review(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "kind": "onboarding_stage_review_validation",
            "reviewed": False,
        }

    tool = {
        "type": "function",
        "name": "onboarding_stage_review",
        "description": "Review the current onboarding stage.",
        "parameters": {"type": "object", "properties": {}},
    }
    loop = ResponsesAgentLoop(
        client=client,
        custom_tool_handlers={"onboarding_stage_review": review},
    )

    _ = [
        event
        async for event in loop.run(
            model="gemini-test",
            input=[{"role": "user", "content": "Looks good"}],
            tools=[tool],
            metadata={"current_route": "/onboarding"},
        )
    ]

    assert client.create_calls[1]["tools"] == [tool]
    assert client.create_calls[1]["tool_choice"] is None


@pytest.mark.asyncio
async def test_responses_agent_loop_executes_tool_cycle_and_resumes_previous_response() -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeCompleted,
        RuntimeSource,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolStart,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_1",
                    tool_name="quant_get_balance",
                    arguments='{"include_breakdown":true}',
                ),
                ResponseReasoningUpdate(reasoning_tokens=2),
                ResponseCompleted(
                    response_id="resp_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 2,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Net worth is [ref:q_001]."),
                ResponseReasoningUpdate(reasoning_tokens=1),
                ResponseCompleted(
                    response_id="resp_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 14,
                        "reasoning_tokens": 1,
                    },
                    sources=[
                        ResponseSource(
                            url="https://example.com/runway",
                            title="Runway note",
                            source_type="web",
                        )
                    ],
                ),
            ],
        ]
    )

    async def quant_get_balance(arguments: dict[str, object]) -> dict[str, object]:
        assert arguments == {"include_breakdown": True}
        return {
            "summary": "Fetched balance snapshot",
            "facts": [
                {
                    "id": "q_001",
                    "label": "Net Worth",
                    "display_value": "HKD 100",
                }
            ],
            "balance": {"net_worth": 100},
        }

    loop = ResponsesAgentLoop(
        client=client,
        custom_tool_handlers={"quant_get_balance": quant_get_balance},
    )

    events = [
        event
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "How much am I worth?"}],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "quant_get_balance",
                        "description": "Get current balance snapshot.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "include_breakdown": {"type": "boolean"},
                            },
                            "additionalProperties": False,
                        },
                    },
                },
                {"type": "web_search"},
            ],
        )
    ]
    non_reasoning_events = [
        event for event in events if type(event).__name__ != "RuntimeReasoning"
    ]

    assert [type(event).__name__ for event in non_reasoning_events] == [
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeTextDelta",
        "RuntimeSource",
        "RuntimeCompleted",
    ]

    assert non_reasoning_events[0] == RuntimeToolStart(
        call_id="call_1",
        tool_name="quant_get_balance",
        is_native=False,
        arguments={"include_breakdown": True},
    )
    assert non_reasoning_events[1] == RuntimeToolEnd(
        call_id="call_1",
        tool_name="quant_get_balance",
        is_native=False,
        summary="Fetched balance snapshot",
        output={
            "summary": "Fetched balance snapshot",
            "facts": [
                {
                    "id": "q_001",
                    "label": "Net Worth",
                    "display_value": "HKD 100",
                }
            ],
            "balance": {"net_worth": 100},
        },
        duration_ms=non_reasoning_events[1].duration_ms,
        facts=[
            {
                "id": "q_001",
                "label": "Net Worth",
                "display_value": "HKD 100",
            }
        ],
    )
    assert non_reasoning_events[1].duration_ms >= 0
    assert non_reasoning_events[2] == RuntimeTextDelta(text="Net worth is [ref:q_001].")
    assert non_reasoning_events[3] == RuntimeSource(
        url="https://example.com/runway",
        title="Runway note",
        source_type="web",
    )
    assert non_reasoning_events[4] == RuntimeCompleted(
        response_id="resp_2",
        usage={
            "input_tokens": 14,
            "output_tokens": 22,
            "reasoning_tokens": 3,
        },
    )

    assert len(client.create_calls) == 2
    assert client.create_calls[0]["input"] == [
        {"role": "user", "content": "How much am I worth?"}
    ]
    assert client.create_calls[0]["stream"] is True
    assert client.create_calls[1]["previous_response_id"] == "resp_1"
    assert client.create_calls[1]["input"] == [
        {
            "type": "function_call_output",
            "call_id": "call_1",
            "output": json.dumps(
                {
                    "summary": "Fetched balance snapshot",
                    "facts": [
                        {
                            "id": "q_001",
                            "label": "Net Worth",
                            "display_value": "HKD 100",
                        }
                    ],
                    "balance": {"net_worth": 100},
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
    ]


@pytest.mark.asyncio
async def test_responses_agent_loop_emits_permission_request_and_stores_pending_resume_state() -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeToolPermissionRequest,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_orchestrator_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_ask_1",
                    tool_name="propose_transaction",
                    arguments='{"amount":88.2}',
                ),
                ResponseCompleted(
                    response_id="resp_ask_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )
    permission_store = InMemoryToolPermissionStore()

    handler_called = False

    async def propose_transaction(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_called
        handler_called = True
        return {"arguments": arguments}

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {"type": "object", "properties": {"amount": {"type": "number"}}},
                "strict": False,
            }
        ],
        custom_tool_handlers={"propose_transaction": propose_transaction},
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=propose_transaction,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_orchestrator_tool_pool_request(provider="xai", model="grok-test"),
    )

    loop = ResponsesAgentLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=permission_store,
    )

    stream = loop.run(
        model="grok-4.3-latest",
        input=[{"role": "user", "content": "Record a transaction"}],
        tools=registry.tools,
        metadata={
            "session_id": "sess-1",
            "actor": "dev-token",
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
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(anext(stream), timeout=0.01)
    finally:
        await stream.aclose()

    assert handler_called is False
    assert non_reasoning_events[0] == RuntimeToolPermissionRequest(
        call_id="call_ask_1",
        tool_name="propose_transaction",
        arguments={"amount": 88.2},
        reason="This tool requires explicit user interaction before it can run.",
        matched_rule="requires-user-interaction",
    )
    assert len(non_reasoning_events) == 1
    assert len(client.create_calls) == 1
    pending = permission_store.get(
        session_id="sess-1",
        call_id="call_ask_1",
        actor="dev-token",
    )
    assert pending.tool_name == "propose_transaction"
    assert pending.arguments == {"amount": 88.2}
    assert pending.previous_response_id == "resp_ask_1"
    assert pending.provider == "xai"
    assert pending.provider_model == "grok-4.3-latest"
    assert pending.prepared_outputs == ()


@pytest.mark.asyncio
async def test_responses_agent_loop_live_permission_resolution_wakes_suspended_turn() -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolPermissionRequest,
        RuntimeToolPermissionResolved,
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
                    call_id="call_ask_live",
                    tool_name="propose_transaction",
                    arguments='{"amount":88.2}',
                ),
                ResponseCompleted(
                    response_id="resp_ask_live",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Prepared the proposal."),
                ResponseCompleted(
                    response_id="resp_done_live",
                    usage={
                        "input_tokens": 12,
                        "output_tokens": 6,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )
    permission_store = InMemoryToolPermissionStore()
    handler_called = False

    async def propose_transaction(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_called
        handler_called = True
        return {"summary": "Prepared proposal", "arguments": arguments}

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {"type": "object", "properties": {"amount": {"type": "number"}}},
                "strict": False,
            }
        ],
        custom_tool_handlers={"propose_transaction": propose_transaction},
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=propose_transaction,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_orchestrator_tool_pool_request(provider="xai", model="grok-test"),
    )

    loop = ResponsesAgentLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=permission_store,
    )

    events: list[object] = []

    async def collect_events() -> None:
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "Record a transaction"}],
            tools=registry.tools,
            metadata={
                "session_id": "sess-live",
                "actor": "dev-token",
                "provider": "xai",
            },
        ):
            if type(event).__name__ != "RuntimeReasoning":
                events.append(event)

    task = asyncio.create_task(collect_events())
    for _ in range(50):
        if any(isinstance(event, RuntimeToolPermissionRequest) for event in events):
            break
        await asyncio.sleep(0.01)
    assert any(isinstance(event, RuntimeToolPermissionRequest) for event in events)
    assert permission_store.resolve(
        session_id="sess-live",
        call_id="call_ask_live",
        actor="dev-token",
        approved=True,
    )

    await asyncio.wait_for(task, timeout=1)

    assert handler_called is True
    assert [type(event).__name__ for event in events] == [
        "RuntimeToolPermissionRequest",
        "RuntimeToolPermissionResolved",
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeTextDelta",
        "RuntimeCompleted",
    ]
    assert events[1] == RuntimeToolPermissionResolved(
        call_id="call_ask_live",
        tool_name="propose_transaction",
        decision="allow",
        reason="User approved the action.",
        matched_rule="user-decision",
    )
    assert isinstance(events[2], RuntimeToolStart)
    assert isinstance(events[3], RuntimeToolEnd)
    assert events[4] == RuntimeTextDelta(text="Prepared the proposal.")
    assert events[5] == RuntimeCompleted(
        response_id="resp_done_live",
        usage={
            "input_tokens": 12,
            "output_tokens": 6,
            "reasoning_tokens": 0,
        },
    )


@pytest.mark.asyncio
async def test_responses_agent_loop_defers_proposal_calls_until_after_pending_ask_user_question() -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeToolPermissionRequest,
    )
    from vestry.orchestrator.tool_contract import (
        ToolDef,
        ToolPermissionSpec,
        ToolSemanticsSpec,
    )
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_orchestrator_tool_pool_request
    from vestry.orchestrator.tools import ResponseToolRegistry

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_proposal_1",
                    tool_name="propose_transaction",
                    arguments='{"amount":88.2}',
                ),
                ResponseToolCall(
                    call_id="call_ask_2",
                    tool_name="ask_user_question",
                    arguments=json.dumps(
                        {
                            "questions": [
                                {
                                    "header": "Account",
                                    "question": "Which account should record this?",
                                    "multiSelect": False,
                                    "options": [
                                        {"label": "Checking", "description": ""},
                                        {"label": "Credit", "description": ""},
                                    ],
                                }
                            ]
                        },
                        separators=(",", ":"),
                    ),
                ),
                ResponseCompleted(
                    response_id="resp_defer_ask_1",
                    usage={
                        "input_tokens": 12,
                        "output_tokens": 9,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )
    permission_store = InMemoryToolPermissionStore()
    proposal_handler_called = False

    async def propose_transaction(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal proposal_handler_called
        proposal_handler_called = True
        return {"summary": "Prepared proposal", "arguments": arguments}

    async def ask_user_question(arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Asked user", "arguments": arguments}

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "propose_transaction",
                "description": "Prepare a transaction proposal.",
                "parameters": {"type": "object", "properties": {"amount": {"type": "number"}}},
                "strict": False,
            },
            {
                "type": "function",
                "name": "ask_user_question",
                "description": "Ask the user a follow-up question.",
                "parameters": {
                    "type": "object",
                    "properties": {"questions": {"type": "array"}},
                },
                "strict": False,
            },
        ],
        custom_tool_handlers={
            "propose_transaction": propose_transaction,
            "ask_user_question": ask_user_question,
        },
        tool_defs=(
            ToolDef(
                name="propose_transaction",
                input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
                handler=propose_transaction,
                description_builder="Prepare a transaction proposal.",
                semantics=ToolSemanticsSpec(requires_user_interaction=False),
                permissions=ToolPermissionSpec(check_permissions=lambda _ctx: "allow"),
            ),
            ToolDef(
                name="ask_user_question",
                input_schema={
                    "type": "object",
                    "properties": {"questions": {"type": "array"}},
                },
                handler=ask_user_question,
                description_builder="Ask the user a follow-up question.",
                semantics=ToolSemanticsSpec(
                    is_read_only=lambda _request: True,
                    is_concurrent_safe=lambda _ctx: True,
                    requires_user_interaction=True,
                    should_defer=True,
                    always_load=True,
                ),
            ),
        ),
        request_ctx=build_orchestrator_tool_pool_request(provider="xai", model="grok-test"),
    )

    loop = ResponsesAgentLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=permission_store,
    )

    stream = loop.run(
        model="grok-4.3-latest",
        input=[{"role": "user", "content": "Record the spend, ask if account is unclear"}],
        tools=registry.tools,
        metadata={
            "session_id": "sess-defer-ask-1",
            "actor": "dev-token",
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
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(anext(stream), timeout=0.01)
    finally:
        await stream.aclose()

    assert proposal_handler_called is False
    assert non_reasoning_events[0] == RuntimeToolPermissionRequest(
        call_id="call_ask_2",
        tool_name="ask_user_question",
        arguments={
            "questions": [
                {
                    "header": "Account",
                    "question": "Which account should record this?",
                    "multiSelect": False,
                    "options": [
                        {"label": "Checking", "description": ""},
                        {"label": "Credit", "description": ""},
                    ],
                }
            ]
        },
        reason="This tool requires explicit user interaction before it can run.",
        matched_rule="requires-user-interaction",
    )
    assert len(non_reasoning_events) == 1
    pending = permission_store.get(
        session_id="sess-defer-ask-1",
        call_id="call_ask_2",
        actor="dev-token",
    )
    assert pending.tool_name == "ask_user_question"
    assert pending.prepared_outputs == ()
    with pytest.raises(KeyError):
        permission_store.get(
            session_id="sess-defer-ask-1",
            call_id="call_proposal_1",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_responses_agent_loop_turns_invalid_ask_user_question_into_tool_error() -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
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
                    call_id="call_ask_invalid_1",
                    tool_name="ask_user_question",
                    arguments=json.dumps(
                        {
                            "questions": [
                                {
                                    "header": "支付账户",
                                    "question": "这些收入（16600、16200）都是汇丰 One 吗？",
                                    "multiSelect": False,
                                    "options": [
                                        {
                                            "label": "是，都是汇丰 One",
                                            "description": "两笔都入账到同一账户",
                                        },
                                        {
                                            "label": "不是，需要分别确认",
                                            "description": "至少有一笔不同",
                                        },
                                    ],
                                }
                            ]
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                ),
                ResponseCompleted(
                    response_id="resp_invalid_ask_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(
                    text="Need separate clarification questions for each transaction."
                ),
                ResponseCompleted(
                    response_id="resp_invalid_ask_2",
                    usage={
                        "input_tokens": 5,
                        "output_tokens": 7,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )
    permission_store = InMemoryToolPermissionStore()

    async def ask_user_question(arguments: dict[str, object]) -> dict[str, object]:
        return {"arguments": arguments}

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "ask_user_question",
                "description": "Ask the user to clarify a bookkeeping ambiguity.",
                "parameters": {"type": "object", "properties": {}},
                "strict": False,
            }
        ],
        custom_tool_handlers={"ask_user_question": ask_user_question},
        tool_defs=(
            ToolDef(
                name="ask_user_question",
                input_schema={"type": "object", "properties": {}},
                handler=ask_user_question,
                description_builder="Ask the user to clarify a bookkeeping ambiguity.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_orchestrator_tool_pool_request(provider="xai", model="grok-test"),
    )

    loop = ResponsesAgentLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=permission_store,
    )

    events = [
        event
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "记账：3 月 31 日收入 16600，今天收入 16200"}],
            tools=registry.tools,
            metadata={
                "session_id": "sess-1",
                "actor": "dev-token",
                "provider": "xai",
            },
        )
    ]
    non_reasoning_events = [
        event for event in events if type(event).__name__ != "RuntimeReasoning"
    ]

    assert [type(event).__name__ for event in non_reasoning_events] == [
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeTextDelta",
        "RuntimeCompleted",
    ]
    assert non_reasoning_events[0] == RuntimeToolStart(
        call_id="call_ask_invalid_1",
        tool_name="ask_user_question",
        is_native=False,
        arguments={
            "questions": [
                {
                    "header": "支付账户",
                    "question": "这些收入（16600、16200）都是汇丰 One 吗？",
                    "multiSelect": False,
                    "options": [
                        {
                            "label": "是，都是汇丰 One",
                            "description": "两笔都入账到同一账户",
                        },
                        {
                            "label": "不是，需要分别确认",
                            "description": "至少有一笔不同",
                        },
                    ],
                }
            ]
        },
    )
    assert isinstance(non_reasoning_events[1], RuntimeToolEnd)
    assert non_reasoning_events[1].tool_name == "ask_user_question"
    assert non_reasoning_events[1].output["kind"] == "tool_error"
    assert non_reasoning_events[1].output["error_code"] == "tool_execution_failed"
    assert "at most one transaction or line item" in non_reasoning_events[1].output["summary"]
    assert non_reasoning_events[2] == RuntimeTextDelta(
        text="Need separate clarification questions for each transaction."
    )
    assert non_reasoning_events[3] == RuntimeCompleted(
        response_id="resp_invalid_ask_2",
        usage={
            "input_tokens": 5,
            "output_tokens": 7,
            "reasoning_tokens": 0,
        },
    )
    with pytest.raises(KeyError):
        permission_store.get(
            session_id="sess-1",
            call_id="call_ask_invalid_1",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_responses_agent_loop_replaces_large_tool_outputs_with_persisted_reference(
    tmp_path: Path,
) -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolStart,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolResultSpec
    from vestry.orchestrator.tool_pool import build_orchestrator_tool_pool_request
    from vestry.orchestrator.tool_result_store import FileToolResultStore
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.orchestrator.tools import ResponseToolRegistry

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_heavy_1",
                    tool_name="quant_deep_scan",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp_heavy_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Referenced heavy result."),
                ResponseCompleted(
                    response_id="resp_heavy_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 6,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )

    async def quant_deep_scan(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Heavy ledger export",
            "metrics": {
                "runway_months": 7.5,
                "avg_burn": 12_500,
            },
            "rows": [
                {"month": f"2026-{index:02d}", "net_cash_flow": -18_000 - index}
                for index in range(1, 24)
            ],
        }

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "quant_deep_scan",
                "description": "Run deep financial scan.",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
                "strict": False,
            }
        ],
        custom_tool_handlers={"quant_deep_scan": quant_deep_scan},
        tool_defs=(
            ToolDef(
                name="quant_deep_scan",
                input_schema={"type": "object", "properties": {}, "additionalProperties": False},
                handler=quant_deep_scan,
                description_builder="Run deep financial scan.",
                results=ToolResultSpec(
                    persist_above_chars=120,
                    fetch_tool_name="tool_result_fetch",
                ),
            ),
        ),
        request_ctx=build_orchestrator_tool_pool_request(provider="xai", model="grok-test"),
    )
    result_store = FileToolResultStore(base_dir=tmp_path)
    runtime_state = ToolRuntimeState()
    loop = ResponsesAgentLoop(
        client=client,
        tool_registry=registry,
        tool_result_store=result_store,
        tool_runtime_state=runtime_state,
    )

    events = [
        event
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "Run the deep scan"}],
            tools=registry.tools,
            metadata={"session_id": "sess-1"},
        )
    ]
    non_reasoning_events = [
        event for event in events if type(event).__name__ != "RuntimeReasoning"
    ]

    assert non_reasoning_events[0] == RuntimeToolStart(
        call_id="call_heavy_1",
        tool_name="quant_deep_scan",
        is_native=False,
    )
    assert isinstance(non_reasoning_events[1], RuntimeToolEnd)
    assert non_reasoning_events[1].tool_name == "quant_deep_scan"
    assert non_reasoning_events[1].output["kind"] == "tool_result_reference"
    assert non_reasoning_events[1].output["tool_name"] == "quant_deep_scan"
    assert non_reasoning_events[1].output["fetch_tool"] == "tool_result_fetch"
    assert non_reasoning_events[1].output["preview"] == {
        "summary": "Heavy ledger export",
        "key_metrics": {
            "metrics.runway_months": 7.5,
            "metrics.avg_burn": 12_500,
        },
    }
    assert non_reasoning_events[2] == RuntimeTextDelta(text="Referenced heavy result.")
    assert non_reasoning_events[3] == RuntimeCompleted(
        response_id="resp_heavy_2",
        usage={
            "input_tokens": 4,
            "output_tokens": 6,
            "reasoning_tokens": 0,
        },
    )

    reference_id = non_reasoning_events[1].output["reference_id"]
    persisted = runtime_state.reference_for_call("call_heavy_1")
    assert persisted is not None
    assert persisted.reference_id == reference_id
    assert Path(persisted.path).exists()
    assert client.create_calls[1]["previous_response_id"] == "resp_heavy_1"
    assert client.create_calls[1]["input"] == [
        {
            "type": "function_call_output",
            "call_id": "call_heavy_1",
            "output": json.dumps(
                non_reasoning_events[1].output,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
    ]


@pytest.mark.asyncio
async def test_responses_agent_loop_refreshes_visible_tools_after_tool_search_discovers_deferred_tools() -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolStart,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_pool import build_orchestrator_tool_pool_request
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.orchestrator.tools import ResponseToolRegistry

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_search_1",
                    tool_name="tool_search",
                    arguments=(
                        '{"query":"allocation","select_names":["risk_optimize_allocation"]}'
                    ),
                ),
                ResponseCompleted(
                    response_id="resp_search_1",
                    usage={
                        "input_tokens": 12,
                        "output_tokens": 9,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseToolCall(
                    call_id="call_risk_1",
                    tool_name="risk_optimize_allocation",
                    arguments='{"target_return":0.1}',
                ),
                ResponseCompleted(
                    response_id="resp_risk_1",
                    usage={
                        "input_tokens": 8,
                        "output_tokens": 6,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Allocation tool loaded and executed."),
                ResponseCompleted(
                    response_id="resp_risk_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 5,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )

    async def tool_search(arguments: dict[str, object]) -> dict[str, object]:
        assert arguments == {
            "query": "allocation",
            "select_names": ["risk_optimize_allocation"],
        }
        return {
            "summary": "Discovered 1 deferred tool.",
            "matches": [
                {
                    "name": "risk_optimize_allocation",
                    "description": "Optimize a portfolio allocation for a target return.",
                }
            ],
            "discovered_tool_names": ["risk_optimize_allocation"],
        }

    async def risk_optimize_allocation(
        arguments: dict[str, object],
    ) -> dict[str, object]:
        assert arguments == {"target_return": 0.1}
        return {
            "summary": "Optimized allocation.",
            "weights": {"stocks": 0.6, "bonds": 0.4},
        }

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "tool_search",
                "description": "Search deferred tools and discover selected matches.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "select_names": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
                "strict": False,
            }
        ],
        custom_tool_handlers={
            "tool_search": tool_search,
            "risk_optimize_allocation": risk_optimize_allocation,
        },
        tool_defs=(
            ToolDef(
                name="tool_search",
                input_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "select_names": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
                handler=tool_search,
                description_builder="Search deferred tools and discover selected matches.",
                semantics=ToolSemanticsSpec(always_load=True),
            ),
            ToolDef(
                name="risk_optimize_allocation",
                input_schema={
                    "type": "object",
                    "properties": {"target_return": {"type": "number"}},
                    "required": ["target_return"],
                    "additionalProperties": False,
                },
                handler=risk_optimize_allocation,
                description_builder="Optimize a portfolio allocation for a target return.",
                semantics=ToolSemanticsSpec(should_defer=True),
            ),
        ),
        request_ctx=build_orchestrator_tool_pool_request(
            provider="xai",
            model="grok-test",
        ),
    )
    runtime_state = ToolRuntimeState()
    loop = ResponsesAgentLoop(
        client=client,
        tool_registry=registry,
        tool_runtime_state=runtime_state,
    )

    events = [
        event
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "Find an allocation tool and use it."}],
            tools=registry.tools,
        )
    ]
    non_reasoning_events = [
        event for event in events if type(event).__name__ != "RuntimeReasoning"
    ]

    assert [type(event).__name__ for event in non_reasoning_events] == [
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeTextDelta",
        "RuntimeCompleted",
    ]
    assert non_reasoning_events[0] == RuntimeToolStart(
        call_id="call_search_1",
        tool_name="tool_search",
        is_native=False,
        arguments={
            "query": "allocation",
            "select_names": ["risk_optimize_allocation"],
        },
    )
    assert isinstance(non_reasoning_events[1], RuntimeToolEnd)
    assert non_reasoning_events[1].call_id == "call_search_1"
    assert non_reasoning_events[1].tool_name == "tool_search"
    assert non_reasoning_events[1].summary == "Discovered 1 deferred tool."
    assert non_reasoning_events[1].output == {
        "summary": "Discovered 1 deferred tool.",
        "matches": [
            {
                "name": "risk_optimize_allocation",
                "description": "Optimize a portfolio allocation for a target return.",
            }
        ],
        "discovered_tool_names": ["risk_optimize_allocation"],
    }
    assert non_reasoning_events[1].duration_ms >= 0
    assert non_reasoning_events[2] == RuntimeToolStart(
        call_id="call_risk_1",
        tool_name="risk_optimize_allocation",
        is_native=False,
        arguments={"target_return": 0.1},
    )
    assert isinstance(non_reasoning_events[3], RuntimeToolEnd)
    assert non_reasoning_events[3].call_id == "call_risk_1"
    assert non_reasoning_events[3].tool_name == "risk_optimize_allocation"
    assert non_reasoning_events[3].summary == "Optimized allocation."
    assert non_reasoning_events[3].output == {
        "summary": "Optimized allocation.",
        "weights": {"stocks": 0.6, "bonds": 0.4},
    }
    assert non_reasoning_events[3].duration_ms >= 0
    assert non_reasoning_events[4] == RuntimeTextDelta(
        text="Allocation tool loaded and executed."
    )
    assert non_reasoning_events[5] == RuntimeCompleted(
        response_id="resp_risk_2",
        usage={
            "input_tokens": 4,
            "output_tokens": 5,
            "reasoning_tokens": 0,
        },
    )

    assert runtime_state.discovered_tool_names == {"risk_optimize_allocation"}
    assert [tool["name"] for tool in client.create_calls[0]["tools"]] == ["tool_search"]
    assert [tool["name"] for tool in client.create_calls[1]["tools"]] == [
        "tool_search",
        "risk_optimize_allocation",
    ]


@pytest.mark.asyncio
async def test_responses_agent_loop_handles_tool_result_fetch_calls(
    tmp_path: Path,
) -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolStart,
    )
    from vestry.orchestrator.tool_contract import ToolDef, ToolResultSpec
    from vestry.orchestrator.tool_pool import build_orchestrator_tool_pool_request
    from vestry.orchestrator.tool_result_store import FileToolResultStore
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.orchestrator.tools import ResponseToolRegistry

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_fetch_1",
                    tool_name="tool_result_fetch",
                    arguments='{"reference_id":"tr_fetch_1","view":"full","select_path":"metrics.runway_months"}',
                ),
                ResponseCompleted(
                    response_id="resp_fetch_1",
                    usage={
                        "input_tokens": 6,
                        "output_tokens": 5,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Fetched persisted result."),
                ResponseCompleted(
                    response_id="resp_fetch_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 7,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )

    async def _placeholder_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {"arguments": arguments}

    registry = ResponseToolRegistry(
        tools=[
            {
                "type": "function",
                "name": "tool_result_fetch",
                "description": "Fetch a persisted tool result reference.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "reference_id": {"type": "string"},
                        "view": {"type": "string"},
                        "select_path": {"type": "string"},
                    },
                    "required": ["reference_id"],
                    "additionalProperties": False,
                },
                "strict": False,
            }
        ],
        custom_tool_handlers={"tool_result_fetch": _placeholder_handler},
        tool_defs=(
            ToolDef(
                name="tool_result_fetch",
                input_schema={
                    "type": "object",
                    "properties": {
                        "reference_id": {"type": "string"},
                        "view": {"type": "string"},
                        "select_path": {"type": "string"},
                    },
                    "required": ["reference_id"],
                    "additionalProperties": False,
                },
                handler=_placeholder_handler,
                description_builder="Fetch a persisted tool result reference.",
                results=ToolResultSpec(
                    never_persist=True,
                    persist_above_chars=None,
                    fetch_tool_name=None,
                ),
            ),
        ),
        request_ctx=build_orchestrator_tool_pool_request(provider="xai", model="grok-test"),
    )
    result_store = FileToolResultStore(base_dir=tmp_path)
    result_store.persist(
        session_id="sess-1",
        call_id="call_heavy_1",
        tool_name="quant_deep_scan",
        output={
            "summary": "Heavy ledger export",
            "metrics": {"runway_months": 7.5, "avg_burn": 12_500},
        },
        summary="Heavy ledger export",
        reference_kind="json_ref",
        fetch_tool_name="tool_result_fetch",
        reference_id="tr_fetch_1",
    )
    loop = ResponsesAgentLoop(
        client=client,
        tool_registry=registry,
        tool_result_store=result_store,
        tool_runtime_state=ToolRuntimeState(),
    )

    events = [
        event
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "Fetch that persisted result"}],
            tools=registry.tools,
            metadata={"session_id": "sess-1"},
        )
    ]
    non_reasoning_events = [
        event for event in events if type(event).__name__ != "RuntimeReasoning"
    ]

    assert non_reasoning_events[0] == RuntimeToolStart(
        call_id="call_fetch_1",
        tool_name="tool_result_fetch",
        is_native=False,
        arguments={
            "reference_id": "tr_fetch_1",
            "view": "full",
            "select_path": "metrics.runway_months",
        },
    )
    assert isinstance(non_reasoning_events[1], RuntimeToolEnd)
    assert non_reasoning_events[1].output == {
        "kind": "tool_result_fetch_result",
        "reference_id": "tr_fetch_1",
        "tool_name": "quant_deep_scan",
        "view": "full",
        "selected_path": "metrics.runway_months",
        "value": 7.5,
    }
    assert non_reasoning_events[2] == RuntimeTextDelta(text="Fetched persisted result.")
    assert non_reasoning_events[3] == RuntimeCompleted(
        response_id="resp_fetch_2",
        usage={
            "input_tokens": 4,
            "output_tokens": 7,
            "reasoning_tokens": 0,
        },
    )
    assert client.create_calls[1]["input"] == [
        {
            "type": "function_call_output",
            "call_id": "call_fetch_1",
            "output": json.dumps(
                non_reasoning_events[1].output,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
    ]
