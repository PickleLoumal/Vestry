from __future__ import annotations

import json
import os

import pytest

from vestry.infrastructure.clients.gemini_responses import GeminiResponsesClient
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
from vestry.memories.contracts import ExtractionOutput


def _sse_payload(*events: object) -> str:
    return "".join(f"data: {json.dumps(event)}\n\n" for event in events)


class _FakeStreamResponse:
    def __init__(self, *, status_code: int = 200, text_body: str = "") -> None:
        self.status_code = status_code
        self._text_body = text_body

    async def __aenter__(self) -> _FakeStreamResponse:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def aiter_text(self):
        yield self._text_body

    async def aiter_bytes(self):
        yield self._text_body.encode()


class _FakePostResponse:
    def __init__(self, *, status_code: int = 200, payload: dict | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self._text = json.dumps(self._payload)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(self._text)

    def json(self) -> dict:
        return self._payload


class _FakeHttpClient:
    def __init__(
        self,
        *,
        stream_response: _FakeStreamResponse | None = None,
        post_response: _FakePostResponse | None = None,
    ) -> None:
        self.stream_response = stream_response
        self.stream_calls: list[dict[str, object]] = []
        self.post_response = post_response
        self.post_calls: list[dict[str, object]] = []
        self.is_closed = False

    def stream(
        self,
        method: str,
        url: str,
        *,
        content: str,
        **kwargs: object,
    ) -> _FakeStreamResponse:
        assert self.stream_response is not None
        self.stream_calls.append(
            {
                "method": method,
                "url": url,
                "body": json.loads(content),
                **kwargs,
            }
        )
        return self.stream_response

    async def post(
        self,
        url: str,
        *,
        content: str,
        **kwargs: object,
    ) -> _FakePostResponse:
        assert self.post_response is not None
        self.post_calls.append(
            {
                "url": url,
                "body": json.loads(content),
                **kwargs,
            }
        )
        return self.post_response

    async def aclose(self) -> None:
        self.is_closed = True


@pytest.mark.asyncio
async def test_gemini_stream_marks_only_provider_usage_as_reported() -> None:
    stream = _FakeStreamResponse(
        text_body=_sse_payload(
            {
                "candidates": [{"content": {"parts": [{"text": "Done."}]}}],
                "usageMetadata": {
                    "promptTokenCount": 17,
                    "candidatesTokenCount": 5,
                    "totalTokenCount": 24,
                },
            }
        )
    )
    client = GeminiResponsesClient(api_key="test-key")
    client._http = _FakeHttpClient(stream_response=stream)

    events = [
        event
        async for event in await client.create(
            model="gemini-3-flash-preview",
            input=[{"role": "user", "content": "Answer."}],
            stream=True,
        )
    ]

    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    assert completed.usage_reported is True
    assert completed.usage["input_tokens"] == 17
    assert completed.active_context_tokens == 24


@pytest.mark.parametrize("streaming", (True, False))
@pytest.mark.asyncio
async def test_gemini_maps_tool_choice_none_to_native_none_mode(
    streaming: bool,
) -> None:
    response_payload = {"candidates": [{"content": {"parts": [{"text": "Done."}]}}]}
    stream = _FakeStreamResponse(text_body=_sse_payload(response_payload))
    http = _FakeHttpClient(
        stream_response=stream,
        post_response=_FakePostResponse(payload=response_payload),
    )
    client = GeminiResponsesClient(api_key="test-key")
    client._http = http

    response = await client.create(
        model="gemini-3.5-flash",
        input=[{"role": "user", "content": "Answer without tools."}],
        tools=[
            {"type": "web_search"},
            {
                "type": "function",
                "name": "read_data",
                "parameters": {"type": "object", "properties": {}},
            },
        ],
        tool_choice="none",
        stream=streaming,
    )
    if streaming:
        assert not isinstance(response, dict)
        _ = [event async for event in response]
        body = http.stream_calls[0]["body"]
    else:
        assert isinstance(response, dict)
        body = http.post_calls[0]["body"]

    assert body["tools"] == [
        {
            "functionDeclarations": [
                {
                    "name": "read_data",
                    "description": "",
                    "parameters": {"type": "object", "properties": {}},
                }
            ]
        }
    ]
    assert body["toolConfig"] == {"functionCallingConfig": {"mode": "NONE"}}
    assert "includeServerSideToolInvocations" not in body["toolConfig"]
    assert "google_search" not in json.dumps(body)
    assert "googleSearch" not in json.dumps(body)


@pytest.mark.parametrize(
    ("native_phase", "expected_phase"),
    [(None, None), ("final_answer", "final_answer")],
)
@pytest.mark.asyncio
async def test_gemini_stream_preserves_optional_native_phase_on_tool_turn(
    native_phase: str | None,
    expected_phase: str | None,
) -> None:
    visible_part = {"text": "I will inspect the ledger."}
    if native_phase is not None:
        visible_part["phase"] = native_phase
    stream = _FakeStreamResponse(
        text_body=_sse_payload(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"thought": True, "text": "Reviewing the ledger."},
                                visible_part,
                                {
                                    "functionCall": {
                                        "id": "fn-native-1",
                                        "name": "financial_health",
                                        "args": {"window": "12m"},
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
            model="gemini-3.5-flash",
            input=[{"role": "user", "content": "Analyze my finances."}],
            tools=[
                {
                    "type": "function",
                    "name": "financial_health",
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
            stream=True,
        )
    ]

    assert any(isinstance(event, ResponseReasoningUpdate) for event in events)
    assert [e for e in events if isinstance(e, ResponseReasoningDelta)] == [
        ResponseReasoningDelta(text="Reviewing the ledger.", summary_index=0)
    ]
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
    assert [type(event).__name__ for event in output_events] == [
        "ResponseAssistantMessageStart",
        "ResponseAssistantMessageDelta",
        "ResponseToolCall",
        "ResponseAssistantMessageDone",
    ]
    start, delta, tool_call, done = output_events
    assert isinstance(start, ResponseAssistantMessageStart)
    assert isinstance(delta, ResponseAssistantMessageDelta)
    assert isinstance(tool_call, ResponseToolCall)
    assert isinstance(done, ResponseAssistantMessageDone)
    assert start.item_id == delta.item_id == done.item_id
    assert start.phase == delta.phase == done.phase == expected_phase
    assert start.output_index == delta.output_index == done.output_index == 0
    assert delta.text == done.text == "I will inspect the ledger."
    assert tool_call.call_id == "fn-native-1"
    assert tool_call.item_id
    assert tool_call.item_id != tool_call.call_id
    assert tool_call.output_index == 1
    assert all(
        getattr(event, "text", None) != "Reviewing the ledger."
        for event in output_events
    )


@pytest.mark.asyncio
async def test_gemini_client_supports_non_stream_structured_json_output() -> None:
    payload = {
        "candidates": [
            {"content": {"parts": [{"text": json.dumps({"ops": [{"op": "no_op"}]})}]}}
        ],
        "usageMetadata": {
            "promptTokenCount": 7,
            "candidatesTokenCount": 3,
            "thoughtsTokenCount": 2,
        },
    }
    http = _FakeHttpClient(post_response=_FakePostResponse(payload=payload))
    client = GeminiResponsesClient(api_key="test-key")
    client._http = http

    response = await client.create(
        model="gemini-3-flash-preview",
        input=[
            {"role": "system", "content": "Return JSON only."},
            {"role": "user", "content": "Consolidate."},
        ],
        stream=False,
        temperature=0,
        max_output_tokens=500,
        text={
            "format": {
                "type": "json_schema",
                "name": "dream_test",
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "ops": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "op": {"type": "string", "enum": ["no_op"]},
                                    "memory_id": {"type": ["string", "null"]},
                                },
                                "required": ["op"],
                            },
                        }
                    },
                    "required": ["ops"],
                },
            }
        },
    )

    assert response["output"][0]["content"][0]["text"] == '{"ops": [{"op": "no_op"}]}'
    assert response["usage"] == {
        "input_tokens": 7,
        "cached_input_tokens": 0,
        "output_tokens": 3,
        "reasoning_tokens": 2,
    }
    call = http.post_calls[0]
    assert call["url"].endswith("/models/gemini-3-flash-preview:generateContent")
    generation_config = call["body"]["generationConfig"]
    assert generation_config["responseMimeType"] == "application/json"
    assert generation_config["thinkingConfig"] == {"thinkingLevel": "minimal"}
    assert generation_config["responseJsonSchema"]["properties"]["ops"]["items"][
        "properties"
    ]["memory_id"] == {"type": ["string", "null"]}
    assert generation_config["responseJsonSchema"]["additionalProperties"] is False


