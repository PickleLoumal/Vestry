from __future__ import annotations

import asyncio
import json
import time
from unittest.mock import AsyncMock

import httpx
import jwt
import pytest
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosedError, InvalidStatus
from websockets.http11 import Response

from vestry.infrastructure.clients import openai_responses as native
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.runtime.json_types import freeze_json_value
from vestry.runtime.online_session import bind_online_session, clear_online_session


def completed(number: int):
    return {
        "type": "response.completed",
        "response": {
            "id": f"response-{number}",
            "status": "completed",
            "object": "response",
            "output": [
                {
                    "id": f"reasoning-{number}",
                    "type": "reasoning",
                    "summary": [],
                    "encrypted_content": f"opaque-{number}",
                }
            ],
            "usage": {"input_tokens": 12, "output_tokens": 3, "total_tokens": 15},
        },
    }


class Socket:
    def __init__(self):
        self.sent = []
        self.events = asyncio.Queue()
        self.closed = False
        self.fail = False

    async def send(self, message):
        self.sent.append(json.loads(message))
        if not self.fail:
            self.events.put_nowait(json.dumps(completed(len(self.sent))).encode())

    async def recv(self, *, decode=False):
        assert decode is False
        if self.fail:
            raise ConnectionClosedError(None, None)
        return await self.events.get()

    async def close(self, **_kwargs):
        self.closed = True


@pytest.fixture
def transport(monkeypatch):
    from openai.lib import _websocket

    connections = []
    usage = AsyncMock()
    monkeypatch.setattr(native, "record_ai_usage", usage)
    monkeypatch.setattr(native.settings, "inference_mode", "direct")

    async def connect(url, **kwargs):
        socket = Socket()
        connections.append((url, kwargs, socket))
        return socket

    monkeypatch.setattr(_websocket, "_WebSocketConnect", connect)
    return connections, usage


async def receive(client, **kwargs):
    events = [
        event
        async for event in await client.create(
            model="gpt-6.1-sol", stream=True, **kwargs
        )
    ]
    return next(event for event in events if isinstance(event, ResponseCompleted))


@pytest.mark.asyncio
async def test_websocket_uses_only_matching_completed_prefix_and_closes_with_run(
    transport,
):
    connections, usage = transport
    client = native.OpenAIResponsesClient(api_key="test-key")
    original = [{"role": "user", "content": [{"type": "input_text", "text": "one"}]}]
    try:
        async with client.turn_session() as turn:
            first = await receive(turn, input=freeze_json_value(original))
            second = await receive(
                turn,
                input="two",
                continuation_state=first.continuation_state,
                previous_response_id=first.response_id,
            )
            third = await receive(
                turn,
                input="three",
                continuation_state=second.continuation_state,
                reasoning={"effort": "high"},
            )
            await receive(turn, input="compacted summary")
            socket = connections[0][2]
            assert len(connections) == 1
            assert socket.sent[0]["input"] == original
            assert "stream" not in socket.sent[0]
            assert socket.sent[0]["store"] is False
            assert socket.sent[1]["previous_response_id"] == first.response_id
            assert socket.sent[1]["input"] == [{"role": "user", "content": "two"}]
            assert "previous_response_id" not in socket.sent[2]
            assert len(socket.sent[2]["input"]) == 5
            assert "previous_response_id" not in socket.sent[3]
            assert not socket.closed
            assert len(third.continuation_state["input"]) == 6
        assert socket.closed
        assert not client._get_http().is_closed
        assert usage.await_count == 4
        # A restored run has durable opaque history but no live server prefix.
        async with client.turn_session() as turn:
            await receive(
                turn, input="restored", continuation_state=first.continuation_state
            )
            assert "previous_response_id" not in connections[1][2].sent[0]
            assert (
                connections[1][2].sent[0]["input"][1]["encrypted_content"] == "opaque-1"
            )
        first.continuation_state["input"][0]["content"][0]["text"] = "changed"
        assert original[0]["content"][0]["text"] == "one"
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_concurrent_runs_and_credentials_have_separate_sockets(
    transport,
):
    connections, _ = transport
    client = native.OpenAIResponsesClient(api_key="first-key")

    async def run(text):
        async with client.turn_session() as turn:
            first = await receive(turn, input=text)
            await receive(
                turn, input="follow-up", continuation_state=first.continuation_state
            )

    try:
        await asyncio.gather(run("A"), run("B"))
        assert len(connections) == 2
        assert {item[2].sent[0]["input"][0]["content"] for item in connections} == {
            "A",
            "B",
        }
        assert all(item[2].closed for item in connections)
        async with client.turn_session() as turn:
            await receive(turn, input="before credential change")
            previous = connections[-1][2]
            turn._explicit_api_key = "second-key"
            await receive(turn, input="new credential")
            assert previous.closed
            assert "previous_response_id" not in connections[-1][2].sent[0]
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_edited_continuation_cannot_reuse_the_unedited_server_prefix(transport):
    connections, _ = transport
    client = native.OpenAIResponsesClient(api_key="test-key")
    try:
        async with client.turn_session() as turn:
            first = await receive(turn, input="original instruction")
            first.continuation_state["input"][0]["content"] = "edited instruction"
            await receive(
                turn, input="follow-up", continuation_state=first.continuation_state
            )
            request = connections[0][2].sent[1]
            assert "previous_response_id" not in request
            assert request["input"][0]["content"] == "edited instruction"
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_disconnected_socket_is_not_replayed_and_next_attempt_sends_full_history(
    transport,
):
    connections, usage = transport
    client = native.OpenAIResponsesClient(api_key="test-key")
    try:
        async with client.turn_session() as turn:
            first = await receive(turn, input="one")
            connections[0][2].fail = True
            with pytest.raises(
                native.OpenAIResponseError, match="connection_interrupted"
            ) as caught:
                await receive(
                    turn, input="two", continuation_state=first.continuation_state
                )
            assert caught.value.retryable
            assert len(connections[0][2].sent) == 2
            assert connections[0][2].closed
            await receive(
                turn, input="two", continuation_state=first.continuation_state
            )
            assert len(connections) == 2
            assert "previous_response_id" not in connections[1][2].sent[0]
        assert usage.await_count == 2
    finally:
        await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 405, 426, 429])
