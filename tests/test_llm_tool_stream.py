from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import vestry.infrastructure.clients.llm as llm_module
from tests.support.responses import assistant_message_events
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
    cost_usd_ticks: int | None = None,
) -> object:
    values = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "output_tokens_details": SimpleNamespace(reasoning_tokens=reasoning_tokens),
    }
    if cost_usd_ticks is not None:
        values["cost_in_usd_ticks"] = cost_usd_ticks
    return SimpleNamespace(
        **values,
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
        self.text = text_body or (
            json.dumps(json_body) if json_body is not None else ""
        )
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

    async def __aenter__(self) -> _FakeStreamResponse:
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

    async def post(
        self,
        url: str,
        *,
        content: str,
        **kwargs: object,
    ) -> _FakeHttpResponse:
        self.post_calls.append(
            {
                "url": url,
                "body": json.loads(content),
                **kwargs,
            }
        )
        return self.post_response

    def stream(
        self,
        method: str,
        url: str,
        *,
        content: str,
        **kwargs: object,
    ) -> _FakeStreamResponse:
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
        ResponseAssistantMessageDelta,
        ResponseAssistantMessageDone,
        ResponseAssistantMessageStart,
        ResponseCompleted,
        ResponseToolCall,
        ResponseWebSearchActivity,
    )

    events = [
        _event(
            "response.output_item.added",
            item=_tool_call_item(
                item_id="fc_1",
                call_id="call_1",
                name="quant_deep_scan",
            ),
            output_index=0,
            sequence_number=1,
        ),
        _event(
            "response.output_item.added",
            item=SimpleNamespace(
                id="msg_1",
                type="message",
                role="assistant",
                status="in_progress",
                phase="commentary",
                content=[],
            ),
            output_index=1,
            sequence_number=2,
        ),
        _event(
            "response.output_text.delta",
            item_id="msg_1",
            output_index=1,
            content_index=0,
            delta="Runway is healthy.",
            logprobs=[],
            sequence_number=3,
        ),
        _event(
            "response.function_call_arguments.done",
            item_id="fc_1",
            output_index=0,
            name="quant_deep_scan",
            arguments='{"window":"12m"}',
            sequence_number=4,
        ),
        _event(
            "response.output_item.done",
            item=SimpleNamespace(
                id="msg_1",
                type="message",
                role="assistant",
                status="completed",
                phase="commentary",
                content=[
                    SimpleNamespace(
                        type="output_text",
                        text="Runway is healthy and fully funded.",
                    )
                ],
            ),
            output_index=1,
            sequence_number=5,
        ),
        _event(
            "response.output_item.done",
            item=_web_search_item("https://example.com/a", "https://example.com/b"),
            output_index=2,
            sequence_number=6,
        ),
        _event(
            "response.completed",
            response=_response(
                response_id="resp_123",
                output=[_message_item("Runway is healthy.")],
                usage=_usage(
                    input_tokens=9,
                    output_tokens=21,
                    reasoning_tokens=7,
                    cost_usd_ticks=1_585_000,
                ),
            ),
            sequence_number=7,
        ),
    ]

    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    fake_http = _FakeHttpClient(
        stream_response=_FakeStreamResponse(text_body=_sse_payload(*events))
    )

    client = responses_module.XAIResponsesClient()
    monkeypatch.setattr(client, "_get_http", lambda: fake_http)

    stream_items = [
        item
        async for item in await client.create(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "How much runway remains?"}],
            tools=[{"type": "function", "function": {"name": "quant_deep_scan"}}],
            include=["reasoning.encrypted_content"],
            reasoning={"effort": "high"},
            stream=True,
        )
    ]

    assert [type(item).__name__ for item in stream_items] == [
        "ResponseWebSearchActivity",
        "ResponseWebSearchActivity",
        "ResponseAssistantMessageStart",
        "ResponseAssistantMessageDelta",
        "ResponseToolCall",
        "ResponseAssistantMessageDone",
        "ResponseCompleted",
    ]
    search_started = stream_items[0]
    search_completed = stream_items[1]
    assert isinstance(search_started, ResponseWebSearchActivity)
    assert isinstance(search_completed, ResponseWebSearchActivity)
    assert search_started.item_id == search_completed.item_id == "ws_1"
    assert search_started.status == "started"
    assert search_completed.status == "completed"
    assert [source.url for source in search_completed.sources] == [
        "https://example.com/a",
        "https://example.com/b",
    ]

    assert stream_items[2] == ResponseAssistantMessageStart(
        item_id="msg_1",
        phase="commentary",
        output_index=1,
    )
    assert stream_items[3] == ResponseAssistantMessageDelta(
        item_id="msg_1",
        phase="commentary",
        text="Runway is healthy.",
        output_index=1,
    )
    assert stream_items[4] == ResponseToolCall(
        call_id="call_1",
        tool_name="quant_deep_scan",
        arguments='{"window":"12m"}',
        item_id="fc_1",
        output_index=0,
    )
    assert stream_items[5] == ResponseAssistantMessageDone(
        item_id="msg_1",
        phase="commentary",
        text="Runway is healthy and fully funded.",
        output_index=1,
    )
    completed = stream_items[6]
    assert isinstance(completed, ResponseCompleted)
    assert completed.response_id == "resp_123"
    assert completed.usage == {
        "input_tokens": 9,
        "cached_input_tokens": 0,
        "output_tokens": 21,
        "reasoning_tokens": 7,
    }
    assert completed.usage_reported is True
    assert completed.cost_usd_ticks == 1_585_000
    assert completed.continuation_state == {
        "schema_version": 1,
        "provider": "xai_responses",
        "input": [
            {"role": "user", "content": "How much runway remains?"},
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": "Runway is healthy."}],
            },
        ],
        "instructions": None,
    }

    assert fake_http.stream_calls[0]["body"]["model"] == "grok-4.3-latest"
    assert fake_http.stream_calls[0]["body"]["input"] == [
        {"role": "user", "content": "How much runway remains?"}
    ]
    assert fake_http.stream_calls[0]["body"]["stream"] is True
    assert fake_http.stream_calls[0]["body"]["store"] is False
    assert fake_http.stream_calls[0]["body"]["include"] == [
        "reasoning.encrypted_content"
    ]
    assert "previous_response_id" not in fake_http.stream_calls[0]["body"]


