from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import ClassVar
from uuid import uuid4

import pytest
from fastapi import HTTPException

from vestry.application.services.profiles import (
    LocalWorkspaceUserConflictError,
    UserProfile,
)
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
    created_profile: UserProfile | None = None
    conflict_user_id: str | None = None
    seen_auth_user_id: str | None = None
    seen_ledger_owner_context: str | None = None
    seen_bootstrap_email: str | None = None

    async def get_by_auth_user_id(self, auth_user_id: str) -> UserProfile | None:
        self.__class__.seen_auth_user_id = auth_user_id
        self.__class__.seen_ledger_owner_context = get_ledger_owner_user_id()
        return self.profile

    async def get_or_create_from_supabase_claims(
        self,
        *,
        auth_user_id: str,
        email: str | None,
    ) -> UserProfile:
        self.__class__.seen_auth_user_id = auth_user_id
        self.__class__.seen_bootstrap_email = email
        self.__class__.seen_ledger_owner_context = get_ledger_owner_user_id()
        if self.conflict_user_id is not None:
            raise LocalWorkspaceUserConflictError(self.conflict_user_id)
        if self.profile is not None:
            return self.profile
        if self.created_profile is None:
            raise AssertionError("created_profile was not configured")
        return self.created_profile


class _FakeLedgerRepository:
    seen_owner_user_ids: ClassVar[list[str | None]] = []

    def __init__(self, *, owner_user_id: str | None = None) -> None:
        self.owner_user_id = owner_user_id

    async def ensure_primary_ledger(self) -> None:
        self.__class__.seen_owner_user_ids.append(self.owner_user_id)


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
    _FakeProfileService.created_profile = None
    _FakeProfileService.conflict_user_id = None
    _FakeProfileService.seen_auth_user_id = None
    _FakeProfileService.seen_ledger_owner_context = None
    _FakeProfileService.seen_bootstrap_email = None
    set_ledger_owner_user_id(None)

    monkeypatch.setattr(auth_dep, "_supabase_auth_enabled", lambda: True)
    monkeypatch.setattr(auth_dep, "_get_supabase_verifier", lambda: verifier)
    monkeypatch.setattr(auth_dep, "ProfileService", _FakeProfileService)
    monkeypatch.setattr(
        "vestry.ledger.repositories.ledger.LedgerRepository",
        _FakeLedgerRepository,
    )
    _FakeLedgerRepository.seen_owner_user_ids = []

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
    assert _FakeLedgerRepository.seen_owner_user_ids == [str(auth_user_id)]


