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
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseToolCall,
    ResponseWebSearchActivity,
)
from vestry.infrastructure.credit_costs import ProviderUsageAttempt
from vestry.runtime.provider_credentials import provider_credentials_scope


@pytest.fixture(autouse=True)
def provider_usage_spy(
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, list[dict[str, Any]]]:
    recorded: list[dict[str, Any]] = []
    uncertain: list[dict[str, Any]] = []
    attempt_number = 0

    async def record(**kwargs: Any) -> None:
        recorded.append(kwargs)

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
            request_started_at=datetime(2026, 8, 15, tzinfo=timezone.utc),
            status="started",
            payload_hash=f"deepseek-attempt-hash-{attempt_number}",
        )

    async def mark_uncertain(*_args: Any, **kwargs: Any) -> None:
        uncertain.append(kwargs)

    monkeypatch.setattr(deepseek_module, "record_ai_usage", record)
    monkeypatch.setattr(deepseek_module, "start_provider_usage_attempt", start_attempt)
    monkeypatch.setattr(
        deepseek_module,
        "mark_provider_usage_attempt_uncertain",
        mark_uncertain,
    )
    return {"recorded": recorded, "uncertain": uncertain}


def _sse(*events: dict[str, Any]) -> bytes:
    return "".join(
        f"data: {json.dumps(event, ensure_ascii=False)}\n\n" for event in events
    ).encode()


def _usage(
    *,
    input_tokens: int = 5,
    output_tokens: int = 7,
    cached_tokens: int = 0,
    reasoning_tokens: int = 0,
) -> dict[str, Any]:
    return {
        "input_tokens": input_tokens,
        "input_tokens_details": {"cached_tokens": cached_tokens},
        "output_tokens": output_tokens,
        "output_tokens_details": {"reasoning_tokens": reasoning_tokens},
        "total_tokens": input_tokens + output_tokens,
    }


def _client(handler: Any, **kwargs: Any) -> DeepSeekResponsesClient:
    client = DeepSeekResponsesClient(api_key="test-key", **kwargs)
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


@pytest.mark.asyncio
async def test_malformed_arguments_recover_through_loop_and_finish_usage_accounting(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    from tests.test_model_tool_loop import _runtime_tool_handler, _tool_snapshot
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted

    requests: list[dict[str, Any]] = []
    executions: list[dict[str, Any]] = []
    invalid = '{"amount": 100 "currency": "HKD"}'

    async def transport(request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode())
        requests.append(body)
        index = len(requests)
        if index <= 2:
            output = {
                "id": f"fc-{index}",
                "type": "function_call",
                "call_id": f"call-{index}",
                "name": "calculate",
                "arguments": invalid if index == 1 else '{"amount":80}',
            }
            events = [
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": {**output, "arguments": ""},
                },
                {
                    "type": "response.function_call_arguments.delta",
                    "item_id": output["id"],
                    "delta": '{"amount":',
                },
                {
                    "type": "response.function_call_arguments.done",
                    "item_id": output["id"],
                    "arguments": output["arguments"],
                },
            ]
        else:
            output = {
                "id": "final",
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Calculation complete."}],
            }
            events = []
        return httpx.Response(
            200,
            content=_sse(
                {"type": "response.created", "response": {"id": f"resp-{index}"}},
                *events,
                {"type": "response.output_item.done", "item": output},
                {
                    "type": "response.completed",
                    "response": {
                        "id": f"resp-{index}",
                        "status": "completed",
                        "output": [output],
                        "usage": _usage(),
                    },
                },
            ),
        )

    @_runtime_tool_handler
    async def calculate(arguments: dict[str, Any]) -> dict[str, Any]:
        executions.append(arguments)
        return {"result": arguments["amount"]}

    client = _client(transport)
    try:
        events = [
            event
            async for event in ModelToolLoop(
                client=client,
                tool_registry=_tool_snapshot({"calculate": calculate}),
            ).run(
                model="deepseek-v4-pro",
                input=[{"role": "user", "content": "Calculate."}],
                metadata={"user_id": "test-user", "provider": "deepseek"},
            )
        ]
    finally:
        await client._http.aclose()
    assert len(requests) == 3
    assert executions == [{"amount": 80}]
    repair_input = requests[1]["input"]
    original = next(x for x in repair_input if x.get("type") == "function_call")
    assert original["arguments"] == invalid
    error = json.loads(
        next(
            x["output"] for x in repair_input if x.get("type") == "function_call_output"
        )
    )
    assert error["retryable"] is True
    assert error["recovery"]["code"] == "invalid_arguments_json"
    assert len(provider_usage_spy["recorded"]) == 3
    assert provider_usage_spy["uncertain"] == []
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1


