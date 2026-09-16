from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.testclient import TestClient

from vestry.application.services import product_auth
from vestry.application.services import profiles as profile_service_module
from vestry.application.services.profiles import (
    ProfileService,
    UserProfile,
)
from vestry.application.services.users import AppUser, UserService
from vestry.infrastructure.storage import avatars as avatar_storage
from vestry.presentation import app as app_module
from vestry.presentation.dependencies import auth as auth_dep
from vestry.presentation.dependencies.auth import USER_WRITE_HEADER_VALUE, CurrentUser
from vestry.presentation.routers import auth as auth_router
from vestry.presentation.schemas.auth import UserLoginRequest, UserProfileUpdateRequest

ROOT = Path(__file__).resolve().parents[1]


def test_user_auth_response_advertises_optional_runtime_capabilities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(auth_router.settings, "use_curated_memory", True)
    user = SimpleNamespace(
        id=uuid4(),
        username="user@example.test",
        display_name="User",
        avatar_url=None,
        is_admin=False,
        timezone="Asia/Hong_Kong",
    )

    response = auth_router._auth_user_response(user)

    assert response.capabilities.curated_memory is True
    assert response.capabilities.dream_profile is True


def test_user_profile_schema_is_owned_by_alembic_migration() -> None:
    migration = ROOT / "alembic/versions/20260503_0027_user_profile_fields.py"
    assert migration.exists()
    text = migration.read_text()
    assert 'op.add_column("app_users", sa.Column("display_name"' in text
    assert 'op.add_column("app_users", sa.Column("avatar_url"' in text


def test_profile_columns_are_not_added_by_memory_runtime_ddl() -> None:
    memory_text = (ROOT / "vestry/infrastructure/rag/memory.py").read_text()

    assert "ADD COLUMN IF NOT EXISTS display_name" not in memory_text
    assert "ADD COLUMN IF NOT EXISTS avatar_url" not in memory_text


