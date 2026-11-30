"""Low-latency coalescing for normalized provider text streams.

The first delta is yielded immediately.  Only subsequent adjacent deltas for
the same logical channel are merged for a short window, so TTFT is unchanged
while WebSocket, React, and durable-event pressure scale with elapsed time
instead of provider token granularity.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterable
from contextlib import suppress
from dataclasses import replace

from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseReasoningDelta,
    ResponseStreamEvent,
)

DEFAULT_DELTA_COALESCE_SECONDS = 0.020


def _channel(event: ResponseStreamEvent) -> tuple[object, ...] | None:
    if isinstance(event, ResponseReasoningDelta):
        return (ResponseReasoningDelta,)
    if isinstance(event, ResponseAssistantMessageDelta):
        return (
            ResponseAssistantMessageDelta,
            event.item_id,
            event.phase,
            event.output_index,
        )
    return None


def _merge(
    left: ResponseStreamEvent,
    right: ResponseStreamEvent,
) -> ResponseStreamEvent:
    if isinstance(left, ResponseReasoningDelta) and isinstance(
        right, ResponseReasoningDelta
    ):
        return replace(left, text=f"{left.text}{right.text}")
    if isinstance(left, ResponseAssistantMessageDelta) and isinstance(
        right, ResponseAssistantMessageDelta
    ):
        return replace(left, text=f"{left.text}{right.text}")
    raise TypeError("Cannot merge provider events from different channels")


async def coalesce_response_stream(
    stream: AsyncIterable[ResponseStreamEvent],
    *,
    window_seconds: float = DEFAULT_DELTA_COALESCE_SECONDS,
) -> AsyncGenerator[ResponseStreamEvent, None]:
    """Yield first delta immediately, then merge adjacent deltas per window."""

    iterator = stream.__aiter__()
    pending: ResponseStreamEvent | None = None
    deadline = 0.0
    next_task: asyncio.Task[ResponseStreamEvent] | None = None
    try:
        try:
            first = await anext(iterator)
        except StopAsyncIteration:
            return
        yield first

        loop = asyncio.get_running_loop()
        seen_channels = {channel} if (channel := _channel(first)) is not None else set()
        while True:
            if next_task is None:
                next_task = asyncio.create_task(anext(iterator))

            if pending is not None:
                remaining = max(0.0, deadline - loop.time())
                # A ready upstream task must not extend an expired batch.
                if remaining == 0.0:
                    yield pending
                    pending = None
                    continue
                done, _ = await asyncio.wait({next_task}, timeout=remaining)
                if not done:
                    yield pending
                    pending = None
                    continue

            try:
                event = await next_task
            except StopAsyncIteration:
                if pending is not None:
                    yield pending
                return
            finally:
                next_task = None

            channel = _channel(event)
            if channel is None:
                if pending is not None:
                    yield pending
                    pending = None
                yield event
                continue

            if channel not in seen_channels:
                if pending is not None:
                    yield pending
                    pending = None
                seen_channels.add(channel)
                yield event
                continue

            if pending is None:
                pending = event
                deadline = loop.time() + max(0.0, window_seconds)
                continue

            if _channel(pending) == channel:
                pending = _merge(pending, event)
                continue

            yield pending
            # A channel transition is latency-sensitive (for example the first
            # answer delta after reasoning), so publish it immediately.
            pending = None
            yield event
    finally:
        try:
            if next_task is not None:
                if not next_task.done():
                    next_task.cancel()
                with suppress(asyncio.CancelledError, StopAsyncIteration):
                    await next_task
        finally:
            close = getattr(iterator, "aclose", None)
            if close is not None:
                await close()


__all__ = [
    "DEFAULT_DELTA_COALESCE_SECONDS",
    "coalesce_response_stream",
]