@pytest.mark.asyncio
async def test_xai_responses_client_preserves_missing_message_phase(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDelta,
        ResponseAssistantMessageDone,
        ResponseAssistantMessageStart,
    )

    stream_events = [
        _event(
            "response.output_item.added",
            item=SimpleNamespace(
                id="msg_without_phase",
                type="message",
                role="assistant",
                status="in_progress",
                content=[],
            ),
            output_index=2,
            sequence_number=1,
        ),
        _event(
            "response.output_text.delta",
            item_id="msg_without_phase",
            output_index=2,
            content_index=0,
            delta="Final",
            logprobs=[],
            sequence_number=2,
        ),
        _event(
            "response.output_item.done",
            item=SimpleNamespace(
                id="msg_without_phase",
                type="message",
                role="assistant",
                status="completed",
                content=[SimpleNamespace(type="output_text", text="Final answer.")],
            ),
            output_index=2,
            sequence_number=3,
        ),
        _event(
            "response.completed",
            response=_response(response_id="resp_without_phase"),
            sequence_number=4,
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

    assert events[:3] == [
        ResponseAssistantMessageStart(
            item_id="msg_without_phase",
            phase=None,
            output_index=2,
        ),
        ResponseAssistantMessageDelta(
            item_id="msg_without_phase",
            phase=None,
            text="Final",
            output_index=2,
        ),
        ResponseAssistantMessageDone(
            item_id="msg_without_phase",
            phase=None,
            text="Final answer.",
            output_index=2,
        ),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("native_phase", "expected_phase"),
    [(None, None), ("final_answer", "final_answer")],
)
async def test_xai_responses_tool_turn_preserves_optional_native_phase(
    monkeypatch: pytest.MonkeyPatch,
    native_phase: str | None,
    expected_phase: str | None,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDelta,
        ResponseAssistantMessageDone,
        ResponseAssistantMessageStart,
        ResponseToolCall,
    )

    stream_events = [
        _event(
            "response.output_item.added",
            item=SimpleNamespace(
                id="msg_without_phase_tool_turn",
                type="message",
                role="assistant",
                status="in_progress",
                content=[],
                phase=native_phase,
            ),
            output_index=0,
            sequence_number=1,
        ),
        _event(
            "response.output_text.delta",
            item_id="msg_without_phase_tool_turn",
            output_index=0,
            content_index=0,
            delta="I will inspect the ledger.",
            sequence_number=2,
        ),
        _event(
            "response.output_item.added",
            item=_tool_call_item(
                item_id="fc_without_phase",
                call_id="call_without_phase",
                name="quant_deep_scan",
                arguments="{}",
            ),
            output_index=1,
            sequence_number=3,
        ),
        _event(
            "response.function_call_arguments.done",
            item_id="fc_without_phase",
            output_index=1,
            name="quant_deep_scan",
            arguments="{}",
            sequence_number=4,
        ),
        _event(
            "response.output_item.done",
            item=SimpleNamespace(
                id="msg_without_phase_tool_turn",
                type="message",
                role="assistant",
                status="completed",
                phase=native_phase,
                content=[
                    SimpleNamespace(
                        type="output_text",
                        text="I will inspect the ledger.",
                    )
                ],
            ),
            output_index=0,
            sequence_number=5,
        ),
        _event(
            "response.completed",
            response=_response(response_id="resp_without_phase_tool_turn"),
            sequence_number=6,
        ),
    ]
    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    monkeypatch.setattr(settings, "grok_api_key", "grok-test-key")
    fake_http = _FakeHttpClient(
        stream_response=_FakeStreamResponse(text_body=_sse_payload(*stream_events))
    )
    client = responses_module.XAIResponsesClient()
    monkeypatch.setattr(client, "_get_http", lambda: fake_http)

    events = [
        event
        async for event in await client.create(
            model="grok-4.3-latest",
            input="Inspect my ledger.",
            stream=True,
        )
    ]

    assert events[:4] == [
        ResponseAssistantMessageStart(
            item_id="msg_without_phase_tool_turn",
            phase=expected_phase,
            output_index=0,
        ),
        ResponseAssistantMessageDelta(
            item_id="msg_without_phase_tool_turn",
            phase=expected_phase,
            text="I will inspect the ledger.",
            output_index=0,
        ),
        ResponseToolCall(
            call_id="call_without_phase",
            tool_name="quant_deep_scan",
            arguments="{}",
            item_id="fc_without_phase",
            output_index=1,
        ),
        ResponseAssistantMessageDone(
            item_id="msg_without_phase_tool_turn",
            phase=expected_phase,
            text="I will inspect the ledger.",
            output_index=0,
        ),
    ]


@pytest.mark.asyncio
async def test_xai_sdk_forwards_none_tool_policy_with_declared_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.clients.xai_sdk_responses import XAISDKResponsesClient

    fake_chat = MagicMock()
    fake_client = MagicMock()
    fake_client.chat.create.return_value = fake_chat

    with patch.dict(
        "sys.modules",
        {
            "xai_sdk.chat": MagicMock(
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
            ),
        },
    ):
        monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
        client = XAISDKResponsesClient(sdk_client=fake_client)
        stream = await client.create(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "Answer without tools."}],
            tools=[
                {
                    "type": "function",
                    "name": "read_data",
                    "description": "Read data.",
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
            tool_choice="none",
            parallel_tool_calls=False,
            stream=True,
        )

    assert stream is not None
    fake_client.chat.create.assert_called_once_with(
        model="grok-4.3-latest",
        tools=[
            (
                "tool",
                "read_data",
                "Read data.",
                {"type": "object", "properties": {}},
            )
        ],
        tool_choice="none",
        parallel_tool_calls=False,
        store_messages=False,
        use_encrypted_content=True,
    )
    fake_chat.append.assert_called_once_with(("user", "Answer without tools."))


@pytest.mark.asyncio
async def test_xai_sdk_responses_client_stream_normalizes_sdk_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDelta,
        ResponseAssistantMessageDone,
        ResponseAssistantMessageStart,
        ResponseCompleted,
        ResponseReasoningUpdate,
        ResponseToolCall,
        ResponseWebSearchAction,
        ResponseWebSearchActivity,
        ResponseWebSearchSource,
    )
    from vestry.infrastructure.clients.xai_sdk_responses import XAISDKResponsesClient

    usage_recorder = AsyncMock()
    monkeypatch.setattr(
        "vestry.infrastructure.clients.xai_sdk_responses.record_ai_usage",
        usage_recorder,
    )

    final_response = SimpleNamespace(
        id="sdk_resp_1",
        content="SDK text done authoritatively.",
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
        reasoning_content="private sdk reasoning",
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
                model="grok-4.3-latest",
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
        ResponseReasoningUpdate(reasoning_tokens=0),
        ResponseWebSearchActivity(
            item_id="xai_sdk_web_search_sdk_resp_1",
            status="started",
            action=ResponseWebSearchAction(kind="search"),
        ),
        ResponseAssistantMessageStart(
            item_id="xai_sdk_message_sdk_resp_1_0",
            phase=None,
            output_index=0,
        ),
        ResponseAssistantMessageDelta(
            item_id="xai_sdk_message_sdk_resp_1_0",
            phase=None,
            text="SDK text ",
            output_index=0,
        ),
        ResponseToolCall(
            call_id="call_1",
            tool_name="summarize_finance",
            arguments='{"query":"runway"}',
            item_id="xai_sdk_tool_sdk_resp_1_1",
            output_index=1,
        ),
        ResponseAssistantMessageDelta(
            item_id="xai_sdk_message_sdk_resp_1_0",
            phase=None,
            text="done.",
            output_index=0,
        ),
        ResponseAssistantMessageDone(
            item_id="xai_sdk_message_sdk_resp_1_0",
            phase=None,
            text="SDK text done authoritatively.",
            output_index=0,
        ),
        ResponseWebSearchActivity(
            item_id="xai_sdk_web_search_sdk_resp_1",
            status="completed",
            action=ResponseWebSearchAction(kind="search"),
            sources=(
                ResponseWebSearchSource(
                    url="https://example.com/chunk-source",
                ),
                ResponseWebSearchSource(
                    url="https://example.com/source",
                    title="Source Title",
                ),
            ),
        ),
        ResponseCompleted(
            response_id="sdk_resp_1",
            usage={
                "input_tokens": 11,
                "cached_input_tokens": 2,
                "output_tokens": 17,
                "reasoning_tokens": 5,
            },
            usage_reported=True,
        ),
    ]
    assert all(
        getattr(event, "text", None) != "private sdk reasoning" for event in events
    )
    fake_client.chat.create.assert_called_once_with(
        model="grok-4.3-latest",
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
        store_messages=False,
        use_encrypted_content=True,
        max_turns=3,
    )
    fake_chat.append.assert_any_call(("user", "Research current rates."))
    fake_chat.append.assert_any_call(final_response)
    usage_recorder.assert_awaited_once()
    assert usage_recorder.await_args.kwargs["provider"] == "xai"
    assert usage_recorder.await_args.kwargs["model"] == "grok-4.3-latest"
    assert usage_recorder.await_args.kwargs["usage"]["cached_input_tokens"] == 2


@pytest.mark.asyncio
async def test_xai_sdk_proto_roundtrip_keeps_only_encrypted_reasoning() -> None:
    from xai_sdk.chat import BaseChat, assistant, user
    from xai_sdk.proto import chat_pb2

    from vestry.infrastructure.clients.xai_sdk_responses import (
        XAISDKResponsesClient,
        _restore_xai_messages,
        _serialize_xai_chat,
    )

    raw_reasoning = "raw private xAI SDK reasoning"
    encrypted_reasoning = "opaque-encrypted-reasoning"
    assistant_message = assistant("I will inspect the ledger.")
    assistant_message.reasoning_content = raw_reasoning
    if hasattr(assistant_message, "encrypted_content"):
        assistant_message.encrypted_content = encrypted_reasoning
    chat = BaseChat(
        stub=MagicMock(),
        conversation_id=None,
        model="grok-4.3-latest",
        messages=[user("Inspect my ledger."), assistant_message],
    )

    checkpoint = _serialize_xai_chat(chat)
    assert checkpoint is not None
    restored_messages = _restore_xai_messages(checkpoint)

    assert all(isinstance(message, chat_pb2.Message) for message in restored_messages)
    restored_assistant = restored_messages[-1]
    assert restored_assistant.reasoning_content == ""
    assert restored_assistant.content == assistant_message.content
    if "encrypted_content" in restored_assistant.DESCRIPTOR.fields_by_name:
        assert restored_assistant.encrypted_content == encrypted_reasoning

    resumed_chat = MagicMock()
    resumed_sdk_client = MagicMock()
    resumed_sdk_client.chat.create.return_value = resumed_chat
    client = XAISDKResponsesClient(sdk_client=resumed_sdk_client)

    _ = await client.create(
        model="grok-4.3-latest",
        input=[
            {
                "type": "function_call_output",
                "call_id": "call-resume-1",
                "output": '{"result":"ok"}',
            }
        ],
        previous_response_id="response-before-restart",
        continuation_state=checkpoint,
        tool_choice="none",
        stream=True,
    )

    resumed_sdk_client.chat.create.assert_called_once_with(
        model="grok-4.3-latest",
        messages=restored_messages,
        store_messages=False,
        use_encrypted_content=True,
        tool_choice="none",
    )
    restored_tool_result = resumed_chat.append.call_args.args[0]
    assert isinstance(restored_tool_result, chat_pb2.Message)
    assert restored_tool_result.role == chat_pb2.MessageRole.ROLE_TOOL
    assert restored_tool_result.content[0].text == '{"result":"ok"}'


@pytest.mark.asyncio
async def test_xai_sdk_fails_closed_when_privacy_options_are_unsupported() -> None:
    from vestry.infrastructure.clients.xai_sdk_responses import XAISDKResponsesClient

    class LegacyChatAPI:
        def create(
            self,
            model: str,
            *,
            messages: list[object] | None = None,
            tools: list[object] | None = None,
        ) -> object:
            raise AssertionError((model, messages, tools))

    client = XAISDKResponsesClient(sdk_client=SimpleNamespace(chat=LegacyChatAPI()))

    with pytest.raises(RuntimeError, match="store_messages"):
        await client.create(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "Inspect my ledger."}],
            tools=[{"type": "web_search"}],
            stream=True,
        )


