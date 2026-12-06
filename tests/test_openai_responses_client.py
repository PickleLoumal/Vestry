from __future__ import annotations

import asyncio
import json
import logging
from unittest.mock import AsyncMock

import httpx
import pytest

from vestry.infrastructure.clients import openai_responses as native
from vestry.infrastructure.clients.response_turn_adapter import extract_response_text
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseToolCall,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.orchestrator.chat_model_modes import (
    provider_options_for_chat_model_mode,
    resolve_chat_model_mode,
)
from vestry.runtime.json_types import freeze_json_value
from vestry.runtime.provider_credentials import provider_credentials_scope
from vestry.runtime.provider_tool_projection import project_provider_tools

MODEL = "gpt-6.1-sol"
TOOLS = [
    {
        "type": "function",
        "name": "calculate",
        "description": "Calculate",
        "parameters": {
            "type": "object",
            "properties": {"amount": {"type": "number"}},
            "required": ["amount"],
            "additionalProperties": False,
        },
    }
]
USAGE = {
    "input_tokens": 12,
    "output_tokens": 8,
    "total_tokens": 20,
    "input_tokens_details": {"cached_tokens": 4},
    "output_tokens_details": {"reasoning_tokens": 3},
}


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_rate_limit_retry_has_one_owner_and_honors_server_wait(
    stream, monkeypatch
):
    calls = []
    delays = []

    async def sleep(delay):
        delays.append(delay)

    def transport(request):
        calls.append(request)
        return httpx.Response(
            429,
            headers={"Retry-After": "60", "x-request-id": "quota-probe"},
            json={"error": {"code": "slow_down", "message": "private"}},
        )

    monkeypatch.setattr(native.asyncio, "sleep", sleep)
    adapter = client(transport)
    try:
        with pytest.raises(native.OpenAIResponseError) as failure:
            result = await adapter.create(model=MODEL, input="test", stream=stream)
            if stream:
                _ = [event async for event in result]
        assert failure.value.retryable is True
        assert failure.value.request_id == "quota-probe"
        assert failure.value.retry_after_seconds == 60
        assert len(calls) == (1 if stream else 3)
        assert delays == ([] if stream else [60, 60])
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_background_rate_limit_recovers_without_duplicate_usage():
    calls = []

    def transport(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "0"},
                json={"error": {"code": "rate_limit_exceeded"}},
            )
        return httpx.Response(200, json=response())

    adapter = client(transport)
    try:
        payload = await adapter.create(model=MODEL, input="test")
        assert payload["status"] == "completed"
        assert len(calls) == 2
        assert calls[0].content == calls[1].content
        native.record_ai_usage.assert_awaited_once()
    finally:
        await adapter.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 429, 503])
async def test_recovered_http_rejection_does_not_open_sentry_issue(monkeypatch, status):
    import sentry_sdk
    import structlog
    from sentry_sdk.integrations.logging import LoggingIntegration
    from sentry_sdk.transport import Transport

    from vestry.logging import _wrap_for_formatter

    envelopes = []
    requests = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    logger = logging.getLogger(native.__name__)
    logger.setLevel(logging.INFO)
    monkeypatch.setattr(
        native,
        "logger",
        structlog.wrap_logger(logger, processors=[_wrap_for_formatter]),
    )
    monkeypatch.setattr(
        native.chatgpt_auth, "scoped_profile", lambda: ("owner", "profile")
    )
    refresh = AsyncMock(side_effect=["old", "new"])
    monkeypatch.setattr(native.chatgpt_auth, "access_token", refresh)

    def transport(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(
                status,
                headers={"Retry-After": "0"},
                json={
                    "error": {
                        "code": "rate_limit_exceeded"
                        if status == 429
                        else "unavailable"
                    }
                },
            )
        if status == 401:
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=Fragments([terminal()]),
            )
        return httpx.Response(200, json=response())

    adapter = client(transport, provider="chatgpt" if status == 401 else "openai")
    try:
        with sentry_sdk.init(
            dsn="https://public@example.com/1",
            transport=MemoryTransport,
            default_integrations=False,
            integrations=[LoggingIntegration()],
            send_client_reports=False,
        ):
            result = await adapter.create(model=MODEL, input="Synthetic probe")
            assert result["status"] == "completed"
            breadcrumbs = sentry_sdk.get_isolation_scope()._breadcrumbs
            assert any("openai_request_rejected" in str(crumb) for crumb in breadcrumbs)
            sentry_sdk.flush()
        assert not [
            item
            for envelope in envelopes
            for item in envelope.items
            if item.headers["type"] == "event"
        ]
        assert len(requests) == 2
        native.record_ai_usage.assert_awaited_once()
        if status == 401:
            refresh.assert_awaited_with("owner", "profile", rejected_token="old")
    finally:
        await adapter.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["insufficient_quota", "billing_hard_limit_reached"])
