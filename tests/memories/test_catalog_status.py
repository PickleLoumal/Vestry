"""Catalog status follows persisted work across startup and reconnects."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from vestry.memories.config import MemoryConfig
from vestry.memories.service import Memories
from vestry.memories.wiki import WikiOrganization
from vestry.presentation.dependencies import get_current_user, providers
from vestry.presentation.routers.memory import router


@pytest.fixture
def service(tmp_path, monkeypatch):
    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    monkeypatch.setattr(providers, "get_memories", lambda: service)
    return service


async def catalog():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="actor")
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/memory/knowledge")
        assert response.status_code == 200
        return response.json()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stage", "expected"),
    [
        ("queued", "waiting"),
        ("preparing", "updating"),
        ("organizing", "updating"),
        ("reviewing", "updating"),
        ("publishing", "updating"),
        ("failed", "failed"),
        ("cancelled", "failed"),
        ("completed", "empty"),
    ],
)
async def test_catalog_distinguishes_waiting_active_and_terminal(
    service, stage, expected
):
    service._organizations["actor"] = WikiOrganization(id="test", stage=stage)
    assert (await catalog())["state"] == expected


@pytest.mark.asyncio
async def test_reopened_app_reads_pending_work_without_reporting_active_update(service):
    store = service.store("actor")
    store.enqueue_consolidation()
    assert service.organization("actor") is None
    assert (await catalog())["state"] == "waiting"
    claim = store.claim_phase2("worker")
    assert (await catalog())["state"] == "updating"
    store.release_job("memory_consolidate_global", "global", claim.ownership_token)
    assert (await catalog())["state"] == "waiting"
    claim = store.claim_phase2("worker")
    store.fail_phase2(claim.ownership_token, "provider unavailable")
    assert (await catalog())["state"] == "failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("completed_organization", [False, True])
async def test_repeated_online_checks_with_no_new_content_stay_silent(
    service, monkeypatch, completed_organization
):
    history = SimpleNamespace(enabled_threads=AsyncMock(return_value={}))
    monkeypatch.setattr(service, "history", lambda _: history)
    consolidate = AsyncMock(side_effect=AssertionError("No work to organize"))
    monkeypatch.setattr(service, "consolidate", consolidate)
    store = service.store("actor")
    claim = store.claim_stage1("empty", "worker", 1, max_running_jobs=1)
    store.finish_stage1("empty", claim.ownership_token, 1, summary="", slug="empty")
    if completed_organization:
        claim = store.claim_phase2("worker")
        assert store.finish_phase2(claim.ownership_token, 1, [])
    for _ in range(2):
        await service.set_online("actor", True)
        await asyncio.wait_for(service._tasks[("actor", "maintenance")], 5)
        await asyncio.sleep(0)
        assert (await catalog())["state"] == "empty"
        assert service.organization("actor") is None
    consolidate.assert_not_awaited()
