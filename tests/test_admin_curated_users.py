"""PR B — GET /admin/memory/users.

Returns one row per active user, joined with the consolidation log so
the UI can show "last dreamed at" next to the user combobox.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.routers import admin


@pytest.fixture(autouse=True)
def _bearer_token(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "test-admin-token")
    monkeypatch.setattr(admin._settings, "use_curated_memory", True, raising=False)


_HEADERS = {"Authorization": "Bearer test-admin-token"}


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(admin.router)
    return app


def _patch(monkeypatch, *, curated, memory) -> None:
    from vestry.presentation.dependencies import providers

    monkeypatch.setattr(
        providers, "get_curated_memory_service", lambda: curated, raising=False
    )
    monkeypatch.setattr(
        providers, "get_memory_service", lambda: memory, raising=False
    )


def _memory_with_rows(rows: list[dict]) -> MagicMock:
    """Build a memory mock whose ``_connection()`` ctx yields a conn
    that returns ``rows`` from ``conn.fetch(...)``."""
    conn = MagicMock()
    conn.fetch = AsyncMock(return_value=rows)

    @asynccontextmanager
    async def _ctx():
        yield conn

    memory = MagicMock(_default_user_id="default")
    memory._connection = _ctx
    return memory


def test_users_returns_count_and_last_consolidated(monkeypatch) -> None:
    last = datetime(2026, 4, 1, tzinfo=timezone.utc)
    rows = [
        {"user_id": "u-1", "count": 7, "last_consolidated_at": last},
        {"user_id": "u-2", "count": 3, "last_consolidated_at": None},
    ]
    _patch(
        monkeypatch,
        curated=MagicMock(),
        memory=_memory_with_rows(rows),
    )

    client = TestClient(_app())
    response = client.get("/admin/memory/users", headers=_HEADERS)

    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["users"]) == 2
    by_user = {u["user_id"]: u for u in body["users"]}
    assert by_user["u-1"]["count"] == 7
    assert by_user["u-1"]["last_consolidated_at"].startswith("2026-04-01")
    assert by_user["u-2"]["last_consolidated_at"] is None
