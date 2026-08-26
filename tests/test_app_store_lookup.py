from __future__ import annotations

import pytest

from vestry.application.services import subscription_icons
from vestry.application.services.app_store import AppStoreMetadata, extract_app_store_id
from vestry.application.services.subscription_icons import resolve_subscription_icon


@pytest.mark.parametrize(
    ("source_url", "expected"),
    [
        ("https://apps.apple.com/us/app/chatgpt/id6448311069", "6448311069"),
        ("https://apps.apple.com:443/us/app/chatgpt/id6448311069", "6448311069"),
        ("https://apps.apple.com/app/id6448311069?uo=4", "6448311069"),
        ("https://itunes.apple.com/lookup?id=6448311069", "6448311069"),
        ("http://apps.apple.com/us/app/chatgpt/id6448311069", None),
        ("javascript://apps.apple.com/us/app/chatgpt/id6448311069", None),
        ("ftp://apps.apple.com/us/app/chatgpt/id6448311069", None),
        ("https://example.com@apps.apple.com/us/app/chatgpt/id6448311069", None),
        ("https://example.com/app/id6448311069", None),
        ("not a url", None),
    ],
)
def test_extract_app_store_id(source_url: str, expected: str | None) -> None:
    assert extract_app_store_id(source_url) == expected


@pytest.mark.anyio
async def test_subscription_icon_resolver_uses_app_store_artwork(monkeypatch) -> None:
    async def fake_lookup(source_url: str) -> AppStoreMetadata:
        return AppStoreMetadata(
            app_id="363590051",
            name="Netflix",
            artwork_url="https://is1-ssl.mzstatic.com/image/thumb/netflix.jpg",
            source_url=source_url,
        )

    monkeypatch.setattr(subscription_icons, "lookup_app_store_metadata", fake_lookup)

    icon = await resolve_subscription_icon(
        "Netflix", "https://apps.apple.com/us/app/netflix/id363590051"
    )

    assert icon.icon_source == "app_store"
    assert icon.icon_key == "363590051"
    assert icon.icon_url == "https://is1-ssl.mzstatic.com/image/thumb/netflix.jpg"


@pytest.mark.anyio
async def test_subscription_icon_resolver_uses_canonical_brand_app_store_artwork(
    monkeypatch,
) -> None:
    requested_urls: list[str] = []

    async def fake_lookup(source_url: str) -> AppStoreMetadata:
        requested_urls.append(source_url)
        return AppStoreMetadata(
            app_id="324684580",
            name="Spotify",
            artwork_url="https://is1-ssl.mzstatic.com/image/thumb/spotify.jpg",
            source_url=source_url,
        )

    monkeypatch.setattr(subscription_icons, "lookup_app_store_metadata", fake_lookup)

    icon = await resolve_subscription_icon("Spotify Premium")

    assert requested_urls == [
        "https://apps.apple.com/us/app/spotify-music-and-podcasts/id324684580"
    ]
    assert icon.icon_source == "app_store"
    assert icon.icon_key == "324684580"
    assert icon.icon_url == "https://is1-ssl.mzstatic.com/image/thumb/spotify.jpg"


@pytest.mark.anyio
async def test_canonical_brand_lookup_failure_falls_back_to_monogram(
    monkeypatch,
) -> None:
    async def failed_lookup(_source_url: str) -> AppStoreMetadata:
        raise RuntimeError("offline")

    monkeypatch.setattr(subscription_icons, "lookup_app_store_metadata", failed_lookup)

    icon = await resolve_subscription_icon("Spotify Premium")

    assert icon.icon_source == "monogram"
    assert icon.icon_key is None
    assert icon.icon_url is None


@pytest.mark.anyio
async def test_subscription_icon_resolver_falls_back_to_favicon_for_custom_url() -> (
    None
):
    icon = await resolve_subscription_icon("Custom", "https://example.com/app")

    assert icon.icon_source == "favicon"
    assert icon.icon_key is None
    assert (
        icon.icon_url == "https://www.google.com/s2/favicons?domain=example.com&sz=64"
    )
