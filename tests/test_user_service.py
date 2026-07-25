from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.application.services import users as users_module
from vestry.application.services.users import UserService


@pytest.mark.asyncio
@pytest.mark.parametrize("user", [None, SimpleNamespace(is_active=False)])
async def test_authenticate_verifies_dummy_hash_for_unavailable_users(
    monkeypatch: pytest.MonkeyPatch,
    user,
) -> None:
    service = UserService(memory=object())
    seen: list[tuple[str, str]] = []

    async def fake_get_by_username(_username: str):
        return user

    def fake_verify_password(password: str, encoded: str) -> bool:
        seen.append((password, encoded))
        return False

    monkeypatch.setattr(service, "get_by_username", fake_get_by_username)
    monkeypatch.setattr(users_module, "verify_password", fake_verify_password)

    authenticated = await service.authenticate(
        username="missing",
        password="password123",
    )

    assert authenticated is None
    assert seen == [("password123", users_module._DUMMY_PASSWORD_HASH)]


@pytest.mark.asyncio
async def test_authenticate_verifies_active_users_stored_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = SimpleNamespace(is_active=True, password_hash="stored-hash")
    service = UserService(memory=object())
    seen: list[tuple[str, str]] = []

    async def fake_get_by_username(_username: str):
        return user

    def fake_verify_password(password: str, encoded: str) -> bool:
        seen.append((password, encoded))
        return True

    monkeypatch.setattr(service, "get_by_username", fake_get_by_username)
    monkeypatch.setattr(users_module, "verify_password", fake_verify_password)

    assert (
        await service.authenticate(username="active", password="password123") is user
    )
    assert seen == [("password123", "stored-hash")]


@pytest.mark.asyncio
async def test_legacy_profile_update_persists_the_settings_timezone() -> None:
    user_id = uuid4()
    calls: list[tuple[str, tuple[object, ...]]] = []

    class FakeConnection:
        async def fetchrow(self, query: str, *args):
            calls.append((query, args))
            if query.lstrip().startswith("SELECT id"):
                return None
            now = datetime.now(timezone.utc)
            return {
                "id": user_id,
                "username": "jjj",
                "display_name": "J",
                "avatar_url": None,
                "password_hash": "hash",
                "is_admin": False,
                "is_active": True,
                "timezone": "America/New_York",
                "created_at": now,
                "updated_at": now,
            }

    class FakeMemory:
        @asynccontextmanager
        async def _connection(self):
            yield FakeConnection()

    updated = await UserService(FakeMemory()).update_profile(
        user_id=user_id,
        username="jjj",
        display_name="J",
        avatar_url=None,
        timezone="America/New_York",
    )

    assert updated.timezone == "America/New_York"
    assert "timezone = COALESCE($5, timezone)" in calls[-1][0]
    assert calls[-1][1][-1] == "America/New_York"
