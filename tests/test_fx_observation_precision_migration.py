"""The FX precision upgrade preserves both the old and explicit date contracts."""

import runpy
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.support.vql_database import relational_session


async def test_fx_precision_upgrade_keeps_old_writers_and_preserves_quoted_rates():
    revision = runpy.run_path(
        str(
            Path(__file__).parents[1]
            / "alembic/versions/20261201_0137_fx_observation_precision.py"
        )
    )

    def migrate(connection, direction):
        with Operations.context(MigrationContext.configure(connection)):
            revision[direction]()

    async with relational_session() as db:
        conn = await db.connection()
        schema = "fx_precision_" + uuid4().hex
        await db.execute(text(f"CREATE SCHEMA {schema}"))
        await db.execute(text(f"SET LOCAL search_path TO {schema}, pg_catalog"))
        await db.execute(
            text("""
            CREATE TABLE fx_rates (
                id int PRIMARY KEY, rate numeric(18,10) NOT NULL, source text NOT NULL,
                date_basis varchar(20) NOT NULL
                    CHECK (date_basis IN ('observation', 'valuation_request'))
            )
        """)
        )
        await db.execute(
            text("""
            CREATE TABLE budgets (quote_id int REFERENCES fx_rates(id))
        """)
        )
        await db.execute(
            text("""
            INSERT INTO fx_rates VALUES
                (1, 1.5, 'market_data_historical', 'valuation_request')
        """)
        )
        await db.execute(text("INSERT INTO budgets VALUES (1)"))
        await conn.run_sync(migrate, "upgrade")
        await db.execute(
            text("""
            INSERT INTO fx_rates (id, rate, source) VALUES
                (2, 0.0000384615384615, 'market_data'),
                (3, 1.4, 'market_data_historical'), (4, 1.3, 'manual')
        """)
        )
        await db.execute(
            text("""
            INSERT INTO fx_rates VALUES
                (5, 1.2, 'market_data', 'valuation_request'),
                (6, 1.1, 'market_data_historical', 'observation')
        """)
        )
        assert (
            await db.scalars(text("SELECT date_basis FROM fx_rates ORDER BY id"))
        ).all() == [
            "valuation_request",
            "observation",
            "valuation_request",
            "observation",
            "valuation_request",
            "observation",
        ]
        for invalid in (None, "unknown"):
            with pytest.raises(IntegrityError):
                async with db.begin_nested():
                    await db.execute(
                        text("INSERT INTO fx_rates VALUES (7, 1, 'manual', :basis)"),
                        {"basis": invalid},
                    )
        with pytest.raises(DBAPIError, match="cannot be represented at scale 10"):
            async with conn.begin_nested():
                await conn.run_sync(migrate, "downgrade")
        assert await db.scalar(text("SELECT rate FROM fx_rates WHERE id=2")) == Decimal(
            "0.0000384615384615"
        )
        await db.execute(text("DELETE FROM fx_rates WHERE id=2"))
        await conn.run_sync(migrate, "downgrade")
        assert await db.scalar(text("SELECT quote_id FROM budgets")) == 1
        assert await db.scalar(text("SELECT rate FROM fx_rates WHERE id=1")) == Decimal(
            "1.5"
        )
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await db.execute(
                    text(
                        "INSERT INTO fx_rates (id, rate, source) "
                        "VALUES (7, 1, 'manual')"
                    )
                )
