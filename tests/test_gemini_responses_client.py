from __future__ import annotations

import json

import pytest

from vestry.infrastructure.clients.gemini_responses import GeminiResponsesClient
from vestry.infrastructure.clients.responses_types import ResponseCompleted, ResponseTextDelta, ResponseToolCall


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


@pytest.mark.asyncio
async def test_gemini_client_maps_native_web_search_to_google_search_rest_field() -> None:
    stream = _FakeStreamResponse(text_body=_sse_payload({"candidates": []}))
    http = _FakeHttpClient(stream_response=stream)
    client = GeminiResponsesClient(api_key="test-key")
    client._http = http

    events = [
        event
        async for event in await client.create(
            model="gemini-3-flash-preview",
            input=[{"role": "user", "content": "Research Tokyo travel costs."}],
            tools=[
                {"type": "web_search"},
                {
                    "type": "function",
                    "name": "travel_budget_builder",
                    "description": "Build a travel budget.",
                    "parameters": {"type": "object", "properties": {}},
                },
            ],
            stream=True,
        )
    ]

    assert any(isinstance(event, ResponseCompleted) for event in events)
    body = http.stream_calls[0]["body"]
    assert body["toolConfig"] == {"includeServerSideToolInvocations": True}
    body_tools = body["tools"]
    assert {"google_search": {}} in body_tools
    assert {
        "functionDeclarations": [
            {
                "name": "travel_budget_builder",
                "description": "Build a travel budget.",
                "parameters": {"type": "object", "properties": {}},
            }
        ]
    } in body_tools


@pytest.mark.asyncio
async def test_gemini_client_preserves_server_side_tool_context_and_function_id() -> None:
    first_stream = _FakeStreamResponse(
        text_body=_sse_payload(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "toolCall": {
                                        "id": "search-1",
                                        "toolType": "GOOGLE_SEARCH",
                                        "args": {"query": "Tokyo hotels"},
                                    }
                                },
                                {
                                    "toolResponse": {
                                        "id": "search-1",
                                        "toolType": "GOOGLE_SEARCH",
                                        "response": {"results": []},
                                    }
                                },
                                {
                                    "functionCall": {
                                        "id": "fn-1",
                                        "name": "travel_budget_builder",
                                        "args": {"destination": "Tokyo"},
                                    }
                                },
                            ]
                        }
                    }
                ]
            }
        )
    )
    http = _FakeHttpClient(stream_response=first_stream)
    client = GeminiResponsesClient(api_key="test-key")
    client._http = http

    first_events = [
        event
        async for event in await client.create(
            model="gemini-3-flash-preview",
            input=[{"role": "user", "content": "Research Tokyo travel costs."}],
            tools=[
                {"type": "web_search"},
                {
                    "type": "function",
                    "name": "travel_budget_builder",
                    "description": "Build a travel budget.",
                    "parameters": {"type": "object", "properties": {}},
                },
            ],
            stream=True,
        )
    ]

    first_tool_call = next(event for event in first_events if isinstance(event, ResponseToolCall))
    assert first_tool_call.call_id == "fn-1"
    completed = next(event for event in first_events if isinstance(event, ResponseCompleted))
    model_parts = client._conversations[completed.response_id].contents[-1]["parts"]
    assert [next(iter(part)) for part in model_parts] == [
        "toolCall",
        "toolResponse",
        "functionCall",
    ]

    second_stream = _FakeStreamResponse(text_body=_sse_payload({"candidates": []}))
    http.stream_response = second_stream
    _ = [
        event
        async for event in await client.create(
            model="gemini-3-flash-preview",
            input=[
                {
                    "call_id": "fn-1",
                    "output": json.dumps({"budget_total": 1000}),
                }
            ],
            previous_response_id=completed.response_id,
            tools=[
                {"type": "web_search"},
                {
                    "type": "function",
                    "name": "travel_budget_builder",
                    "description": "Build a travel budget.",
                    "parameters": {"type": "object", "properties": {}},
                },
            ],
            stream=True,
        )
    ]

    function_response = http.stream_calls[-1]["body"]["contents"][-1]["parts"][0][
        "functionResponse"
    ]
    assert function_response["id"] == "fn-1"
    assert function_response["name"] == "travel_budget_builder"


@pytest.mark.asyncio
async def test_gemini_client_maps_native_web_search_to_vertex_field() -> None:
    stream = _FakeStreamResponse(text_body=_sse_payload({"candidates": []}))
    http = _FakeHttpClient(stream_response=stream)
    client = GeminiResponsesClient(
        api_key="test-key",
        base_url="https://us-central1-aiplatform.googleapis.com/v1beta1/projects/p/locations/us-central1",
    )
    client._http = http

    events = [
        event
        async for event in await client.create(
            model="gemini-3-flash-preview",
            input=[{"role": "user", "content": "Research Tokyo travel costs."}],
            tools=[{"type": "web_search"}],
            stream=True,
        )
    ]

    assert any(isinstance(event, ResponseCompleted) for event in events)
    body_tools = http.stream_calls[0]["body"]["tools"]
    assert {"googleSearch": {}} in body_tools


@pytest.mark.asyncio
async def test_gemini_client_extracts_grounding_metadata_sources() -> None:
    stream = _FakeStreamResponse(
        text_body=_sse_payload(
            {
                "candidates": [
                    {
                        "content": {"parts": [{"text": "Tokyo budget summary."}]},
                        "groundingMetadata": {
                            "groundingChunks": [
                                {
                                    "web": {
                                        "uri": "https://example.com/tokyo-costs",
                                        "title": "Tokyo Travel Costs",
                                    }
                                },
                                {
                                    "web": {
                                        "uri": "https://example.com/hotels",
                                        "title": "Tokyo Hotels",
                                    }
                                },
                            ]
                        },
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
            input=[{"role": "user", "content": "Research Tokyo travel costs."}],
            tools=[{"type": "web_search"}],
            stream=True,
        )
    ]

    assert any(
        isinstance(event, ResponseTextDelta) and event.text == "Tokyo budget summary."
        for event in events
    )
    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    assert [source.url for source in completed.sources] == [
        "https://example.com/tokyo-costs",
        "https://example.com/hotels",
    ]
    assert [source.title for source in completed.sources] == [
        "Tokyo Travel Costs",
        "Tokyo Hotels",
    ]
