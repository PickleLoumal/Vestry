from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.application.services import memory_dream as memory_dream_service
from vestry.application.services.dream_models import DreamRunEventItem, DreamRunSummary
from vestry.infrastructure.rag.dream import DreamGate
from vestry.infrastructure.rag.profile_signals import ProfileSignal
from vestry.orchestrator.chat_model_modes import chat_model_mode_ids
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies import memory as memory_dependencies
from vestry.presentation.dependencies.auth import USER_WRITE_HEADER_VALUE
from vestry.presentation.routers import memory as memory_router


class _AsyncContext:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


class _Conn:
    async def fetchval(self, query: str, *_args):
        assert "rag_profile_signals" in query
        return 7


class _Memory:
    def _connection(self):
        return _AsyncContext(_Conn())


def _app(user_id) -> FastAPI:
    app = FastAPI()
    app.include_router(memory_router.router)

    async def _current_user():
        return CurrentUser(
            id=user_id,
            username="alice",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        )

    app.dependency_overrides[get_current_user] = _current_user
    return app


@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    [
        (
            "patch",
            "/memory/dream/profile",
            {"title": "Dream profile", "patches": []},
        ),
        (
            "post",
            "/memory/curated",
            {
                "memory_type": "feedback",
                "title": "Tone",
                "body": "Prefers concise updates.",
            },
        ),
        (
            "patch",
            f"/memory/curated/{uuid4()}",
            {"new_title": "Tone", "new_body": "Prefers concise updates."},
        ),
        ("delete", f"/memory/curated/{uuid4()}", None),
        ("patch", "/memory/dream/status", {"mode": "fast"}),
        ("post", "/memory/dream/runs", None),
        ("post", f"/memory/dream/runs/{uuid4()}/cancel", None),
    ],
)
def test_memory_mutations_require_user_write_header(
    method: str,
    path: str,
    json_body: dict[str, object] | None,
) -> None:
    client = TestClient(_app(uuid4()))
    request = getattr(client, method)

    response = request(path, json=json_body) if json_body is not None else request(path)

    assert response.status_code == 403
    assert "X-Vestry-User" in response.json()["detail"]


def _patch_services(monkeypatch, *, gate: DreamGate, enabled: bool = True) -> None:
    from vestry.presentation.dependencies import providers

    async def _gate_check(*, user_id: str):
        assert user_id
        return gate

    runner = SimpleNamespace(model="dream-model", gate_check=_gate_check)
    service = SimpleNamespace(_build_runner=lambda: runner)

    monkeypatch.setattr(
        memory_dependencies.settings, "use_curated_memory", True, raising=False
    )
    monkeypatch.setattr(
        memory_dependencies.settings, "dream_enabled", enabled, raising=False
    )
    monkeypatch.setattr(
        memory_dependencies.settings, "dream_min_hours", 24, raising=False
    )
    monkeypatch.setattr(
        memory_dependencies.settings, "dream_min_sessions", 5, raising=False
    )
    monkeypatch.setattr(
        memory_dependencies.settings,
        "dream_loop_interval_seconds",
        3600,
        raising=False,
    )
    monkeypatch.setattr(
        providers,
        "get_curated_memory_service",
        lambda: SimpleNamespace(),
        raising=False,
    )
    monkeypatch.setattr(
        providers, "get_memory_service", lambda: _Memory(), raising=False
    )
    monkeypatch.setattr(
        providers,
        "get_dream_job_service",
        lambda: service,
        raising=False,
    )