async def test_platform_quota_429_does_not_retry(code):
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(
            429, headers={"Retry-After": "60"}, json={"error": {"code": code}}
        )

    adapter = client(transport)
    try:
        with pytest.raises(native.OpenAIResponseError) as failure:
            await adapter.create(model=MODEL, input="test")
        assert failure.value.retryable is False
        assert len(calls) == 1
    finally:
        await adapter.close()


def message(text="完成"):
    return {
        "type": "message",
        "id": "msg-1",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def response(output=None, *, status="completed", **kwargs):
    return {
        "id": "resp-1",
        "object": "response",
        "created_at": 1,
        "model": MODEL,
        "status": status,
        "output": output if output is not None else [message()],
        "usage": USAGE,
        **kwargs,
    }


def terminal(output=None, **kwargs):
    payload = response(output, **kwargs)
    return {"type": f"response.{payload['status']}", "response": payload}


class Fragments(httpx.AsyncByteStream):
    def __init__(self, events):
        self.data = "".join(
            f"data: {json.dumps(event, ensure_ascii=False)}\r\n\r\n" for event in events
        ).encode()
        self.closed = False

    async def __aiter__(self):
        # Deliberately split inside UTF-8 sequences, JSON and SSE boundaries.
        for offset in range(0, len(self.data), 3):
            yield self.data[offset : offset + 3]

    async def aclose(self):
        self.closed = True


@pytest.fixture(autouse=True)
def usage(monkeypatch):
    recorder = AsyncMock()
    monkeypatch.setattr(native, "record_ai_usage", recorder)
    monkeypatch.setattr(native.settings, "runtime_mode", "local_app")
    sdk_type = native.AsyncOpenAI

    def sdk_without_platform_probe(**kwargs):
        sdk = sdk_type(**kwargs)
        # Keep the real SDK parser/request path, but make system metadata
        # deterministic. The managed sandbox can block the thread pool's
        # event-loop wakeup socket even though MockTransport uses no network.
        sdk._platform = "Linux"
        return sdk

    monkeypatch.setattr(native, "AsyncOpenAI", sdk_without_platform_probe)
    return recorder


def client(handler, **kwargs):
    return native.OpenAIResponsesClient(
        api_key="key-one",
        timeout=2,
        websocket_enabled=False,
        **kwargs,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.asyncio
async def test_public_summary_deltas_and_terminal_items_share_part_identity():
    first = {
        "id": "rs-a",
        "type": "reasoning",
        "summary": [
            {"type": "summary_text", "text": "Reading the totals."},
            {"type": "summary_text", "text": "Checking the dates."},
        ],
    }
    second = {
        "id": "rs-b",
        "type": "reasoning",
        "summary": [{"type": "summary_text", "text": "Comparing both."}],
        "encrypted_content": "opaque-continuation",
        "content": [{"type": "reasoning_text", "text": "private-trace"}],
    }
    same_part = {"item_id": "rs-a", "output_index": 0, "summary_index": 0}
    events = [
        {
            "type": "response.reasoning_summary_text.delta",
            "delta": "Reading",
            **same_part,
        },
        {
            "type": "response.reasoning_summary_text.done",
            "text": "Reading the totals.",
            **same_part,
        },
        {
            "type": "response.reasoning_summary_part.done",
            "part": first["summary"][0],
            **same_part,
        },
        {"type": "response.output_item.done", "output_index": 0, "item": first},
        terminal([first, second, message()]),
    ]

    def transport(request):
        assert json.loads(request.content)["reasoning"]["summary"] == "auto"
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=Fragments(events)
        )

    adapter = client(transport)
    try:
        stream = await adapter.create(model=MODEL, input="test", stream=True)
        observed = [e async for e in stream]
    finally:
        await adapter.close()
    assert [e for e in observed if isinstance(e, ResponseReasoningDelta)] == [
        ResponseReasoningDelta(text="Reading", summary_index=0),
        ResponseReasoningDelta(text=" the totals.", summary_index=0),
        ResponseReasoningDelta(text="Checking the dates.", summary_index=1),
        ResponseReasoningDelta(text="Comparing both.", summary_index=2),
    ]
    assert isinstance(observed[-1], ResponseCompleted)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["openai", "chatgpt"])
