"""Server-side Apple WeatherKit adapter. No credentials leave this module."""

from __future__ import annotations

import base64
import json
import math
import re
import time
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from vestry.config import Settings


class WeatherKitConfigurationError(ValueError):
    """WeatherKit cannot be used with the current server configuration."""


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def create_token(config: Settings) -> str:
    # The desktop sidecar is user-owned, not a trusted credential server.
    if config.runtime_mode != "server":
        raise WeatherKitConfigurationError("WeatherKit signing requires server mode")
    if not all(
        (
            config.weatherkit_team_id,
            config.weatherkit_key_id,
            config.weatherkit_service_id,
            config.weatherkit_private_key_path,
        )
    ):
        raise WeatherKitConfigurationError("WeatherKit credentials are incomplete")
    try:
        key = serialization.load_pem_private_key(
            Path(config.weatherkit_private_key_path).read_bytes(), password=None
        )
    except (OSError, ValueError, TypeError) as exc:
        raise WeatherKitConfigurationError(
            "Cannot load WeatherKit signing key"
        ) from exc
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(
        key.curve, ec.SECP256R1
    ):
        raise WeatherKitConfigurationError("WeatherKit requires a P-256 private key")
    now = int(time.time())
    header = {
        "alg": "ES256",
        "kid": config.weatherkit_key_id,
        "id": f"{config.weatherkit_team_id}.{config.weatherkit_service_id}",
    }
    claims = {
        "iss": config.weatherkit_team_id,
        "iat": now,
        "exp": now + 300,
        "sub": config.weatherkit_service_id,
    }
    message = ".".join(
        _base64url(json.dumps(part, separators=(",", ":")).encode())
        for part in (header, claims)
    )
    r, s = decode_dss_signature(key.sign(message.encode(), ec.ECDSA(hashes.SHA256())))
    signature = _base64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"{message}.{signature}"


async def fetch_current_weather(
    client: httpx.AsyncClient, config: Settings, latitude: float, longitude: float
) -> dict[str, Any]:
    token = create_token(config)
    response = await client.get(
        f"https://weatherkit.apple.com/api/v1/weather/en/{latitude}/{longitude}",
        params={"dataSets": "currentWeather", "timezone": "Asia/Hong_Kong"},
        headers={"Authorization": f"Bearer {token}"},
    )
    response.raise_for_status()
    current = response.json()["currentWeather"]
    temperature = current["temperature"]
    condition = current["conditionCode"]
    if (
        isinstance(temperature, bool)
        or not isinstance(temperature, (int, float))
        or not math.isfinite(temperature)
        or not isinstance(condition, str)
        or not condition
    ):
        raise ValueError("Invalid WeatherKit current weather")
    return {
        "temperature": temperature,
        "weather": re.sub(r"(?<=[a-z])(?=[A-Z])", " ", condition).lower(),
        "condition_code": condition,
        "provider": "weatherkit",
        "attribution": {
            "service_name": "Apple Weather",
            "legal_url": current["metadata"]["attributionURL"],
        },
    }