def test_dream_status_returns_gate_and_next_eligible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id = uuid4()
    last = datetime(2026, 5, 5, 9, 0, tzinfo=timezone.utc)
    _patch_services(
        monkeypatch,
        gate=DreamGate(
            status="too_soon",
            last_consolidated_at=last,
            sessions_since_last=3,
            inventory_size=2,
            profile_candidate_count=1,
            detail="elapsed_hours=3.0 min=24.0",
        ),
    )

    response = TestClient(_app(user_id)).get("/memory/dream/status")

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == str(user_id)
    assert body["enabled"] is True
    assert body["mode"] == "reasoning"
    assert body["mode_options"] == chat_model_mode_ids()
    assert body["provider"] == "xai"
    assert body["provider_model"] == "grok-4.3-latest"
    assert body["model"] == "dream-model"
    assert body["gate_status"] == "too_soon"
    assert body["next_eligible_at"] == "2026-05-06T09:00:00Z"
    assert body["sessions_since_last"] == 3
    assert body["pending_signal_count"] == 7
    assert body["pending_candidate_count"] == 1


def test_dream_status_reports_disabled_without_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_services(
        monkeypatch,
        enabled=False,
        gate=DreamGate(status="ok", inventory_size=1, profile_candidate_count=1),
    )

    response = TestClient(_app(uuid4())).get("/memory/dream/status")

    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert response.json()["gate_status"] == "disabled"