async def test_runtime_mode_and_long_metadata_do_not_block_model_input(
    provider, monkeypatch, usage
):
    monkeypatch.setattr(
        native.chatgpt_auth, "scoped_profile", lambda: ("owner", "profile")
    )
    monkeypatch.setattr(
        native.chatgpt_auth, "access_token", AsyncMock(return_value="oauth")
    )
    query = "完整的用户问题" * 200
    metadata = {
        "original_query": query,
        "run_id": "run-long-query",
        **{f"local-{index}": query for index in range(20)},
    }
    bodies = []

    def transport(request):
        bodies.append(json.loads(request.content))
        if provider == "chatgpt":
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=Fragments([terminal()]),
            )
        return httpx.Response(200, json=response())

    adapter = client(transport, provider=provider)
    try:
        await adapter.create(
            model=MODEL,
            input=query,
            metadata=metadata,
            extra_body={
                "provider_options": {
                    "mode": f"{provider}:{MODEL}:effort:high",
                    "reasoning_effort": "high",
                }
            },
        )
    finally:
        await adapter.close()
    assert bodies[0]["input"] == [{"role": "user", "content": query}]
    assert bodies[0]["reasoning"]["effort"] == "high"
    assert "metadata" not in bodies[0]
    assert "mode" not in bodies[0]
    assert usage.await_args.kwargs["metadata"] == metadata


