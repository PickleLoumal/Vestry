"""Provider workers cannot monopolize the local runtime and must cancel cleanly."""

import asyncio
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from vestry.presentation.routers import market


def _blocked_process_quote(symbol, directory):
    # Top-level importable worker: exercise actual AnyIO process serialization.
    root = Path(directory)
    (root / f"{symbol}.started").write_text(str(os.getpid()))
    deadline = time.monotonic() + 10
    while not (root / "release").exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    return market.MarketQuote(symbol=symbol, label=symbol, price=100.0)


async def _started(root: Path, count: int):
    async with asyncio.timeout(8):
        while len(list(root.glob("*.started"))) < count:
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_slow_quote_leaves_default_executor_available(monkeypatch, tmp_path):
    monkeypatch.setattr(market, "_fetch_quote_sync", _blocked_process_quote)
    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor(max_workers=1) as executor:
        loop.set_default_executor(executor)
        quote = asyncio.create_task(market._fetch_quote("TEST", str(tmp_path)))
        try:
            await _started(tmp_path, 1)
            assert int((tmp_path / "TEST.started").read_text()) != os.getpid()
            assert (
                await asyncio.wait_for(
                    asyncio.to_thread(lambda: "workspace ready"), timeout=1
                )
                == "workspace ready"
            )
            assert not quote.done()
        finally:
            (tmp_path / "release").touch()
            result = await quote
        assert result.price == 100.0


@pytest.mark.asyncio
async def test_header_quote_fanout_is_bounded_and_keeps_every_result(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(market, "_fetch_quote_sync", _blocked_process_quote)
    tasks = [
        asyncio.create_task(market._fetch_quote(str(i), str(tmp_path)))
        for i in range(10)
    ]
    try:
        await _started(tmp_path, 2)
        assert len(list(tmp_path.glob("*.started"))) == 2
    finally:
        (tmp_path / "release").touch()
        results = await asyncio.gather(*tasks)
    assert len({p.read_text() for p in tmp_path.glob("*.started")}) <= 2
    assert [result.symbol for result in results] == [str(i) for i in range(10)]
    assert all(result.price == 100.0 for result in results)


@pytest.mark.asyncio
async def test_cancelled_quote_reaps_its_worker_and_next_request_still_works(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(market, "_fetch_quote_sync", _blocked_process_quote)
    quote = asyncio.create_task(market._fetch_quote("cancel", str(tmp_path)))
    await _started(tmp_path, 1)
    worker = int((tmp_path / "cancel.started").read_text())
    quote.cancel()
    with pytest.raises(asyncio.CancelledError):
        await quote
    with pytest.raises(ProcessLookupError):
        os.kill(worker, 0)
    (tmp_path / "release").touch()
    result = await market._fetch_quote("next", str(tmp_path))
    assert result.price == 100.0
    assert int((tmp_path / "next.started").read_text()) != worker
