"""Model settings replace only the slots owned by the current page."""

import asyncio
import os
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.support.model_preferences import StaticModelPreferencesRepository
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_model_preferences_repository
from vestry.presentation.routers.agents import router

SUGGESTION = {
    "provider": "deepseek",
    "model": "deepseek-flash",
    "mode": "deepseek-flash-effort-low",
    "enabled": False,
}


@pytest.mark.asyncio
async def test_scoped_http_reset_preserves_suggestions_and_rejects_out_of_scope_write():
    repo = StaticModelPreferencesRepository()
    await repo.upsert_user_model_preferences(
        "test",
        {
            "version": 1,
            "slots": {"chat_suggestions": SUGGESTION, "csv_import": SUGGESTION},
        },
    )
    app = FastAPI()
    app.include_router(router, prefix="/agents")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=uuid4(), username="test", display_name=None, avatar_url=None, is_admin=False
    )
    app.dependency_overrides[get_model_preferences_repository] = lambda: repo
    with TestClient(app) as client:
        response = client.put(
            "/agents/model-preferences", json={"scope": ["csv_import"], "slots": []}
        )
        assert response.status_code == 200, response.text
        payload = await repo.get_user_model_preferences("test")
        assert payload["slots"] == {"chat_suggestions": SUGGESTION}
        bad = client.put(
            "/agents/model-preferences",
            json={
                "scope": ["csv_import"],
                "slots": [{"slot": "chat_suggestions", **SUGGESTION}],
            },
        )
        assert bad.status_code == 400
        assert (await repo.get_user_model_preferences("test"))["slots"] == payload[
            "slots"
        ]


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)
async def test_concurrent_page_updates_preserve_both_slots_and_another_actor():
    store = RuntimeStore(dsn=os.environ["VESTRY_TEST_POSTGRES_DSN"])
    owner, other = str(uuid4()), str(uuid4())
    try:
        with ledger_owner_scope(owner):
            await store.upsert_user_model_preferences(
                owner, {"version": 1, "slots": {"chat_suggestions": SUGGESTION}}
            )
            await asyncio.gather(
                store.replace_user_model_preference_slots(
                    owner,
                    ["csv_import"],
                    {
                        "version": 1,
                        "slots": {"csv_import": {**SUGGESTION, "enabled": True}},
                    },
                ),
                store.replace_user_model_preference_slots(
                    owner,
                    ["session_title"],
                    {"version": 1, "slots": {"session_title": SUGGESTION}},
                ),
            )
            payload = await store.get_user_model_preferences(owner)
            assert set(payload["slots"]) == {
                "chat_suggestions",
                "csv_import",
                "session_title",
            }
            await store.replace_user_model_preference_slots(
                owner, ["csv_import", "session_title"], {"version": 1, "slots": {}}
            )
            assert (await store.get_user_model_preferences(owner))["slots"] == {
                "chat_suggestions": SUGGESTION
            }
        with ledger_owner_scope(other):
            await store.upsert_user_model_preferences(
                other, {"version": 1, "slots": {"csv_import": SUGGESTION}}
            )
            assert (await store.get_user_model_preferences(other))["slots"] == {
                "csv_import": SUGGESTION
            }
        with ledger_owner_scope(owner):
            assert (await store.get_user_model_preferences(owner))["slots"] == {
                "chat_suggestions": SUGGESTION
            }
    finally:
        for actor in (owner, other):
            with ledger_owner_scope(actor):
                async with store._connection() as conn:
                    await conn.execute(
                        "DELETE FROM rag_user_model_preferences WHERE actor = $1", actor
                    )
        await store.close()


@pytest.mark.asyncio
async def test_subscription_model_outside_api_allowlist_saves_and_reloads():
    repo = StaticModelPreferencesRepository()
    app = FastAPI()
    app.include_router(router, prefix="/agents")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=uuid4(), username="test", display_name=None, avatar_url=None, is_admin=False
    )
    app.dependency_overrides[get_model_preferences_repository] = lambda: repo
    entry = {
        "slot": "csv_import",
        "provider": "chatgpt",
        "model": "account-model",
        "mode": "chatgpt:account-model:effort:ultra",
        "enabled": True,
    }
    with TestClient(app) as client:
        saved = client.put(
            "/agents/model-preferences",
            json={"scope": ["csv_import"], "slots": [entry]},
        )
        assert saved.status_code == 200, saved.text
        loaded = client.get("/agents/model-preferences")
        assert loaded.status_code == 200, loaded.text
        slot = next(s for s in loaded.json()["slots"] if s["slot"] == "csv_import")
        assert (slot["provider"], slot["model"], slot["mode"]) == (
            entry["provider"],
            entry["model"],
            entry["mode"],
        )
        blocked = client.put(
            "/agents/model-preferences",
            json={
                "scope": ["csv_import"],
                "slots": [
                    {
                        **entry,
                        "provider": "openai",
                        "mode": "openai:account-model:effort:ultra",
                    }
                ],
            },
        )
        assert blocked.status_code == 400
