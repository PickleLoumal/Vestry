from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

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


def _plain(value: object) -> object:
    if isinstance(value, SimpleNamespace):
        return {key: _plain(val) for key, val in vars(value).items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


def _sse_payload(*events: object) -> str:
    return "".join(f"data: {json.dumps(_plain(event))}\n\n" for event in events)


class _FakeHttpResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        json_body: object | None = None,
        text_body: str | None = None,
    ) -> None:
        self.status_code = status_code
        self._json_body = json_body
        self.text = text_body or (json.dumps(json_body) if json_body is not None else "")
        self.request = SimpleNamespace(url="https://api.x.ai/v1/responses")

    def json(self) -> object:
        return self._json_body

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError(
                f"Client error '{self.status_code}' for url 'https://api.x.ai/v1/responses'",
                request=self.request,
                response=self,
            )


class _FakeStreamResponse(_FakeHttpResponse):
    def __init__(self, *, status_code: int = 200, text_body: str = "") -> None:
        super().__init__(status_code=status_code, text_body=text_body)

    async def __aenter__(self) -> "_FakeStreamResponse":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def aiter_text(self):
        yield self.text


class _FakeHttpClient:
    def __init__(
        self,
        *,
        post_response: _FakeHttpResponse | None = None,
        stream_response: _FakeStreamResponse | None = None,
    ) -> None:
        self.post_response = post_response or _FakeHttpResponse()
        self.stream_response = stream_response or _FakeStreamResponse()
        self.post_calls: list[dict[str, object]] = []
        self.stream_calls: list[dict[str, object]] = []
        self.is_closed = False

    async def post(self, url: str, *, content: str, **kwargs: object) -> _FakeHttpResponse:
        self.post_calls.append(
            {
                "url": url,
                "body": json.loads(content),
                **kwargs,
            }
        )
        return self.post_response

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
async def test_xai_responses_client_stream_normalizes_events_and_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseTextDelta,
        ResponseToolCall,
    )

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

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    fake_http = _FakeHttpClient(stream_response=_FakeStreamResponse(text_body=_sse_payload(*events)))

    client = responses_module.XAIResponsesClient()
    monkeypatch.setattr(client, "_get_http", lambda: fake_http)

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
        "ResponseCompleted",
    ]
    assert stream_items[0] == ResponseTextDelta(text="Runway is healthy.")
    assert stream_items[1] == ResponseToolCall(
        call_id="call_1",
        tool_name="quant_deep_scan",
        arguments='{"window":"12m"}',
    )
    completed = stream_items[2]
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

    assert fake_http.stream_calls[0]["body"]["model"] == "grok-4.20-reasoning"
    assert fake_http.stream_calls[0]["body"]["input"] == [
        {"role": "user", "content": "How much runway remains?"}
    ]
    assert fake_http.stream_calls[0]["body"]["stream"] is True
    assert fake_http.stream_calls[0]["body"]["include"] == ["reasoning.encrypted_content"]
    assert fake_http.stream_calls[0]["body"]["previous_response_id"] == "resp_prev"