@pytest.mark.asyncio
async def test_provider_owns_reasoning_effort_validation():
    bodies = []

    def transport(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(400, json={"error": {"code": "invalid_request_error"}})

    adapter = client(transport)
    try:
        with pytest.raises(native.OpenAIResponseError, match="invalid_request_error"):
            await adapter.create(
                model=MODEL, input="test", reasoning={"effort": "future-effort"}
            )
    finally:
        await adapter.close()
    assert bodies[0]["reasoning"]["effort"] == "future-effort"


@pytest.mark.asyncio
async def test_invalid_content_type_and_oversized_stream_close_transport(monkeypatch):
    for content_type, limit, expected in [
        ("text/html", 10000, "invalid_stream"),
        ("text/event-stream", 10, "response_too_large"),
    ]:
        fragments = Fragments([terminal()])
        monkeypatch.setattr(native, "_MAX_RESPONSE_BYTES", limit)
        adapter = client(
            lambda _request, content_type=content_type, fragments=fragments: (
                httpx.Response(
                    200,
                    headers={"content-type": content_type},
                    stream=fragments,
                )
            )
        )
        try:
            events = await adapter.create(model=MODEL, input="test", stream=True)
            with pytest.raises(native.OpenAIResponseError, match=expected):
                async for _ in events:
                    pass
            assert fragments.closed
        finally:
            await adapter.close()


@pytest.mark.asyncio
async def test_sdk_debug_logging_does_not_expose_prompts_keys_or_outputs(caplog):
    caplog.set_level(logging.DEBUG, logger="openai")
    adapter = client(
        lambda _request: httpx.Response(
            200, json=response([message("secret-output-unique")])
        )
    )
    try:
        await adapter.create(model=MODEL, input="secret-prompt-unique")
    finally:
        await adapter.close()
    assert "Building HTTP request" in caplog.text
    for secret in ("key-one", "secret-prompt-unique", "secret-output-unique"):
        assert secret not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("wrapped", [True, False])
async def test_subscription_quota_strings_and_objects_never_retry_or_change_billing(
    wrapped, monkeypatch
):
    code = "subscription_sharing_usage_limit_exceeded"
    error = {"code": code, "message": "private-provider-text"} if wrapped else code
    seen = []

    def transport(request):
        seen.append(request.headers["authorization"])
        return httpx.Response(429, json={"error": error})

    monkeypatch.setattr(
        native.chatgpt_auth, "scoped_profile", lambda: ("owner", "profile")
    )
    monkeypatch.setattr(
        native.chatgpt_auth, "access_token", AsyncMock(return_value="synthetic-oauth")
    )
    adapter = client(transport, provider="chatgpt")
    try:
        with pytest.raises(native.OpenAIResponseError) as failure:
            await adapter.create(model=MODEL, input="test")
        assert failure.value.code == code
        assert failure.value.retryable is False
        assert "https://chatgpt.com/settings/usage" in str(failure.value)
        assert "private-provider-text" not in str(failure.value)
        assert seen == ["Bearer synthetic-oauth"]
    finally:
        await adapter.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "model", "effort"),
    [
        (provider, model, effort)
        for provider in ("openai", "chatgpt")
        for model, effort in (
            (MODEL, "medium"),
            ("gpt-6.1-terra", "none"),
            ("gpt-6.1-terra", "max"),
            ("gpt-6.1-sol", "high"),
            ("gpt-6.1-sol", "max"),
        )
    ]
    + [("chatgpt", "account-model", "ultra"), ("chatgpt", "account-model", "default")],
)
async def test_native_wire_streaming_and_collecting_share_terminal_validation(
    provider, model, effort, monkeypatch, usage
):
    mode_id = f"{provider}:{model}:effort:{effort}"
    mode = resolve_chat_model_mode(mode_id)
    assert mode.provider.value == provider
    assert mode.provider_model == model
    monkeypatch.setattr(
        native.chatgpt_auth, "scoped_profile", lambda: ("owner", "profile")
    )
    monkeypatch.setattr(
        native.chatgpt_auth, "access_token", AsyncMock(return_value="oauth-test")
    )
    bodies, fragments = [], []

    def transport(request):
        assert request.url == "https://api.openai.com/v1/responses"
        assert request.headers["authorization"] == (
            "Bearer oauth-test" if provider == "chatgpt" else "Bearer key-one"
        )
        body = json.loads(request.content)
        assert body["model"] == model
        if effort == "default":
            assert "effort" not in body["reasoning"]
        else:
            assert body["reasoning"]["effort"] == effort
        bodies.append(body)
        if not body["stream"]:
            return httpx.Response(200, json=response(model=model))
        fragment = Fragments(
            [
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": message(""),
                },
                {
                    "type": "response.output_text.delta",
                    "item_id": "msg-1",
                    "output_index": 0,
                    "content_index": 0,
                    "delta": "完成",
                },
                terminal(model=model),
            ]
        )
        fragments.append(fragment)
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=fragment
        )

    transport_client = client(transport, provider=provider)
    try:
        for streaming in (True, False):
            result = await transport_client.create(
                model=mode.provider_model,
                input="你好",
                stream=streaming,
                extra_body={
                    "provider_options": provider_options_for_chat_model_mode(mode_id)
                },
                tools=TOOLS,
                instructions="Be precise",
                max_output_tokens=1024,
                max_tool_calls=2,
                temperature=0.5,
                metadata={"scenario": "test"},
            )
            if streaming:
                events = [event async for event in result]
                assert (
                    "".join(
                        event.text
                        for event in events
                        if isinstance(event, ResponseAssistantMessageDelta)
                    )
                    == "完成"
                )
                assert (
                    sum(isinstance(event, ResponseCompleted) for event in events) == 1
                )
            else:
                assert extract_response_text(result) == "完成"
        assert all(fragment.closed for fragment in fragments)
        assert usage.await_count == 2
        for body in bodies:
            assert body["input"] == [{"role": "user", "content": "你好"}]
            assert body["store"] is False
            assert "reasoning.encrypted_content" in body["include"]
            assert (
                body["tools"]
                == project_provider_tools(provider, TOOLS).mutable_declarations()
            )
            if provider == "chatgpt":
                assert body["stream"] is True
                assert (
                    not {
                        "temperature",
                        "metadata",
                        "max_output_tokens",
                        "max_tool_calls",
                        "previous_response_id",
                    }
                    & body.keys()
                )
            else:
                assert body["max_output_tokens"] == 1024
    finally:
        await transport_client.close()