def test_gemini_structured_output_uses_native_memory_schema() -> None:
    schema = ExtractionOutput.model_json_schema()
    projected = GeminiResponsesClient._structured_response_schema(
        {
            "format": {
                "type": "json_schema",
                "name": "memory_extraction",
                "schema": schema,
            }
        }
    )
    assert projected == schema


def test_gemini_tool_uses_json_schema_field_for_references() -> None:
    schema = {
        "type": "object",
        "properties": {
            "root": {"$ref": "#/$defs/node"},
        },
        "required": ["root"],
        "additionalProperties": False,
        "$defs": {
            "node": {
                "anyOf": [
                    {
                        "type": "object",
                        "properties": {"value": {"type": "string"}},
                        "required": ["value"],
                    },
                    {
                        "type": "object",
                        "properties": {"value": {"type": "number"}},
                        "required": ["value"],
                    },
                ]
            }
        },
    }

    client = GeminiResponsesClient(api_key="test-key")
    tools = client._tools_to_gemini(
        [
            {
                "type": "function",
                "name": "recursive_tool",
                "description": "Accept a referenced union.",
                "parameters": schema,
            }
        ]
    )

    assert tools is not None
    declaration = tools[0]["functionDeclarations"][0]
    assert declaration["parametersJsonSchema"] == schema
    assert "parameters" not in declaration


