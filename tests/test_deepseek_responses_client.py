from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest

from vestry.infrastructure.clients import deepseek_responses as deepseek_module
from vestry.infrastructure.clients.deepseek_responses import (
    DeepSeekHTTPError,
    DeepSeekResponsesClient,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseTextDelta,
    ResponseToolCall,
)
from vestry.infrastructure.credit_costs import ProviderUsageAttempt
from vestry.runtime.provider_credentials import provider_credentials_scope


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
            id=f"deepseek-attempt-{attempt_number}",
            provider="deepseek",
            provider_account_id=kwargs["provider_account_id"],
            model=kwargs["model"],
            usage_kind="inference",
            input_type=None,
            user_id=kwargs["user_id"],
            billing_scope="user" if kwargs["user_id"] else "platform",
            scenario=kwargs["scenario"],
            run_id=kwargs["run_id"],
            session_id=kwargs["session_id"],
            provider_pricing_version="deepseek-v4-usd-2026-07-25",
            request_started_at=datetime(2026, 7, 25, tzinfo=timezone.utc),
            status="started",
            payload_hash=f"deepseek-attempt-hash-{attempt_number}",
        )

    async def mark_uncertain(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(deepseek_module, "record_ai_usage", record)
    monkeypatch.setattr(
        deepseek_module,
        "start_provider_usage_attempt",
        start_attempt,
    )
    monkeypatch.setattr(
        deepseek_module,
        "mark_provider_usage_attempt_uncertain",
        mark_uncertain,
    )
    return calls


def test_deepseek_v4_reasoning_effort_matches_current_api_contract() -> None:
    def options(effort: str) -> dict[str, Any]:
        return {"provider_options": {"thinking": True, "reasoning_effort": effort}}

    assert deepseek_module._reasoning_effort(options("low")) == "low"
    assert deepseek_module._reasoning_effort(options("medium")) == "high"
    assert deepseek_module._reasoning_effort(options("xhigh")) == "high"
    assert deepseek_module._reasoning_effort(options("max")) == "max"


@pytest.mark.asyncio
async def test_deepseek_v4_stream_replays_reasoning_and_tool_chain_exactly(
    recorded_credit_usage: list[dict[str, Any]],
) -> None:
    requests: list[dict[str, Any]] = []
    raw_reasoning = "完整保留的 reasoning"

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode())
        requests.append(body)
        if len(requests) == 1:
            chunks = [
                {
                    "id": "deepseek-provider-1",
                    "created": 1784937600,
                    "choices": [{"delta": {"reasoning_content": raw_reasoning}}],
                },
                {"choices": [{"delta": {"content": "I will inspect."}}]},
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
                            },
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
                            },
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
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
                {
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 5,
                        "prompt_cache_hit_tokens": 3,
                        "completion_tokens": 7,
                        "completion_tokens_details": {"reasoning_tokens": 2},
                    },
                },
            ]
        else:
            chunks = [
                {
                    "id": "deepseek-provider-2",
                    "choices": [
                        {
                            "delta": {"content": "Done."},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 8, "completion_tokens": 1},
                }
            ]
        content = (
            "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode())

    client = DeepSeekResponsesClient(api_key="test-key")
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
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Inspect."}],
            tools=tools,
            stream=True,
            tool_choice="required",
            temperature=0.8,
            metadata={"user_id": "user@example.com"},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "max",
                }
            },
        )
    ]

    assert requests[0]["thinking"] == {"type": "enabled"}
    assert requests[0]["reasoning_effort"] == "max"
    assert requests[0]["stream_options"] == {"include_usage": True}
    assert "tool_choice" not in requests[0]
    assert "temperature" not in requests[0]
    assert requests[0]["user_id"].startswith("vestry_")
    assert "user@example.com" not in requests[0]["user_id"]
    assert any(
        isinstance(event, ResponseReasoningDelta) and event.text == raw_reasoning
        for event in first_events
    )
    assert any(isinstance(event, ResponseReasoningUpdate) for event in first_events)
    assert any(
        isinstance(event, ResponseTextDelta) and event.text == "I will inspect."
        for event in first_events
    )
    assert any(
        isinstance(event, ResponseToolCall) and event.call_id == "call_1"
        for event in first_events
    )
    first_completed = next(
        event for event in first_events if isinstance(event, ResponseCompleted)
    )
    assert first_completed.usage_reported is True
    assert first_completed.usage == {
        "input_tokens": 5,
        "cached_input_tokens": 3,
        "output_tokens": 7,
        "reasoning_tokens": 2,
    }
    checkpoint = first_completed.continuation_state
    assert checkpoint is not None
    assert checkpoint["messages"][-1] == {
        "role": "assistant",
        "content": "I will inspect.",
        "reasoning_content": raw_reasoning,
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "lookup", "arguments": '{"x":1}'},
            }
        ],
    }
    assert recorded_credit_usage[0]["provider_account_id"] == (
        "deepseek-platform-default"
    )
    assert recorded_credit_usage[0]["strict_credit_receipt"] is True

    resumed_client = DeepSeekResponsesClient(api_key="test-key")
    resumed_client._http = client._http
    resumed_events = [
        event
        async for event in await resumed_client.create(
            model="deepseek-v4-pro",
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
            previous_response_id=first_completed.response_id,
            continuation_state=checkpoint,
            stream=True,
            extra_body={"provider_options": {"thinking": True}},
        )
    ]

    assert requests[1]["messages"][-3:] == [
        checkpoint["messages"][-1],
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "content": '{"result":"ok"}',
        },
        {
            "role": "user",
            "content": (
                "<evidence-authoring-closure>\n"
                "- e_amount = HKD 148.00\n"
                "</evidence-authoring-closure>"
            ),
        },
    ]
    resumed_completed = next(
        event for event in resumed_events if isinstance(event, ResponseCompleted)
    )
    assert resumed_completed.finish_reason == "stop"
    await resumed_client.close()


