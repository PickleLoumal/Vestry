from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import suppress

import pytest

from vestry.infrastructure.clients.responses_types import (
    ResponseReasoningDelta,
    ResponseStreamEvent,
    ResponseWebSearchActivity,
)
from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeReasoningDelta


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["close", "cancel", "invalid_event"])
async def test_model_loop_owns_provider_until_cleanup_finishes(stop: str) -> None:
    waiting = asyncio.Event()
    closed = asyncio.Event()
    initial_tasks = asyncio.all_tasks()

    class Client:
        async def create(
            self, **_kwargs: object
        ) -> AsyncGenerator[ResponseStreamEvent, None]:
            async def source() -> AsyncGenerator[ResponseStreamEvent, None]:
                try:
                    yield ResponseReasoningDelta(text="first")
                    if stop == "invalid_event":
                        yield ResponseWebSearchActivity(
                            item_id="unexpected", status="started"
                        )
                    waiting.set()
                    await asyncio.Future()
                finally:
                    # Closing must await cleanup, not just request cancellation.
                    await asyncio.sleep(0)
                    closed.set()

            return source()

    stream = ModelToolLoop(client=Client()).run(
        model="test-model", input=[{"role": "user", "content": "hello"}]
    )
    reader: asyncio.Task[object] | None = None
    try:
        async for event in stream:
            if isinstance(event, RuntimeReasoningDelta):
                break
        await asyncio.wait_for(waiting.wait(), timeout=1)
        if stop == "close":
            await stream.aclose()
        elif stop == "cancel":
            reader = asyncio.create_task(anext(stream))
            await asyncio.sleep(0)
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader
        else:
            with pytest.raises(RuntimeError, match="native web search"):
                await anext(stream)
        assert closed.is_set(), "model loop returned before its provider stream closed"
        assert asyncio.all_tasks() <= initial_tasks, "provider reader is still running"
    finally:
        if reader is not None and not reader.done():
            reader.cancel()
            with suppress(asyncio.CancelledError):
                await reader
        await stream.aclose()
        # Reclaim old-code leaks so a failing regression does not pollute others.
        leaked = asyncio.all_tasks() - initial_tasks
        for task in leaked:
            task.cancel()
        await asyncio.gather(*leaked, return_exceptions=True)
