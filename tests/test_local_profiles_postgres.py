"""Local multi-user regression and ablations on rollback-only temporary tables.

Uses real profile, auth, ledger, onboarding, credential and migration code.
External JWT verification and starter automations are outside this test.
Temporary table copies do not copy RLS, triggers or foreign keys.
"""

from __future__ import annotations

import importlib.util
import os
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from vestry.application.services import profiles
from vestry.ledger import db
from vestry.ledger.repositories import ledger
from vestry.ledger.tenancy import get_ledger_owner_user_id, set_ledger_owner_user_id
from vestry.onboarding import postgres
from vestry.presentation.dependencies import auth
from vestry.runtime import provider_credentials as credentials

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Requires a local PostgreSQL test DSN",
)
TABLES = ("user_profiles", "ledgers", "user_onboarding", "provider_credentials")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
async def local_profiles(monkeypatch):
    engine = create_async_engine(os.environ["VESTRY_TEST_POSTGRES_DSN"])
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                # Missing test relations cannot fall through to real data.
                await connection.execute(
                    text("SET LOCAL search_path TO pg_temp, pg_catalog")
                )
                for table in TABLES:
                    await connection.execute(
                        text(
                            f"CREATE TEMP TABLE {table} "
                            f"(LIKE public.{table} INCLUDING ALL) ON COMMIT DROP"
                        )
                    )
                for table, columns, name in (
                    ("ledgers", "owner_user_id", "uq_ledgers_owner_user_id_singleton"),
                    (
                        "provider_credentials",
                        "owner_user_id, provider",
                        "uq_provider_credentials_owner_provider",
                    ),
                ):
                    constraints = await connection.execute(
                        text(
                            "SELECT conname, pg_get_constraintdef(oid) "
                            "FROM pg_constraint "
                            f"WHERE conrelid='pg_temp.{table}'::regclass "
                            "AND contype='u'"
                        )
                    )
                    original = next(
                        row[0] for row in constraints if f"({columns})" in row[1]
                    )
                    if original != name:
                        await connection.execute(
                            text(
                                f'ALTER TABLE {table} RENAME CONSTRAINT "{original}" '
                                f'TO "{name}"'
                            )
                        )
                await connection.execute(
                    text(
                        "ALTER TABLE user_profiles ALTER COLUMN "
                        "starter_experts_initialized SET DEFAULT true"
                    )
                )

                @asynccontextmanager
                async def session_scope():
                    async with AsyncSession(
                        bind=connection,
                        expire_on_commit=False,
                        join_transaction_mode="create_savepoint",
                    ) as session:
                        try:
                            await session.execute(
                                text(
                                    "SELECT set_config("
                                    "'app.current_user_id', :id, true)"
                                ),
                                {"id": get_ledger_owner_user_id() or ""},
                            )
                            yield session
                            await session.commit()
                        except Exception:
                            await session.rollback()
                            raise

                for module in (db, profiles, ledger, postgres, credentials):
                    monkeypatch.setattr(module, "session_scope", session_scope)
                # Environment credentials must never become a signed-in user's keys.
                monkeypatch.setattr(
                    credentials.settings, "xai_api_key", "synthetic-environment-key"
                )
                monkeypatch.setattr(credentials, "_master_key", lambda: b"t" * 32)

                async def identity(actor):
                    # Same username prefix exercises the profile collision path.
                    return SimpleNamespace(
                        id=UUID(actor),
                        actor=actor,
                        email="person@example.test",
                    )

                monkeypatch.setattr(auth, "get_supabase_identity", identity)
                yield connection
            finally:
                await outer.rollback()
                set_ledger_owner_user_id(None)
    finally:
        await engine.dispose()


async def _snapshot(connection):
    snapshot = {}
    for table in TABLES:
        rows = await connection.execute(text(f"SELECT * FROM {table} ORDER BY 1"))
        snapshot[table] = [dict(row) for row in rows.mappings()]
    return snapshot


