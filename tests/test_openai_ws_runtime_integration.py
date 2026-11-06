"""Real SDK framing and shared loop boundaries, with network peers substituted."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosedError, InvalidStatus, SecurityError
from websockets.http11 import Response

from tests.test_model_tool_loop import _runtime_tool_handler, _tool_snapshot
from vestry.infrastructure.clients import openai_responses as native
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    ProviderRetryPolicy,
    RuntimeCompleted,
)
from vestry.runtime.provider_transport import responses_transport_scope


def terminal(response_id, output):
    return {
        "type": "response.completed",
        "response": {
            "id": response_id,
            "status": "completed",
            "object": "response",
            "output": output,
            "usage": {"input_tokens": 12, "output_tokens": 3, "total_tokens": 15},
        },
    }


def answer():
    return {
        "id": "message-final",
        "type": "message",
        "role": "assistant",
        "status": "completed",
        "phase": "final_answer",
        "content": [{"type": "output_text", "text": "Finished.", "annotations": []}],
    }


class ScriptedSocket:
    def __init__(self, scripts):
        self.scripts = iter(scripts)
        self.events = asyncio.Queue()
        self.sent = []
        self.closed = False

    async def send(self, message):
        self.sent.append(json.loads(message))
        for event in next(self.scripts):
            self.events.put_nowait(event)

    async def recv(self, *, decode=False):
        assert decode is False
        event = await self.events.get()
        if isinstance(event, BaseException):
            raise event
        return json.dumps(event).encode()

    async def close(self, **_kwargs):
        self.closed = True


@pytest.mark.asyncio
async def test_retry_after_committed_tool_reopens_full_context_without_reexecuting_tool(
    monkeypatch,
):
    from openai.lib import _websocket

    call = {
        "type": "function_call",
        "id": "tool-item",
        "call_id": "lookup-once",
        "name": "lookup",
        "arguments": "{}",
        "status": "completed",
    }
    first = ScriptedSocket(
        [
            [
                {"type": "response.output_item.done", "output_index": 0, "item": call},
                terminal("tool-response", [call]),
            ],
            [ConnectionClosedError(None, None)],
        ]
    )
    second = ScriptedSocket([[terminal("final-response", [answer()])]])
    sockets = iter([first, second])
    connections = []

    async def connect(_url, **_kwargs):
        socket = next(sockets)
        connections.append(socket)
        return socket

    monkeypatch.setattr(_websocket, "_WebSocketConnect", connect)
    monkeypatch.setattr(native.settings, "inference_mode", "direct")
    usage = AsyncMock()
    monkeypatch.setattr(native, "record_ai_usage", usage)
    tool_runs = []

    @_runtime_tool_handler
    async def lookup(arguments):
        tool_runs.append(arguments)
        return {"ok": True}

    client = native.OpenAIResponsesClient(api_key="test-key")
    try:
        events = [
            event
            async for event in ModelToolLoop(
                client=client,
                tool_registry=_tool_snapshot({"lookup": lookup}),
                provider_retry_policy=ProviderRetryPolicy(
                    max_attempts=2, base_delay_seconds=0, max_delay_seconds=0
                ),
            ).run(
                model="gpt-6.1-sol",
                input=[{"role": "user", "content": "lookup"}],
                metadata={"provider": "openai"},
            )
        ]
        assert len(tool_runs) == 1
        assert len(connections) == 2
        assert len(first.sent) == 2 and len(second.sent) == 1
        assert first.sent[1]["previous_response_id"] == "tool-response"
        assert "previous_response_id" not in second.sent[0]
        assert any(
            item.get("type") == "function_call_output"
            and item["call_id"] == "lookup-once"
            for item in second.sent[0]["input"]
        )
        assert [
            event.response_id for event in events if isinstance(event, RuntimeCompleted)
        ] == ["final-response"]
        assert [
            call.kwargs["provider_request_id"] for call in usage.await_args_list
        ] == ["tool-response", "final-response"]
        assert first.closed and second.closed
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_unsupported_upgrade_is_scoped_to_route_and_credential_not_chat(
    monkeypatch,
):
    from openai.lib import _websocket

    attempted = []
    socket = ScriptedSocket([[terminal("ws-response", [answer()])]])

    async def connect(_url, **kwargs):
        attempted.append(kwargs["additional_headers"]["authorization"])
        if len(attempted) == 1:
            raise InvalidStatus(Response(426, "Upgrade unavailable", Headers(), b"{}"))
        return socket

    monkeypatch.setattr(_websocket, "_WebSocketConnect", connect)
    monkeypatch.setattr(native.settings, "inference_mode", "direct")
    monkeypatch.setattr(native, "record_ai_usage", AsyncMock())
    http_calls = []

    def http(request):
        http_calls.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=f"data: {json.dumps(terminal('http-response', [answer()]))}\n\n",
        )

    client = native.OpenAIResponsesClient(
        api_key="first-key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(http)),
    )
    resident = native.OpenAIResponsesTransport()
    try:
        with responses_transport_scope(resident):
            for key in ["first-key", "first-key", "second-key"]:
                client._explicit_api_key = key
                async with client.turn_session() as turn:
                    _ = [
                        event
                        async for event in await turn.create(
                            model="gpt-6.1-sol", input="hello", stream=True
                        )
                    ]
        assert attempted == ["Bearer first-key", "Bearer second-key"]
        assert len(http_calls) == 2
        assert len(socket.sent) == 1
        assert "previous_response_id" not in socket.sent[0]
        assert not socket.closed
    finally:
        await resident.close()
        await client.close()


def test_installed_sdk_refuses_cross_origin_redirects_with_authorization():
    # Exercise the real connector policy, not a fake that assumes SDK behavior.
    from openai.lib._websocket import _WebSocketConnect

    connector = _WebSocketConnect(
        "wss://inference.example/responses",
        additional_headers={"authorization": "Bearer test-token"},
    )
    redirected = connector.process_redirect(
        InvalidStatus(
            Response(
                302,
                "Moved",
                Headers({"Location": "wss://another.example/responses"}),
                b"",
            )
        )
    )
    assert isinstance(redirected, SecurityError)
    assert connector.uri == "wss://inference.example/responses"


@pytest.mark.asyncio
async def test_managed_token_rotation_and_logout_do_not_reuse_old_authority(
    monkeypatch,
):
    import time

    import jwt
    from openai.lib import _websocket

    from vestry.ledger.tenancy import ledger_owner_scope
    from vestry.runtime.online_session import (
        bind_online_session,
        clear_online_session,
    )

    owner = "00000000-0000-0000-0000-000000000001"
    connections = []

    async def connect(url, **kwargs):
        socket = ScriptedSocket(
            [[terminal(f"response-{len(connections)}", [answer()])]]
        )
        connections.append((url, kwargs, socket))
        return socket

    monkeypatch.setattr(_websocket, "_WebSocketConnect", connect)
    monkeypatch.setattr(native.settings, "inference_mode", "managed")
    monkeypatch.setattr(
        native.settings, "inference_gateway_url", "https://inference.example"
    )
    monkeypatch.setattr(native, "record_ai_usage", AsyncMock())
    http = httpx.AsyncClient(cookies={"oauth": "another-http-session-cookie"})
    client = native.OpenAIResponsesClient(
        api_key="local-provider-key", http_client=http
    )
    resident = native.OpenAIResponsesTransport()
    tokens = [
        jwt.encode(
            {"sub": owner, "exp": time.time() + 3600, "jti": number},
            "fake-key",
            algorithm="HS256",
        )
        for number in range(2)
    ]
    try:
        with ledger_owner_scope(owner), responses_transport_scope(resident):
            for token in tokens:
                bind_online_session(owner, token)
                async with client.turn_session() as turn:
                    _ = [
                        event
                        async for event in await turn.create(
                            model="gpt-6.1-sol", input="hello", stream=True
                        )
                    ]
            assert len(connections) == 2
            assert connections[0][2].closed
            for index, (url, kwargs, socket) in enumerate(connections):
                assert url == "wss://inference.example/v1/inference/openai/responses"
                assert (
                    kwargs["additional_headers"]["authorization"]
                    == f"Bearer {tokens[index]}"
                )
                assert "cookie" not in {
                    key.lower() for key in kwargs["additional_headers"]
                }
                assert "local-provider-key" not in json.dumps(kwargs)
                assert "previous_response_id" not in socket.sent[0]
            clear_online_session()
            async with client.turn_session() as turn:
                with pytest.raises(
                    native.OpenAIResponseError, match="online AI session is unavailable"
                ):
                    _ = [
                        event
                        async for event in await turn.create(
                            model="gpt-6.1-sol", input="after logout", stream=True
                        )
                    ]
            assert len(connections) == 2
            assert len(connections[1][2].sent) == 1
    finally:
        clear_online_session()
        await resident.close()
        await client.close()


@pytest.mark.asyncio
async def test_native_structured_final_and_edited_history_prefix(
    monkeypatch,
):
    from openai.lib import _websocket

    from tests.test_context_assembly import _completed, _rec, _response_item
    from vestry.runtime.chat_run_events import ITEM_KIND_RESPONSE_ITEM
    from vestry.runtime.loop.context_assembly import (
        CanonicalChatTranscriptStore,
        ContextAssembler,
    )
    from vestry.runtime.loop.models import ModelAnswer
    from vestry.runtime.transcript_items import response_item_from_message

    raw = answer()
    raw["content"][0]["text"] = json.dumps(
        {"markdown": "Finished.", "suggested_actions": []}
    )
    reasoning = {
        "type": "reasoning",
        "id": "reasoning-item",
        "summary": [],
        "encrypted_content": "opaque-reasoning",
    }
    socket = ScriptedSocket(
        [[terminal(f"response-{index}", [reasoning, raw])] for index in range(3)]
    )

    async def connect(_url, **_kwargs):
        return socket

    monkeypatch.setattr(_websocket, "_WebSocketConnect", connect)
    monkeypatch.setattr(native.settings, "inference_mode", "direct")
    monkeypatch.setattr(native, "record_ai_usage", AsyncMock())
    client = native.OpenAIResponsesClient(api_key="test-key")
    resident = native.OpenAIResponsesTransport()

    async def run(items):
        return [
            event
            async for event in ModelToolLoop(client=client).run(
                model="gpt-6.1-sol",
                input=items,
                metadata={"provider": "openai"},
                text=ModelAnswer.response_format(),
            )
        ]

    try:
        with responses_transport_scope(resident):
            initial = (
                ContextAssembler(
                    system_prompt="SYS",
                    query="one",
                    transcript_store=CanonicalChatTranscriptStore(),
                    provider="openai",
                )
                .assemble()
                .provider_input()
            )
            events = await run(initial)
            result = next(
                event for event in events if isinstance(event, RuntimeCompleted)
            )
            identity = result.final_response_identity
            assert identity["provider_item"] == raw
            records = (
                _response_item("run", "user", "one"),
                *(
                    _rec(
                        "run",
                        ITEM_KIND_RESPONSE_ITEM,
                        item.model_copy(update={"run_id": "run"}).model_dump(
                            mode="json", exclude_none=True
                        ),
                    )
                    for item in result.response_items
                ),
                _rec(
                    "run",
                    ITEM_KIND_RESPONSE_ITEM,
                    response_item_from_message(
                        role="assistant",
                        content="Finished.",
                        run_id="run",
                        phase="final_answer",
                        response_id=result.response_id,
                        item_id=raw["id"],
                        native_provider=identity["native_provider"],
                        provider_item=identity["provider_item"],
                    ).model_dump(mode="json", exclude_none=True),
                ),
                _completed("run", "Finished."),
            )
            history = CanonicalChatTranscriptStore(records=records)
            next_input = (
                ContextAssembler(
                    system_prompt="SYS",
                    query="two",
                    transcript_store=history,
                    provider="openai",
                )
                .assemble()
                .provider_input()
            )
            assert reasoning in next_input and raw in next_input
            await run(next_input)
            assert socket.sent[1]["previous_response_id"] == "response-0"
            assert raw not in socket.sent[1]["input"]
            # Product-visible history remains typed Markdown, and another provider
            # receives canonical text without OpenAI encrypted receipts.
            alternate = (
                ContextAssembler(
                    system_prompt="SYS",
                    query="two",
                    transcript_store=history,
                    provider="deepseek",
                )
                .assemble()
                .provider_input()
            )
            assert not any(item.get("type") == "reasoning" for item in alternate)
            assert any(
                item.get("role") == "assistant" and item["content"] == "Finished."
                for item in alternate
            )
            edited = CanonicalChatTranscriptStore(
                records=(_response_item("run", "user", "corrected"), *records[1:])
            )
            edited_input = (
                ContextAssembler(
                    system_prompt="SYS",
                    query="three",
                    transcript_store=edited,
                    provider="openai",
                )
                .assemble()
                .provider_input()
            )
            await run(edited_input)
            assert "previous_response_id" not in socket.sent[2]
            assert any(
                item.get("role") == "user" and item["content"] == "corrected"
                for item in socket.sent[2]["input"]
            )
    finally:
        await resident.close()
        await client.close()