@pytest.mark.asyncio
async def test_xai_restores_stateless_continuation_without_remote_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module

    completed_event = _event(
        "response.completed",
        response=_response(response_id="resp_after_resume", output=[]),
        sequence_number=1,
    )
    fake_http = _FakeHttpClient(
        stream_response=_FakeStreamResponse(text_body=_sse_payload(completed_event))
    )
    monkeypatch.setattr(settings, "xai_api_key", "xai-test-key")
    client = responses_module.XAIResponsesClient()
    monkeypatch.setattr(client, "_get_http", lambda: fake_http)
    checkpoint = {
        "schema_version": 1,
        "provider": "xai_responses",
        "input": [
            {"role": "user", "content": "Inspect the ledger."},
            {
                "type": "function_call",
                "id": "fc_1",
                "call_id": "call_1",
                "name": "quant_deep_scan",
                "arguments": "{}",
            },
        ],
        "instructions": "You are the strategist.",
    }

    _ = [
        event
        async for event in await client.create(
            model="grok-test",
            input=[
                {
                    "type": "function_call_output",
                    "call_id": "call_1",
                    "output": "{}",
                }
            ],
            previous_response_id="resp_before_restart",
            continuation_state=checkpoint,
            stream=True,
        )
    ]

    body = fake_http.stream_calls[0]["body"]
    assert body["store"] is False
    assert "previous_response_id" not in body
    assert body["instructions"] == "You are the strategist."
    assert [item.get("type") for item in body["input"] if isinstance(item, dict)] == [
        None,
        "function_call",
        "function_call_output",
    ]


