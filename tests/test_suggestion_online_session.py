from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import jwt
import pytest

from tests.test_chat_suggestions import (
    INPUTS,
    ITEM,
    NOW,
    publish,
)
from tests.test_chat_suggestions import (
    prompt_db as prompt_db,
)
from vestry.application.services.chat_suggestions import ChatSuggestionService
from vestry.config import settings
from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.runtime.online_session import (
    OnlineSessionRequired,
    bind_online_session,
    clear_online_session,
    reject_online_token,
)


def session_token(owner="alice", *, expired=False):
    return jwt.encode(
        {"sub": owner, "exp": time.time() + (-60 if expired else 3600)},
        "isolated-test-key-never-used-in-production",
        algorithm="HS256",
    )


@pytest.fixture(autouse=True)
def managed(monkeypatch):
    monkeypatch.setattr(settings, "inference_mode", "managed")
    monkeypatch.setattr(settings, "inference_gateway_url", "https://inference.invalid")
    clear_online_session()
    yield
    clear_online_session()


@pytest.mark.asyncio
async def test_research_result_preserves_session_failure_for_scheduler(monkeypatch):
    from vestry.application.services import chat_suggestions as suggestions
    from vestry.presentation.dependencies import providers
    from vestry.runtime import model_routing, provider_credentials
    from vestry.runtime.loop.context import TurnContextSnapshot
    from vestry.runtime.loop.engine import VestryLoop
    from vestry.runtime.loop.models import VestryLoopServices
    from vestry.runtime.model_routing.catalog import (
        DEFAULT_VISION_MODE,
        DEFAULT_VISION_MODEL,
    )
    from vestry.runtime.providers.base import ProviderRegistry

    client = DeepSeekResponsesClient()

    async def tool_pool(request, _provider):
        return TurnContextSnapshot.from_turn_request(request).tool_pool_request()

    async def agent(_context):
        await client.create(model="deepseek-chat", input=[])

    loop = VestryLoop(
        services=VestryLoopServices(
            tool_pool=tool_pool, agent=agent, verification=AsyncMock()
        ),
        provider_registry=ProviderRegistry(deepseek_factory=lambda: client),
    )

    monkeypatch.setattr(suggestions, "logger", SimpleNamespace(exception=pytest.fail))
    monkeypatch.setattr(
        providers,
        "get_analysis_workspace_service",
        lambda: SimpleNamespace(delete_session_data=AsyncMock()),
    )
    monkeypatch.setattr(
        providers,
        "prepare_execution_runtime",
        AsyncMock(return_value=loop),
    )
    monkeypatch.setattr(
        provider_credentials,
        "load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    service = ChatSuggestionService(None, None)
    binding = model_routing.SlotOverride(
        provider="deepseek",
        model=DEFAULT_VISION_MODEL.model,
        enabled=True,
        mode=DEFAULT_VISION_MODE,
    )
    with pytest.raises(OnlineSessionRequired):
        await service._research_path(
            "alice",
            {**INPUTS, "ledger_id": None},
            model_routing.UserModelPreferences(
                overrides={model_routing.ModelSlot.CHAT_SUGGESTIONS: binding}
            ),
            "UTC",
            {},
            "context",
        )


@pytest.mark.asyncio
async def test_unstarted_manual_request_is_not_reported_as_running(monkeypatch):
    from vestry.runtime import model_routing

    monkeypatch.setattr(model_routing, "load_user_model_preferences", AsyncMock())
    monkeypatch.setattr(
        model_routing, "resolve", lambda *_a, **_k: SimpleNamespace(enabled=True)
    )
    service = ChatSuggestionService(None, None)
    service.store = SimpleNamespace(
        get=AsyncMock(
            return_value={
                "manual_requested": True,
                "lease_id": None,
                "items": [ITEM],
                "expires_at": None,
                "generated_at": None,
                "last_error": None,
            }
        )
    )
    response = await service.projection("alice")
    assert response.items and response.status == "unavailable"
    assert response.updating is False


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["missing", "expired", "rejected", "other_owner"])
async def test_presence_without_online_credential_does_not_claim_or_generate(state):
    if state != "missing":
        owner = "bob" if state == "other_owner" else "alice"
        token = session_token(owner, expired=state == "expired")
        bind_online_session(owner, token)
        if state == "rejected":
            reject_online_token(token)
    service = ChatSuggestionService(None, None, online_user_ids=lambda: ("alice",))
    service.observe = AsyncMock(return_value=("v1", INPUTS, None, "UTC"))
    service.store = SimpleNamespace(
        claim=AsyncMock(), release=AsyncMock(), publish=AsyncMock(), get=AsyncMock()
    )
    service.generate = AsyncMock(return_value=([ITEM], {}))
    assert await service.run_once() is False
    service.store.claim.assert_not_awaited()
    service.generate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("previous_digest", ["old", "v1"])