def test_dream_preferences_persist_chat_model_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.presentation.dependencies import providers

    actor_id = uuid4()
    saved: dict[str, object] = {}

    class _PreferenceMemory(_Memory):
        async def upsert_user_dream_preferences(
            self,
            actor: str,
            payload: dict[str, object],
        ):
            saved["actor"] = actor
            saved["payload"] = payload

    monkeypatch.setattr(
        memory_dependencies.settings,
        "use_curated_memory",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        providers,
        "get_curated_memory_service",
        lambda: SimpleNamespace(),
        raising=False,
    )
    monkeypatch.setattr(
        providers,
        "get_memory_service",
        lambda: _PreferenceMemory(),
        raising=False,
    )

    response = TestClient(_app(actor_id)).patch(
        "/memory/dream/status",
        headers={"X-Vestry-User": USER_WRITE_HEADER_VALUE},
        json={"mode": "gemini-thinking"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "gemini-thinking"
    assert body["provider"] == "gemini"
    assert body["provider_model"] == "gemini-3.5-flash"
    assert saved == {
        "actor": str(actor_id),
        "payload": {
            "mode": "gemini-thinking",
            "provider": "gemini",
            "provider_model": "gemini-3.5-flash",
        },
    }


def test_dream_run_evidence_resolves_profile_signals_before_source_hydration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.presentation.dependencies import providers

    actor_id = uuid4()
    run_id = uuid4()
    signal_id = uuid4()
    transaction_id = uuid4()
    now = datetime(2026, 5, 6, 8, 0, tzinfo=timezone.utc)

    run = DreamRunSummary(
        id=run_id,
        user_id=str(actor_id),
        trigger="manual",
        force=True,
        status="applied",
        current_phase="complete",
        created_at=now,
        updated_at=now,
    )
    event = DreamRunEventItem(
        run_id=run_id,
        seq=6,
        event="profile_planned",
        phase="profile",
        message="Profile planned",
        payload={"evidence_ids": [str(signal_id)]},
        created_at=now,
    )
    signal = ProfileSignal(
        id=signal_id,
        user_id=str(actor_id),
        signal_key="category:dining_out",
        signal_type="lifestyle",
        source_kind="transaction",
        source_id=str(transaction_id),
        observed_at=now,
        label="外食/餐饮",
        metadata={},
        confidence=0.8,
        consolidated_at=now,
        created_at=now,
    )

    class _SignalService:
        def __init__(self, *, memory_service):
            assert memory_service is memory

        async def list_by_ids(self, *, user_id: str, ids):
            assert user_id == str(actor_id)
            assert list(ids) == [signal_id]
            return [signal]

    async def _hydrate_transactions(*, user_id: str, transaction_ids):
        assert user_id == str(actor_id)
        assert transaction_ids == [transaction_id]
        return [
            {
                "id": transaction_id,
                "description": "Lunch",
                "amount": "88.00",
                "currency": "HKD",
                "type": "expense",
                "date": "2026-05-06",
                "account": "Card",
                "category": "餐饮",
                "tags": ["日常开支"],
            }
        ]

    async def _read_run(requested):
        return run if requested == run_id else None

    async def _list_events(requested):
        return [event] if requested == run_id else []

    memory = SimpleNamespace()
    service = SimpleNamespace(
        read_run=_read_run,
        list_events=_list_events,
    )

    monkeypatch.setattr(
        memory_dependencies.settings,
        "use_curated_memory",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        memory_dependencies.settings, "dream_enabled", True, raising=False
    )
    monkeypatch.setattr(
        providers,
        "get_curated_memory_service",
        lambda: SimpleNamespace(),
        raising=False,
    )
    monkeypatch.setattr(providers, "get_memory_service", lambda: memory, raising=False)
    monkeypatch.setattr(
        providers,
        "get_dream_job_service",
        lambda: service,
        raising=False,
    )
    monkeypatch.setattr(memory_dream_service, "ProfileSignalService", _SignalService)
    monkeypatch.setattr(
        memory_dream_service,
        "_dream_transaction_evidence_rows",
        _hydrate_transactions,
    )

    response = TestClient(_app(actor_id), raise_server_exceptions=False).get(
        f"/memory/dream/runs/{run_id}/evidence"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["signals"][0]["id"] == str(signal_id)
    assert body["transactions"][0]["id"] == str(transaction_id)
    assert body["transactions"][0]["source_signal_ids"] == [str(signal_id)]


def test_dream_run_evidence_returns_recorded_input_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.presentation.dependencies import providers

    actor_id = uuid4()
    run_id = uuid4()
    transaction_id = uuid4()
    now = datetime(2026, 5, 6, 8, 0, tzinfo=timezone.utc)
    run = DreamRunSummary(
        id=run_id,
        user_id=str(actor_id),
        trigger="manual",
        force=True,
        status="applied",
        current_phase="complete",
        created_at=now,
        updated_at=now,
    )
    event = DreamRunEventItem(
        run_id=run_id,
        seq=1,
        event="input_evidence_loaded",
        phase="evidence",
        message="Dream input evidence loaded",
        payload={
            "transactions": [
                {
                    "id": str(transaction_id),
                    "description": "Coffee subscription",
                    "amount": "42.50",
                    "currency": "HKD",
                    "type": "expense",
                    "date": "2026-05-06",
                    "account": "Card",
                    "category": "Subscriptions",
                    "tags": ["recurring"],
                }
            ],
            "sessions": [
                {
                    "session_id": "session-1",
                    "interaction_id": "turn-1",
                    "title": "Budget chat",
                    "query": "Review subscriptions",
                    "response_summary": "Reviewed recurring expenses.",
                    "created_at": "2026-05-06T08:00:00Z",
                }
            ],
        },
        created_at=now,
    )

    async def _read_run(requested):
        return run if requested == run_id else None

    async def _list_events(requested):
        return [event] if requested == run_id else []

    service = SimpleNamespace(read_run=_read_run, list_events=_list_events)
    monkeypatch.setattr(
        memory_dependencies.settings, "dream_enabled", True, raising=False
    )
    monkeypatch.setattr(
        memory_dependencies.settings,
        "use_curated_memory",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        providers,
        "get_curated_memory_service",
        lambda: SimpleNamespace(),
        raising=False,
    )
    monkeypatch.setattr(
        providers,
        "get_memory_service",
        lambda: SimpleNamespace(),
        raising=False,
    )
    monkeypatch.setattr(
        providers,
        "get_dream_job_service",
        lambda: service,
        raising=False,
    )

    response = TestClient(_app(actor_id), raise_server_exceptions=False).get(
        f"/memory/dream/runs/{run_id}/evidence"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["transactions"][0]["description"] == "Coffee subscription"
    assert body["sessions"][0]["interaction_id"] == "turn-1"
