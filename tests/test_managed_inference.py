from __future__ import annotations

import json
import time
from unittest.mock import AsyncMock

import httpx
import jwt
import pytest

from vestry.config import settings
from vestry.infrastructure.clients.inference_transport import (
    inference_http_client,
    managed_identity,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.runtime.online_session import (
    OnlineSessionRequired,
    bind_online_session,
    clear_online_session,
    online_token,
    online_username,
)
from vestry.runtime.provider_credentials import (
    provider_credentials_scope,
    resolve_provider_api_key,
)

OWNER = "00000000-0000-0000-0000-000000000001"


def token(owner=OWNER, *, expires=None, generation=1):
    return jwt.encode(
        {"sub": owner, "exp": expires or time.time() + 3600, "generation": generation},
        "test-signing-key-that-is-not-used-in-production",
        algorithm="HS256",
    )


@pytest.fixture(autouse=True)
def managed(monkeypatch):
    monkeypatch.setattr(settings, "inference_mode", "managed")
    monkeypatch.setattr(settings, "inference_gateway_url", "https://inference.example")
    bind_online_session(OWNER, token())
    yield
    clear_online_session()


@pytest.mark.asyncio
@pytest.mark.parametrize("refresh_during_request", [False, True])
async def test_gateway_auth_rejection_waits_for_new_token(refresh_during_request):
    old, new = token(generation=1), token(generation=2)
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            if refresh_during_request:
                bind_online_session(OWNER, new)
            return httpx.Response(
                401,
                json={
                    "error": {
                        "type": "vestry_gateway",
                        "code": "sign_in_required",
                    }
                },
            )
        return httpx.Response(200, json={"ok": True})

    with ledger_owner_scope(OWNER):
        bind_online_session(OWNER, old)
        async with inference_http_client(
            "deepseek", transport=httpx.MockTransport(handler)
        ) as client:
            with pytest.raises(RuntimeError, match="online AI session"):
                await client.post("https://api.deepseek.com/responses", json={})
            if not refresh_during_request:
                # Renderer heartbeat with the same rejected credential is not a refresh.
                bind_online_session(OWNER, old)
                with pytest.raises(RuntimeError, match="online AI session"):
                    await client.post("https://api.deepseek.com/responses", json={})
                assert len(requests) == 1
                bind_online_session(OWNER, new)
            assert online_token() == new
            assert (
                await client.post("https://api.deepseek.com/responses", json={})
            ).status_code == 200
            assert requests[-1].headers["authorization"] == f"Bearer {new}"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"error": {"type": "provider_error", "code": "sign_in_required"}},
        {"error": {"type": "vestry_gateway", "code": "account_not_enabled"}},
        {"detail": "Unauthorized"},
    ],
)
async def test_other_http_errors_do_not_invalidate_the_online_session(payload):
    with ledger_owner_scope(OWNER):
        before = online_token()
        async with inference_http_client(
            "deepseek",
            transport=httpx.MockTransport(lambda _: httpx.Response(401, json=payload)),
        ) as client:
            response = await client.post("https://api.deepseek.com/responses", json={})
        assert response.status_code == 401
        assert online_token() == before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider,path,operation",
    [
        ("openai", "/v1/responses", "responses"),
        ("deepseek", "/responses", "responses"),
        ("xai", "/v1/responses", "responses"),
        ("glm", "/api/paas/v4/chat/completions", "chat-completions"),
        ("qwen", "/v1/chat/completions", "chat-completions"),
        ("gemini", "/v1beta/openai/chat/completions", "chat-completions"),
        (
            "gemini",
            "/v1beta/models/gemini-test:streamGenerateContent?alt=sse",
            "stream-generate-content",
        ),
        ("typesafe", "/v1/systemone", "systemone"),
        ("deepseek", "/v1/tools/search", "search"),
        ("deepseek", "/v1/tools/fetch", "fetch"),
    ],
)
async def test_all_protocols_only_reach_cloud_with_fresh_user_token(
    provider, path, operation
):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    async with inference_http_client(
        provider, transport=httpx.MockTransport(handler)
    ) as client:
        with (
            ledger_owner_scope(OWNER),
            provider_credentials_scope({provider: "old-local-key"}),
        ):
            for generation in (1, 2):
                fresh = token(generation=generation)
                bind_online_session(OWNER, fresh)
                assert (
                    resolve_provider_api_key(provider, explicit="explicit-key") == fresh
                )
                await client.post(
                    "https://upstream.example" + path,
                    json={"state": "unaltered"},
                    headers={"x-api-key": "secret", "cookie": "private"},
                )
                wire = requests[-1]
                assert (
                    str(wire.url)
                    == f"https://inference.example/v1/inference/{provider}/{operation}"
                )
                assert wire.headers["authorization"] == f"Bearer {fresh}"
                assert "x-api-key" not in wire.headers and "cookie" not in wire.headers
                assert json.loads(wire.content) == {"state": "unaltered"}
                assert int(wire.headers["content-length"]) == len(wire.content)


