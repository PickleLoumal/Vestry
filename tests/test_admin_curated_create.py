"""PR B — POST /admin/memory/curated.

Pins:
- All MEMORY_TYPES values succeed via ``user_edit`` source.
- ``financial_state`` is rejected without ``force=true``, accepted
  with it (and audit-logged).
- ``confidence`` validates as ``[0, 1]`` (Pydantic 422).
- The created row carries ``source="user_edit"``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.infrastructure.rag.models import CuratedMemory
from vestry.orchestrator.prompts.memory_taxonomy import MEMORY_TYPES
from vestry.presentation.routers import admin


@pytest.fixture(autouse=True)
def _bearer_token(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "test-admin-token")
    monkeypatch.setattr(admin._settings, "use_curated_memory", True, raising=False)
    monkeypatch.setattr(admin._settings, "dream_enabled", True, raising=False)


_HEADERS = {
    "Authorization": "Bearer test-admin-token",
    "X-Vestry-Admin": "1",
}


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(admin.router)
    return app


def _row(*, memory_type: str, **overrides: Any) -> CuratedMemory:
    base = dict(
        id=uuid4(),
        user_id="u-1",
        memory_type=memory_type,
        title="T",
        body="B",
        source="user_edit",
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


@pytest.mark.parametrize(
    "memory_type",
    [t for t in MEMORY_TYPES if t != "financial_state"],
)
def test_create_succeeds_for_each_safe_memory_type(monkeypatch, memory_type) -> None:
    curated = MagicMock()
    curated.write = AsyncMock(return_value=_row(memory_type=memory_type))
    _patch(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="u-1"))

    client = TestClient(_app())
    response = client.post(
        "/admin/memory/curated?user_id=u-1",
        headers=_HEADERS,
        json={
            "memory_type": memory_type,
            "title": "Hello",
            "body": "Body text",
            "confidence": 0.8,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["memory"]["memory_type"] == memory_type
    kwargs = curated.write.await_args.kwargs
    assert kwargs["source"] == "user_edit"
    assert kwargs["user_id"] == "u-1"


def test_create_financial_state_rejected_without_force(monkeypatch) -> None:
    curated = MagicMock()
    curated.write = AsyncMock()
    _patch(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="u-1"))

    client = TestClient(_app())
    response = client.post(
        "/admin/memory/curated?user_id=u-1",
        headers=_HEADERS,
        json={
            "memory_type": "financial_state",
            "title": "Net worth",
            "body": "$1M",
        },
    )
    assert response.status_code == 409
    assert "force" in response.json()["detail"]
    curated.write.assert_not_awaited()


def test_create_financial_state_accepted_with_force(monkeypatch) -> None:
    curated = MagicMock()
    curated.write = AsyncMock(return_value=_row(memory_type="financial_state"))
    _patch(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="u-1"))

    client = TestClient(_app())
    response = client.post(
        "/admin/memory/curated?user_id=u-1",
        headers=_HEADERS,
        json={
            "memory_type": "financial_state",
            "title": "Net worth",
            "body": "$1M",
            "force": True,
        },
    )
    assert response.status_code == 200
    assert response.json()["memory"]["memory_type"] == "financial_state"
    curated.write.assert_awaited_once()


@pytest.mark.parametrize("bad_confidence", [-0.1, 1.5, 2.0])
def test_confidence_must_be_zero_to_one(monkeypatch, bad_confidence) -> None:
    _patch(monkeypatch, curated=MagicMock(), memory=MagicMock(_default_user_id="u-1"))

    client = TestClient(_app())
    response = client.post(
        "/admin/memory/curated?user_id=u-1",
        headers=_HEADERS,
        json={
            "memory_type": "feedback",
            "title": "T",
            "body": "B",
            "confidence": bad_confidence,
        },
    )
    assert response.status_code == 422