def test_deepseek_reasoning_effort_matches_native_responses_contract() -> None:
    def options(effort: str) -> dict[str, Any]:
        return {"provider_options": {"thinking": True, "reasoning_effort": effort}}

    assert deepseek_module._reasoning_effort(options("low")) == "low"
    assert deepseek_module._reasoning_effort(options("high")) == "high"
    assert deepseek_module._reasoning_effort(options("max")) == "max"
    assert deepseek_module._reasoning_effort(None) == "high"
    for legacy_effort in ("none", "medium", "xhigh"):
        with pytest.raises(ValueError, match="low, high, max"):
            deepseek_module._reasoning_effort(options(legacy_effort))
    with pytest.raises(ValueError, match="low, high, or max"):
        deepseek_module._reasoning_effort(
            {"provider_options": {"thinking": False}}
        )


@pytest.mark.asyncio
async def test_flash_vision_preserves_native_multimodal_input() -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        return httpx.Response(
            200,
            json={
                "id": "resp_vision",
                "status": "completed",
                "output": [
                    {
                        "id": "msg_vision",
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {"type": "output_text", "text": "A receipt."}
                        ],
                    }
                ],
                "usage": _usage(),
            },
        )

    multimodal_input = [
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": "What is shown?"},
                {
                    "type": "input_image",
                    "image_url": "data:image/png;base64,iVBORw0KGgo=",
                },
            ],
        }
    ]
    client = _client(handler)

    await client.create(
        model="deepseek-v4-flash-vision-exp",
        input=multimodal_input,
    )

    assert requests[0]["model"] == "deepseek-v4-flash-vision-exp"
    assert requests[0]["input"] == multimodal_input
    await client.close()


