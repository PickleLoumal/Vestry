from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from vestry.application.services.profiles import UserProfile
from vestry.infrastructure.auth.supabase import SupabaseJwtClaims
from vestry.ledger.tenancy import get_ledger_owner_user_id, set_ledger_owner_user_id
from vestry.presentation.dependencies import auth as auth_dep


class _FakeVerifier:
    def __init__(self, claims: SupabaseJwtClaims) -> None:
        self.claims = claims
        self.seen_token: str | None = None

    async def verify(self, token: str) -> SupabaseJwtClaims:
        self.seen_token = token
        return self.claims


class _FakeProfileService:
    profile: UserProfile | None = None
    seen_auth_user_id: str | None = None
    seen_ledger_owner_context: str | None = None

    async def get_by_auth_user_id(self, auth_user_id: str) -> UserProfile | None:
        self.__class__.seen_auth_user_id = auth_user_id
        self.__class__.seen_ledger_owner_context = get_ledger_owner_user_id()
        return self.profile


@pytest.mark.asyncio
async def test_get_current_user_maps_supabase_bearer_to_profile(monkeypatch) -> None:
    auth_user_id = uuid4()
    claims = SupabaseJwtClaims(
        subject=str(auth_user_id),
        role="authenticated",
        email="j@example.test",
        issuer="https://project-ref.supabase.co/auth/v1",
        audience="authenticated",
        payload={},
    )
    verifier = _FakeVerifier(claims)
    profile = UserProfile(
        id=uuid4(),
        auth_user_id=auth_user_id,
        username="jjj",
        display_name="J",
        avatar_url="https://example.test/avatar.png",
        is_admin=True,
        is_active=True,
        legacy_app_user_id=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    _FakeProfileService.profile = profile
    _FakeProfileService.seen_auth_user_id = None
    _FakeProfileService.seen_ledger_owner_context = None
    set_ledger_owner_user_id(None)

    monkeypatch.setattr(auth_dep, "_supabase_auth_enabled", lambda: True)
    monkeypatch.setattr(auth_dep, "_get_supabase_verifier", lambda: verifier)
    monkeypatch.setattr(auth_dep, "ProfileService", _FakeProfileService)

    user = await auth_dep.get_current_user(
        authorization="Bearer access-token",
        session_cookie=None,
    )

    assert verifier.seen_token == "access-token"
    assert _FakeProfileService.seen_auth_user_id == str(auth_user_id)
    assert _FakeProfileService.seen_ledger_owner_context == str(auth_user_id)
    assert user.id == auth_user_id
    assert user.actor == str(auth_user_id)
    assert user.username == "jjj"
    assert user.avatar_url == "https://example.test/avatar.png"
    assert get_ledger_owner_user_id() == str(auth_user_id)


@pytest.mark.asyncio
async def test_get_current_user_rejects_missing_supabase_profile(
    monkeypatch,
) -> None:
    auth_user_id = uuid4()
    verifier = _FakeVerifier(
        SupabaseJwtClaims(
            subject=str(auth_user_id),
            role="authenticated",
            email=None,
            issuer="https://project-ref.supabase.co/auth/v1",
            audience="authenticated",
            payload={},
        )
    )
    _FakeProfileService.profile = None
    set_ledger_owner_user_id(None)

    monkeypatch.setattr(auth_dep, "_supabase_auth_enabled", lambda: True)
    monkeypatch.setattr(auth_dep, "_get_supabase_verifier", lambda: verifier)
    monkeypatch.setattr(auth_dep, "ProfileService", _FakeProfileService)

    with pytest.raises(HTTPException) as exc_info:
        await auth_dep.get_current_user(
            authorization="Bearer access-token",
            session_cookie=None,
        )

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Supabase user profile is not active"
    assert get_ledger_owner_user_id() is None


@pytest.mark.asyncio
async def test_get_current_user_keeps_local_bearer_fallback_without_supabase(
    monkeypatch,
) -> None:
    monkeypatch.setattr(auth_dep, "_supabase_auth_enabled", lambda: False)
    monkeypatch.setattr(
        auth_dep,
        "get_settings",
        lambda: SimpleNamespace(dev_bearer_fallback_enabled=True),
    )
    monkeypatch.delenv("VESTRY_API_TOKEN", raising=False)
    set_ledger_owner_user_id(None)

    user = await auth_dep.get_current_user(
        authorization="Bearer dev-token",
        session_cookie=None,
    )

    assert user.actor == "dev-token"
    assert user.username == "dev-token"
    assert get_ledger_owner_user_id() == "dev-token"


@pytest.mark.asyncio
async def test_get_current_user_rejects_unconfigured_local_bearer_by_default(
    monkeypatch,
) -> None:
    monkeypatch.setattr(auth_dep, "_supabase_auth_enabled", lambda: False)
    monkeypatch.setattr(
        auth_dep,
        "get_settings",
        lambda: SimpleNamespace(dev_bearer_fallback_enabled=False),
    )
    monkeypatch.delenv("VESTRY_API_TOKEN", raising=False)
    set_ledger_owner_user_id(None)

    with pytest.raises(HTTPException) as exc_info:
        await auth_dep.get_current_user(
            authorization="Bearer dev-token",
            session_cookie=None,
        )

    assert exc_info.value.status_code == 503
    assert "VESTRY_API_TOKEN" in exc_info.value.detail
    assert get_ledger_owner_user_id() is None