@pytest.mark.asyncio
async def test_xai_sdk_responses_client_stream_normalizes_sdk_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseSource,
        ResponseTextDelta,
        ResponseToolCall,
    )
    from vestry.infrastructure.clients.xai_sdk_responses import XAISDKResponsesClient

    final_response = SimpleNamespace(
        id="sdk_resp_1",
        citations=(
            SimpleNamespace(
                url="https://example.com/source",
                title="Source Title",
            )
        ),
        usage=SimpleNamespace(
            prompt_tokens=11,
            completion_tokens=17,
            reasoning_tokens=5,
            cached_prompt_text_tokens=2,
        ),
    )
    first_chunk = SimpleNamespace(
        content="SDK text ",
        tool_calls=[],
        inline_citations=[],
    )
    tool_chunk = SimpleNamespace(
        content="",
        tool_calls=[
            SimpleNamespace(
                id="call_1",
                function=SimpleNamespace(
                    name="summarize_finance",
                    arguments='{"query":"runway"}',
                ),
            )
        ],
        inline_citations=[],
    )
    final_chunk = SimpleNamespace(
        content="done.",
        tool_calls=[],
        inline_citations=[],
        citations=("https://example.com/chunk-source",),
    )

    fake_chat = MagicMock()
    fake_chat.stream.return_value = [
        (final_response, first_chunk),
        (final_response, tool_chunk),
        (final_response, final_chunk),
    ]

    fake_client = MagicMock()
    fake_client.chat.create.return_value = fake_chat

    with patch.dict(
        "sys.modules",
        {
            "xai_sdk.chat": MagicMock(
                system=lambda text: ("system", text),
                tool=lambda name, description, parameters: (
                    "tool",
                    name,
                    description,
                    parameters,
                ),
                user=lambda text: ("user", text),
            ),
            "xai_sdk.tools": MagicMock(
                web_search=lambda: "sdk_web_search",
                x_search=lambda: "sdk_x_search",
                code_execution=lambda: "sdk_code_execution",
                get_tool_call_type=lambda _tool_call: "client_side_tool",
            ),
        },
    ):
        monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
        monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
        client = XAISDKResponsesClient(sdk_client=fake_client)

        events = [
            event
            async for event in await client.create(
                model="grok-4.20-reasoning",
                input=[
                    {"role": "system", "content": "You are a finance analyst."},
                    {"role": "user", "content": "Research current rates."},
                ],
                tools=[
                    {"type": "web_search"},
                    {
                        "type": "function",
                        "name": "summarize_finance",
                        "description": "Summarize finance facts.",
                        "parameters": {"type": "object", "properties": {}},
                    },
                ],
                include=["inline_citations"],
                stream=True,
                max_tool_calls=3,
            )
        ]

    assert events == [
        ResponseTextDelta(text="SDK text "),
        ResponseToolCall(
            call_id="call_1",
            tool_name="summarize_finance",
            arguments='{"query":"runway"}',
        ),
        ResponseTextDelta(text="done."),
        ResponseCompleted(
            response_id="sdk_resp_1",
            usage={
                "input_tokens": 11,
                "output_tokens": 17,
                "reasoning_tokens": 5,
            },
            sources=[
                ResponseSource(
                    url="https://example.com/chunk-source",
                    title=None,
                    source_type="web",
                ),
                ResponseSource(
                    url="https://example.com/source",
                    title="Source Title",
                    source_type="web",
                )
            ],
        ),
    ]
    fake_client.chat.create.assert_called_once_with(
        model="grok-4.20-reasoning",
        messages=[("system", "You are a finance analyst.")],
        tools=[
            "sdk_web_search",
            (
                "tool",
                "summarize_finance",
                "Summarize finance facts.",
                {"type": "object", "properties": {}},
            ),
        ],
        include=["inline_citations"],
        max_turns=3,
    )
    fake_chat.append.assert_any_call(("user", "Research current rates."))
    fake_chat.append.assert_any_call(final_response)


@pytest.mark.asyncio
async def test_xai_sdk_responses_client_skips_server_side_tool_calls_and_maps_sdk_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.clients.responses_types import ResponseCompleted
    from vestry.infrastructure.clients.responses_types import ResponseToolCall
    from vestry.infrastructure.clients.xai_sdk_responses import XAISDKResponsesClient

    final_response = SimpleNamespace(
        id="sdk_resp_2",
        citations=[],
        usage=SimpleNamespace(
            prompt_tokens=1,
            completion_tokens=2,
            reasoning_tokens=3,
        ),
    )
    tool_chunk = SimpleNamespace(
        content="",
        tool_calls=[
            SimpleNamespace(
                id="server_call",
                call_type="server_side_tool",
                function=SimpleNamespace(
                    name="web_search",
                    arguments='{"query":"rates"}',
                ),
            ),
            SimpleNamespace(
                id="client_call",
                call_type="client_side_tool",
                function=SimpleNamespace(
                    name="quant_deep_scan",
                    arguments='{"window":"12m"}',
                ),
            ),
        ],
        inline_citations=[],
    )

    fake_chat = MagicMock()
    fake_chat.stream.return_value = [(final_response, tool_chunk)]
    fake_client = MagicMock()
    fake_client.chat.create.return_value = fake_chat

    with patch.dict(
        "sys.modules",
        {
            "xai_sdk.chat": MagicMock(
                assistant=lambda text: ("assistant", text),
                system=lambda text: ("system", text),
                tool=lambda name, description, parameters: (
                    "tool",
                    name,
                    description,
                    parameters,
                ),
                user=lambda text: ("user", text),
            ),
            "xai_sdk.tools": MagicMock(
                web_search=lambda: "sdk_web_search",
                x_search=lambda: "sdk_x_search",
                code_execution=lambda: "sdk_code_execution",
                get_tool_call_type=lambda tool_call: tool_call.call_type,
            ),
        },
    ):
        monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
        client = XAISDKResponsesClient(sdk_client=fake_client)

        events = [
            event
            async for event in await client.create(
                model="grok-4.20-reasoning",
                input=[
                    {"role": "assistant", "content": "Earlier answer."},
                    {"role": "user", "content": "Continue."},
                ],
                tools=[
                    {"type": "web_search"},
                    {
                        "type": "function",
                        "name": "quant_deep_scan",
                        "description": "Run a quant scan.",
                        "parameters": {"type": "object", "properties": {}},
                    },
                ],
                include=["reasoning.encrypted_content", "inline_citations"],
                stream=True,
            )
        ]

    assert events == [
        ResponseToolCall(
            call_id="client_call",
            tool_name="quant_deep_scan",
            arguments='{"window":"12m"}',
        ),
        ResponseCompleted(
            response_id="sdk_resp_2",
            usage={
                "input_tokens": 1,
                "output_tokens": 2,
                "reasoning_tokens": 3,
            },
            sources=[],
        ),
    ]
    fake_client.chat.create.assert_called_once_with(
        model="grok-4.20-reasoning",
        tools=[
            "sdk_web_search",
            (
                "tool",
                "quant_deep_scan",
                "Run a quant scan.",
                {"type": "object", "properties": {}},
            ),
        ],
        include=["inline_citations"],
        use_encrypted_content=True,
    )
    fake_chat.append.assert_any_call(("assistant", "Earlier answer."))
    fake_chat.append.assert_any_call(("user", "Continue."))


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

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    fake_http = _FakeHttpClient(post_response=_FakeHttpResponse(json_body={"id": "resp_meta", "output": [], "usage": {}}))

    client = responses_module.XAIResponsesClient()
    monkeypatch.setattr(client, "_get_http", lambda: fake_http)

    await client.create(
        model="grok-4-fast",
        input=[{"role": "user", "content": "Hello"}],
        metadata={"surface": "chat"},
        stream=False,
    )

    assert fake_http.post_calls, "expected /responses POST to be called"
    assert "metadata" not in fake_http.post_calls[0]["body"]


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
async def test_xai_responses_client_keeps_reasoning_usage_on_completed_without_live_reasoning_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import ResponseCompleted, ResponseTextDelta

    stream_events = [
        _event(
            "response.output_item.done",
            item=SimpleNamespace(
                id="rs_1",
                type="reasoning",
                status="completed",
                summary=[],
                content=None,
                encrypted_content="ciphertext",
            ),
            output_index=0,
            sequence_number=1,
        ),
        _event(
            "response.output_text.delta",
            item_id="msg_1",
            output_index=1,
            content_index=0,
            delta="The answer is 42.",
            logprobs=[],
            sequence_number=2,
        ),
        _event(
            "response.completed",
            response=SimpleNamespace(
                id="resp_reason",
                output=[],
                usage=_usage(reasoning_tokens=150),
            ),
            sequence_number=3,
        ),
    ]

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    fake_http = _FakeHttpClient(
        stream_response=_FakeStreamResponse(text_body=_sse_payload(*stream_events))
    )

    client = responses_module.XAIResponsesClient()
    monkeypatch.setattr(client, "_get_http", lambda: fake_http)
    result_stream = await client.create(model="grok-4", input="test", stream=True)
    events = [event async for event in result_stream]

    assert [type(event).__name__ for event in events] == [
        "ResponseTextDelta",
        "ResponseCompleted",
    ]
    assert events[0] == ResponseTextDelta(text="The answer is 42.")
    completed = events[1]
    assert isinstance(completed, ResponseCompleted)
    assert completed.usage["reasoning_tokens"] == 150


