from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator

import pytest

from tests.support.responses import assistant_message_events
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseStreamEvent,
)
from vestry.orchestrator.stream_coalescing import coalesce_response_stream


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
async def test_public_summary_parts_never_coalesce_with_one_another_or_private_text():
    parts = [
        ResponseReasoningDelta("internal"),
        ResponseReasoningDelta("first", summary_index=0),
        ResponseReasoningDelta("A", summary_index=0),
        ResponseReasoningDelta("second", summary_index=1),
        ResponseReasoningDelta("internal again"),
        ResponseReasoningDelta("B", summary_index=0),
    ]

    async def source():
        for part in parts:
            yield part

    received = [event async for event in coalesce_response_stream(source())]
    assert received == parts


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


@pytest.mark.asyncio
async def test_expired_window_yields_buffer_before_another_ready_delta():
    async def ready():
        for text in ("first", "second", "third"):
            yield ResponseReasoningDelta(text=text)

    assert [
        event.text
        async for event in coalesce_response_stream(ready(), window_seconds=0)
    ] == ["first", "second", "third"]