def test_app_user_carries_profile_fields() -> None:
    user = AppUser(
        id=uuid4(),
        username="jjj",
        display_name="J",
        avatar_url="https://example.test/avatar.png",
        password_hash="hash",
        is_admin=True,
        is_active=True,
        timezone="America/New_York",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    assert user.display_name == "J"
    assert user.avatar_url == "https://example.test/avatar.png"
    assert user.timezone == "America/New_York"


def test_normalize_avatar_accepts_upload_path_with_query() -> None:
    uid = uuid4()
    url = f"/uploads/avatars/{uid}.webp?v=173"
    assert UserService._normalize_avatar_url(url) == url


def test_normalize_avatar_rejects_bad_upload_path() -> None:
    with pytest.raises(ValueError):
        UserService._normalize_avatar_url("/uploads/avatars/not-a-uuid.jpg")


def test_normalize_avatar_rejects_wrong_upload_prefix() -> None:
    uid = uuid4()
    with pytest.raises(ValueError):
        UserService._normalize_avatar_url(f"/static/avatars/{uid}.jpg")


def test_normalize_avatar_rejects_double_dot_in_upload_tail() -> None:
    uid = uuid4()
    with pytest.raises(ValueError):
        UserService._normalize_avatar_url(f"/uploads/avatars/{uid}../other.jpg")


def test_normalize_avatar_rejects_path_traversal_upload_path() -> None:
    uid = uuid4()
    with pytest.raises(ValueError):
        UserService._normalize_avatar_url(f"/uploads/avatars/../{uid}.jpg")


def test_normalize_avatar_rejects_insecure_external_url() -> None:
    with pytest.raises(ValueError, match="https://"):
        UserService._normalize_avatar_url("http://example.test/avatar.png")


def test_supabase_profile_avatar_rejects_insecure_external_url() -> None:
    with pytest.raises(ValueError, match="https://"):
        profile_service_module._normalize_avatar_url("http://example.test/avatar.png")


@pytest.mark.asyncio
async def test_avatar_persist_uses_supabase_storage(monkeypatch) -> None:
    uid = uuid4()
    seen: dict[str, object] = {}

    class FakeSupabaseStorageService:
        def __init__(self, *, supabase_url: str, secret_key: str, bucket: str) -> None:
            seen["supabase_url"] = supabase_url
            seen["secret_key"] = secret_key
            seen["bucket"] = bucket

        async def upload_avatar(self, *, auth_user_id, raw, extension, content_type):
            seen["auth_user_id"] = auth_user_id
            seen["raw"] = raw
            seen["extension"] = extension
            seen["content_type"] = content_type
            return (
                "https://project.supabase.co/storage/v1/object/public/"
                "avatars/avatar.png"
            )

    monkeypatch.setattr(
        avatar_storage.settings,
        "supabase_url",
        "https://project.supabase.co",
    )
    monkeypatch.setattr(avatar_storage.settings, "supabase_secret_key", "server-secret")
    monkeypatch.setattr(
        avatar_storage.settings,
        "supabase_storage_avatar_bucket",
        "avatars",
    )
    monkeypatch.setattr(
        avatar_storage,
        "SupabaseStorageService",
        FakeSupabaseStorageService,
    )

    public_url = await avatar_storage.build_avatar_storage().upload_user_avatar(
        user_id=uid,
        raw=b"\x89PNG\r\n\x1a\navatar",
    )

    assert public_url == (
        "https://project.supabase.co/storage/v1/object/public/avatars/avatar.png"
    )
    assert seen == {
        "supabase_url": "https://project.supabase.co",
        "secret_key": "server-secret",
        "bucket": "avatars",
        "auth_user_id": uid,
        "raw": b"\x89PNG\r\n\x1a\navatar",
        "extension": "png",
        "content_type": "image/png",
    }


@pytest.mark.asyncio
async def test_local_app_avatar_storage_stays_local_when_supabase_is_configured(
    monkeypatch,
    tmp_path,
) -> None:
    uid = uuid4()

    class FailingSupabaseStorageService:
        def __init__(self, **_kwargs) -> None:
            raise AssertionError("local_app must not use Supabase Storage")

    monkeypatch.setattr(avatar_storage.settings, "runtime_mode", "local_app")
    monkeypatch.setattr(
        avatar_storage.settings,
        "supabase_url",
        "https://project.supabase.co",
    )
    monkeypatch.setattr(avatar_storage.settings, "supabase_secret_key", "server-secret")
    monkeypatch.setattr(
        avatar_storage.settings,
        "user_avatar_upload_root",
        str(tmp_path),
    )
    monkeypatch.setattr(
        avatar_storage,
        "SupabaseStorageService",
        FailingSupabaseStorageService,
    )

    public_url = await avatar_storage.build_avatar_storage().upload_user_avatar(
        user_id=uid,
        raw=b"\x89PNG\r\n\x1a\navatar",
    )

    assert public_url.startswith(f"/uploads/avatars/{uid}.png?v=")
    assert (tmp_path / "avatars" / f"{uid}.png").read_bytes() == (
        b"\x89PNG\r\n\x1a\navatar"
    )


@pytest.mark.asyncio
async def test_local_avatar_replacement_keeps_current_file_when_replace_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    uid = uuid4()
    avatars_dir = tmp_path / "avatars"
    avatars_dir.mkdir()
    current = avatars_dir / f"{uid}.jpg"
    current.write_bytes(b"current-avatar")

    def fail_replace(_source, _destination) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(avatar_storage.os, "replace", fail_replace)
    storage = avatar_storage.LocalAvatarStorage(upload_root=str(tmp_path))

    with pytest.raises(OSError, match="simulated replace failure"):
        await storage.store_avatar(
            user_id=uid,
            raw=b"replacement-avatar",
            extension="png",
            content_type="image/png",
        )

    assert current.read_bytes() == b"current-avatar"
    assert not (avatars_dir / f"{uid}.png").exists()
    assert list(avatars_dir.glob(f".{uid}.*")) == []


@pytest.mark.asyncio
async def test_local_avatar_repeated_uploads_get_distinct_cache_keys(
    tmp_path: Path,
) -> None:
    uid = uuid4()
    tokens = iter(("first", "second"))
    storage = avatar_storage.LocalAvatarStorage(
        upload_root=str(tmp_path),
        cache_token_factory=lambda: next(tokens),
    )

    first_url = await storage.store_avatar(
        user_id=uid,
        raw=b"first-avatar",
        extension="png",
        content_type="image/png",
    )
    second_url = await storage.store_avatar(
        user_id=uid,
        raw=b"second-avatar",
        extension="png",
        content_type="image/png",
    )

    assert first_url == f"/uploads/avatars/{uid}.png?v=first"
    assert second_url == f"/uploads/avatars/{uid}.png?v=second"
    assert first_url != second_url


@pytest.mark.asyncio
async def test_local_avatar_profile_failure_preserves_previous_profile_url(
    tmp_path: Path,
) -> None:
    uid = uuid4()
    avatars_dir = tmp_path / "avatars"
    avatars_dir.mkdir()
    current = avatars_dir / f"{uid}.jpg"
    current.write_bytes(b"current-avatar")
    seen: dict[str, object] = {}

    class FailingProfileService:
        async def update_avatar_only(self, *, auth_user_id, avatar_url):
            seen.update(
                {
                    "auth_user_id": auth_user_id,
                    "avatar_url": avatar_url,
                }
            )
            raise RuntimeError("simulated profile persistence failure")

    facade = product_auth.ProductAuthFacade(
        memory=None,
        avatar_storage=product_auth.AvatarStorageService(
            avatar_storage.LocalAvatarStorage(
                upload_root=str(tmp_path),
                cache_token_factory=lambda: "173",
            )
        ),
        supabase_product_auth_enabled=True,
        profile_service_factory=FailingProfileService,
    )

    with pytest.raises(RuntimeError, match="profile persistence failure"):
        await facade.update_avatar(
            user_id=uid,
            raw=b"\x89PNG\r\n\x1a\nreplacement-avatar",
        )

    assert current.read_bytes() == b"current-avatar"
    assert (avatars_dir / f"{uid}.png").read_bytes() == (
        b"\x89PNG\r\n\x1a\nreplacement-avatar"
    )
    assert seen == {
        "auth_user_id": uid,
        "avatar_url": f"/uploads/avatars/{uid}.png?v=173",
    }


@pytest.mark.asyncio
async def test_legacy_product_login_is_disabled_with_supabase(monkeypatch) -> None:
    monkeypatch.setattr(
        auth_router.settings,
        "supabase_url",
        "https://project.supabase.co",
    )

    with pytest.raises(HTTPException) as exc_info:
        await auth_router.user_login(
            body=UserLoginRequest(username="legacy", password="password123"),
            request=object(),
            response=Response(),
            memory=None,
        )

    assert exc_info.value.status_code == 410
    assert exc_info.value.detail == "Product login is handled by Supabase Auth"


@pytest.mark.asyncio
async def test_explicit_auth_session_exchange_sets_local_session_cookie(
    monkeypatch,
) -> None:
    auth_user_id = uuid4()
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-session-secret")
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/auth/session",
            "headers": [],
            "scheme": "http",
            "server": ("localhost", 8000),
        }
    )
    response = Response()

    result = await auth_router.sync_user_session(
        request=request,
        response=response,
        user=CurrentUser(
            id=auth_user_id,
            username="jjj",
            display_name="J",
            avatar_url=None,
            is_admin=False,
            via="supabase",
        ),
    )

    assert result.id == str(auth_user_id)
    set_cookie = response.headers["set-cookie"]
    assert auth_dep.USER_SESSION_COOKIE_NAME in set_cookie
    assert f"Max-Age={auth_dep.USER_SESSION_TTL_SECONDS}" in set_cookie
    assert auth_dep.USER_SESSION_TTL_SECONDS == 30 * 24 * 3600