@pytest.mark.asyncio
async def test_native_stream_projects_semantic_events_and_responses_request(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    requests: list[tuple[str, dict[str, Any]]] = []
    response_output = [
        {"id": "rs_1", "type": "reasoning", "content": "Inspect the ledger."},
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "phase": "final_answer",
            "content": [{"type": "output_text", "text": "I will inspect."}],
        },
        {
            "id": "fc_1",
            "type": "function_call",
            "call_id": "call_1",
            "name": "automation_finalize",
            "arguments": '{"status":"ready"}',
        },
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(
            (request.url.path, json.loads((await request.aread()).decode()))
        )
        response = {
            "id": "resp_1",
            "status": "completed",
            "created_at": 1_787_000_000,
            "output": response_output,
            "usage": _usage(cached_tokens=3, reasoning_tokens=2),
        }
        return httpx.Response(
            200,
            content=_sse(
                {"type": "response.created", "response": {"id": "resp_1"}},
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": {"id": "rs_1", "type": "reasoning"},
                },
                {
                    "type": "response.reasoning_text.delta",
                    "item_id": "rs_1",
                    "delta": "Inspect the ledger.",
                },
                {
                    "type": "response.output_item.added",
                    "output_index": 1,
                    "item": {
                        "id": "msg_1",
                        "type": "message",
                        "role": "assistant",
                        "phase": "commentary",
                    },
                },
                {
                    "type": "response.output_text.delta",
                    "item_id": "msg_1",
                    "delta": "I will inspect.",
                },
                {
                    "type": "response.output_item.done",
                    "output_index": 1,
                    "item": response_output[1],
                },
                {
                    "type": "response.output_item.added",
                    "output_index": 2,
                    "item": {
                        "id": "fc_1",
                        "type": "function_call",
                        "call_id": "call_1",
                        "name": "automation_finalize",
                        "arguments": "",
                    },
                },
                {
                    "type": "response.function_call_arguments.delta",
                    "item_id": "fc_1",
                    "delta": '{"status":',
                },
                {
                    "type": "response.function_call_arguments.done",
                    "item_id": "fc_1",
                    "arguments": '{"status":"ready"}',
                },
                {"type": "response.completed", "response": response},
            ),
        )

    client = _client(handler)
    stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Inspect."}],
        tools=[
            {
                "type": "function",
                "name": "automation_finalize",
                "description": "Finalize the automation.",
                "parameters": {
                    "type": "object",
                    "properties": {"status": {"type": "string"}},
                    "required": ["status"],
                    "additionalProperties": False,
                },
            },
            {"type": "web_search"},
            {"type": "code_interpreter"},
            {"type": "custom", "name": "unsupported_custom"},
            {"type": "custom", "name": "apply_patch", "format": "diff"},
        ],
        stream=True,
        tool_choice="required",
        parallel_tool_calls=False,
        temperature=0.8,
        metadata={"user_id": "user@example.com"},
        extra_body={"provider_options": {"thinking": True, "reasoning_effort": "max"}},
    )
    events = [event async for event in stream]

    path, body = requests[0]
    assert path == "/responses"
    assert body["reasoning"] == {"effort": "max"}
    assert body["tools"][0]["name"] == "automation_finalize"
    assert body["tools"][1:] == [{"type": "web_search"}]
    assert all(tool.get("type") != "custom" for tool in body["tools"])
    assert "tool_choice" not in body
    assert body["user"].startswith("vestry_")
    assert "user@example.com" not in body["user"]
    assert "messages" not in body
    assert "thinking" not in body
    assert "temperature" not in body
    assert "stream_options" not in body
    assert "parallel_tool_calls" not in body
    assert any(
        isinstance(event, ResponseReasoningDelta)
        and event.text == "Inspect the ledger."
        for event in events
    )
    assert any(isinstance(event, ResponseReasoningUpdate) for event in events)
    assistant_events = [
        event
        for event in events
        if isinstance(
            event,
            (
                ResponseAssistantMessageStart,
                ResponseAssistantMessageDelta,
                ResponseAssistantMessageDone,
            ),
        )
    ]
    assert assistant_events == [
        ResponseAssistantMessageStart(
            item_id="msg_1",
            phase=None,
            output_index=1,
        ),
        ResponseAssistantMessageDelta(
            item_id="msg_1",
            phase=None,
            text="I will inspect.",
            output_index=1,
        ),
        ResponseAssistantMessageDone(
            item_id="msg_1",
            phase=None,
            text="I will inspect.",
            output_index=1,
        ),
    ]
    tool_call = next(event for event in events if isinstance(event, ResponseToolCall))
    assert (tool_call.call_id, tool_call.tool_name, tool_call.arguments) == (
        "call_1",
        "automation_finalize",
        '{"status":"ready"}',
    )
    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    assert completed.usage == {
        "input_tokens": 5,
        "cached_input_tokens": 3,
        "output_tokens": 7,
        "reasoning_tokens": 2,
    }
    assert completed.active_context_tokens == 12
    assert completed.continuation_state == {
        "schema_version": 3,
        "provider": "deepseek",
        "input": [{"role": "user", "content": "Inspect."}, *response_output],
        "instructions": None,
    }
    assert provider_usage_spy["recorded"][0]["strict_credit_receipt"] is True
    await client.close()