def test_gemini_structured_output_thinking_config_matches_model_family() -> None:
    assert GeminiResponsesClient._structured_output_thinking_config(
        "gemini-3-flash-preview"
    ) == {"thinkingLevel": "minimal"}
    assert GeminiResponsesClient._structured_output_thinking_config(
        "gemini-3-pro-preview"
    ) == {"thinkingLevel": "low"}
    assert GeminiResponsesClient._structured_output_thinking_config(
        "gemini-2.5-flash"
    ) == {"thinkingBudget": 0}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_gemini_non_stream_structured_output_live_smoke() -> None:
    if os.getenv("RUN_GEMINI_SMOKE") != "1":
        pytest.skip("Set RUN_GEMINI_SMOKE=1 to run live Gemini smoke test")
    client = GeminiResponsesClient()
    if not client.enabled:
        pytest.skip("GEMINI_API_KEY is not configured")

    response = await client.create(
        model="gemini-3-flash-preview",
        input=[
            {"role": "system", "content": "Return JSON only."},
            {"role": "user", "content": "Return an empty Dream ops list."},
        ],
        stream=False,
        temperature=0,
        max_output_tokens=80,
        text={
            "format": {
                "type": "json_schema",
                "name": "dream_live_smoke",
                "schema": {
                    "type": "object",
                    "properties": {
                        "ops": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {"op": {"type": "string"}},
                                "required": ["op"],
                            },
                        }
                    },
                    "required": ["ops"],
                },
            }
        },
    )

    parsed = json.loads(response["output"][0]["content"][0]["text"])
    assert isinstance(parsed.get("ops"), list)


