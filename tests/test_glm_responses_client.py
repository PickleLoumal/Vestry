from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from vestry.infrastructure.clients import glm_responses as glm_responses_module
from vestry.infrastructure.clients.glm_responses import GLMResponsesClient
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseToolCall,
)
from vestry.infrastructure.credit_costs import ProviderUsageAttempt
from vestry.runtime.provider_tool_projection import resolve_provider_tool_policy


@pytest.fixture(autouse=True)
def recorded_credit_usage(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    attempt_number = 0

    async def record(**kwargs: Any) -> None:
        calls.append(kwargs)

    async def start_attempt(**kwargs: Any) -> ProviderUsageAttempt:
        nonlocal attempt_number
        attempt_number += 1
        return ProviderUsageAttempt(
            id=f"attempt-{attempt_number}",
            provider="glm",
            provider_account_id=kwargs["provider_account_id"],
            model=kwargs["model"],
            usage_kind="inference",
            input_type=None,
            user_id=kwargs["user_id"],
            billing_scope="user" if kwargs["user_id"] else "platform",
            scenario=kwargs["scenario"],
            run_id=kwargs["run_id"],
            session_id=kwargs["session_id"],
            provider_pricing_version="zai-on-demand-2026-07-18",
            request_started_at=datetime(2026, 7, 23, tzinfo=UTC),
            status="started",
            payload_hash=f"attempt-hash-{attempt_number}",
        )

    async def mark_uncertain(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(glm_responses_module, "record_ai_usage", record)
    monkeypatch.setattr(
        glm_responses_module,
        "start_provider_usage_attempt",
        start_attempt,
    )
    monkeypatch.setattr(
        glm_responses_module,
        "mark_provider_usage_attempt_uncertain",
        mark_uncertain,
    )
    return calls


def _json_response(payload: dict[str, Any]) -> httpx.Response:
    return httpx.Response(
        200,
        json=payload,
        headers={"content-type": "application/json"},
    )


def test_glm_stream_assembler_preserves_provider_tool_index_order() -> None:
    policy = resolve_provider_tool_policy(
        "glm",
        (
            {
                "type": "function",
                "name": "analysis_exec",
                "parameters": {"type": "object"},
            },
        ),
        "auto",
    )
    assembler = glm_responses_module._GLMStreamAssembler(
        response_id="response",
        tool_policy=policy,
    )
    for index in (1, 0):
        events = assembler.accept(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": index,
                                    "id": f"call_{index}",
                                    "function": {
                                        "name": "analysis_exec",
                                        "arguments": json.dumps({"index": index}),
                                    },
                                }
                            ]
                        }
                    }
                ]
            }
        )
        assert events == []

    terminal_events, assistant_message = assembler.finalize()
    calls = [event for event in terminal_events if isinstance(event, ResponseToolCall)]
    assert [(call.call_id, call.output_index) for call in calls] == [
        ("call_0", 1),
        ("call_1", 2),
    ]
    assert [call["id"] for call in assistant_message["tool_calls"]] == [
        "call_0",
        "call_1",
    ]


@pytest.mark.asyncio
async def test_glm_non_stream_request_uses_zai_chat_completion_shape() -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(
            {
                "url": str(request.url),
                "authorization": request.headers.get("authorization"),
                "body": json.loads((await request.aread()).decode()),
            }
        )
        return _json_response(
            {
                "id": "glm-provider-request-1",
                "choices": [
                    {"message": {"role": "assistant", "content": '{"ok":true}'}}
                ],
                "usage": {"prompt_tokens": 2, "completion_tokens": 3},
            }
        )

    client = GLMResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    response = await client.create(
        model="glm-5.2",
        input=[{"role": "user", "content": "hello"}],
        stream=False,
        text={
            "format": {
                "type": "json_schema",
                "name": "result",
                "strict": True,
                "schema": {"type": "object"},
            }
        },
        extra_body={"provider_options": {"thinking": False}},
    )

    assert requests[0]["url"] == "https://api.z.ai/api/paas/v4/chat/completions"
    assert requests[0]["authorization"] == "Bearer test-key"
    assert requests[0]["body"] == {
        "model": "glm-5.2",
        "messages": [{"role": "user", "content": "hello"}],
        "stream": False,
        "thinking": {"type": "disabled"},
        "max_tokens": 100000,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "result",
                "strict": True,
                "schema": {"type": "object"},
            },
        },
    }
    assert response["output"][0]["content"][0]["text"] == '{"ok":true}'
    assert response["_provider_request_id"] == "glm-provider-request-1"

    await client.close()