@pytest.mark.asyncio
async def test_get_current_user_bootstraps_missing_supabase_profile(
    monkeypatch,
) -> None:
    auth_user_id = uuid4()
    verifier = _FakeVerifier(
        SupabaseJwtClaims(
            subject=str(auth_user_id),
            role="authenticated",
            email="new@example.test",
            issuer="https://project-ref.supabase.co/auth/v1",
            audience="authenticated",
            payload={},
        )
    )
    created = UserProfile(
        id=uuid4(),
        auth_user_id=auth_user_id,
        username="new",
        display_name=None,
        avatar_url=None,
        is_admin=False,
        is_active=True,
        legacy_app_user_id=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    _FakeProfileService.profile = None
    _FakeProfileService.created_profile = created
    _FakeProfileService.conflict_user_id = None
    _FakeProfileService.seen_auth_user_id = None
    _FakeProfileService.seen_bootstrap_email = None
    set_ledger_owner_user_id(None)

    monkeypatch.setattr(auth_dep, "_supabase_auth_enabled", lambda: True)
    monkeypatch.setattr(auth_dep, "_get_supabase_verifier", lambda: verifier)
    monkeypatch.setattr(auth_dep, "ProfileService", _FakeProfileService)
    monkeypatch.setattr(
        "vestry.ledger.repositories.ledger.LedgerRepository",
        _FakeLedgerRepository,
    )
    _FakeLedgerRepository.seen_owner_user_ids = []

    user = await auth_dep.get_current_user(
        authorization="Bearer access-token",
        session_cookie=None,
    )

    assert _FakeProfileService.seen_auth_user_id == str(auth_user_id)
    assert _FakeProfileService.seen_bootstrap_email == "new@example.test"
    assert user.id == auth_user_id
    assert user.username == "new"
    assert user.via == "supabase"
    assert get_ledger_owner_user_id() == str(auth_user_id)
    assert _FakeLedgerRepository.seen_owner_user_ids == [str(auth_user_id)]


@pytest.mark.asyncio
async def test_get_current_user_prefers_local_session_when_supabase_enabled(
    monkeypatch,
) -> None:
    auth_user_id = uuid4()
    profile = UserProfile(
        id=uuid4(),
        auth_user_id=auth_user_id,
        username="local",
        display_name="Local",
        avatar_url=None,
        is_admin=False,
        is_active=True,
        legacy_app_user_id=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    _FakeProfileService.profile = profile
    _FakeProfileService.created_profile = None
    _FakeProfileService.conflict_user_id = None
    set_ledger_owner_user_id(None)

    def fail_supabase_verifier():
        raise AssertionError("Supabase verifier should not run")

    monkeypatch.setattr(auth_dep, "_supabase_auth_enabled", lambda: True)
    monkeypatch.setattr(
        auth_dep,
        "_verify_user_session_cookie",
        lambda _value: auth_user_id,
    )
    monkeypatch.setattr(auth_dep, "ProfileService", _FakeProfileService)
    monkeypatch.setattr(auth_dep, "_get_supabase_verifier", fail_supabase_verifier)

    user = await auth_dep.get_current_user(
        authorization=None,
        session_cookie="signed-local-cookie",
    )

    assert user.id == auth_user_id
    assert user.username == "local"
    assert user.via == "session"
    assert get_ledger_owner_user_id() == str(auth_user_id)


@pytest.mark.asyncio
async def test_supabase_bootstrap_header_detects_different_local_workspace_user(
    monkeypatch,
) -> None:
    old_auth_user_id = uuid4()
    new_auth_user_id = uuid4()
    verifier = _FakeVerifier(
        SupabaseJwtClaims(
            subject=str(new_auth_user_id),
            role="authenticated",
            email="new@example.test",
            issuer="https://project-ref.supabase.co/auth/v1",
            audience="authenticated",
            payload={},
        )
    )
    old_profile = UserProfile(
        id=uuid4(),
        auth_user_id=old_auth_user_id,
        username="old",
        display_name="Old",
        avatar_url=None,
        is_admin=False,
        is_active=True,
        legacy_app_user_id=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    _FakeProfileService.profile = old_profile
    _FakeProfileService.created_profile = None
    _FakeProfileService.conflict_user_id = str(old_auth_user_id)
    set_ledger_owner_user_id(None)

    monkeypatch.setattr(auth_dep, "_supabase_auth_enabled", lambda: True)
    monkeypatch.setattr(auth_dep, "_get_supabase_verifier", lambda: verifier)
    monkeypatch.setattr(auth_dep, "ProfileService", _FakeProfileService)
    monkeypatch.setattr(
        auth_dep,
        "_verify_user_session_cookie",
        lambda _value: old_auth_user_id,
    )

    with pytest.raises(HTTPException) as exc_info:
        await auth_dep.get_current_user(
            authorization="Bearer new-access-token",
            session_cookie="old-local-session",
            user_auth_mode="supabase-bootstrap",
        )

    assert verifier.seen_token == "new-access-token"
    assert exc_info.value.status_code == 409
    assert "Local workspace already belongs" in exc_info.value.detail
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
async def test_get_current_user_uses_constant_time_configured_bearer_compare(
    monkeypatch,
) -> None:
    seen: list[tuple[str, str]] = []
    real_compare = auth_dep.hmac.compare_digest

    def _record_compare(a: str, b: str) -> bool:
        seen.append((a, b))
        return real_compare(a, b)

    monkeypatch.setattr(auth_dep, "_supabase_auth_enabled", lambda: False)
    monkeypatch.setenv("VESTRY_API_TOKEN", "expected-token")
    monkeypatch.setattr(auth_dep.hmac, "compare_digest", _record_compare)
    set_ledger_owner_user_id(None)

    user = await auth_dep.get_current_user(
        authorization="Bearer expected-token",
        session_cookie=None,
    )

    assert user.actor == "expected-token"
    assert seen == [("expected-token", "expected-token")]
    assert get_ledger_owner_user_id() == "expected-token"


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