@pytest.mark.parametrize(
    ("stream_event", "terminal_output"),
    [
        (
            {
                "type": "response.output_item.added",
                "output_index": 0,
                "item": {
                    "id": "ctc_added",
                    "type": "custom_tool_call",
                    "call_id": "call_added",
                    "name": "apply_patch",
                    "input": "*** Begin Patch",
                },
            },
            [],
        ),
        (
            {
                "type": "response.custom_tool_call_input.delta",
                "item_id": "ctc_delta",
                "delta": "*** Begin Patch",
            },
            [],
        ),
        (
            {
                "type": "response.output_item.done",
                "output_index": 0,
                "item": {
                    "id": "ctc_done",
                    "type": "custom_tool_call",
                    "call_id": "call_done",
                    "name": "apply_patch",
                    "input": "*** Begin Patch",
                },
            },
            [],
        ),
        (
            None,
            [
                {
                    "id": "ctc_terminal",
                    "type": "custom_tool_call",
                    "call_id": "call_terminal",
                    "name": "apply_patch",
                    "input": "*** Begin Patch",
                }
            ],
        ),
    ],
    ids=("item-added", "input-delta", "item-done", "terminal-snapshot"),
)
@pytest.mark.asyncio
async def test_unsolicited_custom_tool_stream_fails_closed(
    stream_event: dict[str, Any] | None,
    terminal_output: list[dict[str, Any]],
) -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        response = {
            "id": "resp_custom",
            "status": "completed",
            "output": terminal_output,
            "usage": _usage(),
        }
        events = [stream_event] if stream_event is not None else []
        events.append({"type": "response.completed", "response": response})
        return httpx.Response(200, content=_sse(*events))

    client = _client(handler)
    stream = await client.create(
        model="deepseek-v4-pro",
        input="Do not call an undeclared custom tool.",
        stream=True,
    )
    emitted: list[object] = []
    with pytest.raises(RuntimeError, match="undeclared custom tool") as captured:
        async for event in stream:
            emitted.append(event)

    assert captured.value.retryable is False
    assert not any(isinstance(event, ResponseToolCall) for event in emitted)
    await client.close()


@pytest.mark.asyncio
async def test_unsolicited_custom_tool_non_stream_response_fails_closed(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "resp_custom",
                "status": "completed",
                "output": [
                    {
                        "id": "ctc_non_stream",
                        "type": "custom_tool_call",
                        "call_id": "call_non_stream",
                        "name": "apply_patch",
                        "input": "*** Begin Patch",
                    }
                ],
                "usage": _usage(),
            },
        )

    client = _client(handler)
    with pytest.raises(RuntimeError, match="undeclared custom tool") as captured:
        await client.create(model="deepseek-v4-pro", input="Inspect.")

    assert captured.value.retryable is False
    assert len(provider_usage_spy["recorded"]) == 1
    assert provider_usage_spy["uncertain"] == []
    await client.close()