@pytest.mark.asyncio
async def test_glm_non_stream_returns_declared_function_call_output() -> None:
    requests: list[dict[str, Any]] = []
    arguments = json.dumps(
        {
            "cmd": "python -c 'print(min([120, 80]))'",
            "inputs": [],
        }
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        return _json_response(
            {
                "id": "glm-provider-tool-call",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "reasoning_content": "I should calculate this.",
                            "tool_calls": [
                                {
                                    "id": "call_analysis",
                                    "type": "function",
                                    "function": {
                                        "name": "analysis_exec",
                                        "arguments": arguments,
                                    },
                                },
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 2, "completion_tokens": 3},
            }
        )

    client = GLMResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = await client.create(
        model="glm-5.2",
        input=[{"role": "user", "content": "calculate"}],
        tools=[
            {
                "type": "function",
                "name": "analysis_exec",
                "description": "Run constrained analysis code.",
                "parameters": {"type": "object"},
            },
            {
                "type": "function",
                "name": "other_tool",
                "description": "A different declared function.",
                "parameters": {"type": "object"},
            },
        ],
        stream=False,
        tool_choice={"type": "function", "name": "analysis_exec"},
        parallel_tool_calls=True,
    )

    assert requests[0]["tool_choice"] == "auto"
    assert [tool["function"]["name"] for tool in requests[0]["tools"]] == [
        "analysis_exec",
    ]
    assert "parallel_tool_calls" not in requests[0]
    assert response["output"] == [
        {
            "type": "function_call",
            "call_id": "call_analysis",
            "name": "analysis_exec",
            "arguments": arguments,
        }
    ]
    assert response["continuation_state"]["messages"][-1] == {
        "role": "assistant",
        "content": None,
        "reasoning_content": "I should calculate this.",
        "tool_calls": [
            {
                "id": "call_analysis",
                "type": "function",
                "function": {
                    "name": "analysis_exec",
                    "arguments": arguments,
                },
            }
        ],
    }
    await client.close()


@pytest.mark.asyncio
async def test_glm_required_tool_choice_rejects_text_only_completion() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return _json_response(
            {
                "id": "glm-required-without-call",
                "choices": [
                    {"message": {"role": "assistant", "content": "No call needed."}}
                ],
                "usage": {"prompt_tokens": 2, "completion_tokens": 3},
            }
        )

    client = GLMResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    with pytest.raises(RuntimeError) as error:
        await client.create(
            model="glm-5.2",
            input=[{"role": "user", "content": "calculate"}],
            tools=[
                {
                    "type": "function",
                    "name": "analysis_exec",
                    "parameters": {"type": "object"},
                }
            ],
            stream=False,
            tool_choice="required",
        )

    assert getattr(error.value, "retryable", False) is True
    await client.close()


@pytest.mark.asyncio
async def test_glm_stream_required_rejects_text_and_undeclared_tool_terminal() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "Trying a tool."}}]},
            {"choices": [{"delta": {"content": "No valid call."}}]},
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_unknown",
                                    "function": {
                                        "name": "undeclared_tool",
                                        "arguments": "{}",
                                    },
                                },
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            },
        ]
        content = (
            "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode())

    client = GLMResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
        model="glm-5.2",
        input=[{"role": "user", "content": "calculate"}],
        tools=[
            {
                "type": "function",
                "name": "analysis_exec",
                "parameters": {"type": "object"},
            }
        ],
        stream=True,
        tool_choice="required",
    )

    with pytest.raises(RuntimeError) as error:
        _ = [event async for event in stream]

    assert getattr(error.value, "retryable", False) is True
    await client.close()


