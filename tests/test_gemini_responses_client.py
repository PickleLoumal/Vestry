from __future__ import annotations

import json

import pytest

from vestry.infrastructure.clients.gemini_responses import GeminiResponsesClient
from vestry.infrastructure.clients.responses_types import ResponseCompleted, ResponseToolCall


def _sse_payload(*events: object) -> str:
    return "".join(f"data: {json.dumps(event)}\n\n" for event in events)


class _FakeStreamResponse:
    def __init__(self, *, status_code: int = 200, text_body: str = "") -> None:
        self.status_code = status_code
        self._text_body = text_body

    async def __aenter__(self) -> "_FakeStreamResponse":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def aiter_text(self):
        yield self._text_body

    async def aiter_bytes(self):
        yield self._text_body.encode()


class _FakeHttpClient:
    def __init__(self, *, stream_response: _FakeStreamResponse) -> None:
        self.stream_response = stream_response
        self.stream_calls: list[dict[str, object]] = []
        self.is_closed = False

    def stream(self, method: str, url: str, *, content: str, **kwargs: object) -> _FakeStreamResponse:
        self.stream_calls.append(
            {
                "method": method,
                "url": url,
                "body": json.loads(content),
                **kwargs,
            }
        )
        return self.stream_response

    async def aclose(self) -> None:
        self.is_closed = True


@pytest.mark.asyncio
async def test_gemini_client_sequential_mode_keeps_only_first_tool_call_per_turn() -> None:
    stream = _FakeStreamResponse(
        text_body=_sse_payload(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "quant_get_income",
                                        "args": {"period": "march"},
                                    }
                                },
                                {
                                    "functionCall": {
                                        "name": "quant_get_expenses",
                                        "args": {"period": "march"},
                                    }
                                },
                            ]
                        }
                    }
                ]
            }
        )
    )
    http = _FakeHttpClient(stream_response=stream)
    client = GeminiResponsesClient(api_key="test-key")
    client._http = http

    events = [
        event
        async for event in await client.create(
            model="gemini-3-flash-preview",
            input=[{"role": "user", "content": "Analyze March finances."}],
            tools=[
                {
                    "type": "function",
                    "name": "quant_get_income",
                    "description": "Get March income.",
                    "parameters": {"type": "object", "properties": {"period": {"type": "string"}}},
                },
                {
                    "type": "function",
                    "name": "quant_get_expenses",
                    "description": "Get March expenses.",
                    "parameters": {"type": "object", "properties": {"period": {"type": "string"}}},
                },
            ],
            stream=True,
            parallel_tool_calls=False,
        )
    ]

    tool_calls = [event for event in events if isinstance(event, ResponseToolCall)]
    assert len(tool_calls) == 1
    assert tool_calls[0].tool_name == "quant_get_income"
    assert json.loads(tool_calls[0].arguments) == {"period": "march"}

    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    pending = client._conversations[completed.response_id].pending_function_calls
    assert pending == [
        {
            "call_id": tool_calls[0].call_id,
            "name": "quant_get_income",
        }
    ]


@pytest.mark.asyncio
async def test_gemini_client_parallel_mode_preserves_multiple_tool_calls() -> None:
    stream = _FakeStreamResponse(
        text_body=_sse_payload(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "quant_get_income",
                                        "args": {"period": "march"},
                                    }
                                },
                                {
                                    "functionCall": {
                                        "name": "quant_get_expenses",
                                        "args": {"period": "march"},
                                    }
                                },
                            ]
                        }
                    }
                ]
            }
        )
    )
    http = _FakeHttpClient(stream_response=stream)
    client = GeminiResponsesClient(api_key="test-key")
    client._http = http

    events = [
        event
        async for event in await client.create(
            model="gemini-3-flash-preview",
            input=[{"role": "user", "content": "Analyze March finances."}],
            tools=[
                {
                    "type": "function",
                    "name": "quant_get_income",
                    "description": "Get March income.",
                    "parameters": {"type": "object", "properties": {"period": {"type": "string"}}},
                },
                {
                    "type": "function",
                    "name": "quant_get_expenses",
                    "description": "Get March expenses.",
                    "parameters": {"type": "object", "properties": {"period": {"type": "string"}}},
                },
            ],
            stream=True,
            parallel_tool_calls=True,
        )
    ]

    tool_calls = [event for event in events if isinstance(event, ResponseToolCall)]
    assert [event.tool_name for event in tool_calls] == [
        "quant_get_income",
        "quant_get_expenses",
    ]
