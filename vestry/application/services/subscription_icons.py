"""Subscription icon resolution helpers."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

from vestry.application.services.app_store import (
    extract_app_store_id,
    lookup_app_store_metadata,
)

_CANONICAL_APP_STORE_URLS = {
    "spotify": "https://apps.apple.com/us/app/spotify-music-and-podcasts/id324684580",
    "spotify premium": "https://apps.apple.com/us/app/spotify-music-and-podcasts/id324684580",
}


@dataclass(frozen=True)
class SubscriptionIconIdentity:
    icon_source: str
    icon_key: str | None = None
    icon_url: str | None = None


def normalize_host(host: str) -> str:
    normalized = host.lower().strip().rstrip(".")
    return normalized[4:] if normalized.startswith("www.") else normalized


def extract_domain(value: str | None) -> str | None:
    if not value:
        return None
    candidate = value.strip()
    if not candidate:
        return None
    try:
        parsed = urlparse(candidate if "://" in candidate else f"https://{candidate}")
    except ValueError:
        return None
    return normalize_host(parsed.hostname or "") or None


async def resolve_subscription_icon(
    name: str, source_url: str | None = None
) -> SubscriptionIconIdentity:
    normalized_name = " ".join(name.lower().split())
    app_store_url = (
        source_url
        if source_url and extract_app_store_id(source_url)
        else _CANONICAL_APP_STORE_URLS.get(normalized_name)
    )

    if app_store_url:
        metadata = None
        try:
            metadata = await lookup_app_store_metadata(app_store_url)
        except Exception:
            if source_url and extract_app_store_id(source_url):
                return SubscriptionIconIdentity(icon_source="monogram")
        if metadata is not None and metadata.artwork_url:
            return SubscriptionIconIdentity(
                icon_source="app_store",
                icon_key=metadata.app_id,
                icon_url=metadata.artwork_url,
            )

    domain = extract_domain(source_url)
    if domain:
        return SubscriptionIconIdentity(
            icon_source="favicon",
            icon_url=f"https://www.google.com/s2/favicons?domain={domain}&sz=64",
        )

    return SubscriptionIconIdentity(icon_source="monogram")
