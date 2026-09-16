from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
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
    ResponseTextDelta,
    ResponseToolCall,
)
from vestry.infrastructure.credit_costs import ProviderUsageAttempt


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
            request_started_at=datetime(2026, 7, 23, tzinfo=timezone.utc),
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
    assert response["_provider_request_id"] == "glm-provider-request-1"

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
    raw_reasoning = "raw GLM reasoning"
    receipt_persisted = False

    async def record_receipt(**_kwargs: Any) -> None:
        nonlocal receipt_persisted
        receipt_persisted = True

    monkeypatch.setattr(glm_responses_module, "record_ai_usage", record_receipt)

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode())
        requests.append(body)
        if len(requests) == 1:
            chunks = [
                {"choices": [{"delta": {"reasoning_content": raw_reasoning}}]},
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
    events = []
    async for event in stream:
        if isinstance(event, ResponseToolCall):
            assert receipt_persisted is False
        events.append(event)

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
    assert [type(event).__name__ for event in output_events] == ["ResponseToolCall"]
    tool_call = output_events[0]
    assert isinstance(tool_call, ResponseToolCall)
    assert [event.text for event in events if isinstance(event, ResponseTextDelta)] == [
        "answer"
    ]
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
    assert requests[0]["thinking"] == {"type": "enabled", "clear_thinking": False}
    # No profile means no transport-side override; Z.AI applies its documented
    # GLM-5.2 default (max).
    assert "reasoning_effort" not in requests[0]
    assert requests[0]["tool_stream"] is True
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
        stream=True,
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
    assert followup_assistant_events == []
    assert [
        event.text for event in followup_events if isinstance(event, ResponseTextDelta)
    ] == ["done"]

    assert requests[1]["messages"][-3] == {
        "role": "assistant",
        "content": "answer",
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
    assert requests[1]["thinking"] == {"type": "disabled"}

    await client.close()
    await resumed_client.close()


@pytest.mark.asyncio
async def test_glm_failed_followup_does_not_consume_previous_response_state() -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        if len(requests) == 1:
            content = (
                'data: {"choices":[{"delta":{"tool_calls":[{'
                '"index":0,"id":"call_safe","function":{'
                '"name":"lookup","arguments":"{}"}}]}}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, content=content.encode())
        if len(requests) == 2:
            return httpx.Response(503, content=b"temporarily unavailable")
        return httpx.Response(
            200,
            content=(
                b'data: {"choices":[{"delta":{"content":"done"}}]}\n\ndata: [DONE]\n\n'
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
        stream=True,
    )
    with pytest.raises(httpx.HTTPStatusError, match="503"):
        _ = [event async for event in failed]

    retried = await client.create(
        model="glm-5.2",
        input=tool_output,
        previous_response_id=completed.response_id,
        stream=True,
    )
    retried_events = [event async for event in retried]

    assert [
        event.text for event in retried_events if isinstance(event, ResponseTextDelta)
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
                b'data: {"choices":[],"usage":{"completion_tokens":1}}\n\n'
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
    assert first_chunk_sent.is_set()
    assert first_event == ResponseTextDelta(text="first")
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
    assert requests[0]["max_tokens"] == 100000

    await client.close()


@pytest.mark.asyncio
async def test_glm_stream_parses_optional_space_and_eof_tail() -> None:
    payload = {
        "choices": [
            {
                "delta": {"reasoning_content": "tail reasoning"},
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
    events = [event async for event in stream]

    assert [
        event.text for event in events if isinstance(event, ResponseReasoningDelta)
    ] == ["tail reasoning"]
    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    assert completed.finish_reason == "length"
    assert completed.usage_reported is False
    await client.close()
