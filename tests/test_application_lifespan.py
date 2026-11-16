"""Exercise the router lifespan, including failure before its startup yield."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.desktop.lifecycle import admission
from vestry.presentation import app as app_module
from vestry.presentation.dependencies import providers
from vestry.prompts import lifecycle as prompts

_close_runtime = providers.close_vestry_runtime


@pytest.fixture(autouse=True)
def isolated_owners(monkeypatch):
    monkeypatch.setattr(admission, "deadline", 0.0)
    monkeypatch.setattr(admission, "shutdown_failed", False)
    monkeypatch.setattr(app_module.settings, "runtime_mode", "server")
    monkeypatch.setattr(providers, "close_vestry_runtime", AsyncMock())
    monkeypatch.setattr(providers, "get_app_update_bus", lambda: None)
    monkeypatch.setattr(app_module, "close_ledger_engine", AsyncMock())
    for path in (
        "vestry.plugins.platform.runtime.close_plugin_platform",
        "vestry.plugins.gmail.runtime.close_gmail_logins",
        "vestry.runtime.chatgpt_auth.close_login_attempts",
    ):
        monkeypatch.setattr(path, AsyncMock())


@pytest.mark.parametrize("public", [False, True])
async def test_failed_startup_releases_prompt_and_ledger_once(monkeypatch, public):
    closed = asyncio.Event()

    async def prompt_worker():
        try:
            await asyncio.Event().wait()
        finally:
            closed.set()

    async def start_prompts(app, _settings):
        app.state.prompt_sync_task = asyncio.create_task(prompt_worker())
        await asyncio.sleep(0)

    monkeypatch.setattr(prompts, "start_prompt_sync", start_prompts)
    failure = AsyncMock(side_effect=RuntimeError("startup unavailable"))
    if public:
        monkeypatch.setattr(app_module.settings, "runtime_mode", "public_site")
        monkeypatch.setattr(app_module, "initialize_ledger_engine", failure)
    else:
        monkeypatch.setattr(app_module, "_start_services", failure)
    app = app_module.create_app()
    assert app.router.on_startup == app.router.on_shutdown == []
    with pytest.raises(RuntimeError, match="startup unavailable"):
        async with app.router.lifespan_context(app):
            pytest.fail("Failed startup must not admit requests")
    assert closed.is_set()
    app_module.close_ledger_engine.assert_awaited_once()
    assert not app.state.startup_complete
    assert not app.state.runtime_schema_ok
    assert providers.close_vestry_runtime.await_count == (0 if public else 1)


async def test_prompt_producers_cancel_together_before_joining():
    receipt_stopping, sync_stopping = asyncio.Event(), asyncio.Event()

    async def worker(own, other):
        try:
            await asyncio.Event().wait()
        finally:
            own.set()
            await other.wait()

    receipt = asyncio.create_task(worker(receipt_stopping, sync_stopping))
    sync = asyncio.create_task(worker(sync_stopping, receipt_stopping))
    app = SimpleNamespace(
        state=SimpleNamespace(
            prompt_receipt_task=receipt,
            prompt_sync_task=sync,
        )
    )
    await asyncio.sleep(0)
    await asyncio.wait_for(prompts.stop_prompt_sync(app), 1)
    assert receipt.cancelled() and sync.cancelled()
    assert app.state.prompt_receipt_task is app.state.prompt_sync_task is None


async def test_slow_prompt_shutdown_obeys_application_deadline(monkeypatch):
    stopping, finished = asyncio.Event(), asyncio.Event()

    async def prompt_worker():
        try:
            await asyncio.Event().wait()
        finally:
            stopping.set()
            try:
                await asyncio.Event().wait()
            finally:
                finished.set()

    async def start_prompts(app, _settings):
        app.state.prompt_receipt_task = asyncio.create_task(prompt_worker())
        await asyncio.sleep(0)

    monkeypatch.setattr(prompts, "start_prompt_sync", start_prompts)
    monkeypatch.setattr(app_module, "_start_services", AsyncMock())
    app = app_module.create_app()
    async with asyncio.timeout(1):
        async with app.router.lifespan_context(app):
            admission.deadline = time.monotonic() + 3.05
    assert stopping.is_set() and finished.is_set()
    assert admission.shutdown_failed
    # A slow prompt must not skip all the other owners, as the old single
    # timeout around the complete shutdown sequence did.
    providers.close_vestry_runtime.assert_awaited_once()
    app_module.close_ledger_engine.assert_awaited_once()


async def test_outer_cancellation_is_not_swallowed_by_prompt_child_join():
    stopping = asyncio.Event()

    async def child():
        try:
            await asyncio.Event().wait()
        finally:
            stopping.set()
            await asyncio.Event().wait()

    worker = asyncio.create_task(child())
    await asyncio.sleep(0)
    app = SimpleNamespace(state=SimpleNamespace(prompt_receipt_task=worker))
    owner = asyncio.create_task(prompts.stop_prompt_sync(app))
    await stopping.wait()
    owner.cancel()
    with pytest.raises(asyncio.CancelledError):
        await owner
    assert worker.cancelled()


async def test_shutdown_never_constructs_unacquired_runtime_owners(monkeypatch):
    from functools import lru_cache

    @lru_cache
    def absent():
        raise AssertionError("shutdown constructed a service")

    for name in (
        "get_memories",
        "get_execution_runtime",
        "get_typesafe_client",
        "get_analysis_workspace_service",
    ):
        monkeypatch.setattr(providers, name, absent)
    await _close_runtime()
