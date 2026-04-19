"""PR B — GET /admin/memory/curated/{id}/history.

Walks the supersede chain in both directions and returns the rows
ordered by ``created_at ASC`` (oldest first).
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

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


def _row_dict(*, mid, title, created_at, superseded_by=None):
    return {
        "id": mid,
        "user_id": "u-1",
        "memory_type": "playbook",
        "title": title,
        "body": f"body-{title}",
        "source": "user_edit",
        "source_session_id": None,
        "confidence": 0.7,
        "superseded_by": superseded_by,
        "last_referenced_at": None,
        "created_at": created_at,
        "updated_at": created_at,
    }


def _memory_with(*, anchor, chain_rows: list[dict]) -> MagicMock:
    """Memory mock returning ``anchor`` from ``fetchrow`` and ``chain_rows``
    from ``fetch``."""
    conn = MagicMock()
    conn.fetchrow = AsyncMock(return_value=anchor)
    conn.fetch = AsyncMock(return_value=chain_rows)

    @asynccontextmanager
    async def _ctx():
        yield conn

    memory = MagicMock(_default_user_id="u-1")
    memory._connection = _ctx
    return memory


def test_history_returns_chain_in_order(monkeypatch) -> None:
    base = datetime(2026, 4, 1, tzinfo=timezone.utc)
    id_v1, id_v2, id_v3 = uuid4(), uuid4(), uuid4()
    rows = [
        _row_dict(mid=id_v1, title="v1", created_at=base, superseded_by=id_v2),
        _row_dict(
            mid=id_v2,
            title="v2",
            created_at=base + timedelta(hours=1),
            superseded_by=id_v3,
        ),
        _row_dict(mid=id_v3, title="v3", created_at=base + timedelta(hours=2)),
    ]
    _patch(
        monkeypatch,
        curated=MagicMock(),
        memory=_memory_with(anchor={"?column?": 1}, chain_rows=rows),
    )

    client = TestClient(_app())
    response = client.get(
        f"/admin/memory/curated/{id_v2}/history?user_id=u-1",
        headers=_HEADERS,
    )

    assert response.status_code == 200, response.text
    chain = response.json()["chain"]
    assert [item["title"] for item in chain] == ["v1", "v2", "v3"]


def test_history_404_when_anchor_missing(monkeypatch) -> None:
    _patch(
        monkeypatch,
        curated=MagicMock(),
        memory=_memory_with(anchor=None, chain_rows=[]),
    )

    client = TestClient(_app())
    response = client.get(
        f"/admin/memory/curated/{uuid4()}/history?user_id=u-1",
        headers=_HEADERS,
    )

    assert response.status_code == 404