@pytest.mark.asyncio
async def test_xai_sdk_skips_server_tools_and_maps_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseToolCall,
        ResponseWebSearchAction,
        ResponseWebSearchActivity,
    )
    from vestry.infrastructure.clients.xai_sdk_responses import XAISDKResponsesClient

    final_response = SimpleNamespace(
        id="sdk_resp_2",
        citations=[],
        usage=SimpleNamespace(
            prompt_tokens=1,
            completion_tokens=2,
            reasoning_tokens=3,
            cost_in_usd_ticks=1_585_000,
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
                model="grok-4.3-latest",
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
        ResponseWebSearchActivity(
            item_id="xai_sdk_web_search_sdk_resp_2",
            status="started",
            action=ResponseWebSearchAction(kind="search", queries=("rates",)),
        ),
        ResponseToolCall(
            call_id="client_call",
            tool_name="quant_deep_scan",
            arguments='{"window":"12m"}',
            item_id="xai_sdk_tool_sdk_resp_2_0",
            output_index=0,
        ),
        ResponseWebSearchActivity(
            item_id="xai_sdk_web_search_sdk_resp_2",
            status="completed",
            action=ResponseWebSearchAction(kind="search", queries=("rates",)),
        ),
        ResponseCompleted(
            response_id="sdk_resp_2",
            usage={
                "input_tokens": 1,
                "cached_input_tokens": 0,
                "output_tokens": 2,
                "reasoning_tokens": 3,
            },
            usage_reported=True,
            cost_usd_ticks=1_585_000,
        ),
    ]
    fake_client.chat.create.assert_called_once_with(
        model="grok-4.3-latest",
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
        store_messages=False,
        use_encrypted_content=True,
    )
    fake_chat.append.assert_any_call(("assistant", "Earlier answer."))
    fake_chat.append.assert_any_call(("user", "Continue."))


@pytest.mark.asyncio
async def test_chat_stream_with_tools_maps_responses_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDelta,
        ResponseAssistantMessageDone,
        ResponseAssistantMessageStart,
        ResponseCompleted,
        ResponseToolCall,
    )

    create_calls: list[dict[str, object]] = []

    class _FakeResponsesClient:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        async def create(self, **kwargs: object) -> AsyncGenerator[object, None]:
            create_calls.append(kwargs)

            async def _generator() -> AsyncGenerator[object, None]:
                yield ResponseAssistantMessageStart(
                    item_id="message-1",
                    phase=None,
                    output_index=0,
                )
                yield ResponseAssistantMessageDelta(
                    item_id="message-1",
                    phase=None,
                    text="Runway is ",
                    output_index=0,
                )
                yield ResponseToolCall(
                    call_id="call_1",
                    tool_name="cite_fact",
                    arguments='{"fact_id":"fact_0001"}',
                )
                yield ResponseAssistantMessageDelta(
                    item_id="message-1",
                    phase=None,
                    text="stable.",
                    output_index=0,
                )
                yield ResponseAssistantMessageDone(
                    item_id="message-1",
                    phase=None,
                    text="Runway is stable.",
                    output_index=0,
                )
                yield ResponseCompleted(
                    response_id="resp_2",
                    usage={
                        "input_tokens": 3,
                        "output_tokens": 4,
                        "reasoning_tokens": 1,
                    },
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
    assert [item.text for item in stream_items if hasattr(item, "text")] == [
        "Runway is ",
        "stable.",
    ]
    assert stream_items[1].id == "call_1"
    assert stream_items[1].name == "cite_fact"
    assert stream_items[1].arguments == '{"fact_id":"fact_0001"}'

    assert create_calls[0]["model"] == "xai-test-model"
    assert create_calls[0]["input"] == [
        {"role": "user", "content": "How much runway remains?"}
    ]
    assert create_calls[0]["stream"] is True
    assert create_calls[0]["tools"][0]["name"] == "cite_fact"


@pytest.mark.asyncio
async def test_deepseek_chat_stream_yields_canonical_assistant_deltas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
    )

    create_calls: list[dict[str, object]] = []

    class _FakeDeepSeekResponsesClient:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        async def create(self, **kwargs: object) -> AsyncGenerator[object, None]:
            create_calls.append(kwargs)

            async def _generator() -> AsyncGenerator[object, None]:
                for event in assistant_message_events(
                    "现金跑道",
                    "正在缩短。",
                    item_id="deepseek-message-1",
                    phase=None,
                    output_index=0,
                ):
                    yield event
                yield ResponseCompleted(
                    response_id="deepseek-response-1",
                    usage={
                        "input_tokens": 3,
                        "output_tokens": 4,
                        "reasoning_tokens": 1,
                    },
                )

            return _generator()

    monkeypatch.setattr(settings, "deepseek_api_key", "deepseek-test-key")
    monkeypatch.setattr(settings, "deepseek_model", "deepseek-v4-flash-vision-exp")
    monkeypatch.setattr(
        llm_module,
        "DeepSeekResponsesClient",
        _FakeDeepSeekResponsesClient,
    )

    client = llm_module.AsyncLLMClient(provider="deepseek")
    chunks = [
        chunk
        async for chunk in client.chat_stream(
            messages=[{"role": "user", "content": "分析现金跑道"}],
        )
    ]

    assert chunks == ["现金跑道", "正在缩短。"]
    assert create_calls[0]["stream"] is True
    assert create_calls[0]["model"] == "deepseek-v4-flash-vision-exp"


