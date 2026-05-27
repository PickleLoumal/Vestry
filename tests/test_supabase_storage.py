from __future__ import annotations

from uuid import uuid4

import httpx
import pytest

from vestry.infrastructure.storage.supabase import SupabaseStorageService


@pytest.mark.asyncio
async def test_supabase_storage_uploads_avatar_to_stable_user_path() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"Key": "avatars/path"})

    service = SupabaseStorageService(
        supabase_url="https://project-ref.supabase.co",
        secret_key="server-secret-key",
        bucket="avatars",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    user_id = uuid4()

    public_url = await service.upload_avatar(
        auth_user_id=user_id,
        raw=b"\x89PNG\r\n\x1a\navatar",
        extension="png",
        content_type="image/png",
    )

    assert requests
    request = requests[0]
    assert str(request.url) == (
        f"https://project-ref.supabase.co/storage/v1/object/avatars/{user_id}/avatar.png"
    )
    assert request.headers["authorization"] == "Bearer server-secret-key"
    assert request.headers["apikey"] == "server-secret-key"
    assert request.headers["content-type"] == "image/png"
    assert request.headers["x-upsert"] == "true"
    assert public_url == (
        f"https://project-ref.supabase.co/storage/v1/object/public/avatars/{user_id}/avatar.png"
    )
