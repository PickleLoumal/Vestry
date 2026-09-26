from __future__ import annotations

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