@pytest.mark.asyncio
async def test_tool_free_stream_preserves_native_text_without_forcing_tool_choice(
) -> None:
    requests: list[dict[str, Any]] = []
    answer = "Final answer streamed by DeepSeek."
    output = [
        {
            "id": "msg_final",
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": answer}],
        }
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        response = {
            "id": "resp_final",
            "status": "completed",
            "output": output,
            "usage": _usage(),
        }
        return httpx.Response(
            200,
            content=_sse(
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": {"id": "msg_final", "type": "message", "role": "assistant"},
                },
                {
                    "type": "response.output_text.delta",
                    "item_id": "msg_final",
                    "delta": answer,
                },
                {
                    "type": "response.output_item.done",
                    "output_index": 0,
                    "item": output[0],
                },
                {"type": "response.completed", "response": response},
            ),
        )

    client = _client(handler)
    stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Give the final answer without tools."}],
        tools=[
            {
                "type": "function",
                "name": "read_data",
                "description": "Read data.",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
        tool_choice="none",
        stream=True,
    )
    events = [event async for event in stream]

    assert "tool_choice" not in requests[0]
    assert "tools" not in requests[0]
    assert [
        event
        for event in events
        if isinstance(
            event,
            (
                ResponseAssistantMessageStart,
                ResponseAssistantMessageDelta,
                ResponseAssistantMessageDone,
            ),
        )
    ] == [
        ResponseAssistantMessageStart(
            item_id="msg_final",
            phase=None,
            output_index=0,
        ),
        ResponseAssistantMessageDelta(
            item_id="msg_final",
            phase=None,
            text=answer,
            output_index=0,
        ),
        ResponseAssistantMessageDone(
            item_id="msg_final",
            phase=None,
            text=answer,
            output_index=0,
        ),
    ]
    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    assert completed.finish_reason is None
    assert completed.continuation_state is not None
    assert completed.continuation_state["input"][-1] == output[0]
    await client.close()


@pytest.mark.asyncio
async def test_native_web_search_preserves_one_identified_lifecycle() -> None:
    search_item = {
        "id": "ws_1",
        "type": "web_search_call",
        "status": "completed",
        "action": {
            "type": "search",
            "query": "Hong Kong market outlook",
            "sources": [
                {
                    "url": "https://example.com/outlook",
                    "title": "Market outlook",
                }
            ],
        },
    }

    async def handler(_request: httpx.Request) -> httpx.Response:
        response = {
            "id": "resp_search",
            "status": "completed",
            "output": [search_item],
            "usage": _usage(),
        }
        return httpx.Response(
            200,
            content=_sse(
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": {
                        "id": "ws_1",
                        "type": "web_search_call",
                        "status": "in_progress",
                    },
                },
                {
                    "type": "response.web_search_call.searching",
                    "item_id": "ws_1",
                    "output_index": 0,
                    "action": search_item["action"],
                },
                {
                    "type": "response.web_search_call.completed",
                    "item_id": "ws_1",
                    "output_index": 0,
                    "item": search_item,
                },
                {
                    "type": "response.output_item.done",
                    "output_index": 0,
                    "item": search_item,
                },
                {"type": "response.completed", "response": response},
            ),
        )

    client = _client(handler)
    stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Search the market."}],
        tools=[{"type": "web_search"}],
        stream=True,
    )
    search_events = [
        event
        async for event in stream
        if isinstance(event, ResponseWebSearchActivity)
    ]

    assert [event.status for event in search_events] == ["started", "completed"]
    assert {event.item_id for event in search_events} == {"ws_1"}
    assert search_events[-1].action is not None
    assert search_events[-1].action.query == "Hong Kong market outlook"
    assert [source.url for source in search_events[-1].sources] == [
        "https://example.com/outlook"
    ]
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("emit_output_item_done", "item_status", "expected_error"),
    [
        (True, "incomplete", "provider_search_incomplete"),
        (False, "incomplete", "provider_search_incomplete"),
        (False, "in_progress", "Web search did not complete."),
    ],
    ids=("output-item-done", "terminal-snapshot", "nonterminal-snapshot"),
)
async def test_native_web_search_incomplete_is_a_failed_activity(
    emit_output_item_done: bool,
    item_status: str,
    expected_error: str,
) -> None:
    search_item = {
        "id": "ws_incomplete",
        "type": "web_search_call",
        "status": item_status,
        "action": {"type": "search", "query": "market outlook"},
    }
    if item_status == "incomplete":
        search_item["incomplete_details"] = {
            "reason": "provider_search_incomplete"
        }

    async def handler(_request: httpx.Request) -> httpx.Response:
        response = {
            "id": "resp_incomplete",
            "status": "incomplete",
            "output": [search_item],
            "incomplete_details": {"reason": "max_output_tokens"},
            "usage": _usage(),
        }
        events = [
            {
                "type": "response.output_item.added",
                "output_index": 0,
                "item": {
                    "id": "ws_incomplete",
                    "type": "web_search_call",
                    "status": "in_progress",
                },
            }
        ]
        if emit_output_item_done:
            events.append(
                {
                    "type": "response.output_item.done",
                    "output_index": 0,
                    "item": search_item,
                }
            )
        events.append({"type": "response.incomplete", "response": response})
        return httpx.Response(200, content=_sse(*events))

    client = _client(handler)
    stream = await client.create(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Search the market."}],
        tools=[{"type": "web_search"}],
        stream=True,
    )
    events = [event async for event in stream]
    search_events = [
        event for event in events if isinstance(event, ResponseWebSearchActivity)
    ]

    assert [event.status for event in search_events] == ["started", "failed"]
    assert search_events[-1].item_id == "ws_incomplete"
    assert search_events[-1].error == expected_error
    completed = next(
        event for event in events if isinstance(event, ResponseCompleted)
    )
    assert (completed.terminal_status, completed.finish_reason) == (
        "incomplete",
        "length",
    )
    assert completed.continuation_state is not None
    assert completed.continuation_state["input"][-1] == search_item
    await client.close()


