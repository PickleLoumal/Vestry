from __future__ import annotations

import sys
from collections.abc import AsyncGenerator
from types import SimpleNamespace

import pytest

import vestry.infrastructure.clients.llm as llm_module
from vestry.config import settings


def _event(event_type: str, **kwargs: object) -> object:
    return SimpleNamespace(type=event_type, **kwargs)


def _message_item(text: str) -> object:
    return SimpleNamespace(
        id="msg_1",
        type="message",
        role="assistant",
        status="completed",
        content=[SimpleNamespace(type="output_text", text=text)],
    )


def _tool_call_item(
    *,
    item_id: str = "fc_1",
    call_id: str = "call_1",
    name: str = "cite_fact",
    arguments: str = "",
) -> object:
    return SimpleNamespace(
        id=item_id,
        type="function_call",
        call_id=call_id,
        name=name,
        arguments=arguments,
        status="completed",
    )


def _web_search_item(*urls: str) -> object:
    return SimpleNamespace(
        id="ws_1",
        type="web_search_call",
        status="completed",
        action=SimpleNamespace(
            type="search",
            sources=[SimpleNamespace(type="url", url=url) for url in urls],
        ),
    )


def _usage(
    *,
    input_tokens: int = 12,
    output_tokens: int = 18,
    reasoning_tokens: int = 4,
) -> object:
    return SimpleNamespace(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        output_tokens_details=SimpleNamespace(reasoning_tokens=reasoning_tokens),
    )


def _response(
    *,
    response_id: str = "resp_1",
    output: list[object] | None = None,
    usage: object | None = None,
) -> object:
    return SimpleNamespace(
        id=response_id,
        output=output or [],
        usage=usage or _usage(),
    )


class _FakeStream:
    def __init__(self, events: list[object]) -> None:
        self._events = events
        self._index = 0

    def __aiter__(self) -> _FakeStream:
        return self

    async def __anext__(self) -> object:
        if self._index >= len(self._events):
            raise StopAsyncIteration
        event = self._events[self._index]
        self._index += 1
        return event


@pytest.mark.asyncio
async def test_xai_responses_client_stream_normalizes_events_and_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseReasoningUpdate,
        ResponseTextDelta,
        ResponseToolCall,
    )

    init_calls: list[dict[str, object]] = []
    create_calls: list[dict[str, object]] = []
    events = [
        _event(
            "response.output_item.added",
            item=_tool_call_item(item_id="fc_1", call_id="call_1", name="quant_deep_scan"),
            output_index=0,
            sequence_number=1,
        ),
        _event(
            "response.output_text.delta",
            item_id="msg_1",
            output_index=1,
            content_index=0,
            delta="Runway is healthy.",
            logprobs=[],
            sequence_number=2,
        ),
        _event(
            "response.function_call_arguments.done",
            item_id="fc_1",
            output_index=0,
            name="quant_deep_scan",
            arguments='{"window":"12m"}',
            sequence_number=3,
        ),
        _event(
            "response.output_item.done",
            item=_web_search_item("https://example.com/a", "https://example.com/b"),
            output_index=2,
            sequence_number=4,
        ),
        _event(
            "response.completed",
            response=_response(
                response_id="resp_123",
                output=[_message_item("Runway is healthy.")],
                usage=_usage(input_tokens=9, output_tokens=21, reasoning_tokens=7),
            ),
            sequence_number=5,
        ),
    ]

    class _FakeAsyncOpenAI:
        def __init__(
            self,
            *,
            api_key: str | None,
            base_url: str,
            timeout: int | None = None,
        ) -> None:
            init_calls.append(
                {"api_key": api_key, "base_url": base_url, "timeout": timeout},
            )
            self.responses = SimpleNamespace(create=self._create)

        async def _create(self, **kwargs: object) -> _FakeStream:
            create_calls.append(kwargs)
            return _FakeStream(events)

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(AsyncOpenAI=_FakeAsyncOpenAI))

    client = responses_module.XAIResponsesClient()

    stream_items = [
        item
        async for item in await client.create(
            model="grok-4.20-reasoning",
            input=[{"role": "user", "content": "How much runway remains?"}],
            tools=[{"type": "function", "function": {"name": "quant_deep_scan"}}],
            include=["reasoning.encrypted_content"],
            reasoning={"effort": "high"},
            previous_response_id="resp_prev",
            stream=True,
        )
    ]

    assert [type(item).__name__ for item in stream_items] == [
        "ResponseTextDelta",
        "ResponseToolCall",
        "ResponseReasoningUpdate",
        "ResponseCompleted",
    ]
    assert stream_items[0] == ResponseTextDelta(text="Runway is healthy.")
    assert stream_items[1] == ResponseToolCall(
        call_id="call_1",
        tool_name="quant_deep_scan",
        arguments='{"window":"12m"}',
    )
    assert stream_items[2] == ResponseReasoningUpdate(reasoning_tokens=7)

    completed = stream_items[3]
    assert isinstance(completed, ResponseCompleted)
    assert completed.response_id == "resp_123"
    assert completed.usage == {
        "input_tokens": 9,
        "output_tokens": 21,
        "reasoning_tokens": 7,
    }
    assert [source.url for source in completed.sources] == [
        "https://example.com/a",
        "https://example.com/b",
    ]

    assert init_calls == [
        {
            "api_key": "xai-test-key",
            "base_url": "https://api.x.ai/v1",
            "timeout": 120,
        }
    ]
    assert create_calls[0]["model"] == "grok-4.20-reasoning"
    assert create_calls[0]["input"] == [
        {"role": "user", "content": "How much runway remains?"}
    ]
    assert create_calls[0]["stream"] is True
    assert create_calls[0]["include"] == ["reasoning.encrypted_content"]
    assert create_calls[0]["previous_response_id"] == "resp_prev"


