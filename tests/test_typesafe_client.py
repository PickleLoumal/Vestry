import copy
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from vestry.infrastructure.clients import typesafe
from vestry.runtime.provider_credentials import provider_credentials_scope

QUESTION = typesafe.ChoiceQuestion(
    instructions="Which category?", criteria={"coffee": "Coffee", "none": "No match"}
)
RESPONSE = {
    "model": "jev-1.13.0",
    "answers": {
        "category": {
            "type": "choice",
            "choice": "coffee",
            "probabilities": {"coffee": 0.9, "none": 0.1},
            "confidence": 0.8,
        }
    },
    "usage": {"input_tokens": 300, "output_tokens": 20},
}


@pytest.fixture
def usage(monkeypatch):
    recorded = AsyncMock()
    monkeypatch.setattr(typesafe, "record_ai_usage", recorded)
    return recorded


async def call(client):
    return await client.evaluate(
        model="jev-1.13.0", state={"text": "coffee"}, questions={"category": QUESTION}
    )


@pytest.mark.asyncio
async def test_native_request_usage_and_actor_isolation(usage):
    keys = []

    def handle(request):
        assert str(request.url) == "https://api.typesafe.ai/v1/systemone"
        keys.append(request.headers["authorization"])
        payload = json.loads(request.content)
        assert payload["questions"]["category"]["type"] == "choice"
        assert "messages" not in payload
        return httpx.Response(200, json=RESPONSE)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    client = typesafe.TypeSafeClient(http=http)
    for key in ("actor-a", "actor-b"):
        with provider_credentials_scope({"typesafe": key}):
            result = await call(client)
        assert result.answers["category"].choice == "coffee"
    assert not http.is_closed
    await client.aclose()
    assert http.is_closed
    assert keys == ["Bearer actor-a", "Bearer actor-b"]
    assert usage.await_count == 2
    receipt = usage.call_args.kwargs
    assert receipt["provider"] == "typesafe"
    assert receipt["usage"] == RESPONSE["usage"]
    assert receipt["metadata"] == {"usage_scenario": "transaction_suggestions"}
    assert receipt["provider_request_id"].startswith("typesafe-attempt:")
    assert receipt["duration_ms"] >= 0


@pytest.mark.asyncio
@pytest.mark.parametrize("chosen,other", [(0.49999999999999994, 0.5), (0.49, 0.5)])
async def test_native_tie_survives_reported_probability_roundoff(usage, chosen, other):
    response = copy.deepcopy(RESPONSE)
    response["answers"]["category"]["probabilities"] = {
        "coffee": chosen,
        "none": other,
    }
    client = typesafe.TypeSafeClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response))
    )
    with provider_credentials_scope({"typesafe": "test-key"}):
        assert (await call(client)).answers["category"].choice == "coffee"
    usage.assert_awaited_once()


@pytest.mark.asyncio
async def test_bound_actor_never_uses_deployment_secret(monkeypatch, usage):
    monkeypatch.setattr(
        typesafe,
        "get_settings",
        lambda: type("Settings", (), {"typesafe_api_key": "deployment-secret"})(),
    )
    with (
        provider_credentials_scope({}),
        pytest.raises(typesafe.TypeSafeError, match="Add a TypeSafe"),
    ):
        await call(typesafe.TypeSafeClient())
    usage.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    [
        "unknown_id",
        "missing_answer",
        "missing_probability",
        "not_maximum",
        "nan",
        "sum",
        "wrong_model",
    ],
)
async def test_invalid_native_response_fails_closed(fault, usage):
    response = copy.deepcopy(RESPONSE)
    answer = response["answers"]["category"]
    if fault == "unknown_id":
        answer["choice"] = "invented"
    if fault == "missing_answer":
        response["answers"] = {}
    if fault == "missing_probability":
        del answer["probabilities"]["none"]
    if fault == "not_maximum":
        answer["choice"] = "none"
    if fault == "nan":
        answer["confidence"] = "NaN"
    if fault == "sum":
        answer["probabilities"] = {"coffee": 0.9, "none": 0.9}
    if fault == "wrong_model":
        response["model"] = "another-model"
    client = typesafe.TypeSafeClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response))
    )
    with (
        provider_credentials_scope({"typesafe": "test-key"}),
        pytest.raises(typesafe.TypeSafeError, match="invalid decision"),
    ):
        await call(client)
    if fault != "wrong_model":
        usage.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 429, 529, 500, 422])
async def test_provider_errors_do_not_leak_upstream_body_or_retry(status, usage):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(status, json={"error": "secret-and-private-text"})

    client = typesafe.TypeSafeClient(transport=httpx.MockTransport(handle))
    with (
        provider_credentials_scope({"typesafe": "secret"}),
        pytest.raises(typesafe.TypeSafeError) as exc,
    ):
        await call(client)
    assert "secret" not in str(exc.value)
    assert len(requests) == 1
    usage.assert_not_called()


@pytest.mark.asyncio
async def test_request_budget_is_checked_before_network(usage):
    usage.assert_not_called()
    with (
        provider_credentials_scope({"typesafe": "test-key"}),
        pytest.raises(typesafe.TypeSafeError, match="context limit"),
    ):
        await typesafe.TypeSafeClient().evaluate(
            model="jev-1.13.0",
            state={"text": "长" * 12000},
            questions={"category": QUESTION},
        )


def test_jev_pricing_counts_input_and_free_output():
    from vestry.infrastructure.ai_pricing import (
        estimate_ai_cost_usd_ticks,
        safe_ai_telemetry_dimensions,
    )

    assert safe_ai_telemetry_dimensions(provider="typesafe", model="jev-1.13.0") == (
        "typesafe",
        "jev-1.13.0",
    )
    assert (
        estimate_ai_cost_usd_ticks(
            provider="typesafe",
            model="jev-1.13.0",
            input_tokens=1000,
            cached_input_tokens=0,
            output_tokens=500,
            reasoning_tokens=0,
        )
        == 420000
    )


@pytest.mark.asyncio
async def test_accepts_rounded_native_probability_distribution(usage):
    response = copy.deepcopy(RESPONSE)
    response["answers"]["category"]["probabilities"] = {"coffee": 0.9, "none": 0.09}
    client = typesafe.TypeSafeClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response))
    )
    with provider_credentials_scope({"typesafe": "test-key"}):
        result = await call(client)
    assert result.answers["category"].choice == "coffee"
    usage.assert_awaited_once()