@pytest.mark.asyncio
async def test_new_supabase_profile_provisions_starter_experts_once(
    monkeypatch,
) -> None:
    auth_user_id = uuid4()
    ensure_starter_experts = AsyncMock(return_value=[])
    marked: list[object] = []

    class FakeProfileService:
        async def mark_starter_experts_initialized(self, *, auth_user_id):
            marked.append(auth_user_id)

    monkeypatch.setattr(auth_dep, "ProfileService", FakeProfileService)

    profile = UserProfile(
        id=uuid4(),
        auth_user_id=auth_user_id,
        username="new-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
        is_active=True,
        legacy_app_user_id=None,
        timezone="America/New_York",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
        starter_experts_initialized=False,
    )
    initialized = await auth_dep._ensure_starter_experts(
        profile,
        automation_service=SimpleNamespace(
            ensure_starter_experts=ensure_starter_experts,
        ),
    )

    ensure_starter_experts.assert_awaited_once_with(
        user_id=str(auth_user_id),
        timezone_name="America/New_York",
    )
    assert marked == [auth_user_id]
    assert initialized.starter_experts_initialized is True


def test_user_session_middleware_requires_write_header_for_cookie_writes(
    monkeypatch,
) -> None:
    auth_user_id = uuid4()
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-session-secret")
    cookie = auth_dep.issue_user_session_cookie(user_id=auth_user_id)
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/transactions",
            "headers": [(b"cookie", f"vestry_session={cookie}".encode())],
            "scheme": "http",
            "server": ("localhost", 8000),
        }
    )

    assert app_module._requires_user_write_header(request) is True