@pytest.mark.asyncio
async def test_stateless_followup_replays_exact_input_and_provider_output() -> None:
    requests: list[dict[str, Any]] = []
    first_output = [
        {"id": "rs_1", "type": "reasoning", "content": "Need the balance."},
        {
            "id": "fc_1",
            "type": "function_call",
            "call_id": "call_balance",
            "name": "quant_get_balance",
            "arguments": "{}",
        },
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode())
        requests.append(body)
        if len(requests) == 1:
            response = {
                "id": "resp_tool",
                "status": "completed",
                "output": first_output,
                "usage": _usage(),
            }
        else:
            response = {
                "id": "resp_final",
                "status": "completed",
                "output": [
                    {
                        "id": "msg_final",
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "Balance ready."}],
                    }
                ],
                "usage": _usage(input_tokens=12, output_tokens=2),
            }
        return httpx.Response(
            200,
            content=_sse({"type": "response.completed", "response": response}),
        )

    client = _client(handler)
    first_stream = await client.create(
        model="deepseek-v4-flash-vision-exp",
        input=[{"role": "user", "content": "Get balance."}],
        stream=True,
        instructions="Use ledger evidence.",
    )
    first_events = [event async for event in first_stream]
    checkpoint = next(
        event for event in first_events if isinstance(event, ResponseCompleted)
    ).continuation_state
    assert checkpoint is not None

    resumed_client = _client(handler)
    second_stream = await resumed_client.create(
        model="deepseek-v4-flash-vision-exp",
        input=[
            {
                "type": "function_call_output",
                "call_id": "call_balance",
                "output": '{"balance":100}',
            }
        ],
        stream=True,
        previous_response_id="resp_tool",
        continuation_state=checkpoint,
    )
    second_events = [event async for event in second_stream]

    assert requests[1]["input"] == [
        {"role": "user", "content": "Get balance."},
        *first_output,
        {
            "type": "function_call_output",
            "call_id": "call_balance",
            "output": '{"balance":100}',
        },
    ]
    assert requests[1]["instructions"] == "Use ledger evidence."
    assert "previous_response_id" not in requests[1]
    assert [
        event
        for event in second_events
        if isinstance(
            event,
            (
                ResponseAssistantMessageStart,
                ResponseAssistantMessageDelta,
                ResponseAssistantMessageDone,
            ),
        )
    ] == [
        ResponseAssistantMessageStart(
            item_id="msg_final",
            phase=None,
            output_index=0,
        ),
        ResponseAssistantMessageDelta(
            item_id="msg_final",
            phase=None,
            text="Balance ready.",
            output_index=0,
        ),
        ResponseAssistantMessageDone(
            item_id="msg_final",
            phase=None,
            text="Balance ready.",
            output_index=0,
        ),
    ]
    await client.close()
    await resumed_client.close()


def test_legacy_chat_checkpoint_is_rejected_after_native_responses_cutover() -> None:
    with pytest.raises(
        ValueError,
        match="Unsupported DeepSeek continuation schema version",
    ):
        deepseek_module._load_continuation_state(
            {
                "schema_version": 2,
                "provider": "deepseek",
                "messages": [{"role": "user", "content": "Inspect."}],
            }
        )


@pytest.mark.asyncio
async def test_previous_response_id_requires_explicit_continuation_state() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        pytest.fail("A stateless continuation without its durable state must not send")

    client = _client(handler)
    with pytest.raises(
        RuntimeError,
        match="DeepSeek continuation state is required for the prior response",
    ):
        await client.create(
            model="deepseek-v4-flash-vision-exp",
            input=[{"role": "user", "content": "Continue."}],
            stream=True,
            previous_response_id="resp_missing_state",
        )
    await client.close()