@pytest.mark.asyncio
async def test_glm_credit_receipt_is_strict_and_uses_provider_request_id(
    recorded_credit_usage: list[dict[str, Any]],
) -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return _json_response(
            {
                "id": "glm-provider-request-strict",
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 3},
            }
        )

    client = GLMResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    await client.create(
        model="glm-5.2",
        input=[{"role": "user", "content": "hello"}],
        stream=False,
    )

    assert len(recorded_credit_usage) == 1
    receipt = recorded_credit_usage[0]
    assert receipt["provider"] == "glm"
    assert receipt["model"] == "glm-5.2"
    assert receipt["usage"] == {"prompt_tokens": 2, "completion_tokens": 3}
    assert receipt["provider_request_id"] == "glm-provider-request-strict"
    assert receipt["provider_account_id"] == "glm-platform-default"
    assert receipt["provider_attempt"].id == "attempt-1"
    assert receipt["strict_credit_receipt"] is True
    await client.close()


@pytest.mark.asyncio
async def test_glm_stream_emits_reasoning_and_replays_tool_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []
    raw_reasoning = " raw GLM reasoning\n"
    raw_answer = " answer \n"
    receipt_persisted = False
    uncertain_attempts: list[dict[str, Any]] = []

    async def record_receipt(**_kwargs: Any) -> None:
        nonlocal receipt_persisted
        receipt_persisted = True

    async def mark_uncertain(*_args: Any, **kwargs: Any) -> None:
        uncertain_attempts.append(kwargs)

    monkeypatch.setattr(glm_responses_module, "record_ai_usage", record_receipt)
    monkeypatch.setattr(
        glm_responses_module,
        "mark_provider_usage_attempt_uncertain",
        mark_uncertain,
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode())
        requests.append(body)
        if len(requests) == 1:
            chunks = [
                {"choices": [{"delta": {"reasoning_content": raw_reasoning}}]},
                {"choices": [{"delta": {"content": raw_answer}}]},
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_1",
                                        "function": {
                                            "name": "lookup",
                                            "arguments": "",
                                        },
                                    }
                                ]
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "function": {"arguments": '{"x"'},
                                    }
                                ]
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "function": {"arguments": ":1}"},
                                    }
                                ]
                            }
                        }
                    ]
                },
                {
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 5,
                        "completion_tokens": 7,
                        "completion_tokens_details": {"reasoning_tokens": 2},
                    },
                },
            ]
            content = (
                "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
                + "data: [DONE]\n\n"
            )
        else:
            content = (
                'data: {"choices":[{"delta":{"content":"done"}}],'
                '"usage":{"prompt_tokens":1,"completion_tokens":1}}\n\n'
                "data: [DONE]\n\n"
            )
        return httpx.Response(200, content=content.encode())

    client = GLMResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    stream = await client.create(
        model="glm-5.2",
        input=[{"role": "user", "content": "use a tool"}],
        instructions="Follow the GLM system contract.",
        tools=[
            {
                "type": "function",
                "name": "lookup",
                "description": "Lookup data",
                "parameters": {
                    "type": "object",
                    "properties": {"x": {"type": "integer"}},
                },
            }
        ],
        stream=True,
        parallel_tool_calls=True,
        extra_body={"provider_options": {"thinking": True}},
    )
    events = []
    async for event in stream:
        if isinstance(event, ResponseToolCall):
            assert receipt_persisted is False
        events.append(event)
        if isinstance(event, ResponseCompleted):
            break
    await stream.aclose()

    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    assert receipt_persisted is True
    assert any(isinstance(event, ResponseReasoningUpdate) for event in events)
    # Raw thinking streams upstream as dedicated reasoning deltas so the UI
    # can render live collapsible thinking rows...
    assert [
        event.text for event in events if isinstance(event, ResponseReasoningDelta)
    ] == [raw_reasoning]
    output_events = [
        event
        for event in events
        if isinstance(
            event,
            (
                ResponseAssistantMessageStart,
                ResponseAssistantMessageDelta,
                ResponseAssistantMessageDone,
                ResponseToolCall,
            ),
        )
    ]
    assert [type(event).__name__ for event in output_events] == [
        "ResponseAssistantMessageStart",
        "ResponseAssistantMessageDelta",
        "ResponseToolCall",
        "ResponseAssistantMessageDone",
    ]
    tool_call = output_events[2]
    assert isinstance(tool_call, ResponseToolCall)
    assert [
        event.text
        for event in events
        if isinstance(event, ResponseAssistantMessageDelta)
    ] == [raw_answer]
    assert tool_call.call_id == "call_1"
    assert tool_call.tool_name == "lookup"
    assert tool_call.arguments == '{"x":1}'
    assert tool_call.item_id and tool_call.item_id != tool_call.call_id
    assert tool_call.output_index == 1
    # ...but it must never leak into assistant message or tool call events.
    assert all(getattr(event, "text", None) != raw_reasoning for event in output_events)
    assert completed.usage == {
        "input_tokens": 5,
        "cached_input_tokens": 0,
        "output_tokens": 7,
        "reasoning_tokens": 2,
    }
    assert completed.usage_reported is True
    assert uncertain_attempts == []
    assert requests[0]["thinking"] == {"type": "enabled", "clear_thinking": False}
    assert requests[0]["messages"][0] == {
        "role": "system",
        "content": "Follow the GLM system contract.",
    }
    # No profile means no transport-side override; Z.AI applies its documented
    # GLM-5.2 default (max).
    assert "reasoning_effort" not in requests[0]
    assert requests[0]["tool_stream"] is True
    assert requests[0]["tool_choice"] == "auto"
    assert "parallel_tool_calls" not in requests[0]
    assert requests[0]["max_tokens"] == 100000

    checkpoint = completed.continuation_state
    assert checkpoint is not None
    assert checkpoint["messages"][-1]["reasoning_content"] == raw_reasoning

    resumed_client = GLMResponsesClient(api_key="test-key")
    resumed_client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    followup_stream = await resumed_client.create(
        model="glm-5.2",
        input=[
            {
                "type": "function_call_output",
                "call_id": "call_1",
                "output": '{"result":"ok"}',
            },
            {
                "role": "user",
                "content": (
                    "<evidence-authoring-closure>\n"
                    "- e_amount = HKD 148.00\n"
                    "</evidence-authoring-closure>"
                ),
            },
        ],
        previous_response_id=completed.response_id,
        continuation_state=checkpoint,
        instructions="Do not inject this continuation instruction.",
        tools=[
            {
                "type": "function",
                "name": "lookup",
                "description": "Lookup data",
                "parameters": {
                    "type": "object",
                    "properties": {"x": {"type": "integer"}},
                },
            }
        ],
        stream=True,
        tool_choice="none",
        parallel_tool_calls=False,
        extra_body={"provider_options": {"thinking": False}},
    )
    followup_events = [event async for event in followup_stream]

    followup_assistant_events = [
        event
        for event in followup_events
        if isinstance(
            event,
            (
                ResponseAssistantMessageStart,
                ResponseAssistantMessageDelta,
                ResponseAssistantMessageDone,
            ),
        )
    ]
    assert [type(event).__name__ for event in followup_assistant_events] == [
        "ResponseAssistantMessageStart",
        "ResponseAssistantMessageDelta",
        "ResponseAssistantMessageDone",
    ]
    assert [
        event.text
        for event in followup_events
        if isinstance(event, ResponseAssistantMessageDelta)
    ] == ["done"]

    assert requests[1]["messages"][-3] == {
        "role": "assistant",
        "content": raw_answer,
        "reasoning_content": raw_reasoning,
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "lookup", "arguments": '{"x":1}'},
            }
        ],
    }
    assert requests[1]["messages"][-2] == {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": '{"result":"ok"}',
    }
    assert requests[1]["messages"][-1] == {
        "role": "user",
        "content": (
            "<evidence-authoring-closure>\n"
            "- e_amount = HKD 148.00\n"
            "</evidence-authoring-closure>"
        ),
    }
    assert [
        message
        for message in requests[1]["messages"]
        if message.get("role") == "system"
    ] == [
        {
            "role": "system",
            "content": "Follow the GLM system contract.",
        }
    ]
    assert requests[1]["thinking"] == {"type": "disabled"}
    assert "tools" not in requests[1]
    assert "tool_choice" not in requests[1]
    assert "tool_stream" not in requests[1]
    assert "parallel_tool_calls" not in requests[1]
    from vestry.runtime.loop.compaction import estimate_provider_request_overhead
    from vestry.runtime.provider_tool_projection import (
        PreparedProviderTools,
        project_provider_tools,
    )

    canonical_tools = tuple(
        {"type": "function", **tool["function"]} for tool in requests[0]["tools"]
    )
    prepared = PreparedProviderTools(
        "glm", canonical_tools, project_provider_tools("glm", canonical_tools)
    )
    assert estimate_provider_request_overhead(prepared, None).estimated_tokens > 0
    assert (
        estimate_provider_request_overhead(
            prepared, None, tool_choice="none"
        ).estimated_tokens
        == 0
    )

    await client.close()
    await resumed_client.close()


