from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response

from vestry.application.services import product_auth
from vestry.application.services.profiles import UserProfile
from vestry.application.services.users import AppUser, UserService
from vestry.infrastructure.storage import avatars as avatar_storage
from vestry.presentation.dependencies.auth import USER_WRITE_HEADER_VALUE, CurrentUser
from vestry.presentation.routers import auth as auth_router
from vestry.presentation.schemas.auth import UserLoginRequest, UserProfileUpdateRequest

ROOT = Path(__file__).resolve().parents[1]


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
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    assert user.display_name == "J"
    assert user.avatar_url == "https://example.test/avatar.png"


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
        ):
            seen.update(
                {
                    "auth_user_id": auth_user_id,
                    "username": username,
                    "display_name": display_name,
                    "avatar_url": avatar_url,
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
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )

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