@pytest.mark.asyncio
async def test_lossless_checkpoint_survives_new_client_and_is_bound_to_actor():
    reasoning = {
        "id": "rs-1",
        "type": "reasoning",
        "encrypted_content": "opaque",
        "summary": [],
    }
    calls = [
        {
            "type": "function_call",
            "id": f"fc-{index}",
            "call_id": f"call-{index}",
            "name": "calculate",
            "arguments": json.dumps({"amount": index}),
            "status": "completed",
        }
        for index in (1, 2)
    ]
    first = client(
        lambda _: httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=Fragments([terminal([reasoning, *calls])]),
        )
    )
    with ledger_owner_scope("actor-a"):
        events = [
            event
            async for event in await first.create(
                model=MODEL,
                input="calculate",
                tools=TOOLS,
                instructions="Keep this instruction",
                stream=True,
            )
        ]
    await first.close()
    assert [
        event.call_id for event in events if isinstance(event, ResponseToolCall)
    ] == ["call-1", "call-2"]
    checkpoint = next(
        event.continuation_state
        for event in events
        if isinstance(event, ResponseCompleted)
    )
    sent = []
    second = client(
        lambda request: (
            sent.append(json.loads(request.content))
            or httpx.Response(200, json=response())
        )
    )
    try:
        outputs = [
            {
                "type": "function_call_output",
                "call_id": f"call-{index}",
                "output": str(index),
            }
            for index in (1, 2)
        ]
        with ledger_owner_scope("actor-a"):
            await second.create(
                model=MODEL,
                input=outputs,
                previous_response_id="resp-1",
                continuation_state=freeze_json_value(checkpoint),
            )
        assert sent[0]["instructions"] == "Keep this instruction"
        assert sent[0]["input"] == [
            {"role": "user", "content": "calculate"},
            reasoning,
            *calls,
            *outputs,
        ]
        assert "previous_response_id" not in sent[0]
        with (
            ledger_owner_scope("actor-b"),
            pytest.raises(
                native.OpenAIResponseError, match="continuation_identity_mismatch"
            ),
        ):
            await second.create(
                model=MODEL, input=outputs, continuation_state=checkpoint
            )
        assert len(sent) == 1
    finally:
        await second.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["failed", "incomplete", "disconnect", "duplicate"])
async def test_completed_tool_item_is_observed_but_bad_terminal_never_commits(
    kind, usage
):
    call = {
        "id": "fc-1",
        "type": "function_call",
        "call_id": "call-1",
        "name": "calculate",
        "arguments": '{"amount":1}',
    }
    wire = [{"type": "response.output_item.done", "output_index": 0, "item": call}]
    if kind == "failed":
        wire.append(
            terminal(
                [call],
                status="failed",
                error={
                    "code": "subscription_sharing_usage_limit_exceeded",
                    "message": "secret",
                },
            )
        )
    elif kind == "incomplete":
        wire.append(
            terminal(
                [call],
                status="incomplete",
                incomplete_details={"reason": "max_output_tokens"},
            )
        )
    elif kind == "duplicate":
        wire.append(terminal([call, call]))
    transport_client = client(
        lambda _: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=Fragments(wire)
        )
    )
    emitted = []
    try:
        if kind == "incomplete":
            emitted = [
                event
                async for event in await transport_client.create(
                    model=MODEL, input="x", tools=TOOLS, stream=True
                )
            ]
            assert emitted[-1].terminal_status == "incomplete"
        else:
            with pytest.raises(native.OpenAIResponseError) as caught:
                async for event in await transport_client.create(
                    model=MODEL, input="x", tools=TOOLS, stream=True
                ):
                    emitted.append(event)
            assert "secret" not in str(caught.value)
            assert caught.value.retryable is (kind == "disconnect")
        assert (
            len([event for event in emitted if isinstance(event, ResponseToolCall)])
            == 1
        )
        assert not any(
            isinstance(event, ResponseCompleted)
            and event.terminal_status == "completed"
            for event in emitted
        )
        assert usage.await_count == (0 if kind == "disconnect" else 1)
    finally:
        await transport_client.close()


