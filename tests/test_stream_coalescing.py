from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest

from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseStreamEvent,
    ResponseTextDelta,
)
from vestry.orchestrator.stream_coalescing import coalesce_response_stream


@pytest.mark.asyncio
async def test_first_delta_is_immediate_and_following_burst_is_coalesced() -> None:
    async def source() -> AsyncGenerator[ResponseStreamEvent, None]:
        yield ResponseReasoningDelta(text="first")
        yield ResponseReasoningDelta(text=" second")
        yield ResponseReasoningDelta(text=" third")
        yield ResponseTextDelta(text="answer")
        yield ResponseTextDelta(text=" continues")
        yield ResponseCompleted(response_id="resp", usage={}, sources=[])

    stream = coalesce_response_stream(source(), window_seconds=0.020)
    first = await anext(stream)
    rest = [event async for event in stream]

    assert first == ResponseReasoningDelta(text="first")
    assert rest == [
        ResponseReasoningDelta(text=" second third"),
        ResponseTextDelta(text="answer"),
        ResponseTextDelta(text=" continues"),
        ResponseCompleted(response_id="resp", usage={}, sources=[]),
    ]
