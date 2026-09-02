"""User profile lookup for Supabase-authenticated product users."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from vestry.config import get_settings
from vestry.ledger.business_date import DEFAULT_LEDGER_TIMEZONE, normalize_timezone_name
from vestry.ledger.db import session_scope

_PROFILE_RETURNING = """
    id,
    auth_user_id,
    username,
    display_name,
    avatar_url,
    is_admin,
    is_active,
    legacy_app_user_id,
    timezone,
    starter_experts_initialized,
    created_at,
    updated_at
"""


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
    timezone: str
    created_at: datetime
    updated_at: datetime
    starter_experts_initialized: bool = True


class LocalWorkspaceUserConflictError(RuntimeError):
    """Raised when a local workspace already belongs to another Supabase user."""

    def __init__(self, existing_auth_user_id: str | UUID) -> None:
        self.existing_auth_user_id = str(existing_auth_user_id)
        super().__init__(
            "Local workspace already belongs to another Supabase user. "
            "Reset or switch the local workspace before signing in as a "
            "different account."
        )


class ProfileService:
    """Read and update product profiles keyed by Supabase Auth user id."""

    async def list_active_ledger_owner_ids(self) -> list[str]:
        """Return active profile owners that already have a canonical ledger."""
        async with session_scope() as session:
            rows = await session.execute(
                text(
                    """
                    SELECT profile.auth_user_id
                    FROM user_profiles AS profile
                    JOIN ledgers AS ledger
                      ON ledger.owner_user_id = profile.auth_user_id::text
                    WHERE profile.is_active IS TRUE
                    ORDER BY profile.auth_user_id
                    """
                )
            )
            return [str(value) for value in rows.scalars().all()]

    async def get_by_auth_user_id(self, auth_user_id: str | UUID) -> UserProfile | None:
        async with session_scope() as session:
            row = await session.execute(
                text(
                    f"""
                    SELECT {_PROFILE_RETURNING}
                    FROM user_profiles
                    WHERE auth_user_id = :auth_user_id
                    """
                ),
                {"auth_user_id": UUID(str(auth_user_id))},
            )
            record = row.mappings().first()
        return self._from_mapping(record) if record is not None else None

    async def get_timezone(self, auth_user_id: str | UUID | None) -> str:
        if auth_user_id is None:
            return DEFAULT_LEDGER_TIMEZONE
        profile = await self.get_by_auth_user_id(auth_user_id)
        if profile is None:
            return DEFAULT_LEDGER_TIMEZONE
        return profile.timezone or DEFAULT_LEDGER_TIMEZONE

    async def get_or_create_from_supabase_claims(
        self,
        *,
        auth_user_id: str | UUID,
        email: str | None,
    ) -> UserProfile:
        normalized_auth_user_id = UUID(str(auth_user_id))
        existing = await self.get_by_auth_user_id(normalized_auth_user_id)
        if existing is not None:
            return existing

        if get_settings().is_local_app_runtime:
            await self._claim_local_workspace_owner(normalized_auth_user_id)
            await self._seed_env_provider_credentials(normalized_auth_user_id)

        username = _username_from_email_or_id(email, normalized_auth_user_id)
        try:
            async with session_scope() as session:
                result = await session.execute(
                    text(
                        f"""
                        INSERT INTO user_profiles (
                            auth_user_id,
                            username,
                            display_name,
                            avatar_url,
                            timezone
                        )
                        VALUES (
                            :auth_user_id,
                            :username,
                            :display_name,
                            NULL,
                            :timezone
                        )
                        RETURNING {_PROFILE_RETURNING}
                        """
                    ),
                    {
                        "auth_user_id": normalized_auth_user_id,
                        "username": username,
                        "display_name": email,
                        "timezone": DEFAULT_LEDGER_TIMEZONE,
                    },
                )
                record = result.mappings().one()
        except IntegrityError:
            async with session_scope() as session:
                result = await session.execute(
                    text(
                        f"""
                        INSERT INTO user_profiles (
                            auth_user_id,
                            username,
                            display_name,
                            avatar_url,
                            timezone
                        )
                        VALUES (
                            :auth_user_id,
                            :username,
                            :display_name,
                            NULL,
                            :timezone
                        )
                        ON CONFLICT (auth_user_id) DO UPDATE
                        SET updated_at = user_profiles.updated_at
                        RETURNING {_PROFILE_RETURNING}
                        """
                    ),
                    {
                        "auth_user_id": normalized_auth_user_id,
                        "username": f"{username}-{str(normalized_auth_user_id)[:8]}",
                        "display_name": email,
                        "timezone": DEFAULT_LEDGER_TIMEZONE,
                    },
                )
                record = result.mappings().one()
        return self._from_mapping(record)

    async def _claim_local_workspace_owner(
        self,
        auth_user_id: UUID,
    ) -> None:
        async with session_scope() as session:
            result = await session.execute(
                text(
                    """
                    INSERT INTO local_workspace_owner (id, auth_user_id)
                    VALUES (1, :auth_user_id)
                    ON CONFLICT (id) DO NOTHING
                    RETURNING auth_user_id
                    """
                ),
                {"auth_user_id": auth_user_id},
            )
            claimed_auth_user_id = result.scalar_one_or_none()
            if claimed_auth_user_id is not None:
                return
            result = await session.execute(
                text(
                    """
                    SELECT auth_user_id
                    FROM local_workspace_owner
                    WHERE id = 1
                    """
                )
            )
            existing_auth_user_id = result.scalar_one_or_none()
            if (
                existing_auth_user_id is not None
                and existing_auth_user_id != auth_user_id
            ):
                raise LocalWorkspaceUserConflictError(existing_auth_user_id)

    async def _seed_env_provider_credentials(self, auth_user_id: UUID) -> None:
        """First-login half of desktop env-key registration (see app startup).

        The startup seeder cannot run before an owner exists, so a fresh
        install registers environment keys the moment the owner claims the
        workspace. Best-effort: profile creation must not fail on this.
        """
        from vestry.runtime.provider_credentials import seed_env_credentials_for_owner

        await seed_env_credentials_for_owner(
            str(auth_user_id), stage="workspace_owner_claim"
        )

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
                    f"""
                    UPDATE user_profiles
                    SET avatar_url = :avatar_url,
                        updated_at = NOW()
                    WHERE auth_user_id = :auth_user_id
                    RETURNING {_PROFILE_RETURNING}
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
        timezone: str | None = None,
    ) -> UserProfile:
        normalized_username = _normalize_username(username)
        normalized_display_name = _normalize_display_name(display_name)
        normalized_avatar_url = _normalize_avatar_url(avatar_url)
        normalized_timezone = (
            normalize_timezone_name(timezone)
            if timezone is not None
            else None
        )
        try:
            async with session_scope() as session:
                if normalized_timezone is None:
                    result = await session.execute(
                        text(
                            f"""
                            UPDATE user_profiles
                            SET username = :username,
                                display_name = :display_name,
                                avatar_url = :avatar_url,
                                updated_at = NOW()
                            WHERE auth_user_id = :auth_user_id
                            RETURNING {_PROFILE_RETURNING}
                            """
                        ),
                        {
                            "auth_user_id": UUID(str(auth_user_id)),
                            "username": normalized_username,
                            "display_name": normalized_display_name,
                            "avatar_url": normalized_avatar_url,
                        },
                    )
                else:
                    result = await session.execute(
                        text(
                            f"""
                            UPDATE user_profiles
                            SET username = :username,
                                display_name = :display_name,
                                avatar_url = :avatar_url,
                                timezone = :timezone,
                                updated_at = NOW()
                            WHERE auth_user_id = :auth_user_id
                            RETURNING {_PROFILE_RETURNING}
                            """
                        ),
                        {
                            "auth_user_id": UUID(str(auth_user_id)),
                            "username": normalized_username,
                            "display_name": normalized_display_name,
                            "avatar_url": normalized_avatar_url,
                            "timezone": normalized_timezone,
                        },
                    )
                record = result.mappings().first()
        except IntegrityError as exc:
            raise ValueError("username is already taken") from exc
        if record is None:
            raise ValueError("user profile not found")
        return self._from_mapping(record)

    async def mark_starter_experts_initialized(
        self,
        *,
        auth_user_id: str | UUID,
    ) -> None:
        async with session_scope() as session:
            result = await session.execute(
                text(
                    """
                    UPDATE user_profiles
                    SET starter_experts_initialized = TRUE,
                        updated_at = NOW()
                    WHERE auth_user_id = :auth_user_id
                    RETURNING auth_user_id
                    """
                ),
                {"auth_user_id": UUID(str(auth_user_id))},
            )
            initialized_user_id = result.scalar_one_or_none()
        if initialized_user_id is None:
            raise ValueError("user profile not found")

    @staticmethod
    def _from_mapping(row) -> UserProfile:
        raw_tz = row.get("timezone") if hasattr(row, "get") else row["timezone"]
        try:
            timezone = normalize_timezone_name(
                str(raw_tz) if raw_tz is not None else None
            )
        except ValueError:
            timezone = DEFAULT_LEDGER_TIMEZONE
        return UserProfile(
            id=row["id"],
            auth_user_id=row["auth_user_id"],
            username=row["username"],
            display_name=row["display_name"],
            avatar_url=row["avatar_url"],
            is_admin=bool(row["is_admin"]),
            is_active=bool(row["is_active"]),
            legacy_app_user_id=row["legacy_app_user_id"],
            timezone=timezone,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            starter_experts_initialized=bool(
                row.get("starter_experts_initialized", True)
                if hasattr(row, "get")
                else row["starter_experts_initialized"]
            ),
        )


def _normalize_username(username: str) -> str:
    normalized = username.strip().lower()
    if not normalized:
        raise ValueError("username is required")
    if len(normalized) > 80:
        raise ValueError("username is too long")
    return normalized


def _username_from_email_or_id(email: str | None, auth_user_id: UUID) -> str:
    candidate = email.split("@", 1)[0] if email else f"user-{str(auth_user_id)[:8]}"
    normalized = "".join(
        char.lower() if char.isalnum() else "-" for char in candidate.strip()
    ).strip("-")
    while "--" in normalized:
        normalized = normalized.replace("--", "-")
    if not normalized:
        normalized = f"user-{str(auth_user_id)[:8]}"
    return _normalize_username(normalized[:80])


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
    if not normalized.startswith("https://"):
        raise ValueError("external avatar URL must start with https://")
    return normalized