@pytest.mark.asyncio
async def test_actor_without_api_key_never_uses_deployment_or_environment_key(
    monkeypatch,
):
    monkeypatch.setattr(native.settings, "openai_api_key", "deployment-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "environment-secret")
    transport_client = native.OpenAIResponsesClient()
    with provider_credentials_scope({}):
        assert not transport_client.enabled
        with pytest.raises(native.OpenAIResponseError, match="api_key_not_configured"):
            await transport_client.create(model=MODEL, input="x")


@pytest.mark.asyncio
async def test_oauth_retries_401_once_with_issued_identity_only(monkeypatch):
    monkeypatch.setattr(
        native.chatgpt_auth, "scoped_profile", lambda: ("owner", "profile")
    )
    refresh = AsyncMock(side_effect=["old", "new"])
    monkeypatch.setattr(native.chatgpt_auth, "access_token", refresh)
    seen = []

    def transport(request):
        seen.append(request.headers["authorization"])
        if len(seen) == 1:
            return httpx.Response(401, json={"error": {"message": "secret"}})
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=Fragments([terminal()]),
        )

    transport_client = client(transport, provider="chatgpt")
    try:
        await transport_client.create(model=MODEL, input="x")
        assert seen == ["Bearer old", "Bearer new"]
        refresh.assert_awaited_with("owner", "profile", rejected_token="old")
    finally:
        await transport_client.close()


@pytest.mark.asyncio
async def test_cancelled_stream_closes_http_body_without_completion(usage):
    waiting, closed = asyncio.Event(), asyncio.Event()

    class Blocking(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield (
                b'data: {"type":"response.in_progress","response":{"id":"resp-1"}}\n\n'
            )
            waiting.set()
            await asyncio.Future()

        async def aclose(self):
            closed.set()

    transport_client = client(
        lambda _: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=Blocking()
        )
    )
    stream = await transport_client.create(model=MODEL, input="x", stream=True)
    reader = asyncio.create_task(anext(stream))
    await asyncio.wait_for(waiting.wait(), 2)
    reader.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reader
    assert closed.is_set()
    assert usage.await_count == 0
    await transport_client.close()


@pytest.mark.asyncio
async def test_native_client_completes_real_model_tool_loop_with_schema_repair(usage):
    from tests.test_model_tool_loop import _runtime_tool_handler, _tool_snapshot
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted

    requests, executions = [], []

    def transport(request):
        body = json.loads(request.content)
        requests.append(body)
        turn = len(requests)
        output = (
            [
                {
                    "type": "function_call",
                    "id": f"fc-{turn}",
                    "call_id": f"call-{turn}",
                    "name": "calculate",
                    "arguments": '{"amount":' if turn == 1 else '{"amount":7}',
                }
            ]
            if turn <= 2
            else [message("Calculated.")]
        )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=Fragments([terminal(output, id=f"resp-{turn}")]),
        )

    @_runtime_tool_handler
    async def calculate(arguments):
        executions.append(arguments)
        return {"result": arguments["amount"]}

    transport_client = client(transport)
    try:
        events = [
            event
            async for event in ModelToolLoop(
                client=transport_client,
                tool_registry=_tool_snapshot({"calculate": calculate}),
            ).run(
                model=MODEL,
                input=[{"role": "user", "content": "Calculate."}],
                instructions="Use the tool",
                metadata={"user_id": "test-user", "provider": "openai"},
            )
        ]
        assert len(requests) == 3
        assert executions == [{"amount": 7}]
        assert all(request["instructions"] == "Use the tool" for request in requests)
        assert usage.await_count == 3
        assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1
    finally:
        await transport_client.close()


@pytest.mark.parametrize(
    "code",
    [
        "unsupported_country_region_territory",
        "model_not_enabled",
        "account_not_enabled",
        "operation_not_enabled",
    ],
)
def test_forbidden_reason_is_preserved_without_provider_message(code):
    failure = native._error(
        {"error": {"code": code, "message": "private-provider-message"}},
        provider="openai",
        status=403,
        headers={"x-request-id": "req-test"},
    )
    assert failure.code == code
    assert failure.request_id == "req-test"
    assert failure.retryable is False
    assert "private-provider-message" not in str(failure)
