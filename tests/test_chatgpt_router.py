from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers import chatgpt, provider_credentials
from vestry.runtime import chatgpt_auth as auth


@pytest.fixture
async def api():
    app = FastAPI()
    app.include_router(chatgpt.router)
    app.include_router(provider_credentials.router)
    owner = "00000000-0000-0000-0000-000000000001"

    async def current_user():
        return CurrentUser(
            id=UUID(owner),
            username="test-user",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        )

    app.dependency_overrides[get_current_user] = current_user
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, owner


@pytest.mark.asyncio
async def test_model_discovery_uses_actor_and_active_profile_only(api, monkeypatch):
    client, owner = api
    monkeypatch.setattr(
        auth,
        "connection_status",
        AsyncMock(
            return_value={
                "available": True,
                "active_profile_id": "account-a",
                "profiles": [],
            }
        ),
    )
    discover = AsyncMock(
        return_value=[
            {
                "slug": "gpt-6.1-terra",
                "display_name": "Account Terra",
                "visibility": "list",
            },
            {
                "slug": "gpt-6.1-sol",
                "display_name": "Account Sol",
                "visibility": "list",
            },
            {
                "slug": "unlisted-model",
                "display_name": "Account Extra",
                "supported_reasoning_levels": [{"effort": "low"}, {"effort": "ultra"}],
                "context_window": 500_000,
                "visibility": "list",
            },
            {
                "slug": "gpt-6-sol",
                "display_name": "Account Sol 6",
                "visibility": "list",
            },
        ]
    )
    monkeypatch.setattr(auth, "list_models", discover)
    result = await client.get("/chatgpt/models")
    assert result.status_code == 200
    discover.assert_awaited_once_with(owner, "account-a")
    assert result.json()["profile_id"] == "account-a"
    rows = result.json()["models"]
    assert [item["id"] for item in rows] == [
        "gpt-6.1-terra",
        "gpt-6.1-sol",
        "unlisted-model",
        "gpt-6-sol",
    ]
    assert rows[0]["label"] == "Account Terra"
    assert rows[0]["efforts"] == ["none", "low", "medium", "high", "xhigh", "max"]
    assert "none" not in rows[1]["efforts"]
    assert rows[2]["efforts"] == ["low", "ultra"]
    assert rows[2]["context_window"] == 500_000
    assert rows[3]["efforts"] == rows[0]["efforts"]
    assert rows[1]["label"] == "Account Sol"


@pytest.mark.asyncio
async def test_oauth_attempt_cannot_be_read_by_another_vestry_user(api):
    client, _ = api
    attempt = auth.LoginAttempt(
        id="another-users-attempt",
        owner="different-owner",
        profile_id=None,
        state="secret-state",
        nonce="secret-nonce",
        verifier="secret-verifier",
    )
    auth._attempts[attempt.id] = attempt
    try:
        result = await client.get(f"/chatgpt/login/{attempt.id}")
        assert result.status_code == 404
        assert "secret" not in result.text
    finally:
        auth._attempts.pop(attempt.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("retryable,status", [(False, 409), (True, 503)])
async def test_connection_errors_do_not_log_user_out_or_expose_tokens(
    api, monkeypatch, retryable, status
):
    client, owner = api
    start = AsyncMock(
        side_effect=auth.ChatGPTAuthError("network_error", retryable=retryable)
    )
    monkeypatch.setattr(auth, "start_login", start)
    result = await client.post(
        "/chatgpt/login", json={"profile_id": "profile-a", "reconsent": True}
    )
    assert result.status_code == status
    assert result.json() == {
        "detail": {"code": "network_error", "retryable": retryable}
    }
    start.assert_awaited_once_with(owner, "profile-a", reconsent=True)


@pytest.mark.asyncio
async def test_chatgpt_cannot_be_written_as_api_key(api, monkeypatch):
    client, _ = api
    save = AsyncMock()
    monkeypatch.setattr(provider_credentials, "store_credential", save)
    result = await client.put(
        "/provider-credentials/chatgpt", json={"apiKey": "fake-secret"}
    )
    assert result.status_code == 404
    assert "fake-secret" not in result.text
    save.assert_not_awaited()


@pytest.mark.asyncio
async def test_status_schema_projects_only_safe_profile_fields(api, monkeypatch):
    client, _ = api
    monkeypatch.setattr(
        auth,
        "connection_status",
        AsyncMock(
            return_value={
                "available": True,
                "active_profile_id": "profile-a",
                "profiles": [
                    {
                        "id": "profile-a",
                        "label": "Person",
                        "email": None,
                        "registration": "issued-client",
                        "status": "connected",
                        "sharing": True,
                        "verification_pending": False,
                        "credentials": {
                            "access_token": "secret-access",
                            "refresh_token": "secret-refresh",
                        },
                    }
                ],
            }
        ),
    )
    result = await client.get("/chatgpt")
    assert result.status_code == 200
    assert result.json()["profiles"][0]["sharing"] is True
    assert "secret" not in result.text
    assert "credentials" not in result.text
