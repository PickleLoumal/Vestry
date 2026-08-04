from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from vestry.infrastructure.clients import qwen_responses as qwen_module
from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseTextDelta,
    ResponseToolCall,
)


@pytest.fixture(autouse=True)
def ignore_usage_persistence(monkeypatch: pytest.MonkeyPatch) -> None:
    async def record(**_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(qwen_module, "record_ai_usage", record)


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
                    {"message": {"role": "assistant", "content": '{"ok":true}'}}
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
        tool_choice="required",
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
async def test_qwen_stream_preserves_reasoning_tool_chain_and_resumes() -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        if len(requests) == 1:
            chunks = [
                {
                    "id": "qwen-provider-1",
                    "choices": [{"delta": {"reasoning": "先检查账户。"}}],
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
            ]
        else:
            chunks = [
                {
                    "id": "qwen-provider-2",
                    "choices": [
                        {
                            "delta": {"content": "余额已确认。"},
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

    client = QwenResponsesClient(api_key="test-key")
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
            tools=tools,
            stream=True,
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
    assert requests[0]["max_tokens"] == 81920
    assert requests[0]["stream_options"] == {"include_usage": True}
    assert "stop" not in requests[0]
    assert requests[0]["user"].startswith("vestry_")
    assert "user@example.com" not in requests[0]["user"]
    assert any(
        isinstance(event, ResponseReasoningDelta) and event.text == "先检查账户。"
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
        "reasoning": "先检查账户。",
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
            stream=True,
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
    assert any(
        isinstance(event, ResponseTextDelta) and event.text == "余额已确认。"
        for event in resumed_events
    )
    await resumed.close()


@pytest.mark.asyncio
async def test_qwen_direct_stream_recovers_misrouted_reasoning_as_text() -> None:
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
        isinstance(event, ResponseTextDelta) and event.text == "direct answer"
        for event in events
    )
    assert not any(isinstance(event, ResponseReasoningDelta) for event in events)
    await client.close()


@pytest.mark.asyncio
async def test_qwen_recovers_fragmented_raw_xml_tool_call_from_reasoning() -> None:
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
            {
                "choices": [
                    {"delta": {"reasoning_content": "I will inspect.\n<tool_"}}
                ]
            },
            {
                "choices": [
                    {
                        "delta": {
                            "reasoning_content": raw_call[len("<tool_") :]
                        }
                    }
                ]
            },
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
    completed = next(
        event for event in events if isinstance(event, ResponseCompleted)
    )
    assert completed.finish_reason == "tool_calls"
    assert completed.continuation_state is not None
    assert completed.continuation_state["messages"][-1]["tool_calls"][0][
        "id"
    ] == calls[0].call_id
    assert completed.continuation_state["messages"][-1][
        "reasoning_content"
    ] == "I will inspect.\n"
    assert "reasoning" not in completed.continuation_state["messages"][-1]
    await client.close()


@pytest.mark.asyncio
async def test_qwen_emits_closed_raw_tool_call_before_stream_eof() -> None:
    release_terminal_chunk = asyncio.Event()

    class GatedToolCallStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            raw_call = (
                "<tool_call><function=lookup>"
                "<parameter=query>cash</parameter>"
                "</function>"
                "</tool_call>"
            )
            first_payload = {
                "choices": [{"delta": {"content": raw_call}}],
            }
            yield f"data: {json.dumps(first_payload)}\n\n".encode()
            await release_terminal_chunk.wait()
            terminal_payload = {
                "choices": [{"delta": {}, "finish_reason": "tool_calls"}],
            }
            yield f"data: {json.dumps(terminal_payload)}\n\n".encode()
            yield b"data: [DONE]\n\n"

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=GatedToolCallStream())

    client = QwenResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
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
        extra_body={"provider_options": {"thinking": False}},
    )

    first_event = await asyncio.wait_for(anext(stream), timeout=0.25)
    assert isinstance(first_event, ResponseToolCall)
    assert first_event.tool_name == "lookup"
    assert json.loads(first_event.arguments) == {"query": "cash"}

    release_terminal_chunk.set()
    remaining_events = [event async for event in stream]
    assert sum(
        isinstance(event, ResponseToolCall)
        for event in [first_event, *remaining_events]
    ) == 1
    assert isinstance(remaining_events[-1], ResponseCompleted)
    await client.close()


@pytest.mark.asyncio
async def test_qwen_deduplicates_raw_and_native_versions_of_same_tool_call() -> None:
    raw_call = (
        '<tool_call>{"name":"lookup","arguments":{"query":"cash"}}</tool_call>'
    )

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
        isinstance(event, ResponseTextDelta) and "<tool_call>" in event.text
        for event in events
    )
    calls = [event for event in events if isinstance(event, ResponseToolCall)]
    assert len(calls) == 1
    assert calls[0].call_id.startswith("call_qwen_")
    assert calls[0].tool_name == "lookup"
    completed = next(
        event for event in events if isinstance(event, ResponseCompleted)
    )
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
    assert client._conversations == {}
    await client.close()