@pytest.mark.asyncio
async def test_xai_responses_client_yields_reasoning_summary_text_delta_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseReasoningDelta,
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
            "response.completed",
            response=SimpleNamespace(
                id="resp_reason",
                output=[],
                usage=_usage(reasoning_tokens=0),
            ),
            sequence_number=2,
        ),
    ]

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    fake_http = _FakeHttpClient(
        stream_response=_FakeStreamResponse(text_body=_sse_payload(*stream_events))
    )

    client = responses_module.XAIResponsesClient()
    monkeypatch.setattr(client, "_get_http", lambda: fake_http)
    result_stream = await client.create(model="grok-4", input="test", stream=True)
    events = [event async for event in result_stream]

    assert len(events) == 2
    assert isinstance(events[0], ResponseReasoningDelta)
    assert events[0].text == "Let me think"
    assert isinstance(events[1], ResponseCompleted)


@pytest.mark.asyncio
async def test_xai_responses_client_yields_reasoning_update_for_generic_reasoning_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseReasoningUpdate,
    )

    stream_events = [
        _event(
            "response.output_item.added",
            item={
                "id": "rs_1",
                "type": "reasoning",
                "status": "in_progress",
                "summary": [],
            },
            output_index=0,
            sequence_number=1,
        ),
        _event(
            "response.completed",
            response={
                "id": "resp_reason",
                "output": [
                    {
                        "id": "rs_1",
                        "type": "reasoning",
                        "status": "completed",
                        "summary": [],
                        "encrypted_content": "ciphertext",
                    }
                ],
                "usage": {
                    "input_tokens": 1,
                    "output_tokens": 2,
                    "output_tokens_details": {"reasoning_tokens": 3},
                },
            },
            sequence_number=2,
        ),
    ]

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    fake_http = _FakeHttpClient(
        stream_response=_FakeStreamResponse(text_body=_sse_payload(*stream_events))
    )

    client = responses_module.XAIResponsesClient()
    monkeypatch.setattr(client, "_get_http", lambda: fake_http)
    result_stream = await client.create(
        model="grok-4-1-fast-reasoning-latest",
        input="test",
        include=["reasoning.encrypted_content"],
        stream=True,
    )
    events = [event async for event in result_stream]

    assert len(events) == 2
    assert events[0] == ResponseReasoningUpdate(reasoning_tokens=0)
    assert isinstance(events[1], ResponseCompleted)