@pytest.mark.asyncio
async def test_managed_session_follows_chat_context_across_turns_tools_and_retries():
    from vestry.infrastructure.ai_usage import ai_usage_scope

    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    async with inference_http_client(
        "deepseek", transport=httpx.MockTransport(handle)
    ) as client:
        with ledger_owner_scope(OWNER):
            bind_online_session(OWNER, token(), username="用户甲")
            for run_id in ("turn-1", "turn-2"):
                with ai_usage_scope(session_id="chat-1", run_id=run_id):
                    for path in ("/responses", "/responses", "/v1/tools/search"):
                        await client.post(
                            "https://upstream.example" + path,
                            json={"model": "deepseek-flash"},
                            headers={
                                "x-vestry-session-id": "stale-client-header",
                                "x-vestry-username": "spoofed-name",
                            },
                        )
            with ai_usage_scope(session_id="chat-2", run_id="turn-3"):
                await client.post("https://upstream.example/responses", json={})
            with ai_usage_scope(run_id="background-run"):
                await client.post("https://upstream.example/responses", json={})
            await client.post("https://upstream.example/responses", json={})

    assert [r.headers.get("x-vestry-session-id") for r in requests] == [
        *(["chat-1"] * 6),
        "chat-2",
        "background-run",
        None,
    ]
    assert all("session_id" not in json.loads(r.content) for r in requests)
    assert all(
        r.headers["x-vestry-username"] == "%E7%94%A8%E6%88%B7%E7%94%B2"
        for r in requests
    )


def test_online_username_follows_the_verified_profile_and_account_lifecycle():
    other = "00000000-0000-0000-0000-000000000002"
    with ledger_owner_scope(OWNER):
        bind_online_session(OWNER, token(), username="alice")
        assert online_username() == "alice"
        bind_online_session(OWNER, token(generation=2), username="renamed-alice")
        assert online_username() == "renamed-alice"
        with ledger_owner_scope(other):
            assert online_username() is None
        bind_online_session(other, token(other), username="bob")
        assert online_username() is None
        with ledger_owner_scope(other):
            assert online_username() == "bob"
        bind_online_session(OWNER, token(expires=time.time() - 1), username="expired")
        assert online_username() is None
        clear_online_session()
        assert online_username() is None


@pytest.mark.asyncio
async def test_login_and_profile_rename_update_the_usage_display_label(monkeypatch):
    from uuid import UUID

    from starlette.requests import Request
    from starlette.responses import Response

    from vestry.application.services.product_auth import ProductAuthUser
    from vestry.presentation.dependencies.auth import CurrentUser
    from vestry.presentation.routers import auth
    from vestry.presentation.schemas.auth import UserProfileUpdateRequest

    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-session-secret")
    owner = UUID(OWNER)
    user = CurrentUser(
        id=owner,
        username="alice",
        display_name=None,
        avatar_url=None,
        is_admin=False,
        via="supabase",
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/auth/session",
            "scheme": "http",
            "server": ("localhost", 8000),
            "headers": [(b"authorization", f"Bearer {token()}".encode())],
        }
    )
    with ledger_owner_scope(OWNER):
        await auth.sync_user_session(request=request, response=Response(), user=user)
        assert online_username() == "alice"
        updated = ProductAuthUser(
            id=owner,
            username="renamed-alice",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        )
        facade = AsyncMock()
        facade.update_profile.return_value = updated
        monkeypatch.setattr(auth, "_product_auth_facade", lambda _: facade)
        await auth.update_user_me(
            body=UserProfileUpdateRequest(username="renamed-alice"),
            user_write_header="1",
            user=user,
            memory=None,
            automation_service=None,
        )
        assert online_username() == "renamed-alice"


@pytest.mark.asyncio
async def test_shared_typesafe_dependency_routes_each_actor_through_gateway(
    monkeypatch,
):
    from tests.test_typesafe_client import RESPONSE, call
    from vestry.infrastructure.clients import typesafe
    from vestry.presentation.dependencies.providers import get_typesafe_client

    monkeypatch.setattr(typesafe, "record_ai_usage", AsyncMock())
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json=RESPONSE)

    original_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original_client(
            **kwargs, transport=httpx.MockTransport(handle)
        ),
    )
    get_typesafe_client.cache_clear()
    client = get_typesafe_client()
    try:
        for owner in (OWNER, "00000000-0000-0000-0000-000000000002"):
            fresh = token(owner)
            bind_online_session(owner, fresh)
            with ledger_owner_scope(owner):
                assert (await call(client)).answers["category"].choice == "coffee"
            assert str(requests[-1].url) == (
                "https://inference.example/v1/inference/typesafe/systemone"
            )
            assert requests[-1].headers["authorization"] == f"Bearer {fresh}"
            assert get_typesafe_client() is client
    finally:
        await client.aclose()
        get_typesafe_client.cache_clear()