def test_user_session_middleware_does_not_reissue_cookie_on_ordinary_response(
    monkeypatch,
) -> None:
    auth_user_id = uuid4()
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-session-secret")
    cookie = auth_dep.issue_user_session_cookie(user_id=auth_user_id)
    app = FastAPI()
    app.middleware("http")(app_module._user_session_middleware)

    @app.get("/transactions")
    async def list_transactions() -> dict[str, bool]:
        return {"ok": True}

    with TestClient(app) as client:
        response = client.get(
            "/transactions",
            headers={"Cookie": f"{auth_dep.USER_SESSION_COOKIE_NAME}={cookie}"},
        )

    assert response.status_code == 200
    assert "set-cookie" not in response.headers


def test_user_session_middleware_preserves_explicit_account_switch_cookie(
    monkeypatch,
) -> None:
    previous_user_id = uuid4()
    next_user_id = uuid4()
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-session-secret")
    previous_cookie = auth_dep.issue_user_session_cookie(user_id=previous_user_id)
    next_cookie = auth_dep.issue_user_session_cookie(user_id=next_user_id)

    app = FastAPI()
    app.middleware("http")(app_module._user_session_middleware)

    @app.get("/auth/me")
    async def switch_account(response: Response) -> dict[str, str]:
        response.set_cookie(
            key=auth_dep.USER_SESSION_COOKIE_NAME,
            value=next_cookie,
            path="/",
            httponly=True,
            samesite="strict",
        )
        return {"id": str(next_user_id)}

    with TestClient(app) as client:
        response = client.get(
            "/auth/me",
            headers={
                "Cookie": (f"{auth_dep.USER_SESSION_COOKIE_NAME}={previous_cookie}")
            },
        )

        assert response.status_code == 200
        set_cookie_headers = response.headers.get_list("set-cookie")
        assert len(set_cookie_headers) == 1
        parsed = SimpleCookie()
        parsed.load(set_cookie_headers[0])
        effective_cookie = parsed[auth_dep.USER_SESSION_COOKIE_NAME].value
        assert auth_dep._verify_user_session_cookie(effective_cookie) == next_user_id


def test_user_session_middleware_preserves_explicit_logout_cookie(monkeypatch) -> None:
    auth_user_id = uuid4()
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-session-secret")
    cookie = auth_dep.issue_user_session_cookie(user_id=auth_user_id)

    app = FastAPI()
    app.middleware("http")(app_module._user_session_middleware)

    @app.post("/auth/logout")
    async def logout(response: Response) -> Response:
        response.delete_cookie(
            key=auth_dep.USER_SESSION_COOKIE_NAME,
            path="/",
            httponly=True,
            samesite="strict",
        )
        response.status_code = 204
        return response

    with TestClient(app) as client:
        response = client.post(
            "/auth/logout",
            headers={"Cookie": f"{auth_dep.USER_SESSION_COOKIE_NAME}={cookie}"},
        )

        assert response.status_code == 204
        set_cookie_headers = response.headers.get_list("set-cookie")
        assert len(set_cookie_headers) == 1
        parsed = SimpleCookie()
        parsed.load(set_cookie_headers[0])
        deleted_cookie = parsed[auth_dep.USER_SESSION_COOKIE_NAME]
        assert deleted_cookie.value == ""
        assert deleted_cookie["max-age"] == "0"


