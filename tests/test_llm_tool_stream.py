from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

import vestry.infrastructure.clients.llm as llm_module
from vestry.config import settings


def _chunk(*, content: str | None = None, tool_calls: list[object] | None = None) -> object:
    delta = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])


def _tool_call(
    *,
    index: int,
    tool_call_id: str | None = None,
    name: str | None = None,
    arguments: str | None = None,
) -> object:
    return SimpleNamespace(
        index=index,
        id=tool_call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


class _FakeStream:
    def __init__(self, chunks: list[object]) -> None:
        self._chunks = chunks
        self._index = 0

    def __aiter__(self) -> _FakeStream:
        return self

    async def __anext__(self) -> object:
        if self._index >= len(self._chunks):
            raise StopAsyncIteration
        chunk = self._chunks[self._index]
        self._index += 1
        return chunk


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "api_key_attr", "model_attr", "expected_base_url"),
    [
        ("xai", "xai_api_key", "xai_model", "https://api.x.ai/v1"),
        ("gemini", "gemini_api_key", "gemini_model", "https://generativelanguage.googleapis.com/v1beta/openai/"),
    ],
)
async def test_chat_stream_with_tools_yields_text_and_completed_tool_calls(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    api_key_attr: str,
    model_attr: str,
    expected_base_url: str,
) -> None:
    init_calls: list[dict[str, object]] = []
    create_calls: list[dict[str, object]] = []
    chunks = [
        _chunk(content="Runway is "),
        _chunk(
            tool_calls=[
                _tool_call(
                    index=0,
                    tool_call_id="call_1",
                    name="cite_fact",
                    arguments='{"fact_id":"fact_0001"',
                )
            ]
        ),
        _chunk(tool_calls=[_tool_call(index=0, arguments="}")]),
        _chunk(content="."),
    ]

    class _FakeAsyncOpenAI:
        def __init__(self, *, api_key: str | None, base_url: str) -> None:
            init_calls.append({"api_key": api_key, "base_url": base_url})
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=self._create),
            )

        async def _create(self, **kwargs: object) -> _FakeStream:
            create_calls.append(kwargs)
            return _FakeStream(chunks)

    monkeypatch.setattr(settings, "xai_api_key", None)
    monkeypatch.setattr(settings, "grok_api_key", None)
    monkeypatch.setattr(settings, "gemini_api_key", None)
    monkeypatch.setattr(settings, "xai_model", "xai-test-model")
    monkeypatch.setattr(settings, "gemini_model", "gemini-test-model")
    monkeypatch.setattr(settings, api_key_attr, f"{provider}-test-key")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(AsyncOpenAI=_FakeAsyncOpenAI))

    client = llm_module.AsyncLLMClient(provider=provider)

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
        ".",
    ]
    assert getattr(stream_items[1], "id") == "call_1"
    assert getattr(stream_items[1], "name") == "cite_fact"
    assert getattr(stream_items[1], "arguments") == '{"fact_id":"fact_0001"}'

    assert init_calls == [
        {
            "api_key": f"{provider}-test-key",
            "base_url": expected_base_url,
        }
    ]
    assert create_calls[0]["model"] == getattr(settings, model_attr)
    assert create_calls[0]["messages"] == [
        {"role": "user", "content": "How much runway remains?"}
    ]
    assert create_calls[0]["stream"] is True
    assert create_calls[0]["tools"][0]["function"]["name"] == "cite_fact"