@pytest.mark.asyncio
async def test_non_stream_uses_native_structured_output_and_byok(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer user-deepseek-secret"
        requests.append(json.loads((await request.aread()).decode()))
        return httpx.Response(
            200,
            json={
                "id": "resp_json",
                "status": "completed",
                "output": [
                    {
                        "id": "msg_json",
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": '{"ok":true}'}],
                    }
                ],
                "usage": _usage(input_tokens=2, output_tokens=3),
            },
        )

    monkeypatch.setattr(deepseek_module.settings, "deepseek_api_key", "platform-key")
    monkeypatch.setattr(
        deepseek_module.settings,
        "deepseek_provider_account_id",
        "deepseek-platform-account",
    )
    client = DeepSeekResponsesClient()
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with provider_credentials_scope({"deepseek": "user-deepseek-secret"}):
        response = await client.create(
            model="deepseek-v4-flash-vision-exp",
            input="Return JSON.",
            stream=False,
            text={
                "format": {
                    "type": "json_schema",
                    "name": "result",
                    "schema": {
                        "type": "object",
                        "properties": {"ok": {"type": "boolean"}},
                        "required": ["ok"],
                        "additionalProperties": False,
                    },
                }
            },
            metadata={"user_id": "user-1"},
            extra_body={
                "provider_options": {"thinking": True, "reasoning_effort": "low"}
            },
        )

    assert requests[0]["input"] == [{"role": "user", "content": "Return JSON."}]
    assert requests[0]["text"]["format"]["type"] == "json_schema"
    assert response["_provider_request_id"] == "resp_json"
    assert response["continuation_state"]["schema_version"] == 3
    attempt = provider_usage_spy["recorded"][0]["provider_attempt"]
    assert attempt.provider_account_id == "deepseek-platform-account"
    await client.close()


@pytest.mark.asyncio
async def test_incomplete_stream_maps_max_output_tokens_to_length() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        response = {
            "id": "resp_incomplete",
            "status": "incomplete",
            "output": [],
            "incomplete_details": {"reason": "max_output_tokens"},
            "usage": _usage(output_tokens=32_768, reasoning_tokens=32_768),
        }
        return httpx.Response(
            200,
            content=_sse({"type": "response.incomplete", "response": response}),
        )

    client = _client(handler)
    stream = await client.create(model="deepseek-v4-pro", input="Analyze.", stream=True)
    events = [event async for event in stream]
    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    assert completed.terminal_status == "incomplete"
    assert completed.finish_reason == "length"
    await client.close()


@pytest.mark.asyncio
async def test_incomplete_non_stream_fails_after_recording_usage(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "resp_incomplete_non_stream",
                "status": "incomplete",
                "output": [],
                "incomplete_details": {"reason": "max_output_tokens"},
                "usage": _usage(output_tokens=32_768, reasoning_tokens=32_768),
            },
        )

    client = _client(handler)
    with pytest.raises(RuntimeError, match="was incomplete: length"):
        await client.create(model="deepseek-v4-pro", input="Analyze.")

    assert len(provider_usage_spy["recorded"]) == 1
    assert provider_usage_spy["uncertain"] == []
    await client.close()


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.asyncio
async def test_missing_usage_fails_closed_without_retry(
    stream: bool,
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    request_count = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        response = {"id": "resp_missing_usage", "status": "completed", "output": []}
        if stream:
            return httpx.Response(
                200,
                content=_sse({"type": "response.completed", "response": response}),
            )
        return httpx.Response(200, json=response)

    client = _client(handler)
    with pytest.raises(RuntimeError, match="omitted required") as captured:
        result = await client.create(
            model="deepseek-v4-flash-vision-exp",
            input="Hello.",
            stream=stream,
        )
        if stream:
            _ = [event async for event in result]

    assert captured.value.retryable is False
    assert request_count == 1
    assert provider_usage_spy["recorded"] == []
    assert len(provider_usage_spy["uncertain"]) == 1
    await client.close()


@pytest.mark.asyncio
async def test_http_retry_is_bounded_and_redacts_provider_error(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_count = 0
    sleep_delays: list[float] = []

    async def capture_sleep(delay: float) -> None:
        sleep_delays.append(delay)

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(
            429,
            headers={"Retry-After": "1.5", "X-Request-ID": "req_rate_limited"},
            json={
                "error": {
                    "code": "rate_limit_exceeded",
                    "message": "retry with sk-secret123456789",
                }
            },
        )

    monkeypatch.setattr(deepseek_module.asyncio, "sleep", capture_sleep)
    client = _client(handler)
    with pytest.raises(DeepSeekHTTPError) as captured:
        await client.create(
            model="deepseek-v4-flash-vision-exp", input="Hello."
        )

    assert captured.value.provider_request_id == "req_rate_limited"
    assert captured.value.retry_after_seconds == 1.5
    assert "sk-secret123456789" not in str(captured.value)
    assert request_count == 3
    assert sleep_delays == [1.5, 1.5]
    assert len(provider_usage_spy["uncertain"]) == 3
    await client.close()


@pytest.mark.asyncio
async def test_stream_failed_terminal_records_usage_then_raises(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        response = {
            "id": "resp_failed",
            "status": "failed",
            "output": [],
            "error": {"code": "invalid_request_error", "message": "invalid input"},
            "usage": _usage(),
        }
        return httpx.Response(
            200,
            content=_sse({"type": "response.failed", "response": response}),
        )

    client = _client(handler)
    stream = await client.create(model="deepseek-v4-pro", input="Fail.", stream=True)
    with pytest.raises(RuntimeError, match="invalid input"):
        _ = [event async for event in stream]

    assert len(provider_usage_spy["recorded"]) == 1
    assert provider_usage_spy["uncertain"] == []
    await client.close()


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.asyncio
async def test_semantic_failed_terminal_is_never_retried(
    stream: bool,
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    request_count = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        response = {
            "id": "resp_semantic_failure",
            "status": "failed",
            "output": [],
            "error": {
                "code": "insufficient_system_resource",
                "message": "generation terminated",
            },
            "usage": _usage(),
        }
        if stream:
            return httpx.Response(
                200,
                content=_sse({"type": "response.failed", "response": response}),
            )
        return httpx.Response(200, json=response)

    client = _client(handler)
    with pytest.raises(RuntimeError, match="generation terminated") as captured:
        result = await client.create(
            model="deepseek-v4-pro",
            input="Fail once.",
            stream=stream,
        )
        if stream:
            _ = [event async for event in result]

    assert getattr(captured.value, "retryable", None) is False
    assert getattr(captured.value, "max_attempts", None) == 1
    assert request_count == 1
    assert len(provider_usage_spy["recorded"]) == 1
    assert provider_usage_spy["uncertain"] == []
    await client.close()


@pytest.mark.asyncio
async def test_stream_failed_terminal_without_usage_preserves_provider_error(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        response = {
            "id": "resp_failed_without_usage",
            "status": "failed",
            "output": [],
            "error": {"code": "invalid_request_error", "message": "bad input"},
            "usage": None,
        }
        return httpx.Response(
            200,
            content=_sse({"type": "response.failed", "response": response}),
        )

    client = _client(handler)
    stream = await client.create(model="deepseek-v4-pro", input="Fail.", stream=True)
    with pytest.raises(RuntimeError, match="bad input"):
        _ = [event async for event in stream]

    assert provider_usage_spy["recorded"] == []
    assert len(provider_usage_spy["uncertain"]) == 1
    await client.close()


@pytest.mark.asyncio
async def test_tool_limits_fail_before_network_or_usage(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    client = DeepSeekResponsesClient(api_key="test-key")
    tools = [
        {
            "type": "function",
            "name": f"tool_{index}",
            "parameters": {"type": "object", "properties": {}},
        }
        for index in range(129)
    ]
    with pytest.raises(ValueError, match="at most 128"):
        await client.create(model="deepseek-v4-pro", input="Hello.", tools=tools)

    budget_client = DeepSeekResponsesClient(
        api_key="test-key",
        tool_schema_max_bytes=1_024,
    )
    with pytest.raises(ValueError, match="UTF-8 byte budget"):
        await budget_client.create(
            model="deepseek-v4-pro",
            input="Hello.",
            tools=[
                {
                    "type": "function",
                    "name": "oversized",
                    "description": "界" * 1_024,
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
        )

    assert provider_usage_spy["recorded"] == []
    await client.close()
    await budget_client.close()