async def _migration(connection, direction):
    path = ROOT / "alembic/versions/20260916_0100_remove_local_workspace_owner.py"
    spec = importlib.util.spec_from_file_location("remove_workspace_owner", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def run(sync_connection):
        module.op = Operations(MigrationContext.configure(sync_connection))
        getattr(module, direction)()

    await connection.run_sync(run)


@pytest.mark.asyncio
async def test_drop_binding_and_switch_users_preserves_owned_data(local_profiles):
    connection = local_profiles
    a, b = str(uuid4()), str(uuid4())
    # Build the historical metadata table, then migrate an occupied install.
    await _migration(connection, "downgrade")
    await connection.execute(
        text("INSERT INTO local_workspace_owner (id, auth_user_id) VALUES (1, :id)"),
        {"id": UUID(a)},
    )
    first = await auth._get_current_user_from_supabase(a)
    onboarding = postgres.PostgresOnboardingRepository()
    await onboarding.start(owner_user_id=a)
    await connection.execute(
        text(
            "UPDATE user_onboarding SET status='completed', current_step=NULL, "
            "completed_at=now() WHERE owner_user_id=:id"
        ),
        {"id": a},
    )
    await credentials.store_credential(a, "xai", "synthetic-user-a-key")
    before = await _snapshot(connection)

    await _migration(connection, "upgrade")
    assert (
        await connection.scalar(
            text("SELECT to_regclass('pg_temp.local_workspace_owner')")
        )
        is None
    )
    assert await _snapshot(connection) == before

    second = await auth._get_current_user_from_supabase(b)
    assert first.id != second.id
    repo_a = ledger.LedgerRepository(owner_user_id=a)
    repo_b = ledger.LedgerRepository(owner_user_id=b)
    la, lb = await repo_a.list_ledgers(), await repo_b.list_ledgers()
    assert len(la) == len(lb) == 1 and la[0]["id"] != lb[0]["id"]
    assert await repo_b.get_ledger(la[0]["id"]) is None
    assert await repo_b.update_ledger(la[0]["id"], name="foreign") is None
    with pytest.raises(ValueError, match="Ledger not found"):
        await ledger.LedgerRepository(
            owner_user_id=b,
            ledger_id=la[0]["id"],
        ).ensure_primary_ledger()
    await onboarding.start(owner_user_id=b)
    assert (await onboarding.get(a)).status.value == "completed"
    assert (await onboarding.get(b)).status.value == "in_progress"
    assert (await credentials.load_actor_provider_credentials(a))["xai"] == (
        "synthetic-user-a-key"
    )
    assert await credentials.load_actor_provider_credentials(b) == {}

    stable = await _snapshot(connection)
    for actor in (a, b, a, b):
        assert (await auth._get_current_user_from_supabase(actor)).actor == actor
    assert await _snapshot(connection) == stable

    assert (await credentials.load_actor_provider_credentials(a))[
        "xai"
    ] == "synthetic-user-a-key"
    assert not any((await credentials.credential_status(b)).values())


@pytest.mark.asyncio
async def test_first_login_and_relogin_do_not_inherit_environment_keys(local_profiles):
    connection = local_profiles
    assert await connection.scalar(text("SELECT count(*) FROM user_profiles")) == 0
    actor = str(uuid4())
    await auth._get_current_user_from_supabase(actor)
    assert not any((await credentials.credential_status(actor)).values())

    await credentials.store_credential(actor, "xai", "synthetic-explicit-key")
    await auth._get_current_user_from_supabase(actor)
    assert (await credentials.load_actor_provider_credentials(actor))[
        "xai"
    ] == "synthetic-explicit-key"
    await credentials.clear_credential(actor, "xai")
    await auth._get_current_user_from_supabase(actor)
    assert not any((await credentials.credential_status(actor)).values())


@pytest.mark.asyncio
@pytest.mark.parametrize("login_seed", [False, True])
@pytest.mark.parametrize("startup_seed", [False, True])
async def test_environment_seeding_ablation(local_profiles, login_seed, startup_seed):
    """Replay the deleted writer at each former entry point, using real storage.

    Keeping either entry point recreates the unwanted saved-key state. With both
    deleted, profile creation and subsequent logins cannot resurrect a removed key.
    """
    connection = local_profiles
    actor = str(uuid4())

    async def legacy_seed(owner):
        if not (await credentials.credential_status(owner))["xai"]:
            await credentials.store_credential(
                owner, "xai", credentials.settings.xai_api_key
            )

    await auth._get_current_user_from_supabase(actor)
    if login_seed:
        await legacy_seed(actor)
    if startup_seed:
        actors = await connection.execute(
            text("SELECT auth_user_id FROM user_profiles WHERE is_active IS TRUE")
        )
        for row in actors:
            await legacy_seed(str(row[0]))
    assert (await credentials.credential_status(actor))["xai"] is (
        login_seed or startup_seed
    )
    # Removing the UI or clearing the stored row cannot fix an active seed writer.
    await credentials.clear_credential(actor, "xai")
    await auth._get_current_user_from_supabase(actor)
    if startup_seed:
        await legacy_seed(actor)
    assert (await credentials.credential_status(actor))["xai"] is startup_seed
