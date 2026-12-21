from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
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
            request_started_at=datetime(2026, 8, 15, tzinfo=UTC),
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
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("terminal_only", [False, True])
@pytest.mark.parametrize("commentary", [False, True])
@pytest.mark.parametrize("web", [False, True])
async def test_structured_tool_output_is_a_streamed_answer_and_clean_continuation(
    web: bool,
    stream: bool,
    terminal_only: bool,
    commentary: bool,
) -> None:
    from vestry.runtime.loop.models import ModelAnswer

    answer = json.dumps({"markdown": "晚餐已备好。", "suggested_actions": []})
    requests = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(await request.aread())
        requests.append(body)
        assert "text" not in body
        assert body["instructions"].startswith("System instructions\n\n")
        assert body["instructions"].count("vestry_structured_response") == 1
        assert body["tool_choice"] == ("auto" if web else "required")
        if web:
            assert [tool["type"] for tool in body["tools"]] == [
                "function", "deepseek_web_search", "deepseek_read_url", "function"
            ]
        output_name = body["tools"][-1]["name"]
        assert output_name == "vestry_structured_response"
        item = {
            "type": "function_call",
            "id": "answer-item",
            "call_id": "answer-call",
            "name": output_name,
            "arguments": answer,
            "status": "completed",
        }
        commentary_item = {
            "id": "progress",
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "Prepared."}],
        }
        response = {
            "id": "response",
            "status": "completed",
            "output": [commentary_item, item] if commentary else [item],
            "usage": _usage(),
        }
        if not stream:
            return httpx.Response(200, json=response)
        events = []
        if commentary:
            events.append(
                {
                    "type": "response.output_item.done",
                    "output_index": 0,
                    "item": commentary_item,
                }
            )
        output_index = int(commentary)
        if not terminal_only:
            events.append(
                {
                    "type": "response.output_item.added",
                    "output_index": output_index,
                    "item": {**item, "arguments": "", "status": "in_progress"},
                }
            )
            for delta in [answer[:19], answer[19:]]:
                events.append(
                    {
                        "type": "response.function_call_arguments.delta",
                        "item_id": "answer-item",
                        "output_index": output_index,
                        "delta": delta,
                    }
                )
            events.extend(
                [
                    {
                        "type": "response.function_call_arguments.done",
                        "item_id": "answer-item",
                        "arguments": answer,
                    },
                    {
                        "type": "response.output_item.done",
                        "output_index": output_index,
                        "item": item,
                    },
                ]
            )
        events.append({"type": "response.completed", "response": response})
        return httpx.Response(200, content=_sse(*events))

    client = _client(handler)
    tools = [
        {
            "type": "function",
            "name": "read",
            "parameters": {"type": "object", "properties": {}},
        }
    ]
    if web:
        tools.append({"type": "deepseek_web_search"})
    initial_tools = json.dumps(tools)
    kwargs = {
        "model": "deepseek-flash",
        "tools": tools,
        "text": ModelAnswer.response_format(),
        "stream": stream,
    }
    result = await client.create(
        input="晚餐100", instructions="System instructions", **kwargs
    )
    if stream:
        events = [event async for event in result]
        assert not any(isinstance(event, ResponseToolCall) for event in events)
        assert (
            "".join(
                event.text
                for event in events
                if isinstance(event, ResponseAssistantMessageDelta)
                and event.phase == "final_answer"
            )
            == answer
        )
        assert [
            event.text
            for event in events
            if isinstance(event, ResponseAssistantMessageDone)
            and event.phase == "final_answer"
        ] == [answer]
        continuation = next(
            event.continuation_state
            for event in events
            if isinstance(event, ResponseCompleted)
        )
    else:
        assert result["output"][-1]["type"] == "message"
        assert result["output"][-1]["content"][0]["text"] == answer
        continuation = result["continuation_state"]
    assert continuation["instructions"] == "System instructions"
    assert not any(
        item.get("type") == "function_call" for item in continuation["input"]
    )
    result = await client.create(
        input="谢谢", continuation_state=continuation, **kwargs
    )
    if stream:
        _ = [event async for event in result]
    assert len(requests) == 2
    assert json.dumps(tools) == initial_tools
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["plain", "submitted", "continue"])
@pytest.mark.parametrize("terminal_only", [False, True])
@pytest.mark.parametrize("web", [False, True])
async def test_only_the_configured_submission_can_complete_a_tool_turn(
    web: bool,
    mode: str,
    terminal_only: bool,
) -> None:
    from tests.test_model_tool_loop import _runtime_tool_handler, _tool_snapshot
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )
    from vestry.runtime.loop.models import ModelAnswer

    requests = []
    native = {
        "id": "native",
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": "Proposal is ready."}],
    }
    progress = {**native, "phase": "final_answer", "content": [
        {"type": "output_text", "text": "I have the documents and will compare them."},
    ]}
    output = [native]
    if mode != "plain":
        output.append(
            {
                "id": "formatted",
                "type": "function_call",
                "call_id": "formatted-call",
                "name": "vestry_structured_response",
                "arguments": json.dumps(
                    {"markdown": "Proposal is ready.", "suggested_actions": []}
                ),
            }
        )

    async def transport(request):
        requests.append(json.loads(await request.aread()))
        unsubmitted = mode == "continue" and len(requests) <= 2
        message = progress if unsubmitted else native
        events = []
        if not terminal_only:
            events.extend(
                [
                    {
                        "type": "response.output_item.added",
                        "output_index": 0,
                        "item": {**message, "content": []},
                    },
                    {
                        "type": "response.output_text.delta",
                        "item_id": "native",
                        "output_index": 0,
                        "delta": message["content"][0]["text"],
                    },
                    {
                        "type": "response.output_item.done",
                        "output_index": 0,
                        "item": message,
                    },
                ]
            )
        events.append(
            {
                "type": "response.completed",
                "response": {
                    "id": "answer",
                    "status": "completed",
                    "output": [message] if unsubmitted else output,
                    "usage": _usage(),
                },
            }
        )
        return httpx.Response(200, content=_sse(*events))

    @_runtime_tool_handler
    async def read_data(_arguments):
        pytest.fail("A completed answer must not trigger another business operation")

    client = _client(transport)
    try:
        events = [
            event
            async for event in ModelToolLoop(
                client=client,
                tool_registry=_tool_snapshot(
                    {"read_data": read_data}, include_native_web_search=web
                ),
            ).run(
                model="deepseek-flash",
                input="Report the pending proposal.",
                metadata={"provider": "deepseek"},
                text=None if mode == "plain" else ModelAnswer.response_format(),
            )
        ]
    finally:
        await client.close()
    assert len(requests) == (3 if mode == "continue" else 1)
    if mode == "continue":
        assert requests[0]["tool_choice"] == ("auto" if web else "required")
        assert requests[1]["tool_choice"] == "required"
        assert requests[1]["tools"] == [
            tool for tool in requests[0]["tools"] if tool["type"] == "function"
        ]
        for retry in requests[1:]:
            recovery = json.dumps(retry["input"])
            assert "I have the documents" not in recovery
            assert recovery.count("Report the pending proposal.") == 1
            assert recovery.count("runtime_provider_output_recovery") == 1
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == [
        "Proposal is ready."
    ]
    assert sum(isinstance(e, RuntimeCompleted) for e in events) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("after_tool", [False, True])
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("structured", [False, True])
@pytest.mark.parametrize("mixed_turn", [False, True])
async def test_rejected_answer_recovers_from_clean_committed_context(
    after_tool: bool,
    restart: bool,
    structured: bool,
    mixed_turn: bool,
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    from tests.test_model_tool_loop import _runtime_tool_handler, _tool_snapshot
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )
    from vestry.runtime.loop.models import ModelAnswer

    requests = []
    checkpoints = []
    handler_calls = 0
    bad_text = "Draft. <\uff5cDSML\uff5ccalls>uncommitted secret"
    if structured:
        # Escaped DSML is invisible in raw JSON; validate the decoded Markdown.
        bad_text = json.dumps({"markdown": bad_text, "suggested_actions": []})
    outputs = []
    if after_tool:
        outputs.append(
            {
                "id": "read",
                "type": "function_call",
                "call_id": "read-call",
                "name": "read_data",
                "arguments": "{}",
            }
        )
    for item_id, text in (("bad", bad_text), ("clean", "Clean answer.")):
        if structured and item_id == "clean":
            outputs.append(
                {
                    "id": item_id,
                    "type": "function_call",
                    "call_id": "answer-call",
                    "name": "vestry_structured_response",
                    "arguments": json.dumps(
                        {"markdown": text, "suggested_actions": []}
                    ),
                }
            )
            continue
        outputs.append(
            {
                "id": item_id,
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text}],
            }
        )

    async def transport(request):
        requests.append(json.loads(await request.aread()))
        output = outputs[len(requests) - 1]
        response_output = [output]
        if mixed_turn and output["id"] == "bad":
            response_output.append(
                {
                    "id": "rejected-tool",
                    "type": "function_call",
                    "call_id": "rejected-call",
                    "name": "read_data",
                    "arguments": "{}",
                }
            )
        return httpx.Response(
            200,
            content=_sse(
                {
                    "type": "response.completed",
                    "response": {
                        "id": output["id"],
                        "status": "completed",
                        "output": response_output,
                        "usage": _usage(),
                    },
                }
            ),
        )

    @_runtime_tool_handler
    async def read_data(_arguments):
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "Accepted evidence"}

    async def checkpoint(state):
        checkpoints.append(state)
        if restart and state.loop_state.empty_response_count:
            raise RuntimeError("simulated crash at recovery frontier")

    client = _client(transport)
    loop = ModelToolLoop(
        client=client, tool_registry=_tool_snapshot({"read_data": read_data})
    )
    events = []
    try:
        try:
            async for event in loop.run(
                model="deepseek-flash",
                input=[
                    {
                        "role": "user",
                        "content": "Summarize without writing transactions.",
                    }
                ],
                instructions="System contract.",
                metadata={"provider": "deepseek"},
                frontier_checkpoint_sink=checkpoint,
                text=ModelAnswer.response_format() if structured else None,
            ):
                events.append(event)
        except RuntimeError as exc:
            assert restart and str(exc) == "simulated crash at recovery frontier"
            saved = checkpoints[-1]
            resumed = ModelToolLoop(
                client=client, tool_registry=_tool_snapshot({"read_data": read_data})
            )
            async for event in resumed.run(
                model="deepseek-flash",
                input=saved.next_input,
                instructions="System contract.",
                previous_response_id=saved.previous_response_id,
                continuation_state=saved.continuation_state,
                resume_state=saved.loop_state.to_payload(),
                metadata={"provider": "deepseek"},
                text=ModelAnswer.response_format() if structured else None,
            ):
                events.append(event)
    finally:
        await client._http.aclose()

    assert len(requests) == (3 if after_tool else 2)
    assert handler_calls == int(after_tool)
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == [
        "Clean answer."
    ]
    recovered = requests[-1]
    if structured:
        assert recovered["tool_choice"] == "required"
        assert recovered["instructions"].startswith("System contract.\n\n")
        assert recovered["instructions"].count("vestry_structured_response") == 1
    else:
        assert recovered["instructions"] == "System contract."
    assert recovered["input"][:-1] == requests[-2]["input"]
    assert "runtime_provider_output_recovery" in json.dumps(recovered["input"][-1])
    assert "uncommitted secret" not in json.dumps(recovered)
    saved = checkpoints[-1]
    assert saved.previous_response_id == ("read" if after_tool else None)
    assert "uncommitted secret" not in json.dumps(saved.continuation_state)
    assert "uncommitted secret" not in json.dumps(saved.loop_state.to_payload())
    completed = next(e for e in events if isinstance(e, RuntimeCompleted))
    assert completed.usage["output_tokens"] == 7 * len(requests)
    assert len(provider_usage_spy["recorded"]) == len(requests)