@pytest.mark.asyncio
async def test_chat_stream_with_tools_yields_text_and_completed_tool_calls_from_responses_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.clients.responses_types import ResponseCompleted, ResponseTextDelta, ResponseToolCall

    create_calls: list[dict[str, object]] = []

    class _FakeResponsesClient:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        async def create(self, **kwargs: object) -> AsyncGenerator[object, None]:
            create_calls.append(kwargs)

            async def _generator() -> AsyncGenerator[object, None]:
                yield ResponseTextDelta(text="Runway is ")
                yield ResponseToolCall(
                    call_id="call_1",
                    tool_name="cite_fact",
                    arguments='{"fact_id":"fact_0001"}',
                )
                yield ResponseTextDelta(text="stable.")
                yield ResponseCompleted(
                    response_id="resp_2",
                    usage={"input_tokens": 3, "output_tokens": 4, "reasoning_tokens": 1},
                    sources=[],
                )

            return _generator()

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    monkeypatch.setattr(settings, "xai_model", "xai-test-model")
    monkeypatch.setattr(llm_module, "XAIResponsesClient", _FakeResponsesClient)

    client = llm_module.AsyncLLMClient(provider="xai")

    stream_items = [
        item
        async for item in client.chat_stream_with_tools(
            messages=[{"role": "user", "content": "How much runway remains?"}],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "cite_fact",
                        "description": "Reference one fact row by id.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "fact_id": {"type": "string"},
                            },
                            "required": ["fact_id"],
                            "additionalProperties": False,
                        },
                    },
                }
            ],
        )
    ]

    assert [type(item).__name__ for item in stream_items] == [
        "TextDelta",
        "ToolCallDelta",
        "TextDelta",
    ]
    assert [getattr(item, "text", None) for item in stream_items if hasattr(item, "text")] == [
        "Runway is ",
        "stable.",
    ]
    assert getattr(stream_items[1], "id") == "call_1"
    assert getattr(stream_items[1], "name") == "cite_fact"
    assert getattr(stream_items[1], "arguments") == '{"fact_id":"fact_0001"}'

    assert create_calls[0]["model"] == "xai-test-model"
    assert create_calls[0]["input"] == [
        {"role": "user", "content": "How much runway remains?"}
    ]
    assert create_calls[0]["stream"] is True
    assert create_calls[0]["tools"][0]["name"] == "cite_fact"


@pytest.mark.asyncio
async def test_chat_uses_responses_api_non_stream_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_calls: list[dict[str, object]] = []

    class _FakeResponsesClient:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        async def create(self, **kwargs: object) -> object:
            create_calls.append(kwargs)
            return _response(
                response_id="resp_chat",
                output=[_message_item("Concise answer.")],
                usage=_usage(input_tokens=5, output_tokens=6, reasoning_tokens=2),
            )

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    monkeypatch.setattr(settings, "xai_model", "grok-fast-test")
    monkeypatch.setattr(llm_module, "XAIResponsesClient", _FakeResponsesClient)

    client = llm_module.AsyncLLMClient(provider="xai")
    result = await client.chat(
        messages=[
            {"role": "system", "content": "Be concise."},
            {"role": "user", "content": "Summarize my status."},
        ],
        model="grok-fast-test",
    )

    assert result == "Concise answer."
    assert create_calls[0]["stream"] is False
    assert create_calls[0]["model"] == "grok-fast-test"
    assert create_calls[0]["input"] == [
        {"role": "system", "content": "Be concise."},
        {"role": "user", "content": "Summarize my status."},
    ]


