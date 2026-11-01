"""Prove the one-time classification policy against real PostgreSQL."""

import importlib.util
import os
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from vestry.desktop.embedded_pg import EmbeddedPostgres
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountUpdateRequest,
)


def test_new_accounts_use_only_explicit_financial_classification():
    request = AccountCreateRequest(name="Cash", currency_code="HKD", is_liquid=True)
    assert request.is_liquid is True
    assert "liquidity_class" not in AccountCreateRequest.model_fields
    assert "liquidity_class" not in AccountUpdateRequest.model_fields
    assert "is_liquid" not in AccountUpdateRequest(name="Renamed").model_fields_set


@pytest.fixture(scope="module")
def liquidity_postgres_dsn(tmp_path_factory):
    if dsn := os.getenv("VESTRY_TEST_POSTGRES_DSN"):
        yield dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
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


@pytest.mark.asyncio
async def test_binary_liquidity_migrates_all_categories_and_setup_drafts(
    liquidity_postgres_dsn,
):
    """The real PostgreSQL conversion preserves membership and unrelated input data."""
    engine = create_async_engine(liquidity_postgres_dsn)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("SET LOCAL search_path TO pg_temp, pg_catalog")
            )
            await connection.execute(
                text("""
                CREATE TEMP TABLE accounts (
                    id int, type text, liquidity_class varchar(32), debt_class text,
                    CONSTRAINT ck_accounts_financial_classification CHECK (true)
                )
            """)
            )
            await connection.execute(
                text("""
                INSERT INTO accounts VALUES
                  (1,'asset','cash',NULL), (2,'asset','marketable',NULL),
                  (3,'asset','restricted',NULL), (4,'asset','illiquid',NULL),
                  (5,'asset','unclassified',NULL), (6,'asset',NULL,NULL),
                  (7,'credit_card',NULL,NULL), (8,'liability',NULL,'mortgage')
            """)
            )
            await connection.execute(
                text("CREATE TEMP TABLE user_onboarding (draft jsonb)")
            )
            await connection.execute(
                text("""
                INSERT INTO user_onboarding VALUES ('{"source":"manual","accounts":[
                  {"name":"A","liquidity_class":"restricted","notes":"keep"},
                  {"name":"B","liquidity_class":"cash"},
                  {"name":"C","is_liquid": false}, {"name":"D"},
                  {"name":"E","account_type":"credit_card"}]}'),
                  ('{"accounts":[]}'), ('{}')
            """)
            )
            await connection.execute(text("""
                CREATE TEMP TABLE proposal_items (
                    item_id text, current_revision_id text,
                    action_type text, status text)
            """))
            await connection.execute(text("""
                CREATE TEMP TABLE proposal_revisions (
                    item_id text, revision_id text, payload jsonb,
                    details jsonb, status text)
            """))
            await connection.execute(text("""
                INSERT INTO proposal_items VALUES
                    ('pending','p','account_change','pending'),
                    ('approved','a','account_change','approved')
            """))
            await connection.execute(text("""
                INSERT INTO proposal_revisions VALUES
                    ('pending','p','{"action":"update","account_id":"1",
                      "fields":{"liquidity_class":"restricted","name":"Kept"}}',
                      '{"fields":{"liquidity_class":"restricted","name":"Kept"}}','pending'),
                    ('approved','a','{"fields":{"liquidity_class":"cash"}}',
                      '{"fields":{"liquidity_class":"cash"}}','approved')
            """))
            path = (
                Path(__file__).resolve().parents[1]
                / "alembic/versions/20261022_0131_binary_account_liquidity.py"
            )
            spec = importlib.util.spec_from_file_location(
                "binary_liquidity_migration", path
            )
            migration = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(migration)

            def apply(sync_connection, direction):
                with Operations.context(MigrationContext.configure(sync_connection)):
                    getattr(migration, direction)()

            await connection.run_sync(lambda sync: apply(sync, "upgrade"))
            expected = [True, True, False, False, True, True, False, False]
            assert (
                await connection.execute(
                    text("SELECT is_liquid FROM accounts ORDER BY id")
                )
            ).scalars().all() == expected
            assert (
                await connection.execute(
                    text("SELECT debt_class FROM accounts WHERE id=8")
                )
            ).scalar_one() == "mortgage"
            drafts = (
                (await connection.execute(text("SELECT draft FROM user_onboarding")))
                .scalars()
                .all()
            )
            assert {} in drafts and {"accounts": []} in drafts
            assert next(d for d in drafts if d.get("source") == "manual")[
                "accounts"
            ] == [
                {"name": "A", "is_liquid": False, "notes": "keep"},
                {"name": "B", "is_liquid": True},
                {"name": "C", "is_liquid": False},
                {"name": "D", "is_liquid": True},
                {"name": "E", "account_type": "credit_card", "is_liquid": False},
            ]
            revisions = dict((await connection.execute(text(
                "SELECT revision_id, payload FROM proposal_revisions"
            ))).all())
            assert revisions["p"]["fields"] == {"name": "Kept", "is_liquid": False}
            assert revisions["a"]["fields"] == {"liquidity_class": "cash"}
            details = (await connection.execute(text(
                "SELECT details FROM proposal_revisions WHERE revision_id='p'"
            ))).scalar_one()
            assert details["fields"] == revisions["p"]["fields"]
            # Backward migration cannot recreate former categories; it must retain
            # the binary membership when upgraded again, with no runtime adapter.
            await connection.run_sync(lambda sync: apply(sync, "downgrade"))
            await connection.run_sync(lambda sync: apply(sync, "upgrade"))
            assert (
                await connection.execute(
                    text("SELECT is_liquid FROM accounts ORDER BY id")
                )
            ).scalars().all() == expected
            with pytest.raises(IntegrityError):
                async with connection.begin_nested():
                    await connection.execute(
                        text(
                            "INSERT INTO accounts (id,type,is_liquid) "
                            "VALUES (9,'asset',NULL)"
                        )
                    )
            await connection.rollback()
    finally:
        await engine.dispose()
