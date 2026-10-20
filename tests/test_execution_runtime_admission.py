"""Preparation failures must be correlated RPC errors, never accepted turns."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.presentation.routers import agents
from vestry.presentation.schemas.ws import TurnStartRequestModel


def start_request():
    return TurnStartRequestModel.model_validate(
        {
            "id": "first",
            "params": {
                "threadId": "thread",
                "input": [{"type": "text", "text": "hello"}],
            },
        }
    )


@pytest.mark.asyncio
async def test_execution_validation_finishes_before_durable_submission(monkeypatch):
    entered = asyncio.Event()
    release = asyncio.Event()
    messages = []

    async def prepare():
        entered.set()
        await release.wait()

    execute = AsyncMock(
        return_value=agents._WsExecution(result={"turn": {"id": "turn"}})
    )
    monkeypatch.setattr(agents, "prepare_execution_runtime", prepare)
    monkeypatch.setattr(agents, "_execute_ws_request", execute)
    task = asyncio.create_task(
        agents._process_ws_request(
            None,
            SimpleNamespace(put=messages.append),
            start_request(),
            actor="owner",
            thread_id="thread",
            workspace_service=None,
        )
    )
    await entered.wait()
    execute.assert_not_awaited()
    assert messages == []
    release.set()
    await task
    execute.assert_awaited_once()
    assert messages == [{"id": "first", "result": {"turn": {"id": "turn"}}}]


@pytest.mark.asyncio
async def test_invalid_execution_contract_never_acknowledges_or_submits(monkeypatch):
    messages = []
    execute = AsyncMock()
    monkeypatch.setattr(
        agents,
        "prepare_execution_runtime",
        AsyncMock(side_effect=ValueError("invalid tool schema")),
    )
    monkeypatch.setattr(agents, "_execute_ws_request", execute)
    await agents._process_ws_request(
        None,
        SimpleNamespace(put=messages.append),
        start_request(),
        actor="owner",
        thread_id="thread",
        workspace_service=None,
    )
    execute.assert_not_awaited()
    assert messages[0]["id"] == "first"
    assert messages[0]["error"]["code"] == -32603
    assert "result" not in messages[0]


@pytest.mark.asyncio
async def test_authenticated_session_read_does_not_wait_for_execution_preparation(
    monkeypatch,
):
    import threading
    from uuid import uuid4

    import httpx
    from fastapi import FastAPI

    from vestry.presentation.dependencies import providers
    from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
    from vestry.runtime.execution_runtime import ExecutionRuntime

    entered = threading.Event()
    release = threading.Event()
    loop = SimpleNamespace(close=AsyncMock())

    def build():
        entered.set()
        assert release.wait(2)
        return loop

    runtime = ExecutionRuntime(build)
    prepare = asyncio.create_task(runtime.prepare())
    assert await asyncio.to_thread(entered.wait, 1)
    owner = CurrentUser(
        id=uuid4(), username="owner", display_name=None, avatar_url=None, is_admin=False
    )
    history = SimpleNamespace(get_session_summaries=AsyncMock(return_value=[]))
    app = FastAPI()
    app.include_router(agents.router, prefix="/agents")
    app.dependency_overrides[get_current_user] = lambda: owner
    app.dependency_overrides[providers.get_session_history_service] = lambda: history
    app.dependency_overrides[providers.get_proposal_service] = lambda: SimpleNamespace(
        get_pending_session_ids=AsyncMock(return_value=set())
    )
    app.dependency_overrides[providers.get_session_read_state_store] = (
        lambda: SimpleNamespace(get_states=AsyncMock(return_value={}))
    )
    monkeypatch.setattr(providers, "get_execution_runtime", lambda: runtime)
    monkeypatch.setattr(
        providers, "get_vestry_loop", lambda: pytest.fail("Read acquired execution")
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await asyncio.wait_for(
                client.get("/agents/sessions"), timeout=0.5
            )
        assert response.status_code == 200
        assert response.json() == []
        assert not runtime.ready
        history.get_session_summaries.assert_awaited_once_with(
            limit=100, user_id=owner.actor, archived=False
        )
    finally:
        release.set()
        await prepare
        await runtime.close()
