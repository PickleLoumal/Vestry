"""Supabase Storage adapter."""

from __future__ import annotations

from ipaddress import ip_address
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx


def _is_loopback_host(hostname: str) -> bool:
    if hostname == "localhost" or hostname.endswith(".localhost"):
        return True
    try:
        return ip_address(hostname).is_loopback
    except ValueError:
        return False


def _validate_supabase_url(supabase_url: str) -> str:
    if not supabase_url or supabase_url != supabase_url.strip():
        raise ValueError("Supabase URL must be a clean origin")
    try:
        parsed = urlsplit(supabase_url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Supabase URL must be a valid origin") from exc

    if (
        hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or "?" in supabase_url
        or "#" in supabase_url
        or parsed.netloc.endswith(":")
    ):
        raise ValueError("Supabase URL must be a clean origin")
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and _is_loopback_host(hostname)
    ):
        raise ValueError("Supabase URL must use HTTPS unless it targets loopback")

    host = f"[{hostname}]" if ":" in hostname else hostname
    return f"{parsed.scheme}://{host}{f':{port}' if port is not None else ''}"


class SupabaseStorageService:
    def __init__(
        self,
        *,
        supabase_url: str,
        secret_key: str,
        bucket: str = "avatars",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._supabase_url = _validate_supabase_url(supabase_url)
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
            f"{self._supabase_url}/storage/v1/object/{self._bucket}/{object_path}"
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
        # Replacing the stable object must also refresh browser/CDN cache keys.
        return (
            f"{self._supabase_url}/storage/v1/object/public/"
            f"{self._bucket}/{object_path}?cacheNonce={uuid4().hex}"
        )