@pytest.mark.asyncio
async def test_program_output_remains_selected_across_provider_continuations():
    from copy import deepcopy

    from tests.test_model_tool_loop import _runtime_tool_handler, _tool_snapshot
    from vestry.orchestrator.tools.analysis_workspace import _model_projection
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted

    requests = []
    table = {
        "result_id": "owned-result",
        "ref": "v1",
        "preview": {"rows": [{"amount": {"ref": "v2", "display": "HK$10"}}]},
    }
    native = {"protocol": "vql/1", "items": {"balance": table}}
    selected = table["preview"]["rows"][0]["amount"]
    receipt = _model_projection(
        {
            "status": "succeeded",
            "ledger_results": [{"result": native}],
            "stdout": {"text": json.dumps(selected)},
        }
    )
    original = deepcopy(receipt)

    async def transport(request):
        requests.append(json.loads(await request.aread()))
        n = len(requests)
        output = (
            {
                "id": f"fc-{n}",
                "type": "function_call",
                "call_id": f"call-{n}",
                "name": "read_balance",
                "arguments": "{}",
            }
            if n < 3
            else {
                "id": "answer",
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Done."}],
            }
        )
        return httpx.Response(
            200,
            content=_sse(
                {"type": "response.created", "response": {"id": f"resp-{n}"}},
                {"type": "response.output_item.done", "item": output},
                {
                    "type": "response.completed",
                    "response": {
                        "id": f"resp-{n}",
                        "status": "completed",
                        "output": [output],
                        "usage": _usage(),
                    },
                },
            ),
        )

    @_runtime_tool_handler
    async def read_balance(_arguments):
        return receipt

    client = _client(transport)
    try:
        events = [
            event
            async for event in ModelToolLoop(
                client=client,
                tool_registry=_tool_snapshot({"read_balance": read_balance}),
            ).run(
                model="deepseek-flash",
                input=[{"role": "user", "content": "全面分析我的财务状况"}],
                metadata={"provider": "deepseek"},
            )
        ]
    finally:
        await client._http.aclose()
    assert len(requests) == 3
    sent = [
        json.loads(item["output"])
        for item in requests[-1]["input"]
        if item.get("type") == "function_call_output"
    ]
    assert sent == [receipt, receipt]
    assert all("vql_results" not in output for output in sent)
    assert all(
        json.loads(output["diagnostics"]["stdout"]["text"]) == selected
        for output in sent
    )
    assert receipt == original
    assert isinstance(events[-1], RuntimeCompleted)
    saved = [
        json.loads(item.output)
        for item in events[-1].response_items
        if item.type == "function_call_output"
    ]
    assert saved == [receipt, receipt]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "first_name,first_arguments,recovery_code",
    [
        ("calculate", '{"amount": 100 "currency": "HKD"}', "invalid_arguments_json"),
        ("financial_health", "{}", "unknown_tool"),
        ("financial_health", "{}", "search_required"),
    ],
)
async def test_correctable_calls_recover_through_loop_and_finish_usage_accounting(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
    first_name: str,
    first_arguments: str,
    recovery_code: str,
) -> None:
    from tests.test_model_tool_loop import _runtime_tool_handler, _tool_snapshot
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted

    requests: list[dict[str, Any]] = []
    executions: list[dict[str, Any]] = []

    async def transport(request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode())
        requests.append(body)
        index = len(requests)
        if index <= 2:
            output = {
                "id": f"fc-{index}",
                "type": "function_call",
                "call_id": f"call-{index}",
                "name": first_name if index == 1 else "calculate",
                "arguments": first_arguments if index == 1 else '{"amount":80}',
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

    handlers = {"calculate": calculate}
    if recovery_code == "search_required":
        handlers["financial_health"] = calculate
        handlers["tool_search"] = calculate
    snapshot = _tool_snapshot(handlers)
    if recovery_code == "search_required":
        snapshot = _tool_snapshot(
            handlers,
            tool_defs=tuple(
                replace(tool, catalog=replace(tool.catalog, exposure="searchable"))
                if tool.name == "financial_health"
                else tool
                for tool in snapshot.tool_defs
            ),
        )
    client = _client(transport)
    try:
        events = [
            event
            async for event in ModelToolLoop(
                client=client,
                tool_registry=snapshot,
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
    assert original["name"] == first_name
    assert original["arguments"] == first_arguments
    error = json.loads(
        next(
            x["output"] for x in repair_input if x.get("type") == "function_call_output"
        )
    )
    if recovery_code == "invalid_arguments_json":
        assert error["response_action"] == "repair_call"
        assert error["recovery"]["code"] == recovery_code
    else:
        assert error["response_action"] == (
            "discover"
            if recovery_code == "search_required"
            else "continue_without_result"
        )
        assert error["error_code"] == recovery_code
    assert len(provider_usage_spy["recorded"]) == 3
    assert provider_usage_spy["uncertain"] == []
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1


def test_deepseek_reasoning_effort_matches_native_responses_contract() -> None:
    def options(effort: str) -> dict[str, Any]:
        return {"provider_options": {"thinking": True, "reasoning_effort": effort}}

    assert deepseek_module.resolve_deepseek_reasoning_effort(options("low")) == "low"
    assert deepseek_module.resolve_deepseek_reasoning_effort(options("high")) == "high"
    assert deepseek_module.resolve_deepseek_reasoning_effort(options("max")) == "max"
    assert deepseek_module.resolve_deepseek_reasoning_effort(None) == "high"
    assert deepseek_module.resolve_deepseek_reasoning_effort(options("none")) == "none"
    assert (
        deepseek_module.resolve_deepseek_reasoning_effort(options("minimal")) == "low"
    )
    assert (
        deepseek_module.resolve_deepseek_reasoning_effort(options("medium")) == "high"
    )
    assert deepseek_module.resolve_deepseek_reasoning_effort(options("xhigh")) == "high"
    assert (
        deepseek_module.resolve_deepseek_reasoning_effort(
            {"provider_options": {"thinking": False}}
        )
        == "none"
    )
    with pytest.raises(ValueError, match="none, minimal, low"):
        deepseek_module.resolve_deepseek_reasoning_effort(options("ultra"))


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
                        "content": [{"type": "output_text", "text": "A receipt."}],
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
@pytest.mark.parametrize("initial_phase", ["commentary", "final_answer"])
async def test_native_stream_projects_semantic_events_and_responses_request(
    initial_phase: str,
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    requests: list[tuple[str, dict[str, Any]]] = []
    response_output = [
        {
            "id": "rs_1",
            "type": "reasoning",
            "content": [{"type": "reasoning_text", "text": "Inspect the ledger."}],
        },
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "phase": "commentary",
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
                        "phase": initial_phase,
                        "status": "in_progress",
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
        max_tool_calls=1,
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
    assert body["tool_choice"] == "required"
    assert body["user"].startswith("vestry_")
    assert "user@example.com" not in body["user"]
    assert "messages" not in body
    assert "thinking" not in body
    assert "temperature" not in body
    assert "stream_options" not in body
    assert "parallel_tool_calls" not in body
    assert "max_tool_calls" not in body
    assert [event for event in events if isinstance(event, ResponseReasoningDelta)] == [
        ResponseReasoningDelta(text="Inspect the ledger.", summary_index=0)
    ]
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
            phase="commentary" if initial_phase == "commentary" else None,
            output_index=1,
        ),
        ResponseAssistantMessageDelta(
            item_id="msg_1",
            phase="commentary" if initial_phase == "commentary" else None,
            text="I will inspect.",
            output_index=1,
        ),
        ResponseAssistantMessageDone(
            item_id="msg_1",
            phase="commentary",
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


@pytest.mark.asyncio
async def test_tool_choice_none_uses_native_selection_for_v4_closeout() -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        return httpx.Response(
            200,
            json={
                "id": "resp_closeout",
                "status": "completed",
                "output": [
                    {
                        "id": "msg_closeout",
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": " Done. "}],
                    }
                ],
                "usage": _usage(),
            },
        )

    client = _client(handler)
    response = await client.create(
        model="deepseek-v4-pro",
        input="Give the final answer.",
        tools=[
            {
                "type": "function",
                "name": "analysis_exec",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
        tool_choice="none",
        temperature=0.4,
        extra_body={"provider_options": {"thinking": False}},
    )

    assert requests[0]["tool_choice"] == "none"
    assert requests[0]["reasoning"] == {"effort": "none"}
    assert requests[0]["temperature"] == 0.4
    assert requests[0]["tools"][0]["name"] == "analysis_exec"
    assert response["output"][0]["content"][0]["text"] == " Done. "
    await client.close()


@pytest.mark.asyncio
async def test_specific_tool_choice_uses_native_responses_shape() -> None:
    requests: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads((await request.aread()).decode()))
        return httpx.Response(
            200,
            json={
                "id": "resp_specific",
                "status": "completed",
                "output": [
                    {
                        "id": "fc_specific",
                        "type": "function_call",
                        "call_id": "call_specific",
                        "name": "analysis_exec",
                        "arguments": "{}",
                    }
                ],
                "usage": _usage(),
            },
        )

    client = _client(handler)
    await client.create(
        model="deepseek-v4-pro",
        input="Calculate.",
        tools=[
            {
                "type": "function",
                "name": name,
                "parameters": {"type": "object", "properties": {}},
            }
            for name in ("analysis_exec", "analysis_write")
        ],
        tool_choice={"type": "function", "name": "analysis_exec"},
    )

    assert requests[0]["tool_choice"] == {"type": "function", "name": "analysis_exec"}
    assert [tool["name"] for tool in requests[0]["tools"]] == [
        "analysis_exec",
        "analysis_write",
    ]
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("returned_name", "arguments", "tool_choice", "expected_error"),
    (
        ("analysis_exec", "[]", "required", None),
        ("analysis_exec", "{bad", "required", None),
        ("analysis_write", "{}", "required", None),
        ("", "{}", "auto", "omitted its name"),
        ("analysis_write", "{}", "none", "undeclared function call"),
        (
            "analysis_write",
            "{}",
            {"type": "function", "name": "analysis_exec"},
            "undeclared function call",
        ),
    ),
)
async def test_stream_preserves_correctable_calls_for_dispatcher(
    returned_name: str,
    arguments: str,
    tool_choice: Any,
    expected_error: str | None,
) -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        response = {
            "id": "resp_invalid_arguments",
            "status": "completed",
            "output": [
                {
                    "id": "fc_invalid",
                    "type": "function_call",
                    "call_id": "call_invalid",
                    "name": returned_name,
                    "arguments": arguments,
                }
            ],
            "usage": _usage(),
        }
        return httpx.Response(
            200,
            content=_sse(
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": {
                        "id": "fc_invalid",
                        "type": "function_call",
                        "call_id": "call_invalid",
                        "name": returned_name,
                        "arguments": "",
                    },
                },
                {
                    "type": "response.function_call_arguments.done",
                    "item_id": "fc_invalid",
                    "arguments": arguments,
                },
                {"type": "response.completed", "response": response},
            ),
        )

    client = _client(handler)
    stream = await client.create(
        model="deepseek-v4-pro",
        input="Calculate.",
        tools=[
            {
                "type": "function",
                "name": "analysis_exec",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
        stream=True,
        tool_choice=tool_choice,
    )
    emitted: list[object] = []
    if expected_error is not None:
        with pytest.raises(RuntimeError, match=expected_error):
            async for event in stream:
                emitted.append(event)
        assert not any(isinstance(event, ResponseToolCall) for event in emitted)
    else:
        emitted = [event async for event in stream]
        call = next(event for event in emitted if isinstance(event, ResponseToolCall))
        assert call.arguments == arguments
        assert any(isinstance(event, ResponseCompleted) for event in emitted)
    await client.close()


@pytest.mark.asyncio
async def test_stream_rejects_duplicate_function_call_identity() -> None:
    calls = [
        {
            "id": f"fc_{index}",
            "type": "function_call",
            "call_id": "call_duplicate",
            "name": "analysis_exec",
            "arguments": "{}",
        }
        for index in range(2)
    ]

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse(
                *(
                    {
                        "type": "response.output_item.done",
                        "output_index": index,
                        "item": call,
                    }
                    for index, call in enumerate(calls)
                )
            ),
        )

    client = _client(handler)
    stream = await client.create(
        model="deepseek-v4-pro",
        input="Calculate.",
        tools=[
            {
                "type": "function",
                "name": "analysis_exec",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
        stream=True,
    )
    emitted: list[object] = []
    with pytest.raises(RuntimeError, match="duplicate function call id"):
        async for event in stream:
            emitted.append(event)

    assert sum(isinstance(event, ResponseToolCall) for event in emitted) == 1
    await client.close()


@pytest.mark.asyncio
async def test_non_stream_rejects_duplicate_function_call_identity() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "resp_duplicate_calls",
                "status": "completed",
                "output": [
                    {
                        "id": f"fc_{index}",
                        "type": "function_call",
                        "call_id": "call_duplicate",
                        "name": "analysis_exec",
                        "arguments": "{}",
                    }
                    for index in range(2)
                ],
                "usage": _usage(),
            },
        )

    client = _client(handler)
    with pytest.raises(RuntimeError, match="duplicate function call id"):
        await client.create(
            model="deepseek-v4-pro",
            input="Calculate.",
            tools=[
                {
                    "type": "function",
                    "name": "analysis_exec",
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
        )
    await client.close()


@pytest.mark.parametrize(
    ("stream", "output", "expected_error"),
    (
        (False, {"type": "message"}, "terminal output must be a list"),
        (False, [], "without final content or a valid tool call"),
        (
            False,
            [{"id": "rs_invalid", "type": "reasoning", "content": "raw"}],
            "reasoning output omitted its content list",
        ),
        (
            True,
            [{"id": "ci_1", "type": "code_interpreter_call"}],
            "unsupported output item type",
        ),
    ),
)
@pytest.mark.asyncio
async def test_completed_response_rejects_malformed_or_native_code_output(
    stream: bool,
    output: object,
    expected_error: str,
) -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        response = {
            "id": "resp_invalid_output",
            "status": "completed",
            "output": output,
            "usage": _usage(),
        }
        if stream:
            return httpx.Response(
                200,
                content=_sse({"type": "response.completed", "response": response}),
            )
        return httpx.Response(200, json=response)

    client = _client(handler)
    with pytest.raises(RuntimeError, match=expected_error):
        result = await client.create(
            model="deepseek-v4-pro",
            input="Calculate.",
            stream=stream,
        )
        if stream:
            _ = [event async for event in result]
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("frame", "retryable"),
    [
        (None, True),
        ({"type": "response.created", "response": {"output": []}}, True),
        (
            {
                "type": "response.in_progress",
                "response": {"output": [{"type": "message"}]},
            },
            False,
        ),
        (
            {
                "type": "response.output_item.added",
                "item": {"id": "r", "type": "reasoning"},
            },
            False,
        ),
    ],
)
async def test_unsealed_stream_only_replays_before_output(
    frame, retryable, provider_usage_spy
):
    from vestry.infrastructure.clients.provider_retry import ProviderRetryPolicy

    async def handler(_request):
        data = _sse(frame) if frame is not None else b""
        return httpx.Response(200, content=data)

    client = _client(handler)
    try:
        stream = await client.create(
            model="deepseek-v4-pro", input="Hello", stream=True
        )
        with pytest.raises(
            (httpx.RemoteProtocolError, RuntimeError), match="without a terminal event"
        ) as error:
            _ = [event async for event in stream]
        assert ProviderRetryPolicy().is_retryable(error.value) is retryable
        assert len(provider_usage_spy["uncertain"]) == 1
    finally:
        await client.close()


def test_sse_handles_cr_lines_and_split_crlf_without_splitting_json_unicode():
    from vestry.infrastructure.clients.sse import SSEDataDecoder

    decoder = SSEDataDecoder()
    assert decoder.feed("event: response.completed\rdata: x\u2028y\r") == []
    assert decoder.feed("\n\r") == ["x\u2028y"]
    assert decoder.feed("\ndata: next\r\r", eof=True) == ["next"]


@pytest.mark.asyncio
async def test_stream_terminal_event_must_match_embedded_response_status() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        response = {
            "id": "resp_status_mismatch",
            "status": "failed",
            "output": [],
            "usage": _usage(),
        }
        return httpx.Response(
            200,
            content=_sse({"type": "response.completed", "response": response}),
        )

    client = _client(handler)
    stream = await client.create(
        model="deepseek-v4-pro",
        input="Calculate.",
        stream=True,
    )
    with pytest.raises(RuntimeError, match="disagreed with its response status"):
        _ = [event async for event in stream]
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
    ids=(
        "item-added",
        "input-delta",
        "item-done",
        "terminal-snapshot",
    ),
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
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    requests: list[dict[str, Any]] = []
    answer = " Final answer streamed by DeepSeek.\n"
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
    events: list[object] = []
    async for event in stream:
        events.append(event)
        if isinstance(event, ResponseCompleted):
            break
    await stream.aclose()

    assert requests[0].get("tool_choice", "none") == "none"
    assert requests[0]["tools"][0]["name"] == "read_data"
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
    assert provider_usage_spy["uncertain"] == []
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("model", "search_type", "expected_tools"),
    [
        ("deepseek-v4-pro", "web_search", ["web_search"]),
        (
            "deepseek-flash",
            "deepseek_web_search",
            ["deepseek_web_search", "deepseek_read_url"],
        ),
    ],
)
async def test_native_web_search_preserves_one_identified_lifecycle(
    model: str, search_type: str, expected_tools: list[str]
) -> None:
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

    async def handler(request: httpx.Request) -> httpx.Response:
        assert [
            tool["type"] for tool in json.loads(request.content)["tools"]
        ] == expected_tools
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
                    "action": {"type": "search"},
                },
                {
                    "type": "response.web_search_call.completed",
                    "item_id": "ws_1",
                    "output_index": 0,
                    "action": {"type": "search"},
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
        model=model,
        input=[{"role": "user", "content": "Search the market."}],
        tools=[{"type": search_type}],
        stream=True,
    )
    search_events = [
        event async for event in stream if isinstance(event, ResponseWebSearchActivity)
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
        search_item["incomplete_details"] = {"reason": "provider_search_incomplete"}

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
    completed = next(event for event in events if isinstance(event, ResponseCompleted))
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
        {
            "id": "rs_1",
            "type": "reasoning",
            "content": [{"type": "reasoning_text", "text": "Need the balance."}],
        },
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
        tools=[
            {
                "type": "function",
                "name": "quant_get_balance",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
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
        instructions="Do not replace the persisted instruction.",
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
            reasoning={"effort": "medium"},
            text={
                "format": {
                    "type": "json_schema",
                    "name": "result",
                    "schema": {
                        "type": "object",
                        "$defs": {"Flag": {"type": "boolean"}},
                        "properties": {"ok": {"$ref": "#/$defs/Flag"}},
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
    assert requests[0]["reasoning"] == {"effort": "high"}
    assert requests[0]["text"]["format"]["type"] == "json_schema"
    wire_schema = requests[0]["text"]["format"]["schema"]
    assert wire_schema["$defs"] == {"Flag": {"type": "boolean"}}
    assert wire_schema["properties"]["ok"] == {"$ref": "#/$defs/Flag"}
    assert response["_provider_request_id"] == "resp_json"
    assert response["continuation_state"]["schema_version"] == 3
    attempt = provider_usage_spy["recorded"][0]["provider_attempt"]
    assert attempt.provider_account_id == "deepseek-platform-account"
    assert provider_usage_spy["recorded"][0]["reasoning_effort"] == "high"
    await client.close()


@pytest.mark.asyncio
async def test_model_turn_reconciles_live_and_terminal_only_displayable_thoughts() -> (
    None
):
    from tests.test_model_tool_loop import _tool_snapshot
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeReasoningDelta,
        RuntimeReasoningWindowCompleted,
    )

    first = {
        "type": "reasoning",
        "id": "rs_first",
        "content": [
            {"type": "reasoning_text", "text": "Checking the units."},
            {"type": "reasoning_text", "text": "Comparing the volumes."},
        ],
    }
    second = {
        "type": "reasoning",
        "id": "rs_second",
        "content": [{"type": "reasoning_text", "text": "Verifying the sum."}],
    }
    answer = {
        "type": "message",
        "id": "msg_final",
        "role": "assistant",
        "content": [{"type": "output_text", "text": "1500"}],
    }
    response = {
        "id": "resp_bottles",
        "status": "completed",
        "output": [first, second, answer],
        "usage": _usage(reasoning_tokens=3),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/responses"
        return httpx.Response(
            200,
            content=_sse(
                {
                    "type": "response.reasoning_text.delta",
                    "item_id": first["id"],
                    "content_index": 0,
                    "delta": "Checking",
                },
                {
                    "type": "response.reasoning_text.done",
                    "item_id": first["id"],
                    "content_index": 0,
                    "text": "Checking the units.",
                },
                {"type": "response.output_item.done", "output_index": 0, "item": first},
                {"type": "response.completed", "response": response},
            ),
        )

    client = _client(handler)
    try:
        events = [
            event
            async for event in ModelToolLoop(
                client=client, tool_registry=_tool_snapshot({})
            ).run(
                model="deepseek-flash",
                input=[{"role": "user", "content": "What is six times 250?"}],
                instructions="Answer with an integer.",
                metadata={"provider": "deepseek"},
            )
        ]
    finally:
        await client.close()

    thoughts = [event for event in events if isinstance(event, RuntimeReasoningDelta)]
    assert [(e.summary_index, e.text) for e in thoughts] == [
        (0, "Checking"),
        (0, " the units."),
        (1, "Comparing the volumes."),
        (2, "Verifying the sum."),
    ]
    [window] = [
        event for event in events if isinstance(event, RuntimeReasoningWindowCompleted)
    ]
    assert window.status == "completed"
    assert all(e.window_id == window.window_id for e in thoughts)
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("input_refusal", [False, True])
async def test_content_filter_retracts_thoughts_and_keeps_only_the_refusal_receipt(
    input_refusal: bool,
) -> None:
    first = {
        "type": "response.reasoning_text.delta",
        "item_id": "rs",
        "delta": "Provisional.",
    }
    refusal = {"type": "refusal", "refusal": "Image was declined."}
    output = (
        [
            {
                "id": "rs",
                "type": "reasoning",
                "content": [{"type": "reasoning_text", "text": "Withdrawn."}],
            },
            {
                "id": "msg",
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Withdrawn."}, refusal],
            },
        ]
        if input_refusal
        else []
    )
    response = {
        "id": "resp_refused",
        "status": "incomplete",
        "incomplete_details": {"reason": "content_filter"},
        "output": output,
        "usage": _usage(),
    }
    client = _client(
        lambda _: httpx.Response(
            200,
            content=_sse(first, {"type": "response.incomplete", "response": response}),
        )
    )
    try:
        events = [
            event
            async for event in await client.create(
                model="deepseek-flash", input="Look at the shapes.", stream=True
            )
        ]
    finally:
        await client.close()

    assert [e for e in events if isinstance(e, ResponseReasoningDelta)] == [
        ResponseReasoningDelta(text="Provisional.", summary_index=0)
    ]
    assert not any(isinstance(e, ResponseAssistantMessageDelta) for e in events)
    [completed] = [e for e in events if isinstance(e, ResponseCompleted)]
    assert completed.finish_reason == "content_filter"
    expected = (
        ({"id": "msg", "type": "message", "role": "assistant", "content": [refusal]},)
        if input_refusal
        else ()
    )
    assert completed.provider_output == expected
    assert "Withdrawn." not in json.dumps(completed.continuation_state)
    assert "Provisional." not in json.dumps(completed.continuation_state)


@pytest.mark.asyncio
async def test_native_model_turn_retracts_its_refused_thought_window() -> None:
    from tests.test_model_tool_loop import _tool_snapshot
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderGenerationError,
        RuntimeCompleted,
        RuntimeReasoningDelta,
        RuntimeReasoningWindowCompleted,
    )

    frames = _sse(
        {
            "type": "response.reasoning_text.delta",
            "item_id": "rs",
            "delta": "Counting.",
        },
        {
            "type": "response.incomplete",
            "response": {
                "id": "resp_refused",
                "status": "incomplete",
                "incomplete_details": {"reason": "content_filter"},
                "output": [],
                "usage": _usage(),
            },
        },
    )
    client = _client(lambda _: httpx.Response(200, content=frames))
    events = []
    try:
        with pytest.raises(ProviderGenerationError, match="content_filter"):
            async for event in ModelToolLoop(
                client=client, tool_registry=_tool_snapshot({})
            ).run(
                model="deepseek-flash",
                input=[{"role": "user", "content": "Count the shapes."}],
                instructions="Report the total.",
                metadata={"provider": "deepseek"},
            ):
                events.append(event)
    finally:
        await client.close()
    [live] = [e for e in events if isinstance(e, RuntimeReasoningDelta)]
    [end] = [e for e in events if isinstance(e, RuntimeReasoningWindowCompleted)]
    assert live.summary_index == 0
    assert live.window_id == end.window_id
    assert end.finish_reason == "content_filter"
    assert not any(isinstance(e, RuntimeCompleted) for e in events)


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
@pytest.mark.parametrize("retry_after", [1.5, 60.0])
async def test_http_retry_is_bounded_and_preserves_provider_error(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    retry_after: float,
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
            headers={
                "Retry-After": str(retry_after),
                "X-Request-ID": "req_rate_limited",
            },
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
        await client.create(model="deepseek-v4-flash-vision-exp", input="Hello.")

    assert captured.value.provider_request_id == "req_rate_limited"
    assert captured.value.retry_after_seconds == retry_after
    assert "sk-secret123456789" in str(captured.value)
    assert (
        captured.value.response_body["error"]["message"]
        == "retry with sk-secret123456789"
    )
    assert isinstance(captured.value.__cause__, httpx.HTTPStatusError)
    assert request_count == 3
    assert sleep_delays == [retry_after, retry_after]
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


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["insufficient_quota", "billing_hard_limit_reached"])
async def test_quota_429_is_not_replayed(code, provider_usage_spy):
    calls = []

    async def handler(request):
        calls.append(request)
        return httpx.Response(
            429,
            headers={"Retry-After": "60"},
            json={"error": {"code": code, "message": code}},
        )

    client = _client(handler)
    try:
        with pytest.raises(DeepSeekHTTPError) as failure:
            await client.create(model="deepseek-flash", input="Hello.")
        assert failure.value.retryable is False
        assert len(calls) == 1
        assert len(provider_usage_spy["uncertain"]) == 1
    finally:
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
async def test_sse_keepalives_do_not_extend_data_idle_deadline():
    class HeartbeatStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                await asyncio.sleep(0.005)
                yield b": keepalive\n\n"

    response = httpx.Response(200, stream=HeartbeatStream())
    try:
        async with asyncio.timeout(0.5):
            with pytest.raises(httpx.ReadTimeout, match="idle timeout"):
                async for _event in deepseek_module._iter_deepseek_stream_events(
                    response, run_id=None, model="test", idle_timeout=0.03
                ):
                    pytest.fail("SSE comments are not model output")
    finally:
        await response.aclose()


@pytest.mark.asyncio
async def test_sse_data_resets_idle_deadline_without_limiting_total_turn_time():
    class ActiveStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(4):
                await asyncio.sleep(0.02)
                yield b'data: {"type":"response.in_progress"}\n\n'

    response = httpx.Response(200, stream=ActiveStream())
    try:
        events = [
            event
            async for event in deepseek_module._iter_deepseek_stream_events(
                response, run_id=None, model="test", idle_timeout=0.06
            )
        ]
        assert len(events) == 4
    finally:
        await response.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,output,error_match",
    [
        ("incomplete", [], "was incomplete"),
        ("failed", [], "provider rejected selection"),
        (
            "completed",
            [{"id": "unsupported", "type": "code_interpreter_call"}],
            "unsupported output item type",
        ),
    ],
)
async def test_nonstream_billed_failure_exposes_usage_without_second_receipt(
    status: str,
    output: list[dict[str, Any]],
    error_match: str,
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    requests: list[dict[str, Any]] = []
    metadata = {
        "run_id": "run-selection",
        "session_id": "session-selection",
        "usage_scenario": "chat",
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(await request.aread()))
        return httpx.Response(
            200,
            json={
                "id": "selection-failure",
                "status": status,
                "output": output,
                "incomplete_details": {"reason": "max_output_tokens"},
                "error": {
                    "code": "invalid_request",
                    "message": "provider rejected selection",
                },
                "usage": _usage(
                    input_tokens=11,
                    output_tokens=23,
                    cached_tokens=3,
                    reasoning_tokens=4,
                ),
            },
        )

    client = _client(handler)
    try:
        with pytest.raises(RuntimeError, match=error_match) as caught:
            await client.create(
                model="deepseek-v4-pro",
                input="Select existing evidence.",
                stream=False,
                tools=[],
                tool_choice="none",
                metadata=metadata,
                previous_response_id=None,
                continuation_state=None,
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "selection",
                        "strict": True,
                        "schema": {
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                    }
                },
            )
        error = caught.value
        assert error.usage_recorded is True
        assert error.provider_usage_reported is True
        assert error.provider_usage == {
            "input_tokens": 11,
            "cached_input_tokens": 3,
            "output_tokens": 23,
            "reasoning_tokens": 4,
        }
        assert len(requests) == 1
        assert requests[0]["text"]["format"]["type"] == "json_schema"
        assert not any(
            key in requests[0]
            for key in ("tools", "previous_response_id", "continuation_state")
        )
        assert len(provider_usage_spy["recorded"]) == 1
        assert provider_usage_spy["recorded"][0]["metadata"] == metadata
        assert provider_usage_spy["uncertain"] == []
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_nonstream_missing_usage_does_not_claim_reported_usage(
    provider_usage_spy: dict[str, list[dict[str, Any]]],
) -> None:
    client = _client(
        lambda _request: httpx.Response(
            200,
            json={
                "id": "selection-no-usage",
                "status": "incomplete",
                "output": [],
            },
        )
    )
    try:
        with pytest.raises(RuntimeError, match=r"omitted required.*usage") as caught:
            await client.create(model="deepseek-v4-pro", input="Select.", stream=False)
        assert getattr(caught.value, "provider_usage_reported", False) is False
        assert getattr(caught.value, "provider_usage", None) is None
        assert provider_usage_spy["recorded"] == []
        assert len(provider_usage_spy["uncertain"]) == 1
    finally:
        await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "after_tool,outcome",
    [
        (True, "preflight"),
        (False, "completed"),
        (True, "completed"),
        (False, "rejected_again"),
        (True, "rejected_again"),
        (False, "commit_failed"),
        (True, "commit_failed"),
    ],
)
async def test_rejected_request_compacts_the_accepted_frontier_once(
    after_tool, outcome
):
    from tests.test_model_tool_loop import _tool_snapshot
    from tests.test_synthesis_context_compaction import _context, _FakeMemory
    from vestry.attribution.run import AttributionRun
    from vestry.runtime.loop.context import TurnContextSnapshot
    from vestry.runtime.loop.execution import AgentTurnExecutor, _TurnActivityPublisher
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted
    from vestry.runtime.providers.base import ProviderRegistry

    requests = []
    steps = ["tool"] if after_tool else []
    if outcome != "preflight":
        steps.append("reject")
    steps.append("summary")
    if outcome != "commit_failed":
        steps.append("final" if outcome in {"completed", "preflight"} else "reject")
    checkpoints = []
    executed = []

    async def record_observation(_args, *, call_id):
        executed.append(call_id)
        return {"receipt": "only-once-receipt"}

    async def handler(request):
        index = len(requests)
        body = json.loads(await request.aread())
        requests.append(body)
        assert body["max_output_tokens"] == 131_072
        assert body["reasoning"]["effort"] == "high"
        step = steps[index]
        if step == "reject":
            return httpx.Response(
                400,
                json={
                    "error": {
                        "code": "context_length_exceeded",
                        "message": "input 929873 + output 131072",
                    }
                },
            )
        if step == "tool":
            item = {
                "id": "tool-item",
                "type": "function_call",
                "name": "record_observation",
                "call_id": "single-operation",
                "arguments": "{}",
                "status": "completed",
            }
        else:
            if step == "summary":
                assert str(body["input"]).count("Original instruction") == 1
                if after_tool:
                    assert str(body["input"]).count("only-once-receipt") == 1
            else:
                assert checkpoints[-1].compacted
                assert str(body["input"]).count("Original instruction") == 1
                assert "Retained summary" in str(body["input"])
                assert "obsolete assistant answer" not in str(body["input"])
            item = {
                "id": step,
                "type": "message",
                "role": "assistant",
                "content": [
                    {
                        "type": "output_text",
                        "text": (
                            "Retained summary" if step == "summary" else "Finished"
                        ),
                    }
                ],
            }
        response = {
            "id": step,
            "status": "completed",
            "output": [item],
            "usage": _usage(input_tokens=917_490, output_tokens=14)
            if outcome == "preflight" and step == "tool"
            else _usage(),
        }
        return httpx.Response(
            200, content=_sse({"type": "response.completed", "response": response})
        )

    client = _client(handler)
    provider = ProviderRegistry(deepseek_factory=lambda: client).resolve(
        provider="deepseek", provider_model="deepseek-flash"
    )
    context = _context(query="Original instruction")
    context = replace(
        context,
        provider=provider,
        request=replace(
            context.request,
            provider=provider.name,
            provider_model=provider.model,
        ),
    )
    registry = _tool_snapshot({"record_observation": record_observation})
    executor = AgentTurnExecutor(
        tool_registry=registry,
        memory_service=_FakeMemory(),
        system_prompt_builder=lambda **_: "System",
    )
    turn = TurnContextSnapshot.from_turn_request(context.request)
    allowance = executor._provider_output_token_budget(context, turn)
    activity = _TurnActivityPublisher(
        context=context, turn_context=turn, output_allowance=allowance
    )
    attribution = AttributionRun.open(
        run_id=context.request.run_id, session_id=context.request.session_id
    )

    async def compact(state):
        return await executor._compact_intent_frontier_if_needed(
            context=context,
            state=state,
            attribution_run=attribution,
            system_prompt="System",
            reserved_output_tokens=allowance,
            publish_estimate=lambda n: activity.context_window_usage(
                n, provider_model=state.provider_model, source="request_estimate"
            ),
        )

    async def commit(state):
        if state.compacted and outcome == "commit_failed":
            raise RuntimeError("checkpoint write failed")
        checkpoints.append(state)

    async def run():
        return [
            event
            async for event in ModelToolLoop(client=client, tool_registry=registry).run(
                model=provider.model,
                input=[
                    {"role": "assistant", "content": "obsolete assistant answer"},
                    {"role": "user", "content": context.request.query},
                ],
                metadata={"provider": "deepseek", "run_id": context.request.run_id},
                max_output_tokens=allowance,
                frontier_compactor=compact,
                frontier_checkpoint_sink=commit,
            )
        ]

    try:
        if outcome in {"completed", "preflight"}:
            assert isinstance((await run())[-1], RuntimeCompleted)
        elif outcome == "rejected_again":
            with pytest.raises(DeepSeekHTTPError, match="context_length_exceeded"):
                await run()
        else:
            with pytest.raises(RuntimeError, match="checkpoint write failed"):
                await run()
    finally:
        await client.close()
    assert len(requests) == len(steps)
    assert executed == (["single-operation"] if after_tool else [])
    estimates = [e for e in context.emitter.events if e.event == "context_window_usage"]
    assert estimates and all(e.model_context_window == 917_504 for e in estimates)
    assert all(e.source == "request_estimate" for e in estimates)


def test_structured_wire_uses_the_system_contract_once_and_keeps_evidence_as_input():
    from vestry.infrastructure.clients.deepseek_output import (
        StructuredResponseTransport,
    )
    from vestry.runtime.loop.models import ModelAnswer

    history = [
        {"role": "system", "content": "Application instructions"},
        {"role": "system", "content": "Available evidence"},
        {"role": "user", "content": "Check the records"},
    ]
    wire = {
        "input": history, "text": ModelAnswer.response_format(),
        "tools": [{"type": "function", "name": "read"}],
    }
    StructuredResponseTransport.configure(wire)
    assert wire["instructions"].startswith("Application instructions")
    assert wire["instructions"].count("vestry_structured_response") == 1
    submission = wire["tools"][-1]
    assert submission["description"] == ModelAnswer.model_json_schema()["description"]
    assert "description" not in submission["parameters"]
    assert wire["input"] == history[1:]
    assert history[0]["content"] == "Application instructions"


def test_answer_only_continuation_retains_submission_grammar_without_business_tools():
    from vestry.infrastructure.clients.deepseek_output import StructuredResponseTransport
    from vestry.runtime.loop.models import ModelAnswer

    body = {"text": ModelAnswer.response_format(), "tool_choice": "none", "input": [
        {"type": "function_call", "name": "vql_query"},
        {"type": "function_call_output", "output": "prior account receipt"},
    ]}
    transport = StructuredResponseTransport.configure(body)
    assert transport is not None
    assert [t["name"] for t in body["tools"]] == ["vestry_structured_response"]
    assert body["tool_choice"] == {"type": "function", "name": "vestry_structured_response"}
    assert transport.item({"type":"function_call","name":"vestry_structured_response","id":"answer","arguments":"{}"})["phase"] == "final_answer"
