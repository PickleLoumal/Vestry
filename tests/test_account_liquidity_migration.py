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


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires PostgreSQL"
)
async def test_migration_backfills_unknowns_and_drafts_without_changing_false():
    engine = create_async_engine(os.environ["VESTRY_TEST_POSTGRES_DSN"])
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
                    module.upgrade()

                await connection.run_sync(migrate)
                assert (
                    await connection.execute(
                        text("SELECT is_liquid FROM accounts ORDER BY id")
                    )
                ).scalars().all() == [True, False, True]
                await connection.execute(text("INSERT INTO accounts (id) VALUES (4)"))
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
