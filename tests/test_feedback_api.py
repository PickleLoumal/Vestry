from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.feedback.postgres import FeedbackReceiptRecord, FeedbackRepository
from vestry.infrastructure.auth.supabase import SupabaseJwtClaims
from vestry.presentation.dependencies import auth as auth_dependencies
from vestry.presentation.dependencies.auth import (
    SupabaseIdentity,
    get_supabase_identity,
)
from vestry.presentation.routers.feedback import router


class _Worker:
    def __init__(self) -> None:
        self.wake_count = 0

    def wake(self) -> None:
        self.wake_count += 1


class _Verifier:
    async def verify(self, token: str) -> SupabaseJwtClaims:
        assert token == "access-token"
        return SupabaseJwtClaims(
            subject="00000000-0000-4000-8000-000000000001",
            role="authenticated",
            email="owner@example.test",
            issuer="https://project-ref.supabase.co/auth/v1",
            audience="authenticated",
            payload={},
        )


async def _unexpected_profile_provisioning(*args, **kwargs):
    del args, kwargs
    raise AssertionError("feedback authentication must not provision product data")


async def test_feedback_identity_verifies_jwt_without_product_provisioning(
    monkeypatch,
) -> None:
    monkeypatch.setattr(auth_dependencies, "_supabase_auth_enabled", lambda: True)
    monkeypatch.setattr(auth_dependencies, "_get_supabase_verifier", _Verifier)
    monkeypatch.setattr(
        auth_dependencies.ProfileService,
        "get_or_create_from_supabase_claims",
        _unexpected_profile_provisioning,
    )

    identity = await get_supabase_identity("Bearer access-token")

    assert identity == SupabaseIdentity(
        id=UUID("00000000-0000-4000-8000-000000000001"),
        email="owner@example.test",
    )


def test_feedback_api_persists_authenticated_submission_and_wakes_worker(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    async def submit(self, *, owner_user_id, submission):
        del self
        captured["owner_user_id"] = owner_user_id
        captured["submission"] = submission
        return FeedbackReceiptRecord(
            id=UUID("00000000-0000-4000-8000-000000000099"),
            short_id="FB-00000000",
            created_at=datetime(2026, 8, 13, tzinfo=UTC),
            created=True,
        )

    monkeypatch.setattr(FeedbackRepository, "submit", submit)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_supabase_identity] = lambda: SupabaseIdentity(
        id=UUID("00000000-0000-4000-8000-000000000001"),
        email="owner@example.test",
    )
    worker = _Worker()
    app.state.feedback_notification_worker = worker

    with TestClient(app) as client:
        response = client.post(
            "/feedback",
            json={
                "idempotency_key": "00000000-0000-4000-8000-000000000002",
                "category": "ai_response",
                "source": "thumbs_down",
                "reasons": ["incorrect", "missing_context"],
                "message": "The cited balance is wrong.",
                "allow_contact": True,
                "context": {"message_id": "message-1"},
            },
        )

    assert response.status_code == 201
    assert response.json() == {
        "id": "00000000-0000-4000-8000-000000000099",
        "shortId": "FB-00000000",
        "state": "queued_for_notification",
        "createdAt": "2026-08-13T00:00:00Z",
    }
    assert captured["owner_user_id"] == "00000000-0000-4000-8000-000000000001"
    assert worker.wake_count == 1


def test_feedback_api_rejects_unauthenticated_requests() -> None:
    app = FastAPI()
    app.include_router(router)

    with TestClient(app) as client:
        response = client.post(
            "/feedback",
            json={
                "idempotency_key": "00000000-0000-4000-8000-000000000002",
                "category": "bug",
                "source": "settings",
                "message": "Import stopped.",
            },
        )

    assert response.status_code in {401, 503}
