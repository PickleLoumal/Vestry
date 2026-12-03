"""Upgrade the old FX cache without losing dates, amounts or budget references."""

import runpy
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.support.vql_database import relational_session


async def test_quote_date_basis_upgrade_and_downgrade_preserve_linked_rows():
    migration = runpy.run_path(
        str(
            Path(__file__).parents[1]
            / "alembic/versions/20261201_0135_fx_rate_date_basis.py"
        )
    )

    def migrate(connection, direction):
        with Operations.context(MigrationContext.configure(connection)):
            migration[direction]()

    async with relational_session() as db:
        conn = await db.connection()
        await db.execute(text("SET LOCAL search_path TO pg_temp, pg_catalog"))
        await db.execute(
            text("""
            CREATE TEMP TABLE fx_rates (
                id int PRIMARY KEY, as_of timestamptz NOT NULL,
                rate numeric NOT NULL, source text NOT NULL
            )
        """)
        )
        await db.execute(
            text("""
            CREATE TEMP TABLE budgets (
                comparison_fx_rate_id int REFERENCES fx_rates(id) ON DELETE SET NULL
            )
        """)
        )
        await db.execute(
            text("""
            INSERT INTO fx_rates VALUES
            (1, '2026-09-20 23:59+00', 1.4, 'market_data_historical'),
            (2, '2026-09-18 23:59+00', 1.5, 'market_data'),
            (3, '2026-09-17 10:21+00', 1.6, 'manual')
        """)
        )
        await db.execute(text("INSERT INTO budgets VALUES (1)"))
        originals = text("SELECT id, as_of, rate, source FROM fx_rates ORDER BY id")
        references = text("SELECT comparison_fx_rate_id FROM budgets")
        before = (await db.execute(originals)).all()
        await conn.run_sync(migrate, "upgrade")
        basis = (
            await db.scalars(text("SELECT date_basis FROM fx_rates ORDER BY id"))
        ).all()
        assert basis == ["valuation_request", "observation", "observation"]
        assert (await db.execute(originals)).all() == before
        assert await db.scalar(references) == 1
        for value in (None, "unknown"):
            with pytest.raises(IntegrityError):
                async with db.begin_nested():
                    await db.execute(
                        text("UPDATE fx_rates SET date_basis=:value WHERE id=2"),
                        {"value": value},
                    )
        await conn.run_sync(migrate, "downgrade")
        assert (
            await db.execute(text("SELECT * FROM fx_rates ORDER BY id"))
        ).all() == before
        assert await db.scalar(references) == 1
