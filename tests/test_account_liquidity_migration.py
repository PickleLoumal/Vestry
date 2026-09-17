"""Prove the one-time classification policy against real PostgreSQL."""

import importlib.util
import os
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from vestry.desktop.embedded_pg import EmbeddedPostgres
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountUpdateRequest,
)


def test_new_accounts_default_to_liquid_and_null_is_not_a_write_value():
    request = AccountCreateRequest(name="Cash", currency_code="HKD")
    assert request.is_liquid is True
    assert (
        AccountCreateRequest(
            name="Deposit", currency_code="HKD", is_liquid=False
        ).is_liquid
        is False
    )
    assert "is_liquid" not in AccountUpdateRequest(name="Renamed").model_fields_set
    for model, fields in (
        (AccountCreateRequest, {"name": "Cash", "currency_code": "HKD"}),
        (AccountUpdateRequest, {}),
    ):
        with pytest.raises(ValidationError):
            model(**fields, is_liquid=None)


@pytest.fixture(scope="module")
def liquidity_postgres_dsn(tmp_path_factory):
    if dsn := os.getenv("VESTRY_TEST_POSTGRES_DSN"):
        yield dsn
        return
    # Never silently skip the migration regression. Use an isolated synthetic
    # database with the release's PostgreSQL runtime when no test DSN is set.
    postgres = EmbeddedPostgres(
        tmp_path_factory.mktemp("liquidity-migration"), preferred_port=38672
    )
    try:
        runtime = postgres.ensure_running()
        postgres.ensure_database(runtime, "liquidity_test")
        yield runtime.dsn("liquidity_test").replace(
            "postgresql://", "postgresql+asyncpg://", 1
        )
    finally:
        postgres.stop()


@pytest.mark.parametrize("flush_deferred_events", [False, True])
async def test_migration_backfills_unknowns_and_drafts_without_changing_false(
    liquidity_postgres_dsn, flush_deferred_events
):
    engine = create_async_engine(liquidity_postgres_dsn)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                await connection.execute(
                    text("SET LOCAL search_path TO pg_temp, pg_catalog")
                )
                await connection.execute(
                    text("CREATE TEMP TABLE accounts (id int, is_liquid bool)")
                )
                await connection.execute(
                    text("INSERT INTO accounts VALUES (1, NULL), (2, false), (3, true)")
                )
                await connection.execute(
                    text("CREATE TEMP TABLE trigger_calls (id int)")
                )
                await connection.execute(
                    text("""
                    CREATE FUNCTION pg_temp.check_account() RETURNS trigger
                    LANGUAGE plpgsql AS $$ BEGIN
                        INSERT INTO trigger_calls VALUES (NEW.id);
                        RETURN NULL;
                    END $$
                """)
                )
                # Same deferred, all-update event contract installed by 0085.
                # The previous bare temp table could never reproduce the bug.
                await connection.execute(
                    text("""
                    CREATE CONSTRAINT TRIGGER accounts_journal_shape_gate
                    AFTER INSERT OR UPDATE OR DELETE ON accounts
                    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
                    EXECUTE FUNCTION pg_temp.check_account()
                """)
                )
                await connection.execute(
                    text("CREATE TEMP TABLE user_onboarding (draft jsonb)")
                )
                await connection.execute(
                    text("""
                    INSERT INTO user_onboarding VALUES
                    ('{"source":"manual","accounts":[
                        {"name":"unknown","is_liquid": null},
                        {"name":"omitted"},
                        {"name":"deposit","is_liquid": false}]}'),
                    ('{"accounts":[]}'), ('{}')
                """)
                )
                path = (
                    Path(__file__).resolve().parents[1]
                    / "alembic/versions/20260916_0102_account_liquidity_boolean.py"
                )
                spec = importlib.util.spec_from_file_location(
                    "liquidity_boolean_migration", path
                )
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                def migrate(sync_connection):
                    module.op = Operations(MigrationContext.configure(sync_connection))
                    if not flush_deferred_events:
                        execute = module.op.execute

                        def without_flush(sql, *args, **kwargs):
                            if str(sql).startswith("SET CONSTRAINTS"):
                                return
                            return execute(sql, *args, **kwargs)

                        module.op.execute = without_flush
                    module.upgrade()

                if not flush_deferred_events:
                    from sqlalchemy.exc import DBAPIError

                    with pytest.raises(DBAPIError, match="pending trigger events"):
                        await connection.run_sync(migrate)
                    return

                await connection.run_sync(migrate)
                # The fix must execute integrity checks, not disable the trigger.
                assert (
                    await connection.execute(text("SELECT id FROM trigger_calls"))
                ).scalars().all() == [1]
                assert (
                    await connection.execute(
                        text("SELECT is_liquid FROM accounts ORDER BY id")
                    )
                ).scalars().all() == [True, False, True]
                await connection.execute(text("INSERT INTO accounts (id) VALUES (4)"))
                # Normal deferred timing is restored for subsequent writes.
                assert (
                    await connection.execute(text("SELECT count(*) FROM trigger_calls"))
                ).scalar_one() == 1
                await connection.execute(
                    text("SET CONSTRAINTS accounts_journal_shape_gate IMMEDIATE")
                )
                assert (
                    await connection.execute(
                        text("SELECT id FROM trigger_calls ORDER BY id")
                    )
                ).scalars().all() == [1, 4]
                assert (
                    await connection.execute(
                        text("SELECT is_liquid FROM accounts WHERE id=4")
                    )
                ).scalar_one() is True
                with pytest.raises(IntegrityError):
                    async with connection.begin_nested():
                        await connection.execute(
                            text("INSERT INTO accounts VALUES (5, NULL)")
                        )
                drafts = (
                    (
                        await connection.execute(
                            text("SELECT draft FROM user_onboarding")
                        )
                    )
                    .scalars()
                    .all()
                )
                assert {"accounts": []} in drafts and {} in drafts
                draft = next(row for row in drafts if row.get("source") == "manual")
                assert draft["accounts"] == [
                    {"name": "unknown", "is_liquid": True},
                    {"name": "omitted", "is_liquid": True},
                    {"name": "deposit", "is_liquid": False},
                ]
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()