@pytest.mark.asyncio
async def test_local_app_profile_bootstrap_preserves_existing_users(
    monkeypatch,
) -> None:
    requested_auth_user_id = uuid4()
    records = {}
    now = datetime.now(timezone.utc)

    class MappingResult:
        def __init__(self, record):
            self.record = record

        def mappings(self):
            return self

        def first(self):
            return self.record

        def one(self):
            return self.record

    class FakeSession:
        async def execute(self, query, params=None):
            assert "local_workspace_owner" not in str(query)
            actor = params["auth_user_id"]
            if "INSERT INTO user_profiles" in str(query):
                records[actor] = {
                    **params,
                    "id": uuid4(),
                    "avatar_url": None,
                    "is_admin": False,
                    "is_active": True,
                    "legacy_app_user_id": None,
                    "created_at": now,
                    "updated_at": now,
                }
            return MappingResult(records.get(actor))

    @asynccontextmanager
    async def fake_session_scope():
        yield FakeSession()

    monkeypatch.setattr(profile_service_module, "session_scope", fake_session_scope)
    store = AsyncMock()
    monkeypatch.setattr("vestry.runtime.provider_credentials.store_credential", store)
    profiles = ProfileService()
    first = await profiles.get_or_create_from_supabase_claims(
        auth_user_id=uuid4(), email="first@example.test"
    )
    second = await profiles.get_or_create_from_supabase_claims(
        auth_user_id=requested_auth_user_id, email="second@example.test"
    )
    returned = await profiles.get_or_create_from_supabase_claims(
        auth_user_id=first.auth_user_id, email="first@example.test"
    )
    assert first == returned
    assert second.auth_user_id == requested_auth_user_id
    assert first.id != second.id
    assert len(records) == 2
    store.assert_not_awaited()


@pytest.mark.asyncio
async def test_profile_update_writes_supabase_user_profiles(monkeypatch) -> None:
    auth_user_id = uuid4()
    seen: dict[str, object] = {}

    class FakeProfileService:
        async def update_profile(
            self,
            *,
            auth_user_id,
            username,
            display_name,
            avatar_url,
            timezone,
        ):
            seen.update(
                {
                    "auth_user_id": auth_user_id,
                    "username": username,
                    "display_name": display_name,
                    "avatar_url": avatar_url,
                    "timezone": timezone,
                }
            )
            return UserProfile(
                id=uuid4(),
                auth_user_id=auth_user_id,
                username=username,
                display_name=display_name,
                avatar_url=avatar_url,
                is_admin=False,
                is_active=True,
                legacy_app_user_id=None,
                timezone=timezone,
                created_at=datetime.now().astimezone(),
                updated_at=datetime.now().astimezone(),
            )

    class FakeAutomationService:
        async def rebase_user_timezone(self, *, user_id, timezone_name):
            seen["automation_timezone"] = {
                "user_id": user_id,
                "timezone_name": timezone_name,
            }
            return []

    monkeypatch.setattr(
        auth_router.settings,
        "supabase_url",
        "https://project.supabase.co",
    )
    monkeypatch.setattr(product_auth, "ProfileService", FakeProfileService)

    response = await auth_router.update_user_me(
        body=UserProfileUpdateRequest(
            username="jjj",
            display_name="J",
            avatar_url=(
                "https://project.supabase.co/storage/v1/object/public/"
                "avatars/a/avatar.png"
            ),
            timezone="America/New_York",
        ),
        user_write_header=USER_WRITE_HEADER_VALUE,
        user=CurrentUser(
            id=auth_user_id,
            username="old",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        ),
        memory=None,
        automation_service=FakeAutomationService(),
    )

    assert response.id == str(auth_user_id)
    assert response.username == "jjj"
    assert response.display_name == "J"
    assert seen == {
        "auth_user_id": auth_user_id,
        "username": "jjj",
        "display_name": "J",
        "avatar_url": (
            "https://project.supabase.co/storage/v1/object/public/avatars/a/avatar.png"
        ),
        "timezone": "America/New_York",
        "automation_timezone": {
            "user_id": str(auth_user_id),
            "timezone_name": "America/New_York",
        },
    }


