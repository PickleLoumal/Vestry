"""User profile lookup for Supabase-authenticated product users."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from vestry.ledger.db import session_scope


@dataclass(frozen=True, slots=True)
class UserProfile:
    id: UUID
    auth_user_id: UUID
    username: str
    display_name: str | None
    avatar_url: str | None
    is_admin: bool
    is_active: bool
    legacy_app_user_id: UUID | None
    created_at: datetime
    updated_at: datetime


class ProfileService:
    """Read and update product profiles keyed by Supabase Auth user id."""

    async def get_by_auth_user_id(self, auth_user_id: str | UUID) -> UserProfile | None:
        async with session_scope() as session:
            row = await session.execute(
                text(
                    """
                    SELECT
                        id,
                        auth_user_id,
                        username,
                        display_name,
                        avatar_url,
                        is_admin,
                        is_active,
                        legacy_app_user_id,
                        created_at,
                        updated_at
                    FROM user_profiles
                    WHERE auth_user_id = :auth_user_id
                    """
                ),
                {"auth_user_id": UUID(str(auth_user_id))},
            )
            record = row.mappings().first()
        return self._from_mapping(record) if record is not None else None

    async def update_avatar_only(
        self,
        *,
        auth_user_id: str | UUID,
        avatar_url: str | None,
    ) -> UserProfile:
        normalized_avatar_url = _normalize_avatar_url(avatar_url)
        async with session_scope() as session:
            result = await session.execute(
                text(
                    """
                    UPDATE user_profiles
                    SET avatar_url = :avatar_url,
                        updated_at = NOW()
                    WHERE auth_user_id = :auth_user_id
                    RETURNING
                        id,
                        auth_user_id,
                        username,
                        display_name,
                        avatar_url,
                        is_admin,
                        is_active,
                        legacy_app_user_id,
                        created_at,
                        updated_at
                    """
                ),
                {
                    "auth_user_id": UUID(str(auth_user_id)),
                    "avatar_url": normalized_avatar_url,
                },
            )
            record = result.mappings().first()
        if record is None:
            raise ValueError("user profile not found")
        return self._from_mapping(record)

    async def update_profile(
        self,
        *,
        auth_user_id: str | UUID,
        username: str,
        display_name: str | None,
        avatar_url: str | None,
    ) -> UserProfile:
        normalized_username = _normalize_username(username)
        normalized_display_name = _normalize_display_name(display_name)
        normalized_avatar_url = _normalize_avatar_url(avatar_url)
        try:
            async with session_scope() as session:
                result = await session.execute(
                    text(
                        """
                        UPDATE user_profiles
                        SET username = :username,
                            display_name = :display_name,
                            avatar_url = :avatar_url,
                            updated_at = NOW()
                        WHERE auth_user_id = :auth_user_id
                        RETURNING
                            id,
                            auth_user_id,
                            username,
                            display_name,
                            avatar_url,
                            is_admin,
                            is_active,
                            legacy_app_user_id,
                            created_at,
                            updated_at
                        """
                    ),
                    {
                        "auth_user_id": UUID(str(auth_user_id)),
                        "username": normalized_username,
                        "display_name": normalized_display_name,
                        "avatar_url": normalized_avatar_url,
                    },
                )
                record = result.mappings().first()
        except IntegrityError as exc:
            raise ValueError("username is already taken") from exc
        if record is None:
            raise ValueError("user profile not found")
        return self._from_mapping(record)

    @staticmethod
    def _from_mapping(row) -> UserProfile:
        return UserProfile(
            id=row["id"],
            auth_user_id=row["auth_user_id"],
            username=row["username"],
            display_name=row["display_name"],
            avatar_url=row["avatar_url"],
            is_admin=bool(row["is_admin"]),
            is_active=bool(row["is_active"]),
            legacy_app_user_id=row["legacy_app_user_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


def _normalize_username(username: str) -> str:
    normalized = username.strip().lower()
    if not normalized:
        raise ValueError("username is required")
    if len(normalized) > 80:
        raise ValueError("username is too long")
    return normalized


def _normalize_display_name(display_name: str | None) -> str | None:
    if display_name is None:
        return None
    normalized = display_name.strip()
    if not normalized:
        return None
    if len(normalized) > 120:
        raise ValueError("display name is too long")
    return normalized


def _normalize_avatar_url(avatar_url: str | None) -> str | None:
    if avatar_url is None:
        return None
    normalized = avatar_url.strip()
    if not normalized:
        return None
    if len(normalized) > 1000:
        raise ValueError("avatar URL is too long")
    path_only = normalized.split("?", 1)[0]
    if path_only.startswith("/uploads/avatars/"):
        tail = path_only[len("/uploads/avatars/") :]
        if not tail or ".." in tail or "/" in tail or "\\" in tail:
            raise ValueError("invalid avatar path")
        stem_ext = tail.rsplit(".", 1)
        if len(stem_ext) != 2:
            raise ValueError("invalid avatar path")
        stem, ext = stem_ext
        try:
            UUID(stem)
        except ValueError as exc:
            raise ValueError("invalid avatar path") from exc
        if ext.lower() not in ("jpg", "jpeg", "png", "webp"):
            raise ValueError("invalid avatar path")
        return normalized
    if not (normalized.startswith("https://") or normalized.startswith("http://")):
        raise ValueError("avatar URL must start with http:// or https://")
    return normalized
