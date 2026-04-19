"""PR B — PATCH /admin/memory/curated/{id}.

Edits MUST go through ``curated.supersede`` (insert new row + chain
``superseded_by``), never UPDATE in place. Cross-user / unknown id
lookups return 404. Bad bodies return 422.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.infrastructure.rag.models import CuratedMemory
from vestry.presentation.routers import admin


@pytest.fixture(autouse=True)
def _bearer_token(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "test-admin-token")
    monkeypatch.setattr(admin._settings, "use_curated_memory", True, raising=False)


_HEADERS = {
    "Authorization": "Bearer test-admin-token",
    "X-Vestry-Admin": "1",
}


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(admin.router)
    return app


def _row(**overrides) -> CuratedMemory:
    base = dict(
        id=uuid4(),
        user_id="u-1",
        memory_type="playbook",
        title="Old",
        body="Old body",
        source="agent_inline",
        source_session_id=None,
        confidence=0.7,
        superseded_by=None,
        last_referenced_at=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    base.update(overrides)
    return CuratedMemory(**base)


def _patch(monkeypatch, *, curated, memory) -> None:
    from vestry.presentation.dependencies import providers

    monkeypatch.setattr(
        providers, "get_curated_memory_service", lambda: curated, raising=False
    )
    monkeypatch.setattr(
        providers, "get_memory_service", lambda: memory, raising=False
    )


def test_patch_inserts_new_row_via_supersede(monkeypatch) -> None:
    old = _row()
    new = _row(id=uuid4(), title="New", body="New body")
    curated = MagicMock()
    curated.fetch_by_ids = AsyncMock(return_value=[old])
    curated.supersede = AsyncMock(return_value=new)
    _patch(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="u-1"))

    client = TestClient(_app())
    response = client.patch(
        f"/admin/memory/curated/{old.id}?user_id=u-1",
        headers=_HEADERS,
        json={"new_title": "New", "new_body": "New body"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["old_id"] == str(old.id)
    assert body["new"]["title"] == "New"
    assert body["new"]["body"] == "New body"

    kwargs = curated.supersede.await_args.kwargs
    assert kwargs["old_id"] == old.id
    assert kwargs["user_id"] == "u-1"
    assert kwargs["source"] == "user_edit"
    assert kwargs["new_title"] == "New"
    assert kwargs["new_body"] == "New body"


def test_patch_unknown_id_returns_404(monkeypatch) -> None:
    curated = MagicMock()
    curated.fetch_by_ids = AsyncMock(return_value=[])
    curated.supersede = AsyncMock()
    _patch(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="u-1"))

    client = TestClient(_app())
    response = client.patch(
        f"/admin/memory/curated/{uuid4()}?user_id=u-1",
        headers=_HEADERS,
        json={"new_title": "T", "new_body": "B"},
    )

    assert response.status_code == 404
    curated.supersede.assert_not_awaited()


def test_patch_lookup_error_from_service_returns_404(monkeypatch) -> None:
    """``fetch_by_ids`` may surface the row, but supersede races a
    delete and raises ``LookupError``. Surface it as 404."""
    old = _row()
    curated = MagicMock()
    curated.fetch_by_ids = AsyncMock(return_value=[old])
    curated.supersede = AsyncMock(side_effect=LookupError("gone"))
    _patch(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="u-1"))

    client = TestClient(_app())
    response = client.patch(
        f"/admin/memory/curated/{old.id}?user_id=u-1",
        headers=_HEADERS,
        json={"new_title": "T", "new_body": "B"},
    )

    assert response.status_code == 404


def test_patch_requires_title_and_body(monkeypatch) -> None:
    _patch(monkeypatch, curated=MagicMock(), memory=MagicMock(_default_user_id="u-1"))
    client = TestClient(_app())

    response = client.patch(
        f"/admin/memory/curated/{uuid4()}",
        headers=_HEADERS,
        json={"new_title": ""},
    )
    assert response.status_code == 422


def test_patch_keeps_existing_confidence_when_omitted(monkeypatch) -> None:
    old = _row(confidence=0.42)
    new = _row(id=uuid4(), confidence=0.42, title="New", body="New body")
    curated = MagicMock()
    curated.fetch_by_ids = AsyncMock(return_value=[old])
    curated.supersede = AsyncMock(return_value=new)
    _patch(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="u-1"))

    client = TestClient(_app())
    response = client.patch(
        f"/admin/memory/curated/{old.id}",
        headers=_HEADERS,
        json={"new_title": "New", "new_body": "New body"},
    )

    assert response.status_code == 200
    assert curated.supersede.await_args.kwargs["confidence"] == 0.42