async def test_session_loss_preserves_work_and_resumes_after_refresh(
    prompt_db, monkeypatch, previous_digest
):
    from vestry.application.services import chat_suggestions as suggestions
    from vestry.runtime import model_routing

    memory, store = prompt_db
    monkeypatch.setattr(suggestions, "utc_now", lambda: NOW)
    monkeypatch.setattr(model_routing, "load_user_model_preferences", AsyncMock())
    monkeypatch.setattr(
        model_routing, "resolve", lambda *_a, **_k: SimpleNamespace(enabled=True)
    )
    with ledger_owner_scope("alice"):
        await store.observe("alice", previous_digest, enabled=True, now=NOW)
        old = await store.claim("alice", now=NOW)
        assert await publish(store, old, digest=previous_digest)
        await store.request_refresh("alice", now=NOW)

    async def observe(actor):
        await store.observe(actor, "v1", enabled=True, now=NOW)
        return "v1", INPUTS, None, "UTC"

    async def interrupted(actor, _inputs, _prefs, _tz, *, token):
        await store.prepare_work(actor, token, "v1", now=NOW)
        await store.save_work(actor, token, "v1", "context", {"facts": []}, now=NOW)
        clear_online_session()
        # Production provider boundary, not a hand-made exception string.
        DeepSeekResponsesClient()._require_enabled()

    service = ChatSuggestionService(memory, None, online_user_ids=lambda: ("alice",))
    service.observe = observe
    service.generate = interrupted
    bind_online_session("alice", session_token())
    assert await service.run_once() is False
    with ledger_owner_scope("alice"):
        waiting = await store.get("alice")
    assert waiting["lease_id"] is None
    assert waiting["failure_kind"] == "session"
    assert waiting["manual_requested"] is False
    assert waiting["attempts"] == 0
    assert waiting["items"] == [ITEM]
    assert waiting["work"]["context"] == {"facts": []}
    # A late duplicate release must neither consume nor refund another attempt.
    with ledger_owner_scope("alice"):
        await store.release("alice", old, now=NOW, failure_kind="session")
        assert (await store.get("alice"))["attempts"] == 0
    projection = await service.projection("alice")
    assert projection.items and projection.status == "unavailable"
    assert projection.updating is False

    restarted = ChatSuggestionService(memory, None, online_user_ids=lambda: ("alice",))
    restarted.observe = observe
    restarted.generate = AsyncMock(return_value=([ITEM], {}))
    for _ in range(4):
        assert await restarted.run_once() is False
    restarted.generate.assert_not_awaited()
    bind_online_session("bob", session_token("bob"))
    assert await restarted.run_once() is False
    bind_online_session("alice", session_token())
    assert await restarted.run_once() is True
    with ledger_owner_scope("alice"):
        completed = await store.get("alice")
    assert completed["published_fingerprint"] == "v1"
    assert completed["failure_kind"] is None
    assert completed["last_error"] is None
    assert completed["lease_id"] is None
    restarted.generate.assert_awaited_once()
