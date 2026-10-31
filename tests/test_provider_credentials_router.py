from __future__ import annotations

from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers import provider_credentials
from vestry.runtime.credential_verification import CredentialVerificationError


def _provider_credentials_app() -> FastAPI:
    app = FastAPI()
    app.include_router(provider_credentials.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        username="test-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    return app


def test_overlong_provider_key_is_not_echoed_in_validation_response() -> None:
    secret = "SENSITIVE-" + ("s" * 16_384)
    response = TestClient(_provider_credentials_app()).put(
        "/provider-credentials/xai",
        json={"apiKey": secret},
    )

    assert response.status_code == 422
    assert secret not in response.text
    assert response.json() == {"detail": "API key exceeds 16384 characters"}


def test_valid_provider_key_reaches_storage_unchanged(monkeypatch) -> None:
    captured: dict[str, str] = {}

    async def _store(owner_user_id: str, provider: str, secret: str) -> None:
        captured.update(
            owner_user_id=owner_user_id,
            provider=provider,
            secret=secret,
        )

    async def _status(_owner_user_id: str) -> dict[str, bool]:
        return {"xai": True}

    async def _verify(provider: str, secret: str, *, owner_user_id: str) -> None:
        assert owner_user_id == "00000000-0000-0000-0000-000000000001"
        assert provider == "xai"
        assert secret == "xai-secret"
        assert not captured

    monkeypatch.setattr(provider_credentials, "verify_provider_credential", _verify)
    monkeypatch.setattr(provider_credentials, "store_credential", _store)
    monkeypatch.setattr(provider_credentials, "credential_status", _status)

    response = TestClient(_provider_credentials_app()).put(
        "/provider-credentials/xai",
        json={"apiKey": "xai-secret"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "configured": {"xai": True},
        "available": {"xai": True},
        "mode": "direct",
        "models": {},
        "service_status": "ready",
    }
    assert captured == {
        "owner_user_id": "00000000-0000-0000-0000-000000000001",
        "provider": "xai",
        "secret": "xai-secret",
    }


@pytest.mark.parametrize(
    ("code", "retryable", "status"),
    [("invalid_key", False, 422), ("verification_timeout", True, 503)],
)
def test_failed_verification_never_replaces_saved_key_or_logs_user_out(
    monkeypatch, code, retryable, status
) -> None:
    async def _verify(provider: str, secret: str, *, owner_user_id: str) -> None:
        assert provider == "glm"
        assert secret == "private-test-key"
        assert owner_user_id == "00000000-0000-0000-0000-000000000001"
        raise CredentialVerificationError(code, retryable=retryable)

    async def _store(*_args) -> None:
        pytest.fail("Failed verification must not replace an existing credential")

    monkeypatch.setattr(provider_credentials, "verify_provider_credential", _verify)
    monkeypatch.setattr(provider_credentials, "store_credential", _store)
    response = TestClient(_provider_credentials_app()).put(
        "/provider-credentials/glm", json={"apiKey": "private-test-key"}
    )
    assert response.status_code == status
    assert response.json() == {"detail": {"code": code, "retryable": retryable}}
    assert "private-test-key" not in response.text
