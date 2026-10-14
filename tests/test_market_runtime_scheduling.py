"""Slow header quotes must not queue command preparation behind provider I/O."""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from vestry.presentation.routers import market


@pytest.mark.asyncio
async def test_slow_quote_leaves_default_executor_available(monkeypatch):
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()

    def slow_quote(symbol, label):
        loop.call_soon_threadsafe(started.set)
        release.wait(timeout=5)
        return market.MarketQuote(symbol=symbol, label=label, price=100.0)

    monkeypatch.setattr(market, "_fetch_quote_sync", slow_quote)
    with ThreadPoolExecutor(max_workers=1) as default_executor:
        loop.set_default_executor(default_executor)
        quote = asyncio.create_task(market._fetch_quote("TEST", "Test"))
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            # Workspace preparation uses asyncio.to_thread. It must complete
            # while the external quote is still blocked, not after it returns.
            assert await asyncio.wait_for(
                asyncio.to_thread(lambda: "workspace ready"), timeout=1
            ) == "workspace ready"
            assert not quote.done()
        finally:
            release.set()
            result = await quote
        assert result.price == 100.0
