from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from vestry.config import settings
from vestry.runtime import credential_verification as cv

OWNER = "00000000-0000-0000-0000-000000000001"


@pytest.fixture(autouse=True)
def usage_records(monkeypatch):
    async def start(**kwargs):
        return SimpleNamespace(
            **kwargs,
            fallback_provider_request_id="test-attempt",
            request_started_at=datetime.now(timezone.utc),
        )

    started = AsyncMock(side_effect=start)
    recorded = AsyncMock()
    uncertain = AsyncMock()
    monkeypatch.setattr(cv, "start_provider_usage_attempt", started)
    monkeypatch.setattr(cv, "record_ai_usage", recorded)
    monkeypatch.setattr(cv, "mark_provider_usage_attempt_uncertain", uncertain)
    return started, recorded, uncertain


def install_transport(monkeypatch, handler):
    options = []
    original = httpx.AsyncClient

    def client(**kwargs):
        options.append(kwargs)
        return original(**kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(cv.httpx, "AsyncClient", client)
    return options


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider", ["glm", "voyage", "deepseek", "qwen", "xai", "gemini"]
)
async def test_checks_real_provider_contract_with_submitted_key(
    monkeypatch, provider, usage_records
):
    requests = []

    def handler(request):
        requests.append(request)
        assert "test-secret" not in str(request.url)
        if provider == "gemini":
            assert request.headers["x-goog-api-key"] == "test-secret"
            return httpx.Response(200, json={"models": [{"name": "models/gemini"}]})
        assert request.headers["authorization"] == "Bearer test-secret"
        if provider == "glm":
            body = json.loads(request.content)
            assert body["max_tokens"] == 1
            assert body["thinking"] == {"type": "disabled"}
            assert body["model"] == settings.glm_model
            assert request.url.path.endswith("/chat/completions")
            return httpx.Response(
                200,
                json={
                    "usage": {
                        "prompt_tokens": 3,
                        "completion_tokens": 1,
                        "total_tokens": 4,
                    },
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": "Hi"},
                            "finish_reason": "length",
                        }
                    ],
                },
            )
        if provider == "voyage":
            assert json.loads(request.content) == {
                "model": settings.voyage_model,
                "input": ["Hi"],
                "input_type": "query",
            }
            return httpx.Response(
                200,
                json={
                    "data": [{"embedding": [0.1, 0.2]}],
                    "usage": {"total_tokens": 1},
                },
            )
        assert request.method == "GET"
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "test-model"}]})

    options = install_transport(monkeypatch, handler)
    await cv.verify_provider_credential(provider, " test-secret ", owner_user_id=OWNER)
    assert len(requests) == 1
    assert options[0]["follow_redirects"] is False
    assert options[0]["timeout"].connect == 5
    started, recorded, uncertain = usage_records
    if provider in {"glm", "voyage"}:
        started.assert_awaited_once()
        recorded.assert_awaited_once()
        assert recorded.call_args.kwargs["strict_credit_receipt"] is True
        assert recorded.call_args.kwargs["metadata"]["user_id"] == OWNER
    else:
        started.assert_not_awaited()
        recorded.assert_not_awaited()
    uncertain.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "status", "body", "expected", "retryable"),
    [
        (
            "deepseek",
            401,
            {"error": {"message": "private-test-key"}},
            "invalid_key",
            False,
        ),
        ("deepseek", 402, {}, "insufficient_credit", False),
        ("voyage", 403, {}, "access_denied", False),
        ("deepseek", 429, {}, "rate_limited", True),
        ("glm", 429, {"error": {"code": "1113"}}, "insufficient_credit", False),
        ("glm", 429, {"error": {"code": "1311"}}, "access_denied", False),
        ("glm", 429, {"error": {"code": "1310"}}, "quota_exceeded", True),
        (
            "gemini",
            400,
            {"error": {"details": [{"reason": "API_KEY_INVALID"}]}},
            "invalid_key",
            False,
        ),
        ("deepseek", 503, {}, "provider_unavailable", True),
        ("glm", 400, {"error": {"code": "1211"}}, "verification_unavailable", True),
        ("qwen", 302, {}, "verification_unavailable", True),
    ],
)
async def test_classifies_errors_without_echo_or_retry(
    monkeypatch, provider, status, body, expected, retryable
):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            status, json=body, headers={"Location": "https://unrelated.example"}
        )

    install_transport(monkeypatch, handler)
    with pytest.raises(cv.CredentialVerificationError) as caught:
        await cv.verify_provider_credential(
            provider, "private-test-key", owner_user_id=OWNER
        )
    assert caught.value.code == expected
    assert caught.value.retryable is retryable
    assert "private-test-key" not in str(caught.value)
    assert len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.ConnectError])
async def test_network_failure_is_not_invalid_key(monkeypatch, failure):
    def handler(request):
        raise failure("secret in upstream diagnostic", request=request)

    install_transport(monkeypatch, handler)
    with pytest.raises(cv.CredentialVerificationError) as caught:
        await cv.verify_provider_credential(
            "deepseek", "test-secret", owner_user_id=OWNER
        )
    assert caught.value.retryable
    assert caught.value.code in {"verification_timeout", "network_error"}
    assert "secret" not in str(caught.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload", [{}, {"error": {"message": "test-secret"}}, {"data": "ok"}, {"data": []}]
)
async def test_http_200_alone_does_not_prove_authentication(monkeypatch, payload):
    install_transport(monkeypatch, lambda _: httpx.Response(200, json=payload))
    with pytest.raises(
        cv.CredentialVerificationError, match="verification_unavailable"
    ):
        await cv.verify_provider_credential(
            "deepseek", "test-secret", owner_user_id=OWNER
        )


@pytest.mark.asyncio
async def test_qwen_uses_private_runtime_endpoint_and_tls_policy(monkeypatch):
    monkeypatch.setattr(settings, "qwen_base_url", "https://private.example/v1/")
    monkeypatch.setattr(settings, "qwen_verify_ssl", False)
    monkeypatch.setattr(settings, "qwen_tls_ca_bundle", None)

    def handler(request):
        assert str(request.url) == "https://private.example/v1/models"
        return httpx.Response(200, json={"data": [{"id": "private-model"}]})

    options = install_transport(monkeypatch, handler)
    await cv.verify_provider_credential("qwen", "test-secret", owner_user_id=OWNER)
    assert options[0]["verify"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["", " ", "key\ninjection", "key with spaces", "密钥"])
async def test_invalid_header_values_never_reach_network(monkeypatch, key):
    def handler(_):
        pytest.fail("Malformed key should be rejected before network access")

    install_transport(monkeypatch, handler)
    with pytest.raises(cv.CredentialVerificationError, match="invalid_key_format"):
        await cv.verify_provider_credential("glm", key, owner_user_id=OWNER)


@pytest.mark.asyncio
async def test_typesafe_uses_authenticated_native_models_probe(
    monkeypatch, usage_records
):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "jev-latest",
                        "description": "Jev",
                        "release_date": "2026-09-01",
                    }
                ]
            },
        )

    install_transport(monkeypatch, handler)
    await cv.verify_provider_credential("typesafe", "fake-key", owner_user_id=OWNER)
    assert len(requests) == 1
    assert requests[0].method == "GET"
    assert str(requests[0].url) == "https://api.typesafe.ai/v1/models"
    assert requests[0].headers["authorization"] == "Bearer fake-key"
    for recorder in usage_records:
        recorder.assert_not_called()