@pytest.mark.usefixtures("transport")
async def test_only_explicit_unsupported_upgrade_falls_back_to_http(
    monkeypatch, status
):
    from openai.lib import _websocket

    attempts = []
    requests = []

    async def connect(*_args, **_kwargs):
        attempts.append(status)
        raise InvalidStatus(Response(status, "Rejected", Headers(), b"{}"))

    monkeypatch.setattr(_websocket, "_WebSocketConnect", connect)

    def http(request):
        requests.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=f"data: {json.dumps(completed(1))}\n\n",
        )

    client = native.OpenAIResponsesClient(
        api_key="test-key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(http)),
    )
    try:
        async with client.turn_session() as turn:
            if status == 426:
                await receive(turn, input="one")
                await receive(turn, input="two")
                assert len(requests) == 2
                assert len(attempts) == 1
            else:
                with pytest.raises(native.OpenAIResponseError) as caught:
                    await receive(turn, input="one")
                assert caught.value.status_code == status
                assert not requests
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_managed_websocket_uses_verified_gateway_identity_not_provider_key(
    monkeypatch, transport
):
    connections, _ = transport
    owner = "00000000-0000-0000-0000-000000000001"
    token = jwt.encode(
        {"sub": owner, "exp": time.time() + 3600}, "test-signing-key", algorithm="HS256"
    )
    monkeypatch.setattr(native.settings, "inference_mode", "managed")
    monkeypatch.setattr(
        native.settings, "inference_gateway_url", "https://inference.example"
    )
    client = native.OpenAIResponsesClient(api_key="local-secret-never-forwarded")
    try:
        bind_online_session(owner, token, username="Test User")
        with ledger_owner_scope(owner):
            async with client.turn_session() as turn:
                await receive(turn, input="one")
        url, options, _ = connections[0]
        assert url == "wss://inference.example/v1/inference/openai/responses"
        assert options["additional_headers"]["authorization"] == f"Bearer {token}"
        assert "local-secret-never-forwarded" not in json.dumps(options)
        assert options["additional_headers"]["x-vestry-username"] == "Test%20User"
    finally:
        clear_online_session()
        await client.close()


@pytest.mark.asyncio
@pytest.mark.usefixtures("transport")
async def test_post_only_managed_gateway_uses_http_until_credentials_change(
    monkeypatch,
):
    from openai.lib import _websocket

    from vestry.infrastructure.clients.inference_transport import inference_http_client

    owner = "00000000-0000-0000-0000-000000000001"
    attempts, requests = [], []
    monkeypatch.setattr(native.settings, "inference_mode", "managed")
    monkeypatch.setattr(
        native.settings, "inference_gateway_url", "https://inference.example"
    )

    async def connect(url, **_kwargs):
        attempts.append(url)
        raise InvalidStatus(Response(405, "Method Not Allowed", Headers(), b"{}"))

    def http(request):
        requests.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=f"data: {json.dumps(completed(1))}\n\n",
        )

    monkeypatch.setattr(_websocket, "_WebSocketConnect", connect)
    adapter = native.OpenAIResponsesClient(
        api_key="local-key",
        http_client=inference_http_client(
            "openai", transport=httpx.MockTransport(http)
        ),
    )
    try:
        with ledger_owner_scope(owner):
            async with adapter.turn_session() as turn:
                for index in (1, 1, 2):
                    token = jwt.encode(
                        {"sub": owner, "exp": time.time() + 3600, "generation": index},
                        "test-key",
                        algorithm="HS256",
                    )
                    if index == 1 and len(requests) == 1:
                        token = (
                            requests[0].headers["authorization"].removeprefix("Bearer ")
                        )
                    bind_online_session(owner, token)
                    await receive(turn, input="continue")
        assert len(attempts) == 2
        assert len(requests) == 3
        assert all(
            str(request.url)
            == "https://inference.example/v1/inference/openai/responses"
            for request in requests
        )
        assert all(
            request.headers["authorization"] != "Bearer local-key"
            for request in requests
        )
    finally:
        clear_online_session()
        await adapter.close()


@pytest.mark.asyncio
async def test_websocket_rate_limit_keeps_the_gateway_retry_window(
    monkeypatch, transport
):
    connections, usage = transport

    async def send(socket, message):
        socket.sent.append(json.loads(message))
        socket.events.put_nowait(
            json.dumps(
                {
                    "type": "error",
                    "status": 429,
                    "retry_after": 60,
                    "error": {
                        "type": "vestry_gateway",
                        "code": "request_limit_reached",
                    },
                }
            ).encode()
        )

    monkeypatch.setattr(Socket, "send", send)
    adapter = native.OpenAIResponsesClient(api_key="test-key")
    try:
        async with adapter.turn_session() as turn:
            with pytest.raises(native.OpenAIResponseError) as caught:
                await receive(turn, input="one")
        assert caught.value.retryable
        assert caught.value.retry_after_seconds == 60
        assert connections[0][2].closed
        assert usage.await_count == 0
    finally:
        await adapter.close()
