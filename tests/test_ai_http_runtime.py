from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from tests.test_transaction_parse_service import PNG, context, transaction
from vestry.application.services import transaction_parse as service_module
from vestry.infrastructure.clients import deepseek_responses as deepseek_module
from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
from vestry.presentation import ai_app
from vestry.presentation.dependencies import ai as runtime_module
from vestry.presentation.dependencies.ai import AIRequestRuntime, get_ai_request_runtime
from vestry.presentation.dependencies.auth import (
    SupabaseIdentity,
    get_supabase_identity,
)
from vestry.presentation.routers import ai as ai_router
from vestry.presentation.routers import transaction_parse as parse_router
from vestry.runtime.providers import ProviderRegistry

ACTOR = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
async def provider(monkeypatch):
    state = {
        "requests": [],
        "attempts": [],
        "usage": [],
        "output": json.dumps({"transactions": [transaction()]}),
    }

    async def handler(request):
        state["requests"].append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "response-test",
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "id": "message-test",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": state["output"]}],
                    }
                ],
                "usage": {"input_tokens": 50, "output_tokens": 20, "total_tokens": 70},
            },
        )

    client = DeepSeekResponsesClient(api_key="test-key")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    registry = ProviderRegistry(deepseek_factory=lambda: client)

    async def start(**kwargs):
        state["attempts"].append(kwargs)
        return SimpleNamespace(
            id="attempt-test",
            fallback_provider_request_id="attempt-test",
            request_started_at=datetime.now(timezone.utc),
        )

    async def record(**kwargs):
        state["usage"].append(kwargs)

    monkeypatch.setattr(deepseek_module, "start_provider_usage_attempt", start)
    monkeypatch.setattr(deepseek_module, "record_ai_usage", record)
    monkeypatch.setattr(
        deepseek_module, "mark_provider_usage_attempt_uncertain", AsyncMock()
    )
    for module in (ai_app, ai_router, service_module):
        monkeypatch.setattr(module, "get_runtime_provider_registry", lambda: registry)
    yield state
    await registry.close()


def cloud_app():
    app = ai_app.create_app()

    async def identity():
        return SupabaseIdentity(id=UUID(ACTOR), email=None)

    app.dependency_overrides[get_supabase_identity] = identity
    return app


@pytest.mark.asyncio
async def test_cloud_generic_and_transaction_consumers_use_same_deepseek_wire_and_usage(
    provider,
):
    app = cloud_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        parsed = await client.post(
            "/transactions/parse",
            json={"images": [PNG], "context": context().model_dump(mode="json")},
        )
        assert parsed.status_code == 200, parsed.text
        assert parsed.json()["amount_decimal"] == "80.10"
        assert parsed.json()["source_account_id"] == "local-hsbc"
        provider["output"] = '{"document_title":"Invoice"}'
        generic = await client.post(
            "/ai/responses",
            json={
                "instructions": "Extract a document title as JSON.",
                "response_format": "json_object",
                "input": [
                    {
                        "role": "user",
                        "content": [{"type": "input_image", "image_url": PNG}],
                    }
                ],
            },
        )
        assert generic.status_code == 200, generic.text
        assert json.loads(generic.json()["output_text"]) == {
            "document_title": "Invoice"
        }
        assert "continuation_state" not in generic.json()
    assert len(provider["requests"]) == 2
    assert all(
        request["model"] == "deepseek-v4-flash-vision-exp"
        for request in provider["requests"]
    )
    assert all(
        request["reasoning"] == {"effort": "low"} for request in provider["requests"]
    )
    assert all(
        request["text"] == {"format": {"type": "json_object"}}
        for request in provider["requests"]
    )
    assert provider["requests"][0]["input"][1]["content"][1]["image_url"] == PNG
    assert all(attempt["user_id"] == ACTOR for attempt in provider["attempts"])
    assert [attempt["scenario"] for attempt in provider["attempts"]] == [
        "transaction_parse",
        "other",
    ]
    assert all(usage["strict_credit_receipt"] for usage in provider["usage"])
    assert all(
        path not in {r.path for r in app.routes}
        for path in ("/agents/ws", "/transactions", "/accounts")
    )


@pytest.mark.asyncio
async def test_legacy_text_request_uses_desktop_reference_context(
    provider, monkeypatch
):
    load = AsyncMock(return_value=context())
    monkeypatch.setattr(parse_router, "_desktop_context", load)
    app = FastAPI()
    app.include_router(parse_router.router, prefix="/transactions")

    async def runtime():
        return AIRequestRuntime(actor=ACTOR)

    app.dependency_overrides[get_ai_request_runtime] = runtime
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/transactions/parse", json={"text": "Lunch 80.10"}
        )
    assert response.status_code == 200, response.text
    assert response.json()["amount"] == 80.1
    assert response.json()["date"] == "2026-09-04"
    load.assert_awaited_once()
    assert len(provider["requests"]) == 1


@pytest.mark.asyncio
async def test_cloud_requires_local_context_without_reading_cloud_accounts(
    provider, monkeypatch
):
    load = AsyncMock(side_effect=AssertionError("must not read cloud ledger"))
    monkeypatch.setattr(parse_router, "_desktop_context", load)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(cloud_app()), base_url="http://test"
    ) as client:
        response = await client.post("/transactions/parse", json={"text": "Lunch 80"})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "context_required"
    assert not provider["requests"]
    load.assert_not_awaited()


