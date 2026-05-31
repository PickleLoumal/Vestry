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

from vestry.application.services.dream_models import (
    DreamRunEventItem,
    DreamRunSummary,
)
from vestry.infrastructure.rag.models import CuratedMemory
from vestry.infrastructure.rag.profile_signals import (
    ProfileClaimCandidate,
    ProfileSignal,
)
from vestry.presentation.routers import admin
from vestry.presentation.schemas.admin import (
    DreamRunCancelResponse,
    DreamRunCreateResponse,
    DreamRunListResponse,
    DreamRunStatusResponse,
)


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
    dream_jobs: Any | None = None,
) -> None:
    """The three routes import providers *inside* the function body via
    ``from vestry.presentation.dependencies.providers import ...``,
    so we monkeypatch attributes on that module."""
    from vestry.presentation.dependencies import providers

    monkeypatch.setattr(
        providers, "get_curated_memory_service", lambda: curated, raising=False
    )
    monkeypatch.setattr(providers, "get_memory_service", lambda: memory, raising=False)
    monkeypatch.setattr(
        providers, "get_dream_job_service", lambda: dream_jobs, raising=False
    )

    class _StubRegistry:
        def resolve(self, *_args, **_kwargs):
            raise AssertionError("provider should not be resolved in admin tests")

    monkeypatch.setattr(
        providers,
        "get_langgraph_provider_registry",
        lambda: _StubRegistry(),
        raising=False,
    )


def _dream_run(
    *,
    run_id: UUID | None = None,
    user_id: str = "default",
    status: str = "queued",
    force: bool = False,
) -> DreamRunSummary:
    now = datetime.now(timezone.utc)
    return DreamRunSummary(
        id=run_id or uuid4(),
        user_id=user_id,
        trigger="manual",
        force=force,
        status=status,
        current_phase=status,
        created_at=now,
        updated_at=now,
    )