@pytest.mark.asyncio
async def test_deepseek_chat_stream_with_tools_keeps_canonical_text_and_tool_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseToolCall,
    )

    class _FakeDeepSeekResponsesClient:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        async def create(self, **_kwargs: object) -> AsyncGenerator[object, None]:
            async def _generator() -> AsyncGenerator[object, None]:
                for event in assistant_message_events(
                    "我先核对数据。",
                    item_id="deepseek-message-2",
                ):
                    yield event
                yield ResponseToolCall(
                    call_id="deepseek-call-1",
                    tool_name="quant_get_balance",
                    arguments="{}",
                    item_id="deepseek-tool-1",
                    output_index=1,
                )
                yield ResponseCompleted(
                    response_id="deepseek-response-2",
                    usage={
                        "input_tokens": 3,
                        "output_tokens": 4,
                        "reasoning_tokens": 1,
                    },
                )

            return _generator()

    monkeypatch.setattr(settings, "deepseek_api_key", "deepseek-test-key")
    monkeypatch.setattr(
        llm_module,
        "DeepSeekResponsesClient",
        _FakeDeepSeekResponsesClient,
    )

    client = llm_module.AsyncLLMClient(provider="deepseek")
    events = [
        event
        async for event in client.chat_stream_with_tools(
            messages=[{"role": "user", "content": "分析现金跑道"}],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "quant_get_balance",
                        "description": "Read the current balance.",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ],
        )
    ]

    assert events == [
        llm_module.TextDelta(text="我先核对数据。"),
        llm_module.ToolCallDelta(
            id="deepseek-call-1",
            name="quant_get_balance",
            arguments="{}",
        ),
    ]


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
    assert create_calls[0]["max_output_tokens"] is None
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
    fake_http = _FakeHttpClient(
        post_response=_FakeHttpResponse(
            json_body={"id": "resp_meta", "output": [], "usage": {}}
        )
    )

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
async def test_model_tool_loop_omits_instructions_on_followup_turns() -> None:
    """xAI rejects instructions + previous_response_id together.

    On the first turn instructions must be present; on follow-up turns
    (after tool outputs) they must be omitted because the response chain
    already carries them via previous_response_id.
    """
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseToolCall,
    )
    from vestry.runtime.loop.model_loop import ModelToolLoop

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
                        usage={
                            "input_tokens": 10,
                            "output_tokens": 5,
                            "reasoning_tokens": 0,
                        },
                    )

                return _first_stream()

            async def _second_stream():
                for event in assistant_message_events("Done."):
                    yield event
                yield ResponseCompleted(
                    response_id="resp_2",
                    usage={
                        "input_tokens": 15,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                )

            return _second_stream()

    from vestry.orchestrator.tool_contract import (
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
    )
    from vestry.orchestrator.tool_pool import (
        ToolRegistry,
        compile_tool_execution_snapshot,
    )

    async def _test_tool_handler(
        _args: dict[str, object],
        *,
        call_id: str,
    ) -> object:
        assert call_id == "call_1"
        return {"summary": "ok"}

    tool_registry = compile_tool_execution_snapshot(
        ToolRegistry(
            (
                ToolDef(
                    name="test_tool",
                    input_schema={"type": "object", "properties": {}},
                    handler=_test_tool_handler,
                    description_builder="Run test_tool.",
                    catalog=ToolCatalogSpec(open_input_schema_paths=("$",)),
                    display=ToolDisplaySpec(capability_kind="read"),
                ),
            )
        )
    )

    loop = ModelToolLoop(
        client=_FakeClient(),
        tool_registry=tool_registry,
    )

    events = []
    async for event in loop.run(
        model="grok-test",
        input=[{"role": "user", "content": "hi"}],
        instructions="You are helpful.",
    ):
        events.append(event)

    assert len(create_calls) == 2

    assert create_calls[0].get("instructions") == "You are helpful.", (
        "first turn must include instructions"
    )
    assert create_calls[0].get("previous_response_id") is None, (
        "first turn must not have previous_response_id"
    )

    assert create_calls[1].get("instructions") is None, (
        "follow-up turn must NOT include instructions (xAI rejects the combination)"
    )
    assert create_calls[1].get("previous_response_id") == "resp_1", (
        "follow-up turn must chain via previous_response_id"
    )


@pytest.mark.asyncio
async def test_xai_keeps_reasoning_usage_without_live_reasoning_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDelta,
        ResponseAssistantMessageDone,
        ResponseAssistantMessageStart,
        ResponseCompleted,
    )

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
            "response.output_item.added",
            item=SimpleNamespace(
                id="msg_1",
                type="message",
                role="assistant",
                status="in_progress",
                phase=None,
                content=[],
            ),
            output_index=1,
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
            "response.output_item.done",
            item=_message_item("The answer is 42."),
            output_index=1,
            sequence_number=4,
        ),
        _event(
            "response.completed",
            response=SimpleNamespace(
                id="resp_reason",
                output=[],
                usage=_usage(reasoning_tokens=150),
            ),
            sequence_number=5,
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
        "ResponseAssistantMessageStart",
        "ResponseAssistantMessageDelta",
        "ResponseAssistantMessageDone",
        "ResponseCompleted",
    ]
    assert events[0] == ResponseAssistantMessageStart(
        item_id="msg_1",
        phase=None,
        output_index=1,
    )
    assert events[1] == ResponseAssistantMessageDelta(
        item_id="msg_1",
        phase=None,
        text="The answer is 42.",
        output_index=1,
    )
    assert events[2] == ResponseAssistantMessageDone(
        item_id="msg_1",
        phase=None,
        text="The answer is 42.",
        output_index=1,
    )
    completed = events[3]
    assert isinstance(completed, ResponseCompleted)
    assert completed.usage["reasoning_tokens"] == 150


@pytest.mark.asyncio
async def test_xai_responses_client_hides_reasoning_summary_text_delta_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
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
    assert events[0] == ResponseReasoningUpdate(reasoning_tokens=0)
    assert all(getattr(event, "text", None) != "Let me think" for event in events)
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
                        "summary": [
                            {
                                "type": "summary_text",
                                "text": "provider compaction summary",
                            }
                        ],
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
    completed = events[1]
    assert isinstance(completed, ResponseCompleted)
    assert completed.usage["reasoning_tokens"] == 3
    assert completed.continuation_state is not None
    serialized_checkpoint = json.dumps(completed.continuation_state)
    assert "provider compaction summary" in serialized_checkpoint
    assert "ciphertext" in serialized_checkpoint