@pytest.mark.asyncio
async def test_gemini_sequential_mode_keeps_first_tool_call() -> None:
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
                    "parameters": {
                        "type": "object",
                        "properties": {"period": {"type": "string"}},
                    },
                },
                {
                    "type": "function",
                    "name": "quant_get_expenses",
                    "description": "Get March expenses.",
                    "parameters": {
                        "type": "object",
                        "properties": {"period": {"type": "string"}},
                    },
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
                    "parameters": {
                        "type": "object",
                        "properties": {"period": {"type": "string"}},
                    },
                },
                {
                    "type": "function",
                    "name": "quant_get_expenses",
                    "description": "Get March expenses.",
                    "parameters": {
                        "type": "object",
                        "properties": {"period": {"type": "string"}},
                    },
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
async def test_gemini_maps_web_search_to_rest_field() -> None:
    stream = _FakeStreamResponse(text_body=_sse_payload({"candidates": []}))
    http = _FakeHttpClient(stream_response=stream)
    client = GeminiResponsesClient(api_key="test-key")
    client._http = http

    events = [
        event
        async for event in await client.create(
            model="gemini-3-flash-preview",
            input=[{"role": "user", "content": "Research current HKD exchange rates."}],
            tools=[
                {"type": "web_search"},
                {
                    "type": "function",
                    "name": "market_fx_rates",
                    "description": "Read current foreign exchange rates.",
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
                "name": "market_fx_rates",
                "description": "Read current foreign exchange rates.",
                "parameters": {"type": "object", "properties": {}},
            }
        ]
    } in body_tools


@pytest.mark.asyncio
async def test_gemini_35_stream_uses_default_sampling_and_medium_thinking() -> None:
    stream = _FakeStreamResponse(text_body=_sse_payload({"candidates": []}))
    http = _FakeHttpClient(stream_response=stream)
    client = GeminiResponsesClient(api_key="test-key")
    client._http = http

    events = [
        event
        async for event in await client.create(
            model="gemini-3.5-flash",
            input=[{"role": "user", "content": "Analyze my finances."}],
            stream=True,
            temperature=0.2,
        )
    ]

    assert any(isinstance(event, ResponseCompleted) for event in events)
    generation_config = http.stream_calls[0]["body"]["generationConfig"]
    assert "temperature" not in generation_config
    assert generation_config["thinkingConfig"] == {
        "includeThoughts": True,
        "thinkingLevel": "medium",
    }


@pytest.mark.asyncio
async def test_gemini_35_stream_expands_output_budget_for_thinking_tokens() -> None:
    stream = _FakeStreamResponse(text_body=_sse_payload({"candidates": []}))
    http = _FakeHttpClient(stream_response=stream)
    client = GeminiResponsesClient(api_key="test-key")
    client._http = http

    events = [
        event
        async for event in await client.create(
            model="gemini-3.5-flash",
            input=[{"role": "user", "content": "Analyze my finances."}],
            stream=True,
            max_output_tokens=4096,
        )
    ]

    assert any(isinstance(event, ResponseCompleted) for event in events)
    generation_config = http.stream_calls[0]["body"]["generationConfig"]
    assert generation_config["maxOutputTokens"] == 16384


@pytest.mark.asyncio
async def test_gemini_stream_preserves_text_part_thought_signature() -> None:
    stream = _FakeStreamResponse(
        text_body=_sse_payload(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": "Final answer.",
                                    "thoughtSignature": "sig-final",
                                }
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
            model="gemini-3.5-flash",
            input=[{"role": "user", "content": "Analyze my finances."}],
            stream=True,
        )
    ]

    assert any(
        isinstance(event, ResponseAssistantMessageDelta)
        and event.phase is None
        and event.text == "Final answer."
        for event in events
    )
    completed = next(event for event in events if isinstance(event, ResponseCompleted))
    model_parts = client._conversations[completed.response_id].contents[-1]["parts"]
    assert model_parts == [{"text": "Final answer.", "thoughtSignature": "sig-final"}]


@pytest.mark.asyncio
async def test_gemini_publishes_summary_text_and_replays_complete_signed_parts() -> (
    None
):
    summary_text = "Comparing the selected period."
    model_parts = [
        {
            "thought": True,
            "text": summary_text,
            "thoughtSignature": "thought-sig-1",
        },
        {
            "functionCall": {
                "id": "fn-cold-1",
                "name": "financial_health",
                "args": {"window": "12m"},
            },
            "thoughtSignature": "function-call-sig-1",
        },
    ]
    first_http = _FakeHttpClient(
        stream_response=_FakeStreamResponse(
            text_body=_sse_payload(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": model_parts,
                            }
                        }
                    ]
                }
            )
        )
    )
    first_client = GeminiResponsesClient(api_key="test-key")
    first_client._http = first_http

    first_events = [
        event
        async for event in await first_client.create(
            model="gemini-3.5-flash",
            input=[{"role": "user", "content": "Inspect my ledger."}],
            tools=[
                {
                    "type": "function",
                    "name": "financial_health",
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
            stream=True,
        )
    ]
    first_completed = next(
        event for event in first_events if isinstance(event, ResponseCompleted)
    )
    assert any(isinstance(event, ResponseReasoningUpdate) for event in first_events)
    assert [e for e in first_events if isinstance(e, ResponseReasoningDelta)] == [
        ResponseReasoningDelta(text=summary_text, summary_index=0)
    ]
    assert not any(
        getattr(event, "text", None) in {"thought-sig-1", "function-call-sig-1"}
        for event in first_events
    )
    checkpoint = first_completed.continuation_state

    assert checkpoint is not None
    assert checkpoint["contents"][-1]["parts"] == model_parts

    resumed_http = _FakeHttpClient(
        stream_response=_FakeStreamResponse(text_body=_sse_payload({"candidates": []}))
    )
    resumed_client = GeminiResponsesClient(api_key="test-key")
    resumed_client._http = resumed_http

    _ = [
        event
        async for event in await resumed_client.create(
            model="gemini-3.5-flash",
            input=[
                {
                    "type": "function_call_output",
                    "call_id": "fn-cold-1",
                    "output": json.dumps({"net_worth": 42}),
                }
            ],
            previous_response_id=first_completed.response_id,
            continuation_state=checkpoint,
            stream=True,
        )
    ]

    resumed_contents = resumed_http.stream_calls[0]["body"]["contents"]
    assert resumed_contents[-2]["parts"] == model_parts
    assert resumed_contents[-1] == {
        "role": "user",
        "parts": [
            {
                "functionResponse": {
                    "name": "financial_health",
                    "response": {"net_worth": 42},
                    "id": "fn-cold-1",
                }
            }
        ],
    }


@pytest.mark.asyncio
async def test_gemini_preserves_search_context_and_function_id() -> None:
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
                                        "args": {"query": "current HKD exchange rates"},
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
                                        "name": "market_fx_rates",
                                        "args": {"base_currency": "HKD"},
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
            input=[{"role": "user", "content": "Research current HKD exchange rates."}],
            tools=[
                {"type": "web_search"},
                {
                    "type": "function",
                    "name": "market_fx_rates",
                    "description": "Read current foreign exchange rates.",
                    "parameters": {"type": "object", "properties": {}},
                },
            ],
            stream=True,
        )
    ]

    first_tool_call = next(
        event for event in first_events if isinstance(event, ResponseToolCall)
    )
    assert first_tool_call.call_id == "fn-1"
    completed = next(
        event for event in first_events if isinstance(event, ResponseCompleted)
    )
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
                    "output": json.dumps({"USD": 0.128}),
                }
            ],
            previous_response_id=completed.response_id,
            tools=[
                {"type": "web_search"},
                {
                    "type": "function",
                    "name": "market_fx_rates",
                    "description": "Read current foreign exchange rates.",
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
    assert function_response["name"] == "market_fx_rates"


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
                            "groundingSupports": [{
                                "segment": {"text": "budget", "startIndex": 6, "endIndex": 12},
                                "groundingChunkIndices": [1],
                            }],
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
        isinstance(event, ResponseAssistantMessageDelta)
        and event.phase is None
        and event.text == "Tokyo budget summary."
        for event in events
    )
    searches = [
        event for event in events if isinstance(event, ResponseWebSearchActivity)
    ]
    assert [event.status for event in searches] == ["started", "completed"]
    assert searches[0].item_id == searches[1].item_id
    search = searches[1]
    assert search.status == "completed"
    assert [source.url for source in search.sources] == [
        "https://example.com/tokyo-costs",
        "https://example.com/hotels",
    ]
    assert [source.title for source in search.sources] == [
        "Tokyo Travel Costs",
        "Tokyo Hotels",
    ]
    receipt = next(event for event in events if isinstance(event, ResponseCompleted))
    part = receipt.provider_output[0]["content"][0]
    assert part["annotations"] == [{
        "type": "url_citation", "url": "https://example.com/hotels",
        "start_index": 6, "end_index": 12,
    }]


def test_streamed_grounding_indices_include_prior_chunks_and_non_web_slots():
    from vestry.infrastructure.clients.gemini_responses import _collect_grounding_sources, _WebSearchAggregate

    aggregate = _WebSearchAggregate(sources={}, queries={})
    _collect_grounding_sources({"groundingChunks": [{"image": {}}, {"web": {"uri": "https://one.example"}}]}, aggregate)
    _collect_grounding_sources({"groundingChunks": [{"web": {"uri": "https://two.example"}}]}, aggregate)
    _collect_grounding_sources({"groundingSupports": [{
        "segment": {"startIndex": 3, "endIndex": 6, "text": "闻"},
        "groundingChunkIndices": [2, 19],
    }]}, aggregate)
    (message,) = aggregate.annotated_message([{"text": "新"}, {"text": "闻。"}], "m")
    assert message["content"][0]["annotations"] == [
        {"type": "url_citation", "url": "https://two.example", "start_index": 1, "end_index": 2}
    ]
