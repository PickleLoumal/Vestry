"""App Store lookup helpers for subscription artwork."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import httpx


@dataclass(frozen=True)
class AppStoreMetadata:
    app_id: str
    name: str
    artwork_url: str | None
    bundle_id: str | None = None
    source_url: str | None = None


def extract_app_store_id(source_url: str) -> str | None:
    try:
        parsed = urlparse(source_url.strip())
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.username or parsed.password:
        return None

    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host not in {"apps.apple.com", "itunes.apple.com"}:
        return None

    for segment in parsed.path.split("/"):
        if segment.startswith("id") and segment[2:].isdigit():
            return segment[2:]

    query_id = parse_qs(parsed.query).get("id", [None])[0]
    if isinstance(query_id, str) and query_id.isdigit():
        return query_id

    return None


async def lookup_app_store_metadata(
    source_url: str, *, country: str = "us"
) -> AppStoreMetadata:
    app_id = extract_app_store_id(source_url)
    if app_id is None:
        raise ValueError("Unsupported App Store URL")

    async with httpx.AsyncClient(timeout=5.0) as client:
        response = await client.get(
            "https://itunes.apple.com/lookup",
            params={"id": app_id, "entity": "software", "country": country},
        )
        response.raise_for_status()
        payload = response.json()

    results = payload.get("results") if isinstance(payload, dict) else None
    first = results[0] if isinstance(results, list) and results else None
    if not isinstance(first, dict):
        raise LookupError("App Store app not found")

    track_name = first.get("trackName")
    if not isinstance(track_name, str) or not track_name.strip():
        raise LookupError("App Store response did not include an app name")

    artwork_url = (
        first.get("artworkUrl512")
        or first.get("artworkUrl100")
        or first.get("artworkUrl60")
    )
    bundle_id = first.get("bundleId")

    return AppStoreMetadata(
        app_id=app_id,
        name=track_name.strip(),
        artwork_url=(
            artwork_url if isinstance(artwork_url, str) and artwork_url else None
        ),
        bundle_id=bundle_id if isinstance(bundle_id, str) and bundle_id else None,
        source_url=source_url.strip(),
    )
