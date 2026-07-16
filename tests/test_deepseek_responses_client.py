from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import openai
import pytest

from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningUpdate,
    ResponseToolCall,
)


class _FakeChunkStream:
    def __init__(self, chunks: list[object]) -> None:
        self._chunks = chunks

    def __aiter__(self):
        return self

    async def __anext__(self) -> object:
        if not self._chunks:
            raise StopAsyncIteration
        return self._chunks.pop(0)


class _FakeCompletions:
    def __init__(self, chunks: list[object]) -> None:
        self._chunks = chunks
        self.requests: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> _FakeChunkStream:
        self.requests.append(copy.deepcopy(kwargs))
        return _FakeChunkStream(list(self._chunks))


class _FakeAsyncOpenAI:
    def __init__(self, chunks: list[object]) -> None:
        self.chat = SimpleNamespace(completions=_FakeCompletions(chunks))

    async def close(self) -> None:
        return None


def _chunk(
    *,
    content: str | None = None,
    reasoning: str | None = None,
    tool_calls: list[object] | None = None,
) -> object:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(
                    content=content,
                    reasoning_content=reasoning,
                    tool_calls=tool_calls or [],
                ),
                finish_reason=None,
            )
        ],
        usage=None,
    )


@pytest.mark.asyncio
async def test_deepseek_stream_assigns_typed_commentary_without_exposing_reasoning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool_call = SimpleNamespace(
        index=0,
        id="call_deepseek_1",
        function=SimpleNamespace(name="lookup", arguments='{"x":1}'),
    )
    fake_client = _FakeAsyncOpenAI(
        [
            _chunk(reasoning="private reasoning"),
            _chunk(content="I will inspect the ledger."),
            _chunk(tool_calls=[tool_call]),
        ]
    )
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **_kwargs: fake_client)

    client = DeepSeekResponsesClient(api_key="test-key")
    events = [
        event
        async for event in await client.create(
            model="deepseek-chat",
            input=[{"role": "user", "content": "Analyze my finances."}],
            tools=[
                {
                    "type": "function",
                    "name": "lookup",
                    "parameters": {"type": "object", "properties": {}},
                }
            ],
            stream=True,
        )
    ]

    assert any(isinstance(event, ResponseReasoningUpdate) for event in events)
    assert all(getattr(event, "text", None) != "private reasoning" for event in events)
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
    start, delta, emitted_tool_call, done = output_events
    assert isinstance(start, ResponseAssistantMessageStart)
    assert isinstance(delta, ResponseAssistantMessageDelta)
    assert isinstance(emitted_tool_call, ResponseToolCall)
    assert isinstance(done, ResponseAssistantMessageDone)
    assert start.item_id == delta.item_id == done.item_id
    assert start.phase == delta.phase == done.phase == "commentary"
    assert start.output_index == delta.output_index == done.output_index == 0
    assert delta.text == done.text == "I will inspect the ledger."
    assert emitted_tool_call.call_id == "call_deepseek_1"
    assert emitted_tool_call.item_id
    assert emitted_tool_call.item_id != emitted_tool_call.call_id
    assert emitted_tool_call.output_index == 1
    assert all(
        getattr(event, "text", None) != "private reasoning"
        for event in output_events
    )


@pytest.mark.asyncio
async def test_deepseek_fresh_client_resumes_without_reasoning_content_in_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private_reasoning = "raw private DeepSeek reasoning"
    tool_call = SimpleNamespace(
        index=0,
        id="call_deepseek_cold_1",
        function=SimpleNamespace(name="lookup", arguments='{"x":1}'),
    )
    first_sdk_client = _FakeAsyncOpenAI(
        [
            _chunk(reasoning=private_reasoning),
            _chunk(content="I will inspect the ledger."),
            _chunk(tool_calls=[tool_call]),
        ]
    )
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **_kwargs: first_sdk_client)
    first_client = DeepSeekResponsesClient(api_key="test-key")

    first_events = [
        event
        async for event in await first_client.create(
            model="deepseek-chat",
            input=[{"role": "user", "content": "Inspect my ledger."}],
            tools=[
                {
                    "type": "function",
                    "name": "lookup",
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
    assert all(
        getattr(event, "text", None) != private_reasoning for event in first_events
    )
    checkpoint = first_completed.continuation_state

    assert checkpoint is not None
    serialized_checkpoint = json.dumps(checkpoint, ensure_ascii=False)
    assert "reasoning_content" not in serialized_checkpoint
    assert private_reasoning not in serialized_checkpoint
    assert checkpoint["messages"][-1] == {
        "role": "assistant",
        "content": "I will inspect the ledger.",
        "tool_calls": [
            {
                "id": "call_deepseek_cold_1",
                "type": "function",
                "function": {"name": "lookup", "arguments": '{"x":1}'},
            }
        ],
    }

    resumed_sdk_client = _FakeAsyncOpenAI([_chunk(content="Done.")])
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **_kwargs: resumed_sdk_client)
    resumed_client = DeepSeekResponsesClient(api_key="test-key")

    resumed_events = [
        event
        async for event in await resumed_client.create(
            model="deepseek-chat",
            input=[
                {
                    "type": "function_call_output",
                    "call_id": "call_deepseek_cold_1",
                    "output": '{"result":"ok"}',
                }
            ],
            previous_response_id=first_completed.response_id,
            continuation_state=checkpoint,
            stream=True,
        )
    ]

    resumed_request = resumed_sdk_client.chat.completions.requests[0]
    assert resumed_request["messages"][-2:] == [
        checkpoint["messages"][-1],
        {
            "role": "tool",
            "tool_call_id": "call_deepseek_cold_1",
            "content": '{"result":"ok"}',
        },
    ]
    resumed_completed = next(
        event for event in resumed_events if isinstance(event, ResponseCompleted)
    )
    assert resumed_completed.continuation_state is not None
    assert "reasoning_content" not in json.dumps(
        resumed_completed.continuation_state,
        ensure_ascii=False,
    )