def _dream_event(
    *,
    run_id: UUID,
    seq: int,
    event: str = "queued",
) -> DreamRunEventItem:
    return DreamRunEventItem(
        run_id=run_id,
        seq=seq,
        event=event,
        phase="queue",
        message=f"Dream event {seq}",
        payload={"seq": seq},
        created_at=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------------------
# Dream run schemas
# ---------------------------------------------------------------------------


def test_dream_run_schemas_serialize_observability_contract() -> None:
    now = datetime.now(timezone.utc)
    run_id = uuid4()
    deleted_id = uuid4()
    run = DreamRunSummary(
        id=run_id,
        user_id="alice",
        trigger="manual",
        status="queued",
        current_phase="queued",
        deleted_ids=[deleted_id],
        validated_ops=[{"op": "delete", "memory_id": str(deleted_id)}],
        usage={"model": "test-model"},
        created_at=now,
        updated_at=now,
    )
    event = DreamRunEventItem(
        run_id=run_id,
        seq=1,
        event="queued",
        message="Dream run queued",
        created_at=now,
    )

    create_payload = DreamRunCreateResponse(run=run).model_dump(mode="json")
    list_payload = DreamRunListResponse(
        user_id="alice",
        count=1,
        runs=[run],
    ).model_dump(mode="json")
    status_payload = DreamRunStatusResponse(run=run).model_dump(mode="json")
    cancel_payload = DreamRunCancelResponse(run=run).model_dump(mode="json")
    event_payload = event.model_dump(mode="json")

    assert create_payload["run"]["id"] == str(run_id)
    assert create_payload["run"]["user_id"] == "alice"
    assert create_payload["run"]["trigger"] == "manual"
    assert create_payload["run"]["status"] == "queued"
    assert create_payload["run"]["current_phase"] == "queued"
    assert create_payload["run"]["force"] is False
    assert create_payload["run"]["sessions_since_last"] == 0
    assert create_payload["run"]["deleted_ids"] == [str(deleted_id)]
    assert create_payload["run"]["validated_ops"][0]["op"] == "delete"
    assert create_payload["run"]["usage"]["model"] == "test-model"
    assert list_payload["count"] == 1
    assert list_payload["runs"][0]["id"] == str(run_id)
    assert status_payload["run"]["id"] == str(run_id)
    assert cancel_payload["run"]["id"] == str(run_id)
    assert event_payload["payload"] == {}
    assert event_payload["message"] == "Dream run queued"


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


def test_dream_run_create_returns_409_when_dream_disabled(monkeypatch) -> None:
    monkeypatch.setattr(admin._settings, "dream_enabled", False, raising=False)
    client = TestClient(_admin_app())
    response = client.post(
        "/admin/memory/dream/runs",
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
    _patch_providers(
        monkeypatch,
        curated=curated,
        memory=MagicMock(_default_user_id="u-1"),
    )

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


def test_profile_signals_audit_route_returns_signals_and_candidates(
    monkeypatch,
) -> None:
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
        lambda **_kwargs: service,
        raising=False,
    )
    _patch_providers(
        monkeypatch,
        curated=MagicMock(),
        memory=MagicMock(_default_user_id="u-1"),
    )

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
    service.list_unconsolidated_signals.assert_awaited_once_with(
        user_id="u-1",
        limit=200,
    )


def test_curated_list_503_when_service_unavailable(monkeypatch) -> None:
    _patch_providers(
        monkeypatch,
        curated=None,
        memory=MagicMock(_default_user_id="default"),
    )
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
    _patch_providers(
        monkeypatch,
        curated=curated,
        memory=MagicMock(_default_user_id="default"),
    )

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
    _patch_providers(
        monkeypatch,
        curated=curated,
        memory=MagicMock(_default_user_id="default"),
    )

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
    _patch_providers(
        monkeypatch,
        curated=curated,
        memory=MagicMock(_default_user_id="default"),
    )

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
    _patch_providers(
        monkeypatch,
        curated=curated,
        memory=MagicMock(_default_user_id="default"),
    )

    client = TestClient(_admin_app())
    response = client.delete(
        f"/admin/memory/curated/{target.id}",
        headers=_WRITE_HEADERS,
    )
    assert response.status_code == 200
    assert response.json()["memory_type"] == "playbook"


# ---------------------------------------------------------------------------
# Dream run observability routes
# ---------------------------------------------------------------------------


def test_dream_run_create_returns_typed_run_and_uses_service(monkeypatch) -> None:
    run = _dream_run(user_id="u-3", force=True)
    service = MagicMock()
    service.create_run = AsyncMock(return_value=run)
    service.execute_run = AsyncMock(return_value=run)
    _patch_providers(
        monkeypatch,
        curated=MagicMock(),
        memory=MagicMock(_default_user_id="default"),
        dream_jobs=service,
    )

    client = TestClient(_admin_app())
    response = client.post(
        f"/admin/memory/dream/runs?user_id=u-3&force=true&retry_of_run_id={uuid4()}",
        headers=_WRITE_HEADERS,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["run"]["id"] == str(run.id)
    assert body["run"]["user_id"] == "u-3"
    assert body["run"]["status"] == "queued"
    assert body["run"]["force"] is True
    kwargs = service.create_run.await_args.kwargs
    assert kwargs["user_id"] == "u-3"
    assert kwargs["force"] is True
    assert kwargs["trigger"] == "manual"
    assert isinstance(kwargs["retry_of_run_id"], UUID)


def test_dream_run_create_schedules_manual_run_execution(monkeypatch) -> None:
    run = _dream_run(user_id="u-3", force=True)
    scheduled: list[Any] = []
    service = MagicMock()
    service.create_run = AsyncMock(return_value=run)
    service.execute_run = AsyncMock(return_value=run)
    _patch_providers(
        monkeypatch,
        curated=MagicMock(),
        memory=MagicMock(_default_user_id="default"),
        dream_jobs=service,
    )

    class _DoneTask:
        def add_done_callback(self, _callback) -> None:
            return None

    def _capture_task(coro):
        scheduled.append(coro)
        coro.close()
        return _DoneTask()

    monkeypatch.setattr(admin.asyncio, "create_task", _capture_task)

    client = TestClient(_admin_app())
    retry_id = uuid4()
    response = client.post(
        f"/admin/memory/dream/runs?user_id=u-3&force=true&retry_of_run_id={retry_id}",
        headers=_WRITE_HEADERS,
    )

    assert response.status_code == 200
    assert len(scheduled) == 1
    service.execute_run.assert_called_once_with(
        user_id="u-3",
        force=True,
        trigger="manual",
        retry_of_run_id=retry_id,
    )


def test_dream_run_list_returns_current_user_runs(monkeypatch) -> None:
    run = _dream_run(user_id="u-current", status="running")
    service = MagicMock()
    service.list_runs = AsyncMock(return_value=[run])
    _patch_providers(
        monkeypatch,
        curated=MagicMock(),
        memory=MagicMock(_default_user_id="u-current"),
        dream_jobs=service,
    )

    client = TestClient(_admin_app())
    response = client.get(
        "/admin/memory/dream/runs",
        headers={"Authorization": "Bearer test-admin-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == "u-current"
    assert body["count"] == 1
    assert body["runs"][0]["id"] == str(run.id)
    service.list_runs.assert_awaited_once_with(
        user_id="u-current",
        limit=50,
        status=None,
    )


def test_dream_run_status_returns_one_run(monkeypatch) -> None:
    run = _dream_run(status="running")
    service = MagicMock()
    service.read_run = AsyncMock(return_value=run)
    _patch_providers(
        monkeypatch,
        curated=MagicMock(),
        memory=MagicMock(_default_user_id="default"),
        dream_jobs=service,
    )

    client = TestClient(_admin_app())
    response = client.get(
        f"/admin/memory/dream/runs/{run.id}",
        headers={"Authorization": "Bearer test-admin-token"},
    )

    assert response.status_code == 200
    assert response.json()["run"]["id"] == str(run.id)
    service.read_run.assert_awaited_once_with(run.id)


def test_dream_run_cancel_records_cancel(monkeypatch) -> None:
    run = _dream_run(status="running")
    cancelled = run.model_copy(update={"cancel_reason": "operator"})
    service = MagicMock()
    service.request_cancel = AsyncMock(return_value=cancelled)
    _patch_providers(
        monkeypatch,
        curated=MagicMock(),
        memory=MagicMock(_default_user_id="default"),
        dream_jobs=service,
    )

    client = TestClient(_admin_app())
    response = client.post(
        f"/admin/memory/dream/runs/{run.id}/cancel?reason=operator",
        headers=_WRITE_HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["run"]["cancel_reason"] == "operator"
    service.request_cancel.assert_awaited_once_with(run.id, reason="operator")


def test_dream_run_events_sse_emits_frames_and_replays_after_seq(monkeypatch) -> None:
    run_id = uuid4()
    seen_after_seq: list[int] = []

    async def _stream_events(run_id_arg: UUID, *, after_seq: int):
        assert run_id_arg == run_id
        seen_after_seq.append(after_seq)
        yield _dream_event(run_id=run_id, seq=2, event="inventory_loaded")
        yield _dream_event(run_id=run_id, seq=3, event="completed")

    service = MagicMock()
    service.read_run = AsyncMock(return_value=_dream_run(run_id=run_id))
    service.stream_events = _stream_events
    _patch_providers(
        monkeypatch,
        curated=MagicMock(),
        memory=MagicMock(_default_user_id="default"),
        dream_jobs=service,
    )

    client = TestClient(_admin_app())
    with client.stream(
        "GET",
        f"/admin/memory/dream/runs/{run_id}/events?after_seq=1",
        headers={"Authorization": "Bearer test-admin-token"},
    ) as response:
        body = response.read().decode()

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert seen_after_seq == [1]
    assert body.count("event: dream_run_event") == 2
    assert '"seq":2' in body
    assert '"event":"inventory_loaded"' in body
    assert '"seq":3' in body


def test_dream_run_events_returns_404_when_run_unknown(monkeypatch) -> None:
    run_id = uuid4()
    service = MagicMock()
    service.read_run = AsyncMock(return_value=None)
    service.stream_events = MagicMock()
    _patch_providers(
        monkeypatch,
        curated=MagicMock(),
        memory=MagicMock(_default_user_id="default"),
        dream_jobs=service,
    )

    client = TestClient(_admin_app())
    response = client.get(
        f"/admin/memory/dream/runs/{run_id}/events",
        headers={"Authorization": "Bearer test-admin-token"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "dream run not found"
    service.read_run.assert_awaited_once_with(run_id)
    service.stream_events.assert_not_called()


def test_legacy_dream_post_route_is_removed() -> None:
    client = TestClient(_admin_app())
    response = client.post(
        "/admin/memory/dream",
        headers=_WRITE_HEADERS,
    )
    assert response.status_code in {404, 405}
