from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from vestry.infrastructure.clients import qwen_responses as qwen_module
from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseToolCall,
)
from vestry.runtime.provider_tool_projection import resolve_provider_tool_policy


@pytest.fixture(autouse=True)
def ignore_usage_persistence(monkeypatch: pytest.MonkeyPatch) -> None:
    async def record(**_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(qwen_module, "record_ai_usage", record)


def test_qwen_nonthinking_specific_choice_uses_native_chat_shape() -> None:
    client = QwenResponsesClient(api_key="test-key")
    policy = resolve_provider_tool_policy(
        "qwen",
        (
            {
                "type": "function",
                "name": "analysis_exec",
                "parameters": {"type": "object"},
            },
            {
                "type": "function",
                "name": "other_tool",
                "parameters": {"type": "object"},
            },
        ),
        {"type": "function", "name": "analysis_exec"},
    )

    body = client._request_body(
        model="Qwen3.6-27B",
        messages=[{"role": "user", "content": "calculate"}],
        tool_policy=policy,
        stream=False,
        temperature=None,
        max_output_tokens=None,
        text=None,
        parallel_tool_calls=None,
        metadata=None,
        extra_body={"provider_options": {"thinking": False}},
    )

    assert body["tool_choice"] == {
        "type": "function",
        "function": {"name": "analysis_exec"},
    }
    assert [tool["function"]["name"] for tool in body["tools"]] == [
        "analysis_exec",
        "other_tool",
    ]


def test_qwen_raw_tool_ids_cannot_collide_with_native_ids() -> None:
    ledger = qwen_module._QwenToolCallLedger(response_id="response")
    ledger.accept_raw(
        [
            qwen_module._QwenRawToolCall("analysis_exec", '{"value":1}'),
            qwen_module._QwenRawToolCall("analysis_exec", '{"value":2}'),
        ]
    )
    calls = ledger.finalize(
        [
            qwen_module.CanonicalToolCall(
                0,
                "call_qwen_response_2",
                "analysis_exec",
                '{"value":1}',
            )
        ]
    )

    raw_call = calls[1]
    assert raw_call.call_id == "call_qwen_response_3"
    assert [call.output_index for call in calls] == [1, 2]
    assert len({call.call_id for call in calls}) == 2


def test_qwen_mixed_tool_variants_reject_ambiguous_total_order() -> None:
    ledger = qwen_module._QwenToolCallLedger(response_id="response")
    ledger.accept_raw(
        [qwen_module._QwenRawToolCall("analysis_exec", '{"source":"raw"}')]
    )

    with pytest.raises(RuntimeError, match="did not define one total order"):
        ledger.finalize(
            [
                qwen_module.CanonicalToolCall(
                    0,
                    "native_1",
                    "analysis_exec",
                    '{"source":"native"}',
                )
            ]
        )


def test_qwen_non_stream_preserves_reasoning_then_content_wire_order() -> None:
    message = QwenResponsesClient._message_from_completion(
        {
            "choices": [
                {
                    "message": {
                        "reasoning": (
                            "reasoning "
                            '<tool_call>{"name":"analysis_exec",'
                            '"arguments":{"value":1}}</tool_call>'
                        ),
                        "content": (
                            "content "
                            '<tool_call>{"name":"other_tool",'
                            '"arguments":{"value":2}}</tool_call>'
                        ),
                    }
                }
            ]
        },
        allowed_tool_names=frozenset({"analysis_exec", "other_tool"}),
        thinking=False,
    )

    assert message["content"] == "reasoning content "
    assert [call["function"]["name"] for call in message["tool_calls"]] == [
        "analysis_exec",
        "other_tool",
    ]


@pytest.mark.asyncio
async def test_qwen_non_stream_uses_official_direct_sampling_defaults() -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        return httpx.Response(
            200,
            json={
                "id": "qwen-request-1",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "reasoning": '{"ok":true}',
                        }
                    }
                ],
                "usage": {"prompt_tokens": 4, "completion_tokens": 3},
            },
        )

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = await client.create(
        model="Qwen3.6-27B",
        input=[{"role": "user", "content": "hello"}],
        stream=False,
        tools=[
            {
                "type": "function",
                "name": "classify_expense",
                "description": "Classify one expense.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False,
                },
            }
        ],
        tool_choice="auto",
        text={"format": {"type": "json_object"}},
        extra_body={"provider_options": {"thinking": False}},
    )

    body = requests[0]
    assert body["chat_template_kwargs"] == {
        "enable_thinking": False,
        "preserve_thinking": True,
    }
    assert body["temperature"] == 0.7
    assert body["top_p"] == 0.8
    assert body["top_k"] == 20
    assert body["min_p"] == 0.0
    assert body["presence_penalty"] == 1.5
    assert body["repetition_penalty"] == 1.0
    assert body["max_tokens"] == 32768
    assert body["tool_choice"] == "auto"
    assert body["response_format"] == {"type": "json_object"}
    assert response["output"][0]["content"][0]["text"] == '{"ok":true}'
    assert response["usage"] == {
        "input_tokens": 4,
        "cached_input_tokens": 0,
        "output_tokens": 3,
        "reasoning_tokens": 0,
    }
    await client.close()