@pytest.mark.asyncio
async def test_expiry_account_switch_logout_and_unconfigured_fail_closed(monkeypatch):
    def no_network(_):
        pytest.fail("Must reject before network I/O")

    async with inference_http_client(
        "openai", transport=httpx.MockTransport(no_network)
    ) as client:
        with ledger_owner_scope(OWNER):
            identity = managed_identity("openai")
            bind_online_session(OWNER, token(generation=2))
            assert managed_identity("openai") == identity
            bind_online_session("other", token("other"))
            assert online_token() is None
            with pytest.raises(RuntimeError, match="Sign in"):
                await client.post("https://upstream.example/responses", json={})
            bind_online_session(OWNER, token(expires=time.time() - 10))
            assert resolve_provider_api_key("openai", explicit="old-key") is None
            clear_online_session()
            with pytest.raises(RuntimeError, match="Sign in"):
                await client.post("https://upstream.example/responses", json={})
            monkeypatch.setattr(settings, "inference_gateway_url", None)
            with pytest.raises(RuntimeError, match="operator"):
                await client.post("https://upstream.example/responses", json={})


@pytest.mark.asyncio
async def test_openai_native_tool_continuation_survives_token_refresh(monkeypatch):
    from tests.test_openai_responses_client import MODEL, Fragments, terminal
    from vestry.infrastructure.clients import openai_responses as native
    from vestry.infrastructure.clients.responses_types import ResponseCompleted

    monkeypatch.setattr(native, "record_ai_usage", AsyncMock())
    bodies = []

    def handler(request):
        assert request.url.host == "inference.example"
        bodies.append(json.loads(request.content))
        output = (
            [
                {
                    "type": "function_call",
                    "id": "fc-1",
                    "call_id": "call-1",
                    "name": "calculate",
                    "arguments": "{}",
                    "status": "completed",
                }
            ]
            if len(bodies) == 1
            else None
        )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=Fragments([terminal(output)]),
        )

    http = inference_http_client("openai", transport=httpx.MockTransport(handler))
    client = native.OpenAIResponsesClient(http_client=http)
    with ledger_owner_scope(OWNER):
        events = [
            e async for e in await client.create(model=MODEL, input="test", stream=True)
        ]
        complete = next(e for e in events if isinstance(e, ResponseCompleted))
        bind_online_session(OWNER, token(generation=2))
        events = [
            e
            async for e in await client.create(
                model=MODEL,
                input=[
                    {
                        "type": "function_call_output",
                        "call_id": "call-1",
                        "output": "42",
                    }
                ],
                continuation_state=complete.continuation_state,
                stream=True,
            )
        ]
        assert any(isinstance(e, ResponseCompleted) for e in events)
        assert bodies[-1]["store"] is False
        assert "previous_response_id" not in bodies[-1]
    await client.close()


def test_old_onboarding_key_checkpoint_maps_to_next_screen():
    from vestry.onboarding.models import OnboardingState, OnboardingStep

    state = OnboardingState.started(owner_user_id=OWNER)
    state.current_step = OnboardingStep.API_KEYS
    assert state.to_dict()["current_step"] == "manual-account"
    state.draft = {"source": "csv"}
    assert state.to_dict()["current_step"] == "upload"


def test_managed_deepseek_never_tells_user_to_fill_local_keys(monkeypatch):
    from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient

    client = DeepSeekResponsesClient(api_key="old-personal-key")
    with ledger_owner_scope(OWNER):
        monkeypatch.setattr(settings, "inference_gateway_url", None)
        assert not client.enabled
        with pytest.raises(RuntimeError, match="cloud service has not been configured"):
            client._require_enabled()
        monkeypatch.setattr(
            settings, "inference_gateway_url", "https://inference.example"
        )
        clear_online_session()
        with pytest.raises(OnlineSessionRequired, match="online AI session"):
            client._require_enabled()


