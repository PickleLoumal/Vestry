"""Application-user persistence and password verification."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import os
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from asyncpg.exceptions import UniqueViolationError

from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.ledger.business_date import normalize_timezone_name

_PBKDF2_ALGORITHM = "pbkdf2_sha256"
_PBKDF2_ITERATIONS = 310_000
_SALT_BYTES = 16
_DUMMY_PASSWORD_HASH = (
    "pbkdf2_sha256$310000$dmVzdHJ5LWF1dGgtZHVtbXk=$"
    "Y8rDDFBTEaleEN23s7BpCP7yWTzM5DxX2CpXscjFeGk="
)


@dataclass(frozen=True, slots=True)
class AppUser:
    id: UUID
    username: str
    display_name: str | None
    avatar_url: str | None
    password_hash: str
    is_admin: bool
    is_active: bool
    timezone: str
    created_at: datetime
    updated_at: datetime


def hash_password(password: str) -> str:
    salt = os.urandom(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _PBKDF2_ITERATIONS,
    )
    return "$".join(
        (
            _PBKDF2_ALGORITHM,
            str(_PBKDF2_ITERATIONS),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        )
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations_raw, salt_raw, digest_raw = encoded.split("$", 3)
        if algorithm != _PBKDF2_ALGORITHM:
            return False
        iterations = int(iterations_raw)
        salt = base64.b64decode(salt_raw.encode("ascii"))
        expected = base64.b64decode(digest_raw.encode("ascii"))
    except Exception:
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual, expected)


class UserService:
    def __init__(self, memory: RuntimeStore) -> None:
        self._memory = memory

    async def create_user(
        self,
        *,
        username: str,
        password: str,
        is_admin: bool = False,
    ) -> AppUser:
        normalized = self._normalize_username(username)
        self._validate_password(password)
        password_hash = await asyncio.to_thread(hash_password, password)
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO app_users (username, password_hash, is_admin)
                VALUES ($1, $2, $3)
                RETURNING *
                """,
                normalized,
                password_hash,
                is_admin,
            )
        if row is None:
            raise RuntimeError("failed to create user")
        return self._from_row(row)

    async def get_by_id(self, user_id: UUID | str) -> AppUser | None:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM app_users WHERE id = $1",
                UUID(str(user_id)),
            )
        return self._from_row(row) if row is not None else None

    async def get_by_username(self, username: str) -> AppUser | None:
        normalized = self._normalize_username(username)
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM app_users WHERE username = $1",
                normalized,
            )
        return self._from_row(row) if row is not None else None

    async def authenticate(self, *, username: str, password: str) -> AppUser | None:
        user = await self.get_by_username(username)
        encoded = (
            user.password_hash
            if user is not None and user.is_active
            else _DUMMY_PASSWORD_HASH
        )
        password_matches = await asyncio.to_thread(verify_password, password, encoded)
        if user is None or not user.is_active or not password_matches:
            return None
        return user

    async def update_avatar_only(
        self,
        *,
        user_id: UUID | str,
        avatar_url: str | None,
    ) -> AppUser:
        normalized_avatar_url = self._normalize_avatar_url(avatar_url)
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                UPDATE app_users
                SET avatar_url = $2,
                    updated_at = NOW()
                WHERE id = $1
                RETURNING *
                """,
                UUID(str(user_id)),
                normalized_avatar_url,
            )
        if row is None:
            raise ValueError("user not found")
        return self._from_row(row)

    async def update_profile(
        self,
        *,
        user_id: UUID | str,
        username: str,
        display_name: str | None,
        avatar_url: str | None,
        timezone: str | None = None,
    ) -> AppUser:
        normalized_username = self._normalize_username(username)
        normalized_display_name = self._normalize_display_name(display_name)
        normalized_avatar_url = self._normalize_avatar_url(avatar_url)
        normalized_timezone = (
            normalize_timezone_name(timezone) if timezone is not None else None
        )
        async with self._memory._connection() as conn:
            existing = await conn.fetchrow(
                "SELECT id FROM app_users WHERE username = $1 AND id <> $2",
                normalized_username,
                UUID(str(user_id)),
            )
            if existing is not None:
                raise ValueError("username is already taken")
            try:
                row = await conn.fetchrow(
                    """
                    UPDATE app_users
                    SET username = $2,
                        display_name = $3,
                        avatar_url = $4,
                        timezone = COALESCE($5, timezone),
                        updated_at = NOW()
                    WHERE id = $1
                    RETURNING *
                    """,
                    UUID(str(user_id)),
                    normalized_username,
                    normalized_display_name,
                    normalized_avatar_url,
                    normalized_timezone,
                )
            except UniqueViolationError as exc:
                raise ValueError("username is already taken") from exc
        if row is None:
            raise ValueError("user not found")
        return self._from_row(row)

    @staticmethod
    def _normalize_username(username: str) -> str:
        normalized = username.strip().lower()
        if not normalized:
            raise ValueError("username is required")
        if len(normalized) > 80:
            raise ValueError("username is too long")
        return normalized

    @staticmethod
    def _validate_password(password: str) -> None:
        if len(password) < 8:
            raise ValueError("password must be at least 8 characters")

    @staticmethod
    def _normalize_display_name(display_name: str | None) -> str | None:
        if display_name is None:
            return None
        normalized = display_name.strip()
        if not normalized:
            return None
        if len(normalized) > 120:
            raise ValueError("display name is too long")
        return normalized

    @staticmethod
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

    @staticmethod
    def _from_row(row) -> AppUser:
        data = dict(row)
        return AppUser(
            id=data["id"],
            username=data["username"],
            display_name=data.get("display_name"),
            avatar_url=data.get("avatar_url"),
            password_hash=data["password_hash"],
            is_admin=bool(data["is_admin"]),
            is_active=bool(data["is_active"]),
            timezone=normalize_timezone_name(data.get("timezone")),
            created_at=data["created_at"],
            updated_at=data["updated_at"],
        )
