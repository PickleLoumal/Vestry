from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from types import SimpleNamespace

import pytest

from tests.support.responses import assistant_message_events
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseStreamEvent,
)
from vestry.orchestrator.stream_coalescing import coalesce_response_stream


@pytest.mark.asyncio
@pytest.mark.parametrize("window_seconds", [0.0, 2.0])
@pytest.mark.parametrize("channel", ["reasoning", "assistant"])
async def test_buffered_source_flushes_when_window_expires(
    monkeypatch: pytest.MonkeyPatch, window_seconds: float, channel: str
) -> None:
    now = 0.0
    produced = 0
    # Advance the coalescer clock without changing the task scheduler's clock.
    monkeypatch.setattr(
        asyncio, "get_running_loop", lambda: SimpleNamespace(time=lambda: now)
    )

    def delta(text: str) -> ResponseStreamEvent:
        if channel == "reasoning":
            return ResponseReasoningDelta(text=text)
        return ResponseAssistantMessageDelta(
            item_id="answer", phase="final_answer", output_index=0, text=text
        )

    async def source() -> AsyncGenerator[ResponseStreamEvent, None]:
        nonlocal now, produced
        for index in range(10):
            now += 1.0
            produced += 1
            yield delta(str(index))
        yield ResponseCompleted(response_id="resp", usage={})

    stream = coalesce_response_stream(source(), window_seconds=window_seconds)
    try:
        assert await anext(stream) == delta("0")
        second = await anext(stream)
        # A ready provider must not hold the entire response until completion.
        assert produced < 10
        assert second == delta("1" if window_seconds == 0.0 else "123")
        rest = [event async for event in stream]
        assert "0" + second.text + "".join(event.text for event in rest[:-1]) == (
            "0123456789"
        )
        assert all(event == delta(event.text) for event in rest[:-1])
        assert rest[-1] == ResponseCompleted(response_id="resp", usage={})
    finally:
        await stream.aclose()


@pytest.mark.asyncio
async def test_first_delta_is_immediate_and_following_burst_is_coalesced() -> None:
    async def source() -> AsyncGenerator[ResponseStreamEvent, None]:
        yield ResponseReasoningDelta(text="first")
        yield ResponseReasoningDelta(text=" second")
        yield ResponseReasoningDelta(text=" third")
        for event in assistant_message_events("answer", " continues"):
            yield event
        yield ResponseCompleted(response_id="resp", usage={})

    stream = coalesce_response_stream(source(), window_seconds=0.020)
    first = await anext(stream)
    rest = [event async for event in stream]

    assert first == ResponseReasoningDelta(text="first")
    assert rest == [
        ResponseReasoningDelta(text=" second third"),
        *assistant_message_events("answer", " continues"),
        ResponseCompleted(response_id="resp", usage={}),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("after_buffered_delta", [False, True])
async def test_closing_coalescer_settles_reader_and_closes_provider_stream(
    after_buffered_delta: bool,
) -> None:
    closed = asyncio.Event()

    async def source() -> AsyncGenerator[ResponseStreamEvent, None]:
        try:
            yield ResponseReasoningDelta(text="first")
            yield ResponseReasoningDelta(text="second")
            await asyncio.Future()
        finally:
            closed.set()

    provider = source()
    stream = coalesce_response_stream(provider, window_seconds=0.001)
    try:
        assert (await anext(stream)).text == "first"
        if after_buffered_delta:
            assert (await anext(stream)).text == "second"
            assert provider.ag_running
        await stream.aclose()
        assert closed.is_set()
        assert not provider.ag_running
    finally:
        await provider.aclose()
