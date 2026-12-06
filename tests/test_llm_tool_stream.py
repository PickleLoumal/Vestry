from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import vestry.infrastructure.clients.llm as llm_module
from tests.support.responses import assistant_message_events
from vestry.config import settings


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
                name="financial_health",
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
            name="financial_health",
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
            tools=[{"type": "function", "function": {"name": "financial_health"}}],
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
        tool_name="financial_health",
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
                name="financial_health",
                arguments="{}",
            ),
            output_index=1,
            sequence_number=3,
        ),
        _event(
            "response.function_call_arguments.done",
            item_id="fc_without_phase",
            output_index=1,
            name="financial_health",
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
            tool_name="financial_health",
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
                "name": "financial_health",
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
async def test_chat_uses_responses_api_non_stream_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_calls: list[dict[str, object]] = []

    class _FakeResponsesClient:
        enabled = True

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
    monkeypatch.setattr(
        "vestry.infrastructure.clients.xai_responses.XAIResponsesClient",
        _FakeResponsesClient,
    )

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
async def test_xai_responses_client_streams_only_public_summary_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseReasoningDelta,
        ResponseReasoningUpdate,
    )

    stream_events = [
        _event(
            "response.reasoning_text.delta",
            item_id="rs_1",
            output_index=0,
            delta="private reasoning",
        ),
        _event(
            "response.reasoning_summary_text.delta",
            item_id="rs_1",
            output_index=0,
            summary_index=0,
            delta="Comparing sources.",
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

    assert events[:-1] == [
        ResponseReasoningUpdate(reasoning_tokens=0),
        ResponseReasoningDelta(text="Comparing sources.", summary_index=0),
    ]
    assert isinstance(events[-1], ResponseCompleted)


@pytest.mark.asyncio
async def test_xai_responses_client_yields_reasoning_update_for_generic_reasoning_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.infrastructure.clients.xai_responses as responses_module
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseReasoningDelta,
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

    assert events[:-1] == [
        ResponseReasoningUpdate(reasoning_tokens=0),
        ResponseReasoningDelta(text="provider compaction summary", summary_index=0),
    ]
    completed = events[-1]
    assert isinstance(completed, ResponseCompleted)
    assert completed.usage["reasoning_tokens"] == 3
    assert completed.continuation_state is not None
    serialized_checkpoint = json.dumps(completed.continuation_state)
    assert "provider compaction summary" in serialized_checkpoint
    assert "ciphertext" in serialized_checkpoint
