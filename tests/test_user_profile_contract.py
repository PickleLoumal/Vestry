from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from vestry.application.services.users import AppUser, UserService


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