@pytest.mark.asyncio
async def test_glm_failed_followup_keeps_durable_continuation_retryable() -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        if len(requests) == 1:
            content = (
                'data: {"choices":[{"delta":{"tool_calls":[{'
                '"index":0,"id":"call_safe","function":{'
                '"name":"lookup","arguments":"{}"}}]}}]}\n\n'
                'data: {"choices":[],"usage":{'
                '"prompt_tokens":2,"completion_tokens":1}}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, content=content.encode())
        if len(requests) == 2:
            return httpx.Response(503, content=b"temporarily unavailable")
        return httpx.Response(
            200,
            content=(
                b'data: {"choices":[{"delta":{"content":"done"}}]}\n\n'
                b'data: {"choices":[],"usage":{'
                b'"prompt_tokens":3,"completion_tokens":1}}\n\n'
                b"data: [DONE]\n\n"
            ),
        )

    client = GLMResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    first = await client.create(
        model="glm-5.2",
        input=[{"role": "user", "content": "use tool"}],
        tools=[
            {
                "type": "function",
                "name": "lookup",
                "description": "Lookup data",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
        stream=True,
    )
    first_events = [event async for event in first]
    completed = next(
        event for event in first_events if isinstance(event, ResponseCompleted)
    )
    continuation = completed.continuation_state
    assert continuation is not None
    tool_output = [
        {
            "type": "function_call_output",
            "call_id": "call_safe",
            "output": '{"ok":true}',
        }
    ]

    failed = await client.create(
        model="glm-5.2",
        input=tool_output,
        previous_response_id=completed.response_id,
        continuation_state=continuation,
        stream=True,
    )
    with pytest.raises(httpx.HTTPStatusError, match="503"):
        _ = [event async for event in failed]

    retried = await client.create(
        model="glm-5.2",
        input=tool_output,
        previous_response_id=completed.response_id,
        continuation_state=continuation,
        stream=True,
    )
    retried_events = [event async for event in retried]

    assert [
        event.text
        for event in retried_events
        if isinstance(event, ResponseAssistantMessageDelta)
    ] == ["done"]
    assert requests[1]["messages"] == requests[2]["messages"]
    assert requests[2]["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "call_safe",
        "content": '{"ok":true}',
    }
    await client.close()


@pytest.mark.asyncio
async def test_glm_visible_text_is_yielded_before_provider_stream_completes() -> None:
    first_chunk_sent = asyncio.Event()
    release_completion = asyncio.Event()

    class GatedStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            first_chunk_sent.set()
            yield b'data: {"choices":[{"delta":{"content":"first"}}]}\n\n'
            await release_completion.wait()
            yield (
                b'data: {"choices":[],"usage":{'
                b'"prompt_tokens":1,"completion_tokens":1}}\n\n'
                b"data: [DONE]\n\n"
            )

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=GatedStream())

    client = GLMResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
        model="glm-5.2",
        input=[{"role": "user", "content": "hello"}],
        stream=True,
        extra_body={"provider_options": {"thinking": False}},
    )

    first_event = await asyncio.wait_for(anext(stream), timeout=0.5)
    first_delta = await asyncio.wait_for(anext(stream), timeout=0.5)
    assert first_chunk_sent.is_set()
    assert first_event == ResponseAssistantMessageStart(
        item_id=first_delta.item_id,
        phase=None,
        output_index=0,
    )
    assert first_delta == ResponseAssistantMessageDelta(
        item_id=first_delta.item_id,
        phase=None,
        text="first",
        output_index=0,
    )
    release_completion.set()
    remaining = [event async for event in stream]
    assert any(isinstance(event, ResponseCompleted) for event in remaining)
    await client.close()


@pytest.mark.asyncio
async def test_glm_request_normalizes_reasoning_effort_alias_and_top_p() -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        return _json_response(
            {
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 1},
            }
        )

    client = GLMResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    await client.create(
        model="glm-5.2",
        input=[{"role": "user", "content": "hard problem"}],
        stream=False,
        temperature=1.0,
        max_output_tokens=4096,
        extra_body={
            "provider_options": {
                "thinking": True,
                "reasoning_effort": "medium",
                "top_p": 0.95,
            }
        },
    )

    assert requests[0]["thinking"] == {"type": "enabled", "clear_thinking": False}
    assert requests[0]["reasoning_effort"] == "high"
    assert requests[0]["temperature"] == 1.0
    assert requests[0]["top_p"] == 0.95
    assert requests[0]["max_tokens"] == 4096

    await client.close()