@pytest.mark.asyncio
async def test_xai_responses_client_omits_unsupported_metadata_argument(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module

    create_calls: list[dict[str, object]] = []

    class _FakeAsyncOpenAI:
        def __init__(
            self,
            *,
            api_key: str | None,
            base_url: str,
            timeout: int | None = None,
        ) -> None:
            self.responses = SimpleNamespace(create=self._create)

        async def _create(self, **kwargs: object) -> object:
            create_calls.append(kwargs)
            return _response(response_id="resp_meta")

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(AsyncOpenAI=_FakeAsyncOpenAI))

    client = responses_module.XAIResponsesClient()

    await client.create(
        model="grok-4-fast",
        input=[{"role": "user", "content": "Hello"}],
        metadata={"surface": "chat"},
        stream=False,
    )

    assert create_calls, "expected responses.create to be called"
    assert "metadata" not in create_calls[0]


@pytest.mark.asyncio
async def test_responses_loop_omits_instructions_on_followup_turns() -> None:
    """xAI rejects instructions + previous_response_id together.

    On the first turn instructions must be present; on follow-up turns
    (after tool outputs) they must be omitted because the response chain
    already carries them via previous_response_id.
    """
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseTextDelta,
        ResponseToolCall,
    )
    from vestry.orchestrator.responses_loop import ResponsesAgentLoop

    create_calls: list[dict[str, object]] = []
    call_counter = 0

    class _FakeClient:
        async def create(self, **kwargs: object) -> object:
            nonlocal call_counter
            create_calls.append(kwargs)

            if call_counter == 0:
                call_counter += 1

                async def _first_stream():
                    yield ResponseToolCall(
                        call_id="call_1",
                        tool_name="test_tool",
                        arguments="{}",
                    )
                    yield ResponseCompleted(
                        response_id="resp_1",
                        usage={"input_tokens": 10, "output_tokens": 5, "reasoning_tokens": 0},
                        sources=[],
                    )

                return _first_stream()

            async def _second_stream():
                yield ResponseTextDelta(text="Done.")
                yield ResponseCompleted(
                    response_id="resp_2",
                    usage={"input_tokens": 15, "output_tokens": 8, "reasoning_tokens": 0},
                    sources=[],
                )

            return _second_stream()

    async def _test_tool_handler(_args: dict) -> object:
        return {"summary": "ok"}

    loop = ResponsesAgentLoop(
        client=_FakeClient(),
        custom_tool_handlers={"test_tool": _test_tool_handler},
    )

    events = []
    async for event in loop.run(
        model="grok-test",
        input=[{"role": "user", "content": "hi"}],
        instructions="You are helpful.",
    ):
        events.append(event)

    assert len(create_calls) == 2

    assert create_calls[0].get("instructions") == "You are helpful.", \
        "first turn must include instructions"
    assert create_calls[0].get("previous_response_id") is None, \
        "first turn must not have previous_response_id"

    assert create_calls[1].get("instructions") is None, \
        "follow-up turn must NOT include instructions (xAI rejects the combination)"
    assert create_calls[1].get("previous_response_id") == "resp_1", \
        "follow-up turn must chain via previous_response_id"


@pytest.mark.asyncio
async def test_xai_responses_client_streams_reasoning_summary_deltas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify response.reasoning_summary_text.delta events are surfaced as ResponseReasoningDelta."""
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseReasoningDelta,
        ResponseReasoningUpdate,
    )

    stream_events = [
        _event(
            "response.reasoning_summary_text.delta",
            item_id="rs_1",
            output_index=0,
            summary_index=0,
            delta="Let me think",
            sequence_number=1,
        ),
        _event(
            "response.reasoning_summary_text.delta",
            item_id="rs_1",
            output_index=0,
            summary_index=0,
            delta=" about this...",
            sequence_number=2,
        ),
        _event(
            "response.output_text.delta",
            item_id="msg_1",
            output_index=1,
            content_index=0,
            delta="The answer is 42.",
            logprobs=[],
            sequence_number=3,
        ),
        _event(
            "response.completed",
            response=SimpleNamespace(
                id="resp_reason",
                output=[],
                usage=_usage(reasoning_tokens=150),
            ),
            sequence_number=4,
        ),
    ]

    class _FakeAsyncOpenAI:
        def __init__(self, *, api_key, base_url, timeout=None):
            self.responses = SimpleNamespace(create=self._create)

        async def _create(self, **kwargs):
            return _FakeStream(stream_events)

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(AsyncOpenAI=_FakeAsyncOpenAI))

    client = responses_module.XAIResponsesClient()
    result_stream = await client.create(model="grok-4", input="test", stream=True)
    events = [event async for event in result_stream]

    reasoning_deltas = [e for e in events if isinstance(e, ResponseReasoningDelta)]
    assert len(reasoning_deltas) == 2
    assert reasoning_deltas[0].text == "Let me think"
    assert reasoning_deltas[1].text == " about this..."

    reasoning_updates = [e for e in events if isinstance(e, ResponseReasoningUpdate)]
    assert len(reasoning_updates) == 1
    assert reasoning_updates[0].reasoning_tokens == 150
