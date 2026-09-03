"""Avatar storage adapters."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from uuid import UUID, uuid4

from vestry.application.services.avatar_storage import AvatarStorageService
from vestry.config import settings
from vestry.infrastructure.storage.supabase import SupabaseStorageService


def _new_cache_token() -> str:
    return uuid4().hex


class LocalAvatarStorage:
    def __init__(
        self,
        *,
        upload_root: str,
        cache_token_factory: Callable[[], str] = _new_cache_token,
    ) -> None:
        self._upload_root = upload_root
        self._cache_token_factory = cache_token_factory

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
        filename = f"{user_id}.{extension}"
        dest = avatars_dir / filename
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=avatars_dir,
                prefix=f".{user_id}.",
                delete=False,
            ) as temp_file:
                temp_path = Path(temp_file.name)
                temp_file.write(raw)
                temp_file.flush()
                os.fsync(temp_file.fileno())
            os.replace(temp_path, dest)
            temp_path = None
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

        # Keep the previous supported-format file as a bounded fallback. The
        # profile URL is persisted after this method returns; deleting a prior
        # extension here would make that still-current URL return 404 if the
        # profile write subsequently fails. AvatarStorageService admits only
        # jpg/png/webp, so this retains at most three files per user.
        return f"/uploads/avatars/{filename}?v={self._cache_token_factory()}"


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