@pytest.mark.asyncio
async def test_bad_input_and_model_output_do_not_become_transactions(
    provider,
):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(cloud_app()), base_url="http://test"
    ) as client:
        invalid = await client.post(
            "/transactions/parse",
            json={"images": ["data:image/jpeg;base64,private-invalid-data"]},
        )
        assert invalid.status_code == 422
        assert "private-invalid-data" not in invalid.text
        assert not provider["requests"]
        provider["output"] = "{}"
        failed = await client.post(
            "/transactions/parse",
            json={"text": "Lunch", "context": context().model_dump(mode="json")},
        )
        assert failed.status_code == 502
        assert failed.json()["detail"]["code"] == "invalid_model_output"
        assert "amount" not in failed.json()


@pytest.mark.asyncio
async def test_cloud_authentication_does_not_accept_arbitrary_bearer(
    provider, monkeypatch
):
    from vestry.presentation.dependencies import auth

    monkeypatch.setattr(auth, "_supabase_auth_enabled", lambda: True)
    verifier = SimpleNamespace(
        verify=AsyncMock(side_effect=auth.SupabaseJwtError("invalid JWT"))
    )
    monkeypatch.setattr(auth, "_get_supabase_verifier", lambda: verifier)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(ai_app.create_app()), base_url="http://test"
    ) as client:
        for headers in ({}, {"Authorization": "Bearer dev-token"}):
            response = await client.post(
                "/ai/responses",
                headers=headers,
                json={"input": [{"role": "user", "content": "Hello"}]},
            )
            assert response.status_code == 401
    assert not provider["requests"]


@pytest.mark.asyncio
async def test_request_timeout_cancels_work_and_returns_terminal_error(monkeypatch):
    monkeypatch.setattr(runtime_module, "AI_REQUEST_TIMEOUT_SECONDS", 0.01)
    cancelled = asyncio.Event()

    async def parse(*_args, **_kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(parse_router.TransactionParseService, "parse", parse)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(cloud_app()), base_url="http://test"
    ) as client:
        response = await client.post(
            "/transactions/parse",
            json={"text": "Lunch", "context": context().model_dump(mode="json")},
        )
    assert response.status_code == 504
    assert response.json()["detail"]["code"] == "ai_timeout"
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_cloud_lifecycle_closes_shared_provider_and_usage_storage(monkeypatch):
    initialize, close_db, close_provider = AsyncMock(), AsyncMock(), AsyncMock()
    monkeypatch.setattr(ai_app, "initialize_ledger_engine", initialize)
    monkeypatch.setattr(ai_app, "close_ledger_engine", close_db)
    monkeypatch.setattr(
        ai_app,
        "get_runtime_provider_registry",
        lambda: SimpleNamespace(close=close_provider),
    )
    app = ai_app.create_app()
    async with app.router.lifespan_context(app):
        initialize.assert_awaited_once()
    close_provider.assert_awaited_once()
    close_db.assert_awaited_once()


def test_cloud_import_does_not_load_chat_rag_or_full_app():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from vestry.presentation.ai_app import app
assert '/ai/responses' in {r.path for r in app.routes}
assert '/transactions/parse' in {r.path for r in app.routes}
for name in ('vestry.presentation.app', 'vestry.presentation.routers.agents',
             'vestry.infrastructure.runtime_store.store',
             'vestry.presentation.dependencies.providers'):
    assert name not in sys.modules, name
""",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
async def test_cloud_uses_existing_jwt_verifier_without_provisioning_users(
    provider, monkeypatch
):
    import time

    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec

    from vestry.infrastructure.auth.supabase import SupabaseJwtVerifier
    from vestry.presentation.dependencies import auth

    private_key = ec.generate_private_key(ec.SECP256R1())
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(private_key.public_key()))
    jwk.update(kid="test-key", alg="ES256", use="sig")
    verifier = SupabaseJwtVerifier(
        supabase_url="https://auth.example.test",
        jwks_fetcher=lambda: {"keys": [jwk]},
    )
    monkeypatch.setattr(auth, "_supabase_auth_enabled", lambda: True)
    monkeypatch.setattr(auth, "_get_supabase_verifier", lambda: verifier)
    provision = AsyncMock(
        side_effect=AssertionError("cloud inference must not provision a ledger user")
    )
    monkeypatch.setattr(
        auth.ProfileService, "get_or_create_from_supabase_claims", provision
    )
    now = int(time.time())
    token = jwt.encode(
        {
            "sub": ACTOR,
            "iss": "https://auth.example.test/auth/v1",
            "aud": "authenticated",
            "role": "authenticated",
            "iat": now,
            "exp": now + 60,
        },
        private_key,
        algorithm="ES256",
        headers={"kid": "test-key"},
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(ai_app.create_app()), base_url="http://test"
    ) as client:
        response = await client.post(
            "/ai/responses",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "input": [{"role": "user", "content": "Summarize this note."}],
            },
        )
    assert response.status_code == 200, response.text
    assert provider["attempts"][0]["user_id"] == ACTOR
    provision.assert_not_awaited()


@pytest.mark.asyncio
async def test_legacy_clients_cannot_mislabel_foreign_amount(provider, monkeypatch):
    monkeypatch.setattr(
        parse_router, "_desktop_context", AsyncMock(return_value=context())
    )
    provider["output"] = json.dumps({"transactions": [transaction(currency="USD")]})
    app = FastAPI()
    app.include_router(parse_router.router, prefix="/transactions")

    async def runtime():
        return AIRequestRuntime(actor=ACTOR)

    app.dependency_overrides[get_ai_request_runtime] = runtime
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        legacy = await client.post(
            "/transactions/parse", json={"text": "USD 80.10 lunch"}
        )
        modern = await client.post(
            "/transactions/parse",
            json={
                "text": "USD 80.10 lunch",
                "context": context().model_dump(mode="json"),
            },
        )
    assert legacy.status_code == 422
    assert legacy.json()["detail"]["code"] == "transaction_requires_review"
    assert modern.status_code == 200
    assert modern.json()["currency"] == "USD"
    assert "cross_currency" in modern.json()["issues"]