def test_glm_rejects_unknown_reasoning_effort() -> None:
    with pytest.raises(ValueError, match="none, minimal, low"):
        glm_responses_module._reasoning_effort(
            {"provider_options": {"thinking": True, "reasoning_effort": "ultra"}}
        )


@pytest.mark.asyncio
async def test_glm_stream_parses_optional_space_and_rejects_missing_usage() -> None:
    payload = {
        "choices": [
            {
                "delta": {
                    "reasoning_content": "tail reasoning",
                    "content": "done",
                },
                "finish_reason": "length",
            }
        ]
    }

    async def handler(_request: httpx.Request) -> httpx.Response:
        # Deliberately no space after `data:` and no trailing newline.
        return httpx.Response(200, content=f"data:{json.dumps(payload)}".encode())

    client = GLMResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
        model="glm-5.2",
        input=[{"role": "user", "content": "think"}],
        stream=True,
        extra_body={"provider_options": {"thinking": True}},
    )
    events: list[Any] = []
    with pytest.raises(RuntimeError) as error:
        async for event in stream:
            events.append(event)

    assert [
        event.text for event in events if isinstance(event, ResponseReasoningDelta)
    ] == ["tail reasoning"]
    assert [
        event.text
        for event in events
        if isinstance(event, ResponseAssistantMessageDelta)
    ] == ["done"]
    assert getattr(error.value, "retryable", None) is False
    assert "omitted required" in str(error.value)
    assert not any(isinstance(event, ResponseCompleted) for event in events)
    await client.close()


def test_glm_resolves_only_unambiguous_search_result_references():
    from vestry.infrastructure.clients.glm_responses import _GLMStreamAssembler
    from vestry.runtime.provider_tool_projection import resolve_provider_tool_policy

    assembler = _GLMStreamAssembler("resp", resolve_provider_tool_policy("glm", (), None))
    assembler.accept({"web_search": [
        {"refer": "ref_1", "link": "https://example.org/one", "title": "First"},
        {"refer": "ref_2", "link": "https://example.org/two", "title": "Second"},
        {"refer": "ref_2", "link": "https://example.org/other", "title": "Other"},
    ]})
    text = "市场消息[来源：ref_1]，另一条[ref_2]。"
    assembler.accept({"choices": [{"delta": {"content": text}}]})
    (message,) = assembler.annotated_message()
    (annotation,) = message["content"][0]["annotations"]
    assert annotation["url"] == "https://example.org/one"
    assert text[annotation["start_index"]:annotation["end_index"]] == "[来源：ref_1]"