@pytest.mark.parametrize("provider", ["deepseek", "glm", "qwen", "gemini", "xai"])
def test_provider_adapters_preserve_online_session_exception(provider):
    from importlib import import_module

    classes = {
        "deepseek": "DeepSeekResponsesClient",
        "glm": "GLMResponsesClient",
        "qwen": "QwenResponsesClient",
        "gemini": "GeminiResponsesClient",
        "xai": "XAIResponsesClient",
    }
    module = import_module(f"vestry.infrastructure.clients.{provider}_responses")
    client = getattr(module, classes[provider])()
    clear_online_session()
    with ledger_owner_scope(OWNER), pytest.raises(OnlineSessionRequired):
        client._require_enabled()


@pytest.mark.asyncio
async def test_other_inference_adapters_preserve_online_session_exception():
    from vestry.infrastructure.clients.deepseek_web_search import (
        DeepSeekWebSearchClient,
    )
    from vestry.infrastructure.clients.llm import AsyncLLMClient
    from vestry.infrastructure.clients.openai_responses import OpenAIResponsesClient
    from vestry.infrastructure.clients.typesafe import TypeSafeClient

    clear_online_session()
    with ledger_owner_scope(OWNER):
        with pytest.raises(OnlineSessionRequired):
            DeepSeekWebSearchClient()._credential()
        with pytest.raises(OnlineSessionRequired):
            AsyncLLMClient(provider="deepseek")._require_enabled()
        with pytest.raises(OnlineSessionRequired):
            await OpenAIResponsesClient()._credential()
        with pytest.raises(OnlineSessionRequired):
            await TypeSafeClient().evaluate(model="jev-1.13.0", state={}, questions={})


@pytest.mark.asyncio
async def test_typesafe_http_denial_is_not_a_local_session_expiry():
    from tests.test_typesafe_client import QUESTION
    from vestry.infrastructure.clients.typesafe import TypeSafeClient, TypeSafeError

    with ledger_owner_scope(OWNER):
        before = online_token()
        client = TypeSafeClient(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(403, json={"error": "not authorized"})
            )
        )
        with pytest.raises(TypeSafeError, match="could not authorize"):
            await client.evaluate(
                model="jev-1.13.0", state={}, questions={"q": QUESTION}
            )
        assert online_token() == before


@pytest.mark.asyncio
async def test_managed_catalog_uses_online_session_and_never_local_credentials(
    monkeypatch,
):
    from tests.test_provider_credentials_router import _provider_credentials_app
    from vestry.presentation.routers import provider_credentials as router

    async def no_store(*_args):
        pytest.fail("Managed service must not read or write user provider keys")

    monkeypatch.setattr(router, "credential_status", no_store)
    monkeypatch.setattr(router, "store_credential", no_store)
    requests = []

    def catalog(request):
        requests.append(request)
        assert request.url == "https://inference.example/v1/models"
        assert request.headers["authorization"] == f"Bearer {online_token(OWNER)}"
        return httpx.Response(200, json={"models": {"deepseek": ["deepseek-flash"]}})

    original_client = httpx.AsyncClient
    # The app test transport is created before replacing only the outbound client.
    async with original_client(
        transport=httpx.ASGITransport(_provider_credentials_app()),
        base_url="http://local",
    ) as client:
        monkeypatch.setattr(
            router.httpx,
            "AsyncClient",
            lambda **kwargs: original_client(
                transport=httpx.MockTransport(catalog), **kwargs
            ),
        )
        response = await client.get("/provider-credentials")
        assert response.json() == {
            "mode": "managed",
            "configured": {},
            "available": {"deepseek": True},
            "models": {"deepseek": ["deepseek-flash"]},
            "service_status": "ready",
        }
        assert (
            await client.put(
                "/provider-credentials/deepseek", json={"apiKey": "ignored"}
            )
        ).status_code == 409
        clear_online_session()
        assert (await client.get("/provider-credentials")).json()[
            "service_status"
        ] == "sign_in_required"
        assert len(requests) == 1


@pytest.mark.parametrize("effort,expected", [("high", "high"), ("default", "medium")])
def test_saved_subscription_preferences_use_managed_api_without_new_key(
    effort, expected
):
    from vestry.runtime.model_routing import (
        ModelSlot,
        SlotOverride,
        UserModelPreferences,
        resolve,
    )

    prefs = UserModelPreferences(
        overrides={
            ModelSlot.SESSION_TITLE: SlotOverride(
                provider="chatgpt",
                model="gpt-6.1-sol",
                mode=f"chatgpt:gpt-6.1-sol:effort:{effort}",
            )
        }
    )
    binding = resolve(ModelSlot.SESSION_TITLE, prefs=prefs)
    assert binding.provider == "openai"
    assert binding.mode == f"openai:gpt-6.1-sol:effort:{expected}"
    assert "API key" not in binding.label
