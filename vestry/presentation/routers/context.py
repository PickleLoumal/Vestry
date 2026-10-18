"""
Environment context router.

Provides weather data for a fixed location (Hong Kong).
"""

from __future__ import annotations

import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends

from vestry.config import settings
from vestry.infrastructure.clients.weatherkit import (
    WeatherKitConfigurationError,
    fetch_current_weather,
)
from vestry.logging import get_logger
from vestry.presentation.dependencies import CurrentUser, get_current_user

router = APIRouter()
logger = get_logger(__name__)

# ── Fixed location ──────────────────────────────────────────────────────────

_CITY = "Hong Kong"
_LAT = 22.3193
_LON = 114.1694

# ── In-memory cache (single entry, 5-min TTL) ──────────────────────────────

_cache: tuple[float, dict[str, Any]] | None = None
_CACHE_TTL = 300  # seconds

# ── WMO weather code → short label ─────────────────────────────────────────

_WMO_LABELS: dict[int, str] = {
    0: "clear",
    1: "mostly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "rime fog",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    56: "freezing drizzle",
    57: "heavy freezing drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    66: "freezing rain",
    67: "heavy freezing rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light showers",
    81: "showers",
    82: "heavy showers",
    85: "light snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm w/ hail",
    99: "heavy thunderstorm w/ hail",
}


def _weather_label(code: int) -> str:
    return _WMO_LABELS.get(code, "unknown")


# ── Endpoint ────────────────────────────────────────────────────────────────


@router.get("/environment")
async def get_environment(
    current_user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Return environment context for Hong Kong: city, timezone, temperature, weather.

    Weather fetched from the configured provider. Successful results cached for 5 min.
    WeatherKit requires credentials on a trusted server. No automatic provider fallback.
    """
    global _cache

    # Weather is location-scoped and cacheable. Timezone is user-scoped and
    # must always come from the authenticated profile, never from this cache.
    if (
        _cache
        and (time.time() - _cache[0]) < _CACHE_TTL
        and _cache[1].get("provider") == settings.weather_provider
    ):
        return {**_cache[1], "timezone": current_user.timezone}

    result: dict[str, Any] = {
        "city": _CITY,
        "temperature": None,
        "weather": None,
        "provider": settings.weather_provider,
        "status": "unavailable",
        "attribution": None,
    }

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            if settings.weather_provider == "weatherkit":
                result.update(await fetch_current_weather(client, settings, _LAT, _LON))
                result["status"] = "ok"
                _cache = (time.time(), result)
                return {**result, "timezone": current_user.timezone}
            resp = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": _LAT,
                    "longitude": _LON,
                    "current_weather": "true",
                },
            )
            if resp.status_code == 200:
                cw = resp.json().get("current_weather")
                if cw:
                    result["temperature"] = cw.get("temperature")
                    code = cw.get("weathercode")
                    if isinstance(code, int):
                        result["weather"] = _weather_label(code)
                    if (
                        result["temperature"] is not None
                        and result["weather"] is not None
                    ):
                        result["status"] = "ok"
    except WeatherKitConfigurationError:
        result["status"] = "not_configured"
        logger.warning("weatherkit_not_configured")
    except Exception:
        # Never log upstream response bodies, tokens or private-key file paths.
        logger.warning("weather_request_failed", provider=settings.weather_provider)

    if result["status"] == "ok":
        _cache = (time.time(), result)
    return {**result, "timezone": current_user.timezone}
