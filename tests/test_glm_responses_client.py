from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from vestry.infrastructure.clients.glm_responses import GLMResponsesClient
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseTextDelta,
    ResponseToolCall,
)


def _json_response(payload: dict[str, Any]) -> httpx.Response:
    return httpx.Response(
        200,
        json=payload,
        headers={"content-type": "application/json"},
    )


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
        text={"format": {"type": "json_schema", "schema": {"type": "object"}}},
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
        "response_format": {"type": "json_object"},
    }
    assert response["output"][0]["content"][0]["text"] == '{"ok":true}'

    await client.close()


@pytest.mark.asyncio
async def test_glm_stream_emits_reasoning_and_replays_tool_output() -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode())
        requests.append(body)
        if len(requests) == 1:
            chunks = [
                {"choices": [{"delta": {"reasoning_content": "think"}}]},
                {"choices": [{"delta": {"content": "answer"}}]},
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
            content = "".join(
                f"data: {json.dumps(chunk)}\n\n" for chunk in chunks
            ) + "data: [DONE]\n\n"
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
        extra_body={"provider_options": {"thinking": True}},
    )
    events = [event async for event in stream]

    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    assert any(
        isinstance(event, ResponseReasoningDelta) and event.text == "think"
        for event in events
    )
    assert any(
        isinstance(event, ResponseTextDelta) and event.text == "answer"
        for event in events
    )
    assert any(
        isinstance(event, ResponseToolCall)
        and event.call_id == "call_1"
        and event.tool_name == "lookup"
        and event.arguments == '{"x":1}'
        for event in events
    )
    assert completed.usage == {
        "input_tokens": 5,
        "output_tokens": 7,
        "reasoning_tokens": 2,
    }
    assert requests[0]["thinking"] == {"type": "enabled", "clear_thinking": False}
    assert requests[0]["reasoning_effort"] == "max"
    assert requests[0]["tool_stream"] is True
    assert requests[0]["max_tokens"] == 100000

    followup_stream = await client.create(
        model="glm-5.2",
        input=[
            {
                "type": "function_call_output",
                "call_id": "call_1",
                "output": '{"result":"ok"}',
            }
        ],
        previous_response_id=completed.response_id,
        stream=True,
        extra_body={"provider_options": {"thinking": False}},
    )
    _ = [event async for event in followup_stream]

    assert requests[1]["messages"][-2] == {
        "role": "assistant",
        "content": "answer",
        "reasoning_content": "think",
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "lookup", "arguments": '{"x":1}'},
            }
        ],
    }
    assert requests[1]["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": '{"result":"ok"}',
    }
    assert requests[1]["thinking"] == {"type": "disabled"}

    await client.close()


@pytest.mark.asyncio
async def test_glm_request_accepts_explicit_reasoning_effort_and_top_p() -> None:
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
                "reasoning_effort": "high",
                "top_p": 0.95,
            }
        },
    )

    assert requests[0]["thinking"] == {"type": "enabled", "clear_thinking": False}
    assert requests[0]["reasoning_effort"] == "high"
    assert requests[0]["temperature"] == 1.0
    assert requests[0]["top_p"] == 0.95
    assert requests[0]["max_tokens"] == 100000

    await client.close()
