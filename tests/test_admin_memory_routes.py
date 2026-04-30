"""PR4 — admin curated-memory routes.

Three routes added under the existing strict bearer auth:

- ``GET    /admin/memory/curated``       — list active curated rows
- ``DELETE /admin/memory/curated/{id}``  — hard-delete (with ``user_profile`` guard)
- ``POST   /admin/memory/dream``         — manually trigger consolidation

These tests pin the surface contract operators rely on: bearer auth
flows through unchanged, the ``use_curated_memory`` / ``dream_enabled``
feature flags both gate access with a 409 rather than 500, and the
``user_profile`` deletion guardrail mirrors the slash-command + dream
runner behaviour so an admin can't accidentally nuke profile facts
through the back door either.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.infrastructure.rag.dream import DreamResult
from vestry.infrastructure.rag.models import CuratedMemory
from vestry.infrastructure.rag.profile_signals import ProfileClaimCandidate, ProfileSignal
from vestry.presentation.routers import admin


@pytest.fixture(autouse=True)
def _bearer_token(monkeypatch) -> None:
    """All admin routes require a configured bearer token."""
    monkeypatch.setenv("VESTRY_API_TOKEN", "test-admin-token")


@pytest.fixture(autouse=True)
def _enable_curated_and_dream(monkeypatch) -> None:
    """Default curated/dream flags ON so route bodies execute. Tests
    that need to assert the *off* path flip these explicitly."""
    monkeypatch.setattr(admin._settings, "use_curated_memory", True, raising=False)
    monkeypatch.setattr(admin._settings, "dream_enabled", True, raising=False)


def _admin_app() -> FastAPI:
    app = FastAPI()
    app.include_router(admin.router)
    return app


# PR A: writes now require the X-Vestry-Admin CSRF header in addition
# to bearer/cookie auth. Tests that exercise write paths layer it on top
# of the bearer token via this helper.
_WRITE_HEADERS = {
    "Authorization": "Bearer test-admin-token",
    "X-Vestry-Admin": "1",
}


def _row(
    *,
    user_id: str = "default",
    memory_type: str = "user_profile",
    title: str = "T",
    memory_id: UUID | None = None,
) -> CuratedMemory:
    return CuratedMemory(
        id=memory_id or uuid4(),
        user_id=user_id,
        memory_type=memory_type,
        title=title,
        body="B",
        source="agent_inline",
        source_session_id=None,
        confidence=0.85,
        superseded_by=None,
        last_referenced_at=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _patch_providers(
    monkeypatch,
    *,
    curated: Any | None,
    memory: Any | None = None,
) -> None:
    """The three routes import providers *inside* the function body via
    ``from vestry.presentation.dependencies.providers import ...``,
    so we monkeypatch attributes on that module."""
    from vestry.presentation.dependencies import providers

    monkeypatch.setattr(
        providers, "get_curated_memory_service", lambda: curated, raising=False
    )
    monkeypatch.setattr(
        providers, "get_memory_service", lambda: memory, raising=False
    )

    class _StubRegistry:
        def resolve(self, *a, **kw):
            raise AssertionError("provider should not be resolved in admin tests")

    monkeypatch.setattr(
        providers,
        "get_langgraph_provider_registry",
        lambda: _StubRegistry(),
        raising=False,
    )


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def test_curated_list_requires_admin_credentials() -> None:
    client = TestClient(_admin_app())
    response = client.get("/admin/memory/curated")
    # PR A: cookie-or-bearer auth — neither present means 401, not 422.
    assert response.status_code == 401


def test_curated_list_rejects_wrong_token() -> None:
    client = TestClient(_admin_app())
    response = client.get(
        "/admin/memory/curated",
        headers={"Authorization": "Bearer bogus"},
    )
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# Feature-flag gating
# ---------------------------------------------------------------------------


def test_curated_list_returns_409_when_curated_disabled(monkeypatch) -> None:
    monkeypatch.setattr(admin._settings, "use_curated_memory", False, raising=False)
    client = TestClient(_admin_app())
    response = client.get(
        "/admin/memory/curated",
        headers={"Authorization": "Bearer test-admin-token"},
    )
    assert response.status_code == 409
    assert "disabled" in response.json()["detail"]


def test_dream_route_returns_409_when_dream_disabled(monkeypatch) -> None:
    monkeypatch.setattr(admin._settings, "dream_enabled", False, raising=False)
    client = TestClient(_admin_app())
    response = client.post(
        "/admin/memory/dream",
        headers=_WRITE_HEADERS,
    )
    assert response.status_code == 409
    assert "dream" in response.json()["detail"]


# ---------------------------------------------------------------------------
# GET /admin/memory/curated
# ---------------------------------------------------------------------------


def test_curated_list_returns_serialized_rows(monkeypatch) -> None:
    rows = [_row(memory_type="user_profile", title="Founder")]
    curated = MagicMock()
    curated.list_for_user = AsyncMock(return_value=rows)
    _patch_providers(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="u-1"))

    client = TestClient(_admin_app())
    response = client.get(
        "/admin/memory/curated?user_id=u-1&memory_type=user_profile",
        headers={"Authorization": "Bearer test-admin-token"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == "u-1"
    assert body["count"] == 1
    assert body["memories"][0]["title"] == "Founder"
    assert body["memories"][0]["memory_type"] == "user_profile"
    assert body["memories"][0]["id"] == str(rows[0].id)
    # user_id filter must be propagated to the service.
    kwargs = curated.list_for_user.await_args.kwargs
    assert kwargs["user_id"] == "u-1"
    assert kwargs["memory_type"] == "user_profile"


def test_profile_signals_audit_route_returns_signals_and_candidates(monkeypatch) -> None:
    evidence_id = uuid4()
    signal = ProfileSignal(
        id=evidence_id,
        user_id="u-1",
        signal_key="meal:breakfast:mcdonalds",
        signal_type="preference",
        source_kind="transaction",
        source_id="tx-1",
        observed_at=datetime(2026, 4, 30, tzinfo=timezone.utc),
        label="早餐麦当劳",
        metadata={"merchant": "mcdonalds"},
        confidence=0.82,
        consolidated_at=None,
        created_at=datetime(2026, 4, 30, tzinfo=timezone.utc),
    )
    candidate = ProfileClaimCandidate(
        signal_key="meal:breakfast:mcdonalds",
        signal_type="preference",
        label="早餐麦当劳",
        wording="早餐场景多次出现麦当劳。",
        evidence_ids=(str(evidence_id),),
        evidence_count=3,
        source_scope="mixed",
        confidence=0.84,
        metadata={"source_counts": {"transaction": 2, "session": 1}},
    )
    service = MagicMock()
    service.list_unconsolidated_signals = AsyncMock(return_value=[signal])
    service.list_candidates_for_dream = AsyncMock(return_value=[candidate])
    monkeypatch.setattr(
        admin,
        "ProfileSignalService",
        lambda *, memory_service: service,
        raising=False,
    )
    _patch_providers(monkeypatch, curated=MagicMock(), memory=MagicMock(_default_user_id="u-1"))

    client = TestClient(_admin_app())
    response = client.get(
        "/admin/memory/profile-signals?user_id=u-1",
        headers={"Authorization": "Bearer test-admin-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == "u-1"
    assert body["signals"][0]["signal_key"] == "meal:breakfast:mcdonalds"
    assert body["candidates"][0]["evidence_count"] == 3
    service.list_unconsolidated_signals.assert_awaited_once_with(user_id="u-1", limit=200)


def test_curated_list_503_when_service_unavailable(monkeypatch) -> None:
    _patch_providers(monkeypatch, curated=None, memory=MagicMock(_default_user_id="default"))
    client = TestClient(_admin_app())
    response = client.get(
        "/admin/memory/curated",
        headers={"Authorization": "Bearer test-admin-token"},
    )
    assert response.status_code == 503


# ---------------------------------------------------------------------------
# DELETE /admin/memory/curated/{id}
# ---------------------------------------------------------------------------


def test_curated_delete_404_when_id_unknown(monkeypatch) -> None:
    curated = MagicMock()
    curated.fetch_by_ids = AsyncMock(return_value=[])
    _patch_providers(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="default"))

    client = TestClient(_admin_app())
    unknown = uuid4()
    response = client.delete(
        f"/admin/memory/curated/{unknown}",
        headers=_WRITE_HEADERS,
    )
    assert response.status_code == 404


def test_curated_delete_409_when_user_profile_without_force(monkeypatch) -> None:
    target = _row(memory_type="user_profile")
    curated = MagicMock()
    curated.fetch_by_ids = AsyncMock(return_value=[target])
    curated.delete = AsyncMock(return_value=True)
    _patch_providers(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="default"))

    client = TestClient(_admin_app())
    response = client.delete(
        f"/admin/memory/curated/{target.id}",
        headers=_WRITE_HEADERS,
    )
    assert response.status_code == 409
    assert "force" in response.json()["detail"]
    curated.delete.assert_not_awaited()


def test_curated_delete_force_overrides_user_profile_guard(monkeypatch) -> None:
    target = _row(memory_type="user_profile")
    curated = MagicMock()
    curated.fetch_by_ids = AsyncMock(return_value=[target])
    curated.delete = AsyncMock(return_value=True)
    _patch_providers(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="default"))

    client = TestClient(_admin_app())
    response = client.delete(
        f"/admin/memory/curated/{target.id}?force=true",
        headers=_WRITE_HEADERS,
    )
    assert response.status_code == 200
    assert response.json()["deleted"] is True
    curated.delete.assert_awaited_once()


def test_curated_delete_non_profile_proceeds_without_force(monkeypatch) -> None:
    target = _row(memory_type="playbook")
    curated = MagicMock()
    curated.fetch_by_ids = AsyncMock(return_value=[target])
    curated.delete = AsyncMock(return_value=True)
    _patch_providers(monkeypatch, curated=curated, memory=MagicMock(_default_user_id="default"))

    client = TestClient(_admin_app())
    response = client.delete(
        f"/admin/memory/curated/{target.id}",
        headers=_WRITE_HEADERS,
    )
    assert response.status_code == 200
    assert response.json()["memory_type"] == "playbook"


# ---------------------------------------------------------------------------
# POST /admin/memory/dream
# ---------------------------------------------------------------------------


def test_dream_post_invokes_runner_with_force_flag(monkeypatch) -> None:
    curated = MagicMock()
    memory = MagicMock(_default_user_id="default")
    _patch_providers(monkeypatch, curated=curated, memory=memory)

    runner = MagicMock()
    runner.run = AsyncMock(
        return_value=DreamResult(
            status="applied",
            ops_proposed=2,
            ops_applied=2,
            superseded_ids=(uuid4(),),
            rewritten_ids=(),
            deleted_ids=(uuid4(),),
        )
    )
    monkeypatch.setattr(
        admin, "DreamRunner", lambda **_: runner, raising=True
    )

    client = TestClient(_admin_app())
    response = client.post(
        "/admin/memory/dream?user_id=u-3&force=true",
        headers=_WRITE_HEADERS,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == "u-3"
    assert body["status"] == "applied"
    assert body["ops_applied"] == 2
    assert len(body["deleted_ids"]) == 1
    assert runner.run.await_args.kwargs["force"] is True
    assert runner.run.await_args.kwargs["user_id"] == "u-3"
