from __future__ import annotations

from urllib.parse import parse_qs, urlsplit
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
    assert public_url.split("?", 1)[0] == (
        f"https://project-ref.supabase.co/storage/v1/object/public/avatars/{user_id}/avatar.png"
    )


@pytest.mark.asyncio
async def test_avatar_replacement_refreshes_url_but_reuses_object() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"Key": "avatars/path"})

    user_id = uuid4()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        service = SupabaseStorageService(
            supabase_url="https://project-ref.supabase.co",
            secret_key="server-secret-key",
            client=client,
        )
        urls = [
            await service.upload_avatar(
                auth_user_id=user_id,
                raw=raw,
                extension="png",
                content_type="image/png",
            )
            for raw in (b"first-avatar", b"replacement-avatar")
        ]

    assert urls[0] != urls[1]
    assert requests[0].url == requests[1].url
    assert requests[0].content == b"first-avatar"
    assert requests[1].content == b"replacement-avatar"
    assert all(request.headers["x-upsert"] == "true" for request in requests)
    assert urlsplit(urls[0]).path == urlsplit(urls[1]).path
    nonces = [parse_qs(urlsplit(url).query)["cacheNonce"][0] for url in urls]
    assert all(nonces)
    assert nonces[0] != nonces[1]


@pytest.mark.parametrize(
    "supabase_url",
    [
        "http://project-ref.supabase.co",
        "ftp://project-ref.supabase.co",
        "project-ref.supabase.co",
        "https://user:password@project-ref.supabase.co",
        "https://project-ref.supabase.co/storage",
        "https://project-ref.supabase.co//",
        "https://project-ref.supabase.co/?token=secret",
        "https://project-ref.supabase.co/#fragment",
        "https://project-ref.supabase.co?",
        "https://project-ref.supabase.co#",
        "https://project-ref.supabase.co:not-a-port",
        "https://project-ref.supabase.co:70000",
        "https://[::1",
    ],
)
def test_supabase_storage_rejects_urls_that_are_not_clean_safe_origins(
    supabase_url: str,
) -> None:
    with pytest.raises(ValueError, match="Supabase URL"):
        SupabaseStorageService(
            supabase_url=supabase_url,
            secret_key="server-secret-key",
        )


def test_supabase_url_validation_never_exposes_rejected_userinfo() -> None:
    with pytest.raises(ValueError) as exc_info:
        SupabaseStorageService(
            supabase_url="https://alice:super-secret@project-ref.supabase.co",
            secret_key="server-secret-key",
        )

    message = str(exc_info.value)
    assert "alice" not in message
    assert "super-secret" not in message


@pytest.mark.parametrize(
    ("supabase_url", "expected_origin"),
    [
        ("https://project-ref.supabase.co/", "https://project-ref.supabase.co"),
        (
            "https://project-ref.supabase.co:8443",
            "https://project-ref.supabase.co:8443",
        ),
        ("http://localhost:54321", "http://localhost:54321"),
        ("http://api.localhost:54321/", "http://api.localhost:54321"),
        ("http://127.0.0.1:54321", "http://127.0.0.1:54321"),
        ("http://[::1]:54321", "http://[::1]:54321"),
    ],
)
def test_supabase_storage_accepts_https_remote_and_http_loopback_origins(
    supabase_url: str,
    expected_origin: str,
) -> None:
    service = SupabaseStorageService(
        supabase_url=supabase_url,
        secret_key="server-secret-key",
    )

    assert service._supabase_url == expected_origin
