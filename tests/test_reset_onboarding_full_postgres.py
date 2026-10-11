"""Full reset API proof using disposable copies of the real database schemas.

VESTRY_TEST_LEDGER_POSTGRES_DSN must point to a migrated database. Only its schema
is read with pg_dump; all fixture rows and mutations live in newly created DBs.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import unquote, urlsplit, urlunsplit
from uuid import UUID, uuid4

import asyncpg
import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from scripts import reset_onboarding as reset
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.onboarding import postgres
from vestry.onboarding.service import OnboardingService
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers import onboarding


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("reset_path", ["/onboarding/debug/reset", "/account/reset"])
async def test_full_reset_with_goal_returns_to_first_onboarding_step(
    monkeypatch, tmp_path, reset_path
) -> None:
    import base64
    from vestry.config import settings as test_settings
    from vestry.runtime.provider_credentials import encrypt_secret

    monkeypatch.setattr(
        test_settings,
        "provider_credential_encryption_key",
        base64.urlsafe_b64encode(os.urandom(32)).decode(),
    )
    source_dsn = os.getenv("VESTRY_TEST_LEDGER_POSTGRES_DSN", "").strip()
    pg_dump, pg_restore = shutil.which("pg_dump"), shutil.which("pg_restore")
    if not source_dsn or not pg_dump or not pg_restore:
        pytest.skip(
            "Set VESTRY_TEST_LEDGER_POSTGRES_DSN and install pg_dump/pg_restore"
        )

    parsed = urlsplit(source_dsn)
    ledger_db, rag_db = (f"vestry_reset_{kind}_{uuid4().hex}" for kind in ("l", "r"))
    ledger_dsn = urlunsplit(parsed._replace(path=f"/{ledger_db}"))
    runtime_dsn = urlunsplit(parsed._replace(path=f"/{rag_db}"))
    pg_env = dict(
        os.environ,
        PGHOST=parsed.hostname or "localhost",
        PGPORT=str(parsed.port or 5432),
        PGUSER=unquote(parsed.username or "postgres"),
        PGPASSWORD=unquote(parsed.password or ""),
    )
    admin = await asyncpg.connect(source_dsn)
    memory = RuntimeStore(
        dsn=runtime_dsn,
    )
    engine = create_async_engine(reset._sqlalchemy_dsn(ledger_dsn))
    owner = (
        str(uuid4())
        if reset_path == "/account/reset"
        else str(reset.TARGET_AUTH_USER_ID)
    )
    other_owner = str(uuid4())
    target_ledger, other_ledger = uuid4(), uuid4()
    try:
        await admin.execute(f'CREATE DATABASE "{ledger_db}" TEMPLATE template0')
        await admin.execute(f'CREATE DATABASE "{rag_db}" TEMPLATE template0')
        schema = tmp_path / "ledger-schema.dump"
        subprocess.run(
            [
                pg_dump,
                "--schema-only",
                "--format=custom",
                "--file",
                str(schema),
                "--dbname",
                unquote(parsed.path.lstrip("/")),
            ],
            env=pg_env,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                pg_restore,
                "--exit-on-error",
                "--no-owner",
                "--no-privileges",
                "--dbname",
                ledger_db,
                str(schema),
            ],
            env=pg_env,
            check=True,
            capture_output=True,
        )
        await memory.initialize()
        async with memory._connection() as connection:
            await connection.execute(
                """INSERT INTO memory.automation_events
                   (id, user_id, event_type, source_ref, occurred_at, payload)
                   VALUES ($1, $2, 'ledger.transaction.created',
                           'reset-test', NOW(), '{}')""",
                uuid4(),
                owner,
            )

        connection = await asyncpg.connect(ledger_dsn)
        try:
            for user_id, ledger_id in (
                (owner, target_ledger),
                (other_owner, other_ledger),
            ):
                goal, revision = uuid4(), uuid4()
                async with connection.transaction():
                    await connection.execute(
                        """INSERT INTO ledgers
                           (id, name, reporting_currency, owner_user_id)
                           VALUES ($1, 'Reset test', 'USD', $2)""",
                        ledger_id,
                        user_id,
                    )
                    await connection.execute(
                        """INSERT INTO goals
                           (id, ledger_id, current_definition_revision_id)
                           VALUES ($1, $2, $3)""",
                        goal,
                        ledger_id,
                        revision,
                    )
                    await connection.execute(
                        """INSERT INTO goal_definition_revisions
                           (id, goal_id, ledger_id, revision_number,
                            title, effective_from)
                           VALUES ($1, $2, $3, 1, 'Test goal', CURRENT_DATE)""",
                        revision,
                        goal,
                        ledger_id,
                    )
                    await connection.execute(
                        """INSERT INTO goal_factor_rules
                           (id, definition_revision_id, ledger_id, metric_key,
                            identity_key, label, unit, scope, "window",
                            presentation_role, health_effect, direction,
                            healthy_boundary, critical_boundary, position)
                           VALUES ($1, $2, $3, 'net_worth',
                            'net_worth:ledger:current_position:-', 'Net worth',
                            'USD', '{"type":"ledger"}',
                            '{"kind":"current_position"}', 'primary', 'required',
                            'at_least', 1000, 500, 0)""",
                        uuid4(),
                        revision,
                        ledger_id,
                    )
                    await connection.execute(
                        """INSERT INTO provider_credentials
                           (id, owner_user_id, provider, encrypted_secret)
                           VALUES ($1, $2, 'deepseek', $3)""",
                        uuid4(),
                        user_id,
                        encrypt_secret(
                            owner_user_id=user_id,
                            provider="deepseek",
                            secret="isolated-synthetic-provider-key",
                        ),
                    )
                    await connection.execute(
                        """INSERT INTO user_onboarding
                           (owner_user_id, status, current_step)
                           VALUES ($1, 'completed', NULL)""",
                        user_id,
                    )
            await connection.execute(
                """INSERT INTO user_profiles (auth_user_id, username, display_name)
                   VALUES ($1, $2, 'Completed tester')""",
                UUID(owner),
                reset.TARGET_USERNAME,
            )
            other_goal_before = await connection.fetchrow(
                "SELECT * FROM goals WHERE ledger_id = $1", other_ledger
            )
        finally:
            await connection.close()

        monkeypatch.setenv("VESTRY_DATA_HOME", str(tmp_path))
        monkeypatch.setattr(
            onboarding,
            "get_settings",
            lambda: SimpleNamespace(
                is_local_app_runtime=True,
                ledger_db_dsn=ledger_dsn,
                runtime_dsn=runtime_dsn,
            ),
        )
        monkeypatch.setattr(
            "vestry.presentation.dependencies.get_session_manager",
            lambda: SimpleNamespace(close_for_delete=AsyncMock()),
        )
        monkeypatch.setattr(postgres, "session_scope", async_sessionmaker(engine).begin)
        app = FastAPI()
        app.include_router(onboarding.router, prefix="/onboarding")
        if reset_path == "/account/reset":
            from vestry.application.admin.reset_account import AccountResetService
            from vestry.application.services.chat_suggestions import (
                ChatSuggestionService,
            )
            from vestry.memories.service import Memories
            from vestry.memories.config import MemoryConfig
            from vestry.presentation.routers import account, chat_suggestions
            from vestry.presentation.dependencies.providers import (
                get_chat_suggestion_service,
            )
            from vestry.ledger import db
            from vestry.ledger.tenancy import ledger_owner_scope
            from vestry.runtime.model_routing import (
                ModelSlot,
                load_user_model_preferences,
                resolve,
            )

            monkeypatch.setattr(db, "_engine", engine)
            monkeypatch.setattr(
                db,
                "_session_factory",
                async_sessionmaker(engine, expire_on_commit=False),
            )
            memories = Memories(
                root=tmp_path / "memory",
                runtime=memory,
                control=SimpleNamespace(),
                providers=SimpleNamespace(),
                config=MemoryConfig(),
            )
            suggestions = ChatSuggestionService(
                memory, memories, online_user_ids=lambda: (owner,)
            )
            generated = []

            async def generation(actor, inputs, prefs, tz):
                generated.append(
                    (
                        actor,
                        inputs,
                        resolve(ModelSlot.CHAT_SUGGESTIONS, prefs=prefs).mode,
                    )
                )
                draft = {"title": "Plan a trip", "prompt": "Help me plan a short trip."}
                from vestry.application.services.chat_suggestions import fingerprint

                return [{"id": fingerprint(draft), **draft}], {}

            suggestions.generate = generation
            reset_service = AccountResetService(
                session_factory=async_sessionmaker(engine).begin,
                runtime_dsn=runtime_dsn,
                home=tmp_path,
                memories=memories,
                suggestions=suggestions,
                sessions=SimpleNamespace(close_for_delete=AsyncMock()),
                analysis=SimpleNamespace(delete_session_data=AsyncMock()),
                presence=SimpleNamespace(disconnect_user=AsyncMock()),
            )
            app.include_router(account.router)
            app.include_router(chat_suggestions.router)
            app.dependency_overrides[account.get_account_reset_service] = (
                lambda: reset_service
            )
            app.dependency_overrides[get_chat_suggestion_service] = lambda: suggestions
            memories.store(owner)  # Persist a real isolated Memory DB.
            memories.home(owner).mkdir(parents=True, exist_ok=True)
            (memories.home(owner) / "owned.txt").write_text("owned")
            memories.home(other_owner).mkdir(parents=True, exist_ok=True)
            (memories.home(other_owner) / "retained.txt").write_text("retained")

        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            id=UUID(owner),
            username=reset.TARGET_USERNAME,
            display_name=None,
            avatar_url=None,
            is_admin=False,
        )
        app.dependency_overrides[onboarding.get_onboarding_service] = lambda: (
            OnboardingService(repository=postgres.PostgresOnboardingRepository())
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://reset-test"
        ) as client:
            if reset_path == "/account/reset":
                settings = (await client.get("/chat-suggestions/settings")).json()
                settings.update(
                    prompt="Find travel ideas I would enjoy.",
                    interval_hours=0,
                    sources=["conversations"],
                    model_mode="deepseek-v4-pro-effort-low",
                )
                response = await client.put(
                    "/chat-suggestions/settings",
                    json=settings,
                    headers={"X-Vestry-User": "1"},
                )
                assert response.status_code == 200, response.text
                assert (
                    await client.get("/chat-suggestions/settings")
                ).json() == settings
                assert await suggestions.run_once() is False
                response = await client.post(
                    "/chat-suggestions/refresh", headers={"X-Vestry-User": "1"}
                )
                assert response.status_code == 202, response.text
                import asyncio

                await asyncio.gather(*suggestions._tasks.values())
                assert len(generated) == 1
                assert generated[0][1]["preferences"]["prompt"] == settings["prompt"]
                assert generated[0][1]["ledger_id"] is None
                assert generated[0][2] == settings["model_mode"]
                projection = (await client.get("/chat-suggestions")).json()
                assert projection["status"] == "ready" and len(projection["items"]) == 1
                assert await suggestions.run_once() is False
                assert (
                    await client.post(
                        "/account/reset",
                        json={"confirmation": "oops"},
                        headers={"X-Vestry-User": "1"},
                    )
                ).status_code == 422
                with ledger_owner_scope(owner):
                    assert (
                        await load_user_model_preferences(memory, actor=owner)
                    ).overrides

            assert (await client.get("/onboarding/state")).json()[
                "status"
            ] == "completed"
            assert (
                await client.post(
                    reset_path,
                    json={"confirmation": "RESET"},
                    headers={"X-Vestry-User": "1"},
                )
            ).status_code == 204
            state = (await client.get("/onboarding/state")).json()
            assert state["status"] == "not_started"
            assert state["current_step"] == "profile-setup"
            assert state["draft"] == {}
            assert (await reset.inspect_rag(runtime_dsn, owner)).owned_counts == {}
            if reset_path == "/account/reset":
                assert not memories.home(owner).exists()
                assert (
                    memories.home(other_owner) / "retained.txt"
                ).read_text() == "retained"
                assert (await client.get("/chat-suggestions/settings")).json()[
                    "interval_hours"
                ] == 24
            # The same requests OnboardingGate makes after a full-page reload.
            started = (await client.post("/onboarding/start")).json()
            assert started["status"] == "in_progress"
            assert started["current_step"] == "profile-setup"
            assert started["draft"] == {}
            assert (
                await client.post(
                    reset_path,
                    json={"confirmation": "RESET"},
                    headers={"X-Vestry-User": "1"},
                )
            ).status_code == 204

        connection = await asyncpg.connect(ledger_dsn)
        try:
            assert (
                await connection.fetchval(
                    "SELECT COUNT(*) FROM goals WHERE ledger_id = $1", target_ledger
                )
                == 0
            )
            assert (
                await connection.fetchval(
                    "SELECT COUNT(*) FROM goal_definition_revisions "
                    "WHERE ledger_id = $1",
                    target_ledger,
                )
                == 0
            )
            assert (
                await connection.fetchrow(
                    "SELECT * FROM goals WHERE ledger_id = $1", other_ledger
                )
                == other_goal_before
            )
            assert (
                await connection.fetchval(
                    "SELECT status FROM user_onboarding WHERE owner_user_id = $1",
                    other_owner,
                )
                == "completed"
            )
            from vestry.config import get_settings

            assert (
                await connection.fetchval(
                    "SELECT reporting_currency FROM ledgers WHERE id=$1", target_ledger
                )
                == get_settings().default_reporting_currency
            )
            assert (
                await connection.fetchval(
                    "SELECT reporting_currency FROM ledgers WHERE id=$1", other_ledger
                )
                == "USD"
            )
            assert (
                await connection.fetchval(
                    "SELECT COUNT(*) FROM provider_credentials WHERE owner_user_id=$1",
                    owner,
                )
                == 0
            )
            assert (
                await connection.fetchval(
                    "SELECT COUNT(*) FROM provider_credentials WHERE owner_user_id=$1",
                    other_owner,
                )
                == 1
            )
            assert await connection.fetchval("SELECT COUNT(*) FROM ledgers") == 2
        finally:
            await connection.close()
    finally:
        await reset.close_ledger_engine()
        await engine.dispose()
        await memory.close()
        await admin.execute(f'DROP DATABASE IF EXISTS "{rag_db}" WITH (FORCE)')
        await admin.execute(f'DROP DATABASE IF EXISTS "{ledger_db}" WITH (FORCE)')
        await admin.close()
