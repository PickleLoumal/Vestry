import asyncio
import threading

import pytest

from vestry.runtime.execution_runtime import ExecutionRuntime


@pytest.mark.asyncio
async def test_execution_preparation_is_singleflight_and_one_caller_cannot_cancel_it():
    started = threading.Event()
    release = threading.Event()
    calls = []
    result = object()

    def build():
        calls.append(True)
        started.set()
        assert release.wait(2)
        return result

    runtime = ExecutionRuntime(build)
    first = asyncio.create_task(runtime.prepare())
    second = asyncio.create_task(runtime.prepare())
    await asyncio.to_thread(started.wait, 1)
    assert not runtime.ready
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    release.set()
    assert await second is result
    assert await runtime.prepare() is result
    assert runtime.ready
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_failed_validation_is_shared_and_never_advertises_ready():
    error = ValueError("tool contract invalid")
    calls = []

    def build():
        calls.append(True)
        raise error

    runtime = ExecutionRuntime(build)
    for _ in range(2):
        with pytest.raises(ValueError) as caught:
            await runtime.prepare()
        assert caught.value is error
    assert not runtime.ready
    assert len(calls) == 1
    await runtime.close()


@pytest.mark.asyncio
async def test_shutdown_waits_for_inflight_construction_before_closing_resources():
    release = threading.Event()
    closed = []

    class Loop:
        async def close(self):
            closed.append(True)

    def build():
        assert release.wait(2)
        return Loop()

    runtime = ExecutionRuntime(build)
    waiting = asyncio.create_task(runtime.prepare())
    await asyncio.sleep(0)
    closing = asyncio.create_task(runtime.close())
    await asyncio.sleep(0)
    assert not closing.done()
    release.set()
    await waiting
    await closing
    assert closed == [True]
    with pytest.raises(RuntimeError, match="shutting down"):
        await runtime.prepare()


def test_catalog_preparer_and_read_dependency_share_one_concurrent_construction(
    monkeypatch,
):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from functools import lru_cache

    from vestry.presentation.dependencies import providers

    started = threading.Event()
    release = threading.Event()
    calls = []
    catalog = object()

    @lru_cache(maxsize=1)
    def build():
        calls.append(True)
        started.set()
        assert release.wait(2)
        return catalog

    monkeypatch.setattr(providers, "_build_tool_definition_registry", build)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(providers.get_tool_definition_registry)
        assert started.wait(1)
        second = pool.submit(providers.get_tool_definition_registry)
        try:
            with pytest.raises(TimeoutError):
                second.result(timeout=0.05)
            assert len(calls) == 1
        finally:
            release.set()
        assert first.result() is catalog
        assert second.result() is catalog
        assert len(calls) == 1
