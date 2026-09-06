from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.application.services import users as users_module
from vestry.application.services.users import UserService


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["create", "active", "inactive", "missing"])
async def test_password_work_keeps_event_loop_responsive(
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    loop = asyncio.get_running_loop()
    loop_progressed = Event()
    user_id = uuid4()
    now = datetime.now(timezone.utc)
    row = {
        "id": user_id,
        "username": "alice",
        "password_hash": "stored-hash",
        "is_admin": False,
        "is_active": operation != "inactive",
        "timezone": "Asia/Hong_Kong",
        "created_at": now,
        "updated_at": now,
    }
    connection_open = False

    def blocking_password_work(password: str, encoded: str | None = None):
        assert password == "password123"
        if operation == "create":
            assert not connection_open, "hashing must not hold a DB connection"
        else:
            assert encoded == (
                "stored-hash"
                if operation == "active"
                else users_module._DUMMY_PASSWORD_HASH
            )
        # The loop must run this callback while the password worker is blocked.
        loop.call_soon_threadsafe(loop_progressed.set)
        assert loop_progressed.wait(timeout=2), "password work blocked the event loop"
        return "stored-hash" if operation == "create" else True

    class FakeConnection:
        async def fetchrow(self, query: str, *args):
            if query.lstrip().startswith("INSERT"):
                assert args == ("alice", "stored-hash", False)
            return None if operation == "missing" else row

    class FakeMemory:
        @asynccontextmanager
        async def _connection(self):
            nonlocal connection_open
            connection_open = True
            try:
                yield FakeConnection()
            finally:
                connection_open = False

    monkeypatch.setattr(users_module, "hash_password", blocking_password_work)
    monkeypatch.setattr(users_module, "verify_password", blocking_password_work)
    service = UserService(FakeMemory())
    if operation == "create":
        result = await service.create_user(username="Alice", password="password123")
    else:
        result = await service.authenticate(username="Alice", password="password123")
    if operation in {"create", "active"}:
        assert result is not None
        assert result.id == user_id
    else:
        assert result is None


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

    assert await service.authenticate(username="active", password="password123") is user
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