@pytest.mark.asyncio
async def test_qwen_non_stream_returns_function_call_output() -> None:
    requests: list[dict[str, Any]] = []
    arguments = json.dumps(
        {
            "cmd": "python -c 'print(sorted([3, 1, 2]))'",
            "inputs": [],
        }
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        return httpx.Response(
            200,
            json={
                "id": "qwen-provider-tool-call",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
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
            },
        )

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = await client.create(
        model="Qwen3.6-27B",
        input=[{"role": "user", "content": "calculate"}],
        tools=[
            {
                "type": "function",
                "name": "analysis_exec",
                "parameters": {"type": "object"},
            },
            {
                "type": "function",
                "name": "other_tool",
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
    assert requests[0]["parallel_tool_calls"] is True
    assert "tool_stream" not in requests[0]
    assert response["output"] == [
        {
            "type": "function_call",
            "call_id": "call_analysis",
            "name": "analysis_exec",
            "arguments": arguments,
        }
    ]
    assert response["continuation_state"]["messages"][-1]["tool_calls"] == [
        {
            "id": "call_analysis",
            "type": "function",
            "function": {
                "name": "analysis_exec",
                "arguments": arguments,
            },
        }
    ]
    await client.close()


@pytest.mark.asyncio
async def test_qwen_non_stream_required_rejects_text_only_completion() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "qwen-required-without-call",
                "choices": [
                    {"message": {"role": "assistant", "content": "No call needed."}}
                ],
                "usage": {"prompt_tokens": 2, "completion_tokens": 3},
            },
        )

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    with pytest.raises(RuntimeError) as error:
        await client.create(
            model="Qwen3.6-27B",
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
async def test_qwen_stream_preserves_reasoning_tool_chain_and_resumes() -> None:
    requests: list[dict[str, Any]] = []
    raw_reasoning = " 先检查账户。\n"
    raw_answer = " 余额已确认。\n"

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        if len(requests) == 1:
            chunks = [
                {
                    "id": "qwen-provider-1",
                    "choices": [{"delta": {"reasoning": raw_reasoning}}],
                },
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
                                        "function": {"arguments": '{"account"'},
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
                                        "function": {"arguments": ':"cash"}'},
                                    }
                                ]
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
                {
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 6,
                        "completion_tokens": 9,
                        "completion_tokens_details": {"reasoning_tokens": 4},
                    },
                },
                {"choices": [], "usage": {}},
            ]
        else:
            chunks = [
                {
                    "id": "qwen-provider-2",
                    "choices": [
                        {
                            "delta": {"content": raw_answer},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 4},
                }
            ]
        content = (
            "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode())

    client = QwenResponsesClient(
        api_key="test-key",
        thinking_max_output_tokens=70_000,
    )
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tools = [
        {
            "type": "function",
            "name": "lookup",
            "parameters": {"type": "object", "properties": {}},
        }
    ]
    first_events = [
        event
        async for event in await client.create(
            model="Qwen3.6-27B",
            input=[{"role": "user", "content": "检查余额"}],
            instructions="Follow the Qwen system contract.",
            tools=tools,
            stream=True,
            parallel_tool_calls=True,
            metadata={"user_id": "user@example.com"},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "stop": ["END"],
                }
            },
        )
    ]

    assert requests[0]["chat_template_kwargs"] == {
        "enable_thinking": True,
        "preserve_thinking": True,
    }
    assert requests[0]["temperature"] == 1.0
    assert requests[0]["top_p"] == 0.95
    assert requests[0]["presence_penalty"] == 0.0
    assert requests[0]["max_tokens"] == 70_000
    assert requests[0]["stream_options"] == {"include_usage": True}
    assert requests[0]["tool_choice"] == "auto"
    assert requests[0]["parallel_tool_calls"] is True
    assert "tool_stream" not in requests[0]
    assert "stop" not in requests[0]
    assert requests[0]["user"].startswith("vestry_")
    assert "user@example.com" not in requests[0]["user"]
    assert requests[0]["messages"][0] == {
        "role": "system",
        "content": "Follow the Qwen system contract.",
    }
    assert any(
        isinstance(event, ResponseReasoningDelta) and event.text == raw_reasoning
        for event in first_events
    )
    assert any(
        isinstance(event, ResponseToolCall)
        and event.call_id == "call_1"
        and event.arguments == '{"account":"cash"}'
        for event in first_events
    )
    first_completed = next(
        event for event in first_events if isinstance(event, ResponseCompleted)
    )
    assert first_completed.finish_reason == "tool_calls"
    assert first_completed.usage_reported is True
    checkpoint = first_completed.continuation_state
    assert checkpoint is not None
    assert checkpoint["messages"][-1] == {
        "role": "assistant",
        "content": "",
        "reasoning": raw_reasoning,
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {
                    "name": "lookup",
                    "arguments": '{"account":"cash"}',
                },
            }
        ],
    }

    resumed = QwenResponsesClient(api_key="test-key")
    resumed._http = client._http
    resumed_events = [
        event
        async for event in await resumed.create(
            model="Qwen3.6-27B",
            input=[
                {
                    "type": "function_call_output",
                    "call_id": "call_1",
                    "output": '{"balance":148}',
                }
            ],
            previous_response_id=first_completed.response_id,
            continuation_state=checkpoint,
            instructions="Do not inject this continuation instruction.",
            tools=tools,
            stream=True,
            tool_choice="none",
            parallel_tool_calls=False,
            extra_body={"provider_options": {"thinking": True}},
        )
    ]

    assert requests[1]["messages"][-2:] == [
        checkpoint["messages"][-1],
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "content": '{"balance":148}',
        },
    ]
    assert [
        message
        for message in requests[1]["messages"]
        if message.get("role") == "system"
    ] == [
        {
            "role": "system",
            "content": "Follow the Qwen system contract.",
        }
    ]
    assert requests[1]["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "lookup",
                "description": "",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    assert requests[1]["tool_choice"] == "none"
    assert "parallel_tool_calls" not in requests[1]
    assert "tool_stream" not in requests[1]
    assert any(
        isinstance(event, ResponseAssistantMessageDelta) and event.text == raw_answer
        for event in resumed_events
    )
    await resumed.close()


@pytest.mark.asyncio
async def test_qwen_direct_stream_normalizes_reasoning_field_as_text() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        content = (
            'data: {"choices":[{"delta":{"reasoning":"direct answer"},'
            '"finish_reason":"stop"}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode())

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    events = [
        event
        async for event in await client.create(
            model="Qwen3.6-27B",
            input=[{"role": "user", "content": "answer directly"}],
            stream=True,
            extra_body={"provider_options": {"thinking": False}},
        )
    ]

    assert any(
        isinstance(event, ResponseAssistantMessageDelta)
        and event.text == "direct answer"
        for event in events
    )
    assert not any(isinstance(event, ResponseReasoningDelta) for event in events)
    await client.close()


@pytest.mark.asyncio
async def test_qwen_stream_rejects_undeclared_raw_tool_markup() -> None:
    raw_content = (
        'Visible text.<tool_call>{"name":"unknown","arguments":{}}</tool_call>'
    )

    async def handler(_request: httpx.Request) -> httpx.Response:
        payload = {
            "choices": [
                {
                    "delta": {"content": raw_content},
                    "finish_reason": "stop",
                }
            ]
        }
        return httpx.Response(
            200,
            content=(f"data: {json.dumps(payload)}\n\ndata: [DONE]\n\n").encode(),
        )

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
        model="Qwen3.6-27B",
        input=[{"role": "user", "content": "inspect"}],
        stream=True,
    )

    with pytest.raises(RuntimeError, match="undeclared raw tool-call markup"):
        _ = [event async for event in stream]
    await client.close()


@pytest.mark.asyncio
async def test_qwen_non_stream_rejects_malformed_raw_tool_markup() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "qwen-malformed-raw-tool",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                "Visible text.<tool_call>{malformed}</tool_call>"
                            ),
                        }
                    }
                ],
                "usage": {"prompt_tokens": 2, "completion_tokens": 3},
            },
        )

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(RuntimeError, match="malformed or undeclared"):
        await client.create(
            model="Qwen3.6-27B",
            input=[{"role": "user", "content": "inspect"}],
            tools=[
                {
                    "type": "function",
                    "name": "analysis_exec",
                    "parameters": {"type": "object"},
                }
            ],
        )
    await client.close()


