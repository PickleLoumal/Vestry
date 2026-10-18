import base64
import json
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from vestry.config import Settings
from vestry.infrastructure.clients.weatherkit import (
    WeatherKitConfigurationError,
    create_token,
    fetch_current_weather,
)
from vestry.presentation.routers import context


@pytest.fixture
def credentials(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "weather.p8"
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    config = Settings(
        _env_file=None,
        runtime_mode="server",
        weather_provider="weatherkit",
        weatherkit_team_id="TEAM123456",
        weatherkit_key_id="KEY1234567",
        weatherkit_service_id="com.example.weather",
        weatherkit_private_key_path=str(path),
    )
    return config, key


def decode(part):
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def test_token_signature_and_apple_claims(credentials):
    config, key = credentials
    header, payload, signature = create_token(config).split(".")
    assert json.loads(decode(header)) == {
        "alg": "ES256",
        "kid": "KEY1234567",
        "id": "TEAM123456.com.example.weather",
    }
    claims = json.loads(decode(payload))
    assert set(claims) == {"iss", "iat", "exp", "sub"}
    assert claims["iss"] == "TEAM123456"
    assert claims["sub"] == "com.example.weather"
    assert claims["exp"] - claims["iat"] == 300
    raw = decode(signature)
    assert len(raw) == 64
    der = encode_dss_signature(
        int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")
    )
    key.public_key().verify(
        der, f"{header}.{payload}".encode(), ec.ECDSA(hashes.SHA256())
    )


@pytest.mark.parametrize("mode", ["local_app", "public_site"])
def test_no_signing_in_distributed_app(credentials, mode):
    config, _ = credentials
    config.runtime_mode = mode
    with pytest.raises(WeatherKitConfigurationError):
        create_token(config)


@pytest.mark.asyncio
async def test_weatherkit_request_and_normalization(credentials):
    config, _ = credentials

    def respond(request):
        assert str(request.url).startswith(
            "https://weatherkit.apple.com/api/v1/weather/en/22.3193/114.1694?"
        )
        assert request.url.params["dataSets"] == "currentWeather"
        assert request.headers["Authorization"].startswith("Bearer ")
        return httpx.Response(
            200,
            json={
                "currentWeather": {
                    "temperature": 23.6,
                    "conditionCode": "PartlyCloudy",
                    "metadata": {
                        "attributionURL": "https://weatherkit.apple.com/legal-attribution.html"
                    },
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await fetch_current_weather(client, config, 22.3193, 114.1694)
    assert result["temperature"] == 23.6
    assert result["weather"] == "partly cloudy"
    assert result["attribution"]["service_name"] == "Apple Weather"
    assert "Bearer" not in json.dumps(result)


@pytest.mark.asyncio
async def test_missing_credentials_do_not_fallback_or_cache(monkeypatch):
    monkeypatch.setattr(
        context, "settings", Settings(_env_file=None, weather_provider="weatherkit")
    )
    monkeypatch.setattr(context, "_cache", None)
    result = await context.get_environment(SimpleNamespace(timezone="Asia/Hong_Kong"))
    assert result["status"] == "not_configured"
    assert result["provider"] == "weatherkit"
    assert result["temperature"] is None
    assert context._cache is None


@pytest.mark.asyncio
async def test_cache_preserves_user_timezone_and_expires(monkeypatch, credentials):
    config, _ = credentials
    monkeypatch.setattr(context, "settings", config)
    monkeypatch.setattr(context, "_cache", None)
    calls = []

    async def fetch(*_args):
        calls.append(1)
        return {"temperature": 24, "weather": "clear", "provider": "weatherkit"}

    monkeypatch.setattr(context, "fetch_current_weather", fetch)
    await context.get_environment(SimpleNamespace(timezone="Asia/Hong_Kong"))
    result = await context.get_environment(SimpleNamespace(timezone="Europe/London"))
    assert result["timezone"] == "Europe/London"
    assert len(calls) == 1
    monkeypatch.setattr(context, "_cache", (0, context._cache[1]))
    await context.get_environment(SimpleNamespace(timezone="Europe/London"))
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_failure_is_redacted_and_not_cached(monkeypatch, credentials):
    config, _ = credentials
    monkeypatch.setattr(context, "settings", config)
    monkeypatch.setattr(context, "_cache", None)

    async def fail(*_args):
        raise ValueError("private signing material")

    monkeypatch.setattr(context, "fetch_current_weather", fail)
    result = await context.get_environment(SimpleNamespace(timezone="Asia/Hong_Kong"))
    assert result["status"] == "unavailable"
    assert "private signing material" not in json.dumps(result)
    assert context._cache is None