@pytest.mark.asyncio
async def test_avatar_upload_updates_supabase_user_profile(monkeypatch) -> None:
    auth_user_id = uuid4()
    seen: dict[str, object] = {}

    class FakeProfileService:
        async def update_avatar_only(self, *, auth_user_id, avatar_url):
            seen.update({"auth_user_id": auth_user_id, "avatar_url": avatar_url})
            return UserProfile(
                id=uuid4(),
                auth_user_id=auth_user_id,
                username="jjj",
                display_name="J",
                avatar_url=avatar_url,
                is_admin=False,
                is_active=True,
                legacy_app_user_id=None,
                timezone="Asia/Hong_Kong",
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )

    class FakeUploadFile:
        def __init__(self) -> None:
            self._sent = False

        async def read(self, _size: int = -1) -> bytes:
            if self._sent:
                return b""
            self._sent = True
            return b"\x89PNG\r\n\x1a\navatar"

    async def fake_persist_user_avatar(*, user_id, raw):
        seen["persist_user_id"] = user_id
        seen["raw"] = raw
        return (
            "https://project.supabase.co/storage/v1/object/public/avatars/a/avatar.png"
        )

    monkeypatch.setattr(
        auth_router.settings,
        "supabase_url",
        "https://project.supabase.co",
    )
    monkeypatch.setattr(product_auth, "ProfileService", FakeProfileService)

    class FakeAvatarStorage:
        async def upload_user_avatar(self, *, user_id, raw):
            return await fake_persist_user_avatar(user_id=user_id, raw=raw)

    monkeypatch.setattr(
        auth_router,
        "build_avatar_storage",
        lambda: FakeAvatarStorage(),
    )

    response = await auth_router.upload_user_avatar(
        user_write_header=USER_WRITE_HEADER_VALUE,
        user=CurrentUser(
            id=auth_user_id,
            username="jjj",
            display_name="J",
            avatar_url=None,
            is_admin=False,
        ),
        memory=None,
        file=FakeUploadFile(),
    )

    assert response.id == str(auth_user_id)
    assert response.avatar_url == (
        "https://project.supabase.co/storage/v1/object/public/avatars/a/avatar.png"
    )
    assert seen == {
        "persist_user_id": auth_user_id,
        "raw": b"\x89PNG\r\n\x1a\navatar",
        "auth_user_id": auth_user_id,
        "avatar_url": (
            "https://project.supabase.co/storage/v1/object/public/avatars/a/avatar.png"
        ),
    }


@pytest.mark.asyncio
async def test_avatar_upload_rejects_oversized_file_before_storage(monkeypatch) -> None:
    auth_user_id = uuid4()
    called = False

    class OversizedUploadFile:
        def __init__(self) -> None:
            self.remaining = auth_router.AVATAR_UPLOAD_MAX_BYTES + 1

        async def read(self, size: int = -1) -> bytes:
            if self.remaining <= 0:
                return b""
            chunk_size = self.remaining if size < 0 else min(size, self.remaining)
            self.remaining -= chunk_size
            return b"x" * chunk_size

    class FakeAvatarStorage:
        async def upload_user_avatar(self, *, user_id, raw):
            nonlocal called
            _ = (user_id, raw)
            called = True
            return "https://example.test/avatar.png"

    monkeypatch.setattr(
        auth_router,
        "build_avatar_storage",
        lambda: FakeAvatarStorage(),
    )

    with pytest.raises(HTTPException) as exc_info:
        await auth_router.upload_user_avatar(
            user_write_header=USER_WRITE_HEADER_VALUE,
            user=CurrentUser(
                id=auth_user_id,
                username="jjj",
                display_name="J",
                avatar_url=None,
                is_admin=False,
            ),
            memory=None,
            file=OversizedUploadFile(),
        )

    assert exc_info.value.status_code == 413
    assert called is False


@pytest.mark.asyncio
async def test_avatar_upload_keeps_reading_after_short_nonempty_chunk(
    monkeypatch,
) -> None:
    auth_user_id = uuid4()
    called = False

    class ShortThenOversizedUploadFile:
        def __init__(self) -> None:
            self._chunks = [
                b"\x89PNG\r\n\x1a\n",
                b"x" * (auth_router.AVATAR_UPLOAD_MAX_BYTES + 1),
            ]

        async def read(self, size: int = -1) -> bytes:
            _ = size
            if not self._chunks:
                return b""
            return self._chunks.pop(0)

    class FakeAvatarStorage:
        async def upload_user_avatar(self, *, user_id, raw):
            nonlocal called
            _ = (user_id, raw)
            called = True
            return "https://example.test/avatar.png"

    monkeypatch.setattr(
        auth_router,
        "build_avatar_storage",
        lambda: FakeAvatarStorage(),
    )

    with pytest.raises(HTTPException) as exc_info:
        await auth_router.upload_user_avatar(
            user_write_header=USER_WRITE_HEADER_VALUE,
            user=CurrentUser(
                id=auth_user_id,
                username="jjj",
                display_name="J",
                avatar_url=None,
                is_admin=False,
            ),
            memory=None,
            file=ShortThenOversizedUploadFile(),
        )

    assert exc_info.value.status_code == 413
    assert called is False
