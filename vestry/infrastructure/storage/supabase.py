"""Supabase Storage adapter."""

from __future__ import annotations

from uuid import UUID

import httpx


class SupabaseStorageService:
    def __init__(
        self,
        *,
        supabase_url: str,
        secret_key: str,
        bucket: str = "avatars",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._supabase_url = supabase_url.rstrip("/")
        self._secret_key = secret_key
        self._bucket = bucket.strip("/")
        self._client = client

    async def upload_avatar(
        self,
        *,
        auth_user_id: UUID,
        raw: bytes,
        extension: str,
        content_type: str,
    ) -> str:
        ext = extension.lower().lstrip(".")
        object_path = f"{auth_user_id}/avatar.{ext}"
        upload_url = (
            f"{self._supabase_url}/storage/v1/object/"
            f"{self._bucket}/{object_path}"
        )
        headers = {
            "Authorization": f"Bearer {self._secret_key}",
            "apikey": self._secret_key,
            "Content-Type": content_type,
            "x-upsert": "true",
        }

        if self._client is not None:
            response = await self._client.post(upload_url, content=raw, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(upload_url, content=raw, headers=headers)
        response.raise_for_status()
        return (
            f"{self._supabase_url}/storage/v1/object/public/"
            f"{self._bucket}/{object_path}"
        )
