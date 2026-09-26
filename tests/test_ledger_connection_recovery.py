"""A stopped idle PG connection must not break the next tenant-scoped read."""

import asyncio
from types import SimpleNamespace

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from vestry.config import Settings
from vestry.desktop.embedded_pg import EmbeddedPostgres
from vestry.ledger import db
from vestry.ledger.tenancy import ledger_owner_scope


@pytest.fixture(scope="module")
def isolated_postgres(tmp_path_factory):
    postgres = EmbeddedPostgres(
        tmp_path_factory.mktemp("stale-pool"), preferred_port=38673
    )
    try:
        runtime = postgres.ensure_running()
        postgres.ensure_database(runtime, "stale_pool_test")
        yield runtime.dsn("stale_pool_test")
    finally:
        postgres.stop()


@pytest.mark.parametrize("disable_checkout_check", [True, False])
async def test_tenant_read_after_idle_connection_is_terminated(
    isolated_postgres,
    monkeypatch,
    disable_checkout_check,
):
    check = (
        False
        if disable_checkout_check
        else Settings.model_fields["ledger_db_local_pool_pre_ping"].default
    )
    monkeypatch.setattr(db, "_engine", None)
    monkeypatch.setattr(db, "_session_factory", None)
    monkeypatch.setattr(
        db,
        "settings",
        SimpleNamespace(
            ledger_db_dsn=isolated_postgres,
            ledger_db_schema=None,
            ledger_db_mode="local",
            ledger_db_statement_cache_size=None,
            ledger_db_pool_pre_ping=check,
            ledger_db_pool_size=1,
            ledger_db_max_overflow=0,
            ledger_db_pool_timeout=1,
        ),
    )
    admin = await asyncpg.connect(isolated_postgres)
    try:
        with ledger_owner_scope("00000000-0000-0000-0000-000000000001"):
            async with db.session_scope() as session:
                pid = await session.scalar(text("SELECT pg_backend_pid()"))
            await admin.fetchval("SELECT pg_terminate_backend($1)", pid)
            for _ in range(100):
                if not await admin.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE pid=$1)", pid
                ):
                    break
                await asyncio.sleep(0.01)
            else:
                pytest.fail("isolated connection was not terminated")
            # Allow the driver's socket callback to observe the confirmed close.
            await asyncio.sleep(0.05)
            if disable_checkout_check:
                with pytest.raises(DBAPIError, match="connection is closed"):
                    async with db.session_scope():
                        pytest.fail("closed connection unexpectedly checked out")
            else:
                async with db.session_scope() as session:
                    assert (
                        await session.scalar(
                            text("SELECT current_setting('app.current_user_id')")
                        )
                        == "00000000-0000-0000-0000-000000000001"
                    )
                    assert await session.scalar(text("SELECT pg_backend_pid()")) != pid
    finally:
        await admin.close()
        await db.close_ledger_engine()
