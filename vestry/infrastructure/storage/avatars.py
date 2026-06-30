"""Avatar storage adapters."""

from __future__ import annotations

import time
from pathlib import Path
from uuid import UUID

from vestry.application.services.avatar_storage import AvatarStorageService
from vestry.config import settings
from vestry.infrastructure.storage.supabase import SupabaseStorageService


class LocalAvatarStorage:
    def __init__(self, *, upload_root: str, clock=time.time) -> None:
        self._upload_root = upload_root
        self._clock = clock

    async def store_avatar(
        self,
        *,
        user_id: UUID,
        raw: bytes,
        extension: str,
        content_type: str,
    ) -> str:
        del content_type
        root = Path(self._upload_root).resolve()
        avatars_dir = root / "avatars"
        avatars_dir.mkdir(parents=True, exist_ok=True)
        for existing in avatars_dir.glob(f"{user_id}.*"):
            if existing.is_file():
                existing.unlink()
        filename = f"{user_id}.{extension}"
        dest = avatars_dir / filename
        dest.write_bytes(raw)
        return f"/uploads/avatars/{filename}?v={int(self._clock())}"


class SupabaseAvatarStorage:
    def __init__(self, *, supabase_url: str, secret_key: str, bucket: str) -> None:
        self._supabase_url = supabase_url
        self._secret_key = secret_key
        self._bucket = bucket

    async def store_avatar(
        self,
        *,
        user_id: UUID,
        raw: bytes,
        extension: str,
        content_type: str,
    ) -> str:
        return await SupabaseStorageService(
            supabase_url=self._supabase_url,
            secret_key=self._secret_key,
            bucket=self._bucket,
        ).upload_avatar(
            auth_user_id=user_id,
            raw=raw,
            extension=extension,
            content_type=content_type,
        )


def build_avatar_storage() -> AvatarStorageService:
    if (
        not settings.is_local_app_runtime
        and settings.supabase_url
        and settings.supabase_secret_key
    ):
        return AvatarStorageService(
            SupabaseAvatarStorage(
                supabase_url=settings.supabase_url,
                secret_key=settings.supabase_secret_key,
                bucket=settings.supabase_storage_avatar_bucket,
            )
        )
    return AvatarStorageService(
        LocalAvatarStorage(upload_root=settings.user_avatar_upload_root)
    )