@pytest.mark.asyncio
async def test_deepseek_replays_exact_call_after_late_argument_fragments() -> None:
    requests: list[dict[str, Any]] = []
    arguments = '{"bullets":["daily brief completed"]}'

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode())
        requests.append(body)
        if len(requests) == 1:
            chunks = [
                {
                    "id": "deepseek-provider-tool",
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_memory",
                                        "function": {
                                            "name": "automation_memory_append",
                                            "arguments": arguments,
                                        },
                                    }
                                ]
                            }
                        }
                    ],
                },
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "function": {"arguments": arguments},
                                    }
                                ]
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "usage": {"prompt_tokens": 8, "completion_tokens": 4},
                },
            ]
        else:
            chunks = [
                {
                    "id": "deepseek-provider-final",
                    "choices": [
                        {
                            "delta": {"content": "Done."},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 1},
                }
            ]
        content = (
            "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=content.encode())

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tools = [
        {
            "type": "function",
            "name": "automation_memory_append",
            "parameters": {"type": "object", "properties": {}},
        }
    ]
    first_events = [
        event
        async for event in await client.create(
            model="deepseek-v4-flash",
            input=[{"role": "user", "content": "Create the daily brief."}],
            tools=tools,
            stream=True,
            extra_body={"provider_options": {"thinking": True}},
        )
    ]

    tool_calls = [
        event for event in first_events if isinstance(event, ResponseToolCall)
    ]
    assert [(call.call_id, call.arguments) for call in tool_calls] == [
        ("call_memory", arguments)
    ]
    first_completed = next(
        event for event in first_events if isinstance(event, ResponseCompleted)
    )
    checkpoint = first_completed.continuation_state
    assert checkpoint is not None
    assert checkpoint["messages"][-1]["tool_calls"] == [
        {
            "id": "call_memory",
            "type": "function",
            "function": {
                "name": "automation_memory_append",
                "arguments": arguments,
            },
        }
    ]

    resumed_events = [
        event
        async for event in await client.create(
            model="deepseek-v4-flash",
            input=[
                {
                    "type": "function_call_output",
                    "call_id": "call_memory",
                    "output": '{"memory_status":"staged"}',
                }
            ],
            previous_response_id=first_completed.response_id,
            continuation_state=checkpoint,
            tools=tools,
            stream=True,
            extra_body={"provider_options": {"thinking": True}},
        )
    ]
    assert requests[1]["messages"][-2:] == [
        checkpoint["messages"][-1],
        {
            "role": "tool",
            "tool_call_id": "call_memory",
            "content": '{"memory_status":"staged"}',
        },
    ]
    assert any(isinstance(event, ResponseCompleted) for event in resumed_events)
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_recovers_streamed_dsml_tool_call_and_replays_it() -> None:
    requests: list[dict[str, Any]] = []
    double_fullwidth_pipe = "\uff5c" * 2
    token = f"{double_fullwidth_pipe}DSML{double_fullwidth_pipe}"
    dsml_chunks = [
        f"<{double_fullwidth_pipe}DS",
        f'ML{double_fullwidth_pipe}tool_calls><{token}invoke name="tool_search">',
        f'<{token}parameter name="exact" string="true">',
        f"dream_profile_commit</{token}parameter>",
        f"</{token}invoke></{token}tool_calls>",
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        if len(requests) == 1:
            chunks = [
                {
                    "id": "deepseek-dsml-1",
                    "choices": [{"delta": {"content": "Committing now. "}}],
                },
                *[
                    {"choices": [{"delta": {"content": chunk}}]}
                    for chunk in dsml_chunks
                ],
                {
                    "choices": [{"delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 20},
                },
            ]
        else:
            chunks = [
                {
                    "id": "deepseek-dsml-2",
                    "choices": [
                        {
                            "delta": {"content": "Committed."},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 4},
                }
            ]
        payload = (
            "".join(
                f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks
            )
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=payload.encode())

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tools = [
        {
            "type": "function",
            "name": "tool_search",
            "parameters": {
                "type": "object",
                "properties": {"exact": {"type": "string"}},
            },
        }
    ]
    first_stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Update Dream"}],
        tools=tools,
        stream=True,
        extra_body={"provider_options": {"thinking": True}},
    )
    first_events = [event async for event in first_stream]

    assert (
        "".join(
            event.text for event in first_events if isinstance(event, ResponseTextDelta)
        )
        == "Committing now. "
    )
    tool_calls = [
        event for event in first_events if isinstance(event, ResponseToolCall)
    ]
    assert len(tool_calls) == 1
    assert tool_calls[0].tool_name == "tool_search"
    assert json.loads(tool_calls[0].arguments) == {"exact": "dream_profile_commit"}
    first_completed = next(
        event for event in first_events if isinstance(event, ResponseCompleted)
    )
    assert first_completed.finish_reason == "tool_calls"
    checkpoint = first_completed.continuation_state
    assert checkpoint is not None
    assert checkpoint["messages"][-1] == {
        "role": "assistant",
        "content": "Committing now. ",
        "reasoning_content": "",
        "tool_calls": [
            {
                "id": tool_calls[0].call_id,
                "type": "function",
                "function": {
                    "name": "tool_search",
                    "arguments": '{"exact":"dream_profile_commit"}',
                },
            }
        ],
    }

    resumed_stream = await client.create(
        model="deepseek-v4-pro",
        input=[
            {
                "type": "function_call_output",
                "call_id": tool_calls[0].call_id,
                "output": '{"status":"ready"}',
            }
        ],
        previous_response_id=first_completed.response_id,
        continuation_state=checkpoint,
        tools=tools,
        stream=True,
        extra_body={"provider_options": {"thinking": True}},
    )
    _ = [event async for event in resumed_stream]
    assert requests[1]["messages"][-2:] == [
        checkpoint["messages"][-1],
        {
            "role": "tool",
            "tool_call_id": tool_calls[0].call_id,
            "content": '{"status":"ready"}',
        },
    ]
    await client.close()


def test_deepseek_dsml_decoder_releases_calls_only_after_the_whole_block() -> None:
    decoder = deepseek_module._DSMLContentDecoder(frozenset({"lookup", "commit"}))

    visible, first_calls = decoder.feed(
        "<||DSML||tool_calls>"
        '<||DSML||invoke name="lookup">'
        '<||DSML||parameter name="query" string="true">cashflow'
        "</||DSML||parameter>"
        "</||DSML||invoke>"
    )

    assert visible == []
    assert first_calls == []

    visible, second_calls = decoder.feed(
        '<||DSML||invoke name="commit"></||DSML||invoke></||DSML||tool_calls>'
    )

    assert visible == []
    assert second_calls == []
    assert decoder.candidate_closed is True

    visible, released_calls = decoder.feed("", eof=True)

    assert visible == []
    assert [call.name for call in released_calls] == ["lookup", "commit"]
    assert json.loads(released_calls[0].arguments) == {"query": "cashflow"}


def test_deepseek_dsml_decoder_discards_staged_calls_on_late_trailing_content() -> None:
    decoder = deepseek_module._DSMLContentDecoder(frozenset({"lookup"}))

    visible, calls = decoder.feed(
        '<||DSML||tool_calls><||DSML||invoke name="lookup">'
        '</||DSML||invoke></||DSML||tool_calls>'
    )
    assert visible == []
    assert calls == []

    visible, calls = decoder.feed("unexpected answer text", eof=True)

    assert visible == []
    assert calls == []
    assert decoder.candidate_invalid is True


@pytest.mark.asyncio
async def test_deepseek_recovers_multiple_dsml_calls_from_reasoning(
    recorded_credit_usage: list[dict[str, Any]],
) -> None:
    dsml = (
        "Checked the plan. "
        "<||DSML||tool_calls>"
        '<||DSML||invoke name="lookup">'
        '<||DSML||parameter name="query" string="true">cashflow</||DSML||parameter>'
        "</||DSML||invoke>"
        '<||DSML||invoke name="commit">'
        '<||DSML||parameter name="dry_run" string="false">false</||DSML||parameter>'
        '<||DSML||parameter name="payload" string="false">'
        '{"amount":12}</||DSML||parameter>'
        "</||DSML||invoke>"
        "</||DSML||tool_calls>"
    )

    async def handler(_request: httpx.Request) -> httpx.Response:
        chunks = [
            {"choices": [{"delta": {"reasoning_content": dsml[:47]}}]},
            {
                "choices": [
                    {
                        "delta": {"reasoning_content": dsml[47:]},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            },
        ]
        payload = (
            "".join(
                f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks
            )
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=payload.encode())

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Run both"}],
        tools=[
            {"type": "function", "name": "lookup", "parameters": {"type": "object"}},
            {"type": "function", "name": "commit", "parameters": {"type": "object"}},
        ],
        stream=True,
        extra_body={"provider_options": {"thinking": True}},
    )
    events = []
    async for event in stream:
        if isinstance(event, ResponseToolCall):
            assert recorded_credit_usage
        events.append(event)

    assert (
        "".join(
            event.text for event in events if isinstance(event, ResponseReasoningDelta)
        )
        == "Checked the plan. "
    )
    calls = [event for event in events if isinstance(event, ResponseToolCall)]
    assert [call.tool_name for call in calls] == ["lookup", "commit"]
    assert json.loads(calls[0].arguments) == {"query": "cashflow"}
    assert json.loads(calls[1].arguments) == {
        "dry_run": False,
        "payload": {"amount": 12},
    }
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_merges_native_and_dsml_calls_without_losing_repeats() -> None:
    repeated_dsml = (
        "<||DSML||tool_calls>"
        '<||DSML||invoke name="commit"></||DSML||invoke>'
        '<||DSML||invoke name="commit"></||DSML||invoke>'
        "</||DSML||tool_calls>"
    )

    async def handler(_request: httpx.Request) -> httpx.Response:
        chunks = [
            {
                "choices": [
                    {
                        "delta": {
                            "content": repeated_dsml,
                            "reasoning_content": repeated_dsml,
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
                                    "id": "call_native",
                                    "function": {
                                        "name": "lookup",
                                        "arguments": '{"query":"safe"}',
                                    },
                                },
                                {
                                    "index": 1,
                                    "id": "call_incomplete",
                                    "function": {
                                        "name": "commit",
                                        "arguments": "",
                                    },
                                },
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            },
        ]
        payload = (
            "".join(
                f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks
            )
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=payload.encode())

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Run all calls"}],
        tools=[
            {"type": "function", "name": "lookup", "parameters": {"type": "object"}},
            {"type": "function", "name": "commit", "parameters": {"type": "object"}},
        ],
        stream=True,
        extra_body={"provider_options": {"thinking": True}},
    )
    events = [event async for event in stream]

    calls = [event for event in events if isinstance(event, ResponseToolCall)]
    assert [call.tool_name for call in calls] == ["commit", "commit", "lookup"]
    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    checkpoint = completed.continuation_state
    assert checkpoint is not None
    stored_calls = checkpoint["messages"][-1]["tool_calls"]
    assert [call["function"]["name"] for call in stored_calls] == [
        "commit",
        "commit",
        "lookup",
    ]
    assert all(call["id"] != "call_incomplete" for call in stored_calls)
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_rejects_tool_finish_without_a_complete_tool_call() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        chunks = [
            {"choices": [{"delta": {"content": "最后两个确认项需要你拍板。"}}]},
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_incomplete_question",
                                    "function": {
                                        "name": "ask_user_question",
                                        "arguments": '{"questions":[',
                                    },
                                }
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            },
        ]
        payload = (
            "".join(
                f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks
            )
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=payload.encode())

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Ask the remaining questions"}],
        tools=[
            {
                "type": "function",
                "name": "ask_user_question",
                "parameters": {"type": "object"},
            }
        ],
        stream=True,
    )

    with pytest.raises(
        RuntimeError,
        match="tool_calls without a complete valid tool call",
    ):
        _ = [event async for event in stream]

    await client.close()


@pytest.mark.asyncio
async def test_deepseek_fails_closed_on_tool_free_dsml_and_deduplicates_native_calls(
) -> None:
    token = f"{chr(0xFF5C)}DSML{chr(0xFF5C)}"
    rejected_dsml = (
        f'<{token}tool_calls><{token}invoke name="use_tool">'
        f"</{token}invoke></{token}tool_calls>"
    )
    duplicate_dsml = (
        f'<{token}tool_calls><{token}invoke name="lookup">'
        f'<{token}parameter name="query" string="true">safe</{token}parameter>'
        f"</{token}invoke></{token}tool_calls>"
    )
    request_count = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        if request_count == 1:
            chunks = [
                {
                    "choices": [
                        {
                            "delta": {"content": rejected_dsml},
                            "finish_reason": "stop",
                        }
                    ]
                }
            ]
        else:
            chunks = [
                {"choices": [{"delta": {"content": duplicate_dsml}}]},
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_native",
                                        "function": {
                                            "name": "lookup",
                                            "arguments": '{"query":"safe"}',
                                        },
                                    }
                                ]
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
            ]
        chunks.append(
            {
                "choices": [],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            }
        )
        payload = (
            "".join(
                f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks
            )
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=payload.encode())

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tools = [
        {
            "type": "function",
            "name": "lookup",
            "parameters": {"type": "object"},
        }
    ]
    rejected_stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Explain markup"}],
        tools=None,
        stream=True,
        extra_body={"provider_options": {"thinking": True}},
    )
    rejected_events = []
    with pytest.raises(RuntimeError, match="invalid DSML tool-call block"):
        async for event in rejected_stream:
            rejected_events.append(event)
    assert rejected_events == []

    native_stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Use lookup"}],
        tools=tools,
        stream=True,
        extra_body={"provider_options": {"thinking": True}},
    )
    native_events = [event async for event in native_stream]
    native_calls = [
        event for event in native_events if isinstance(event, ResponseToolCall)
    ]
    assert len(native_calls) == 1
    assert native_calls[0].call_id.startswith("call_recovered_")
    assert all(
        "DSML" not in event.text
        for event in native_events
        if isinstance(event, ResponseTextDelta)
    )
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_tool_free_closeout_corrects_dsml_retry_and_returns_answer(
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
        RuntimeTextDelta,
    )

    token = f"{chr(0xFF5C)}DSML{chr(0xFF5C)}"
    dsml = (
        f'<{token}tool_calls><{token}invoke name="quant_get_balance">'
        f"</{token}invoke></{token}tool_calls>"
    )
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode())
        requests.append(body)
        has_correction = any(
            message.get("role") == "user"
            and "Do not emit DSML" in str(message.get("content") or "")
            for message in body["messages"]
        )
        content = (
            "Final answer from the available evidence."
            if has_correction
            else dsml
        )
        chunk = {
            "choices": [
                {
                    "delta": {"content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 8},
        }
        payload = f"data: {json.dumps(chunk, ensure_ascii=False)}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, content=payload.encode())

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=2,
                base_delay_seconds=0,
                max_delay_seconds=0,
            ),
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Deliver the final answer."}],
            metadata={"provider": "deepseek"},
            extra_body={"provider_options": {"thinking": False}},
        )
    ]

    assert len(requests) == 2
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Final answer from the available evidence."
    ]
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_recovers_only_exact_terminal_plain_tool_call() -> None:
    request_count = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        if request_count == 1:
            chunks = [
                {"choices": [{"delta": {"content": "look"}}]},
                {
                    "choices": [
                        {
                            "delta": {"content": 'up {"query":"cashflow"}'},
                            "finish_reason": "stop",
                        }
                    ]
                },
            ]
        else:
            chunks = [
                {
                    "choices": [
                        {
                            "delta": {
                                "content": (
                                    'I will explain lookup {"query":"cashflow"} '
                                    "in prose."
                                )
                            },
                            "finish_reason": "stop",
                        }
                    ]
                }
            ]
        chunks.append(
            {
                "choices": [],
                "usage": {"prompt_tokens": 8, "completion_tokens": 4},
            }
        )
        payload = (
            "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=payload.encode())

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tools = [
        {
            "type": "function",
            "name": "lookup",
            "parameters": {"type": "object", "properties": {}},
        }
    ]

    recovered_stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "lookup"}],
        tools=tools,
        stream=True,
        extra_body={"provider_options": {"thinking": True}},
    )
    recovered_events = [event async for event in recovered_stream]
    assert [
        event for event in recovered_events if isinstance(event, ResponseTextDelta)
    ] == []
    recovered_calls = [
        event for event in recovered_events if isinstance(event, ResponseToolCall)
    ]
    assert len(recovered_calls) == 1
    assert recovered_calls[0].tool_name == "lookup"
    assert json.loads(recovered_calls[0].arguments) == {"query": "cashflow"}
    completed = next(
        event for event in recovered_events if isinstance(event, ResponseCompleted)
    )
    assert completed.finish_reason == "tool_calls"

    prose_stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "explain"}],
        tools=tools,
        stream=True,
        extra_body={"provider_options": {"thinking": True}},
    )
    prose_events = [event async for event in prose_stream]
    assert [
        event for event in prose_events if isinstance(event, ResponseToolCall)
    ] == []
    assert (
        "".join(
            event.text for event in prose_events if isinstance(event, ResponseTextDelta)
        )
        == 'I will explain lookup {"query":"cashflow"} in prose.'
    )
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_ambiguous_streamed_plain_tool_call_fails_closed(
    recorded_credit_usage: list[dict[str, Any]],
) -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        chunks = [
            {
                "choices": [
                    {
                        "delta": {"content": 'lookup {"query":'},
                        "finish_reason": "stop",
                    }
                ]
            },
            {
                "choices": [],
                "usage": {"prompt_tokens": 8, "completion_tokens": 4},
            },
        ]
        payload = (
            "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=payload.encode())

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "lookup"}],
        tools=[
            {
                "type": "function",
                "name": "lookup",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
        stream=True,
    )

    with pytest.raises(
        RuntimeError,
        match="ambiguous plain-text tool call",
    ) as raised:
        _ = [event async for event in stream]

    assert getattr(raised.value, "retryable", False) is True
    assert getattr(raised.value, "max_attempts", None) == 2
    assert len(recorded_credit_usage) == 1
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_ambiguous_plain_tool_call_retries_once_then_fails_closed(
    recorded_credit_usage: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = 0
    uncertain_calls: list[dict[str, Any]] = []

    async def no_sleep(_delay: float) -> None:
        return None

    async def mark_uncertain(*_args: Any, **kwargs: Any) -> None:
        uncertain_calls.append(kwargs)

    monkeypatch.setattr(deepseek_module.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(
        deepseek_module,
        "mark_provider_usage_attempt_uncertain",
        mark_uncertain,
    )

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(
            200,
            json={
                "id": f"plain-invalid-{requests}",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": 'lookup {"query":',
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 8, "completion_tokens": 4},
            },
        )

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(RuntimeError, match="ambiguous plain-text tool call"):
        await client.create(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "lookup"}],
            tools=[
                {
                    "type": "function",
                    "name": "lookup",
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
            stream=False,
        )

    assert requests == 2
    assert len(recorded_credit_usage) == 2
    assert uncertain_calls == []
    await client.close()


@pytest.mark.parametrize(
    ("invalid_content", "invalid_finish_reason"),
    [
        ("", "stop"),
        ("not json", "stop"),
        ('{"ok":"yes"}', "stop"),
        ('{"ok":true}', "length"),
    ],
)
@pytest.mark.asyncio
async def test_deepseek_json_contract_retries_invalid_outputs_once(
    invalid_content: str,
    invalid_finish_reason: str,
    recorded_credit_usage: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []

    async def no_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(deepseek_module.asyncio, "sleep", no_sleep)

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        content = invalid_content if len(requests) == 1 else '{"ok":true}'
        finish_reason = invalid_finish_reason if len(requests) == 1 else "stop"
        return httpx.Response(
            200,
            json={
                "id": f"json-contract-{len(requests)}",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": finish_reason,
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
            },
        )

    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = await client.create(
        model="deepseek-v4-flash",
        input=[{"role": "user", "content": "return status"}],
        stream=False,
        text={
            "format": {
                "type": "json_schema",
                "name": "status",
                "schema": schema,
                "strict": True,
            }
        },
    )

    assert len(requests) == 2
    assert all(
        request["response_format"] == {"type": "json_object"} for request in requests
    )
    contract_prompt = requests[0]["messages"][0]["content"]
    assert "Return exactly one JSON object" in contract_prompt
    assert "JSON Schema" in contract_prompt
    assert "Example JSON shape" in contract_prompt
    assert response["output"][0]["content"][0]["text"] == '{"ok":true}'
    assert len(recorded_credit_usage) == 2
    assert all(call["strict_credit_receipt"] is True for call in recorded_credit_usage)
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_enforces_tool_count_and_utf8_schema_budget_before_request(
    recorded_credit_usage: list[dict[str, Any]],
) -> None:
    client = DeepSeekResponsesClient(api_key="test-key")
    too_many_tools = [
        {
            "type": "function",
            "name": f"tool_{index}",
            "parameters": {"type": "object", "properties": {}},
        }
        for index in range(129)
    ]
    with pytest.raises(ValueError, match="at most 128"):
        await client.create(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "hello"}],
            tools=too_many_tools,
        )

    budget_client = DeepSeekResponsesClient(
        api_key="test-key",
        tool_schema_max_bytes=1_024,
    )
    with pytest.raises(ValueError, match="UTF-8 byte budget"):
        await budget_client.create(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "hello"}],
            tools=[
                {
                    "type": "function",
                    "name": "oversized",
                    "description": "界" * 1_024,
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
        )

    compatible = {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    }
    assert deepseek_module._strict_schema_compatible(compatible) is True
    assert (
        deepseek_module._strict_schema_compatible(
            {"type": "object", "properties": {"query": {"type": "string"}}}
        )
        is False
    )
    assert recorded_credit_usage == []
    await client.close()
    await budget_client.close()


@pytest.mark.asyncio
async def test_deepseek_http_error_preserves_retry_contract_and_redacts_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_count = 0
    sleep_delays: list[float] = []
    uncertain_calls: list[dict[str, Any]] = []

    async def capture_sleep(delay: float) -> None:
        sleep_delays.append(delay)

    async def mark_uncertain(*_args: Any, **kwargs: Any) -> None:
        uncertain_calls.append(kwargs)

    monkeypatch.setattr(deepseek_module.asyncio, "sleep", capture_sleep)
    monkeypatch.setattr(
        deepseek_module,
        "mark_provider_usage_attempt_uncertain",
        mark_uncertain,
    )

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(
            429,
            headers={"Retry-After": "1.5", "X-Request-ID": "request-rate-limited"},
            json={
                "error": {
                    "code": "rate_limit_exceeded",
                    "message": "retry with sk-secret123456789",
                }
            },
        )

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(DeepSeekHTTPError) as captured:
        await client.create(
            model="deepseek-v4-flash",
            input=[{"role": "user", "content": "hello"}],
        )

    error = captured.value
    assert error.status_code == 429
    assert error.error_code == "rate_limit_exceeded"
    assert error.provider_request_id == "request-rate-limited"
    assert error.retry_after_seconds == 1.5
    assert error.retryable is True
    assert "sk-secret123456789" not in str(error)
    assert request_count == 3
    assert sleep_delays == [1.5, 1.5]
    assert len(uncertain_calls) == 3
    assert all(
        call["provider_request_id"] == "request-rate-limited"
        for call in uncertain_calls
    )
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_failed_followup_keeps_previous_response_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []
    uncertain_calls: list[dict[str, Any]] = []

    async def mark_uncertain(*_args: Any, **kwargs: Any) -> None:
        uncertain_calls.append(kwargs)

    monkeypatch.setattr(
        deepseek_module,
        "mark_provider_usage_attempt_uncertain",
        mark_uncertain,
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        if len(requests) == 1:
            return httpx.Response(
                200,
                content=(
                    b'data: {"choices":[{"delta":{"tool_calls":[{'
                    b'"index":0,"id":"call_safe","function":{'
                    b'"name":"lookup","arguments":"{}"}}]}}]}\n\n'
                    b'data: {"choices":[],"usage":{'
                    b'"prompt_tokens":4,"completion_tokens":2}}\n\n'
                    b"data: [DONE]\n\n"
                ),
            )
        if len(requests) == 2:
            return httpx.Response(503, content=b"temporarily unavailable")
        return httpx.Response(
            200,
            content=(
                b'data: {"choices":[{"delta":{"content":"done"}}]}\n\n'
                b'data: {"choices":[],"usage":{'
                b'"prompt_tokens":6,"completion_tokens":1}}\n\n'
                b"data: [DONE]\n\n"
            ),
        )

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    first_stream = await client.create(
        model="deepseek-v4-flash",
        input=[{"role": "user", "content": "use tool"}],
        tools=[
            {
                "type": "function",
                "name": "lookup",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
        stream=True,
        extra_body={"provider_options": {"thinking": False}},
    )
    first_events = [event async for event in first_stream]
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

    failed_stream = await client.create(
        model="deepseek-v4-flash",
        input=tool_output,
        previous_response_id=completed.response_id,
        stream=True,
        extra_body={"provider_options": {"thinking": False}},
    )
    with pytest.raises(RuntimeError, match="503"):
        _ = [event async for event in failed_stream]
    assert uncertain_calls[-1]["error_code"] == "DeepSeekHTTPError"

    retry_stream = await client.create(
        model="deepseek-v4-flash",
        input=tool_output,
        previous_response_id=completed.response_id,
        stream=True,
        extra_body={"provider_options": {"thinking": False}},
    )
    retry_events = [event async for event in retry_stream]

    assert [
        event.text for event in retry_events if isinstance(event, ResponseTextDelta)
    ] == ["done"]
    assert requests[1]["messages"] == requests[2]["messages"]
    assert requests[2]["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "call_safe",
        "content": '{"ok":true}',
    }
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_non_stream_thinking_tool_call_replays_empty_reasoning() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "deepseek-empty-reasoning",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_empty_reasoning",
                                    "type": "function",
                                    "function": {
                                        "name": "lookup",
                                        "arguments": "{}",
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 4, "completion_tokens": 1},
            },
        )

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "lookup"}],
        tools=[
            {
                "type": "function",
                "name": "lookup",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
        stream=False,
        extra_body={"provider_options": {"thinking": True}},
    )

    checkpoint = response["continuation_state"]
    assert checkpoint["messages"][-1]["reasoning_content"] == ""
    await client.close()


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.asyncio
async def test_deepseek_missing_usage_fails_closed_and_marks_attempt_uncertain(
    stream: bool,
    recorded_credit_usage: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uncertain_calls: list[dict[str, Any]] = []

    async def mark_uncertain(*_args: Any, **kwargs: Any) -> None:
        uncertain_calls.append(kwargs)

    monkeypatch.setattr(
        deepseek_module,
        "mark_provider_usage_attempt_uncertain",
        mark_uncertain,
    )

    async def handler(_request: httpx.Request) -> httpx.Response:
        if stream:
            return httpx.Response(
                200,
                content=(
                    b'data: {"id":"missing-stream-usage","choices":[{'
                    b'"delta":{"content":"unbilled"}}]}\n\n'
                    b"data: [DONE]\n\n"
                ),
            )
        return httpx.Response(
            200,
            json={
                "id": "missing-non-stream-usage",
                "choices": [{"message": {"role": "assistant", "content": "unbilled"}}],
            },
        )

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    with pytest.raises(RuntimeError, match="omitted required") as captured:
        result = await client.create(
            model="deepseek-v4-flash",
            input=[{"role": "user", "content": "hello"}],
            stream=stream,
            extra_body={"provider_options": {"thinking": False}},
        )
        if stream:
            _ = [event async for event in result]

    assert getattr(captured.value, "retryable", False) is True
    assert recorded_credit_usage == []
    assert len(uncertain_calls) == 1
    assert uncertain_calls[0]["provider_request_id"].startswith("missing-")
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_v4_non_stream_supports_json_and_non_thinking_controls(
    recorded_credit_usage: list[dict[str, Any]],
) -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        return httpx.Response(
            200,
            json={
                "id": "deepseek-json-1",
                "choices": [
                    {"message": {"role": "assistant", "content": '{"ok":true}'}}
                ],
                "usage": {"prompt_tokens": 2, "completion_tokens": 3},
            },
        )

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = await client.create(
        model="deepseek-v4-flash",
        input=[{"role": "user", "content": "JSON"}],
        stream=False,
        temperature=0.2,
        tool_choice="auto",
        text={"format": {"type": "json_schema", "schema": {"type": "object"}}},
        extra_body={"provider_options": {"thinking": False}},
    )

    assert requests[0]["stream"] is False
    assert requests[0]["thinking"] == {"type": "disabled"}
    assert requests[0]["temperature"] == 0.2
    assert requests[0]["tool_choice"] == "auto"
    assert requests[0]["response_format"] == {"type": "json_object"}
    assert response["output"][0]["content"][0]["text"] == '{"ok":true}'
    assert response["_provider_request_id"] == "deepseek-json-1"
    assert recorded_credit_usage[0]["strict_credit_receipt"] is True
    await client.close()


@pytest.mark.asyncio
async def test_deepseek_uses_actor_byok_and_keeps_usage_account_identity(
    recorded_credit_usage: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer user-deepseek-secret"
        return httpx.Response(
            200,
            json={
                "id": "deepseek-byok-1",
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2},
            },
        )

    monkeypatch.setattr(
        deepseek_module.settings,
        "deepseek_api_key",
        "platform-deepseek-key",
    )
    monkeypatch.setattr(
        deepseek_module.settings,
        "deepseek_provider_account_id",
        "deepseek-platform-account",
    )
    client = DeepSeekResponsesClient()
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with provider_credentials_scope({"deepseek": "user-deepseek-secret"}):
        await client.create(
            model="deepseek-v4-flash",
            input=[{"role": "user", "content": "hello"}],
            metadata={"user_id": "user-1"},
        )

    attempt = recorded_credit_usage[0]["provider_attempt"]
    assert attempt.provider_account_id == "deepseek-platform-account"
    await client.close()
