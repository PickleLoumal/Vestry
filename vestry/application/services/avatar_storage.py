"""Avatar validation and storage port for product auth profiles."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

_AVATAR_MAX_BYTES = 2 * 1024 * 1024
_CONTENT_TYPES = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


class AvatarTooLargeError(ValueError):
    """Raised when an avatar payload exceeds the product upload limit."""


class UnsupportedAvatarImageError(ValueError):
    """Raised when an avatar payload is not a supported image format."""


class AvatarStorageError(RuntimeError):
    """Raised when the selected storage backend fails."""


class AvatarStoragePort(Protocol):
    async def store_avatar(
        self,
        *,
        user_id: UUID,
        raw: bytes,
        extension: str,
        content_type: str,
    ) -> str: ...


def detect_image_format(data: bytes) -> str | None:
    """Return storage extension key: jpg | png | webp."""
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return None


class AvatarStorageService:
    def __init__(
        self,
        port: AvatarStoragePort,
        *,
        max_bytes: int = _AVATAR_MAX_BYTES,
    ) -> None:
        self._port = port
        self._max_bytes = max_bytes

    async def upload_user_avatar(self, *, user_id: UUID, raw: bytes) -> str:
        if len(raw) > self._max_bytes:
            raise AvatarTooLargeError("Avatar file too large (max 2MB)")
        fmt = detect_image_format(raw)
        if fmt is None:
            raise UnsupportedAvatarImageError(
                "unsupported or corrupt image (use JPEG, PNG, or WebP)"
            )
        try:
            return await self._port.store_avatar(
                user_id=user_id,
                raw=raw,
                extension=fmt,
                content_type=_CONTENT_TYPES[fmt],
            )
        except Exception as exc:
            raise AvatarStorageError("Avatar upload failed") from exc