@pytest.mark.asyncio
async def test_qwen_normalizes_fragmented_raw_xml_tool_call_from_reasoning() -> None:
    raw_call = (
        "<tool_call>\n"
        "<function=lookup>\n"
        "<parameter=query>cash balance</parameter>\n"
        "<parameter=exact>true</parameter>\n"
        "</function>\n"
        "</tool_call>"
    )

    async def handler(_request: httpx.Request) -> httpx.Response:
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "I will inspect.\n<tool_"}}]},
            {"choices": [{"delta": {"reasoning_content": raw_call[len("<tool_") :]}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        ]
        content = (
            "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode())

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    events = [
        event
        async for event in await client.create(
            model="Qwen3.6-27B",
            input=[{"role": "user", "content": "inspect"}],
            tools=[
                {
                    "type": "function",
                    "name": "lookup",
                    "parameters": {"type": "object"},
                }
            ],
            stream=True,
            extra_body={"provider_options": {"thinking": True}},
        )
    ]

    reasoning = "".join(
        event.text for event in events if isinstance(event, ResponseReasoningDelta)
    )
    assert reasoning == "I will inspect.\n"
    calls = [event for event in events if isinstance(event, ResponseToolCall)]
    assert len(calls) == 1
    assert calls[0].tool_name == "lookup"
    assert json.loads(calls[0].arguments) == {
        "query": "cash balance",
        "exact": True,
    }
    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    assert completed.finish_reason == "tool_calls"
    assert completed.continuation_state is not None
    assert (
        completed.continuation_state["messages"][-1]["tool_calls"][0]["id"]
        == calls[0].call_id
    )
    assert (
        completed.continuation_state["messages"][-1]["reasoning_content"]
        == "I will inspect.\n"
    )
    assert "reasoning" not in completed.continuation_state["messages"][-1]
    await client.close()


@pytest.mark.asyncio
async def test_qwen_deduplicates_raw_and_native_versions_of_same_tool_call() -> None:
    raw_call = '<tool_call>{"name":"lookup","arguments":{"query":"cash"}}</tool_call>'

    async def handler(_request: httpx.Request) -> httpx.Response:
        chunks = [
            {"choices": [{"delta": {"content": raw_call}}]},
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "native_1",
                                    "function": {
                                        "name": "lookup",
                                        "arguments": '{"query":"cash"}',
                                    },
                                }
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

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    events = [
        event
        async for event in await client.create(
            model="Qwen3.6-27B",
            input=[{"role": "user", "content": "inspect"}],
            tools=[
                {
                    "type": "function",
                    "name": "lookup",
                    "parameters": {"type": "object"},
                }
            ],
            stream=True,
            extra_body={"provider_options": {"thinking": True}},
        )
    ]

    assert not any(
        isinstance(event, ResponseAssistantMessageDelta) and "<tool_call>" in event.text
        for event in events
    )
    calls = [event for event in events if isinstance(event, ResponseToolCall)]
    assert len(calls) == 1
    assert calls[0].call_id == "native_1"
    assert calls[0].tool_name == "lookup"
    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    assert completed.continuation_state is not None
    assert completed.continuation_state["messages"][-1]["tool_calls"] == [
        {
            "id": calls[0].call_id,
            "type": "function",
            "function": {
                "name": "lookup",
                "arguments": calls[0].arguments,
            },
        }
    ]
    await client.close()


@pytest.mark.asyncio
async def test_qwen_rejects_reasoning_only_completion_as_retryable() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        content = (
            'data: {"choices":[{"delta":{"reasoning":"still thinking"},'
            '"finish_reason":"length"}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode())

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
        model="Qwen3.6-27B",
        input=[{"role": "user", "content": "finish the answer"}],
        stream=True,
        extra_body={"provider_options": {"thinking": True}},
    )

    with pytest.raises(RuntimeError) as error:
        _ = [event async for event in stream]

    assert getattr(error.value, "retryable", False) is True
    await client.close()


@pytest.mark.asyncio
async def test_qwen_stream_required_rejects_text_only_completion() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        content = (
            'data: {"choices":[{"delta":{"content":"No call needed."},'
            '"finish_reason":"stop"}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode())

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
        model="Qwen3.6-27B",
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
