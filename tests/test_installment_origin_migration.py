from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Requires PostgreSQL for transactional temporary-table migration check",
)
async def test_remove_all_source_metadata_keeps_financial_rows() -> None:
    path = (
        Path(__file__).parents[1]
        / "alembic/versions/20261006_0110_remove_installment_origin.py"
    )
    spec = importlib.util.spec_from_file_location("remove_installment_origin", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_async_engine(os.environ["VESTRY_TEST_POSTGRES_DSN"])
    try:
        async with engine.connect() as connection, connection.begin():
            # PostgreSQL resolves this temporary table before the live table.
            # DDL and rows are discarded together when the transaction ends.
            await connection.execute(
                text("""
                    CREATE TEMP TABLE installments (
                        id integer PRIMARY KEY,
                        total_amount numeric NOT NULL,
                        exclude_from_budget boolean NOT NULL DEFAULT false,
                        exclude_from_ei boolean NOT NULL DEFAULT false,
                        origin varchar(32) NOT NULL,
                        origin_metadata jsonb NOT NULL,
                        CONSTRAINT ck_installments_origin_valid
                          CHECK (origin IN ('conversation', 'statement_conversion'))
                    ) ON COMMIT DROP
                """)
            )
            await connection.execute(
                text("""
                    INSERT INTO installments
                        (id, total_amount, origin, origin_metadata) VALUES
                    (1, 530, 'conversation', '{"unused_source": "chat"}'),
                    (2, 530, 'statement_conversion',
                       '{"conversion_context": {"statement_amount": 500,
                          "statement_period_start": "2026-09-01",
                          "statement_period_end": "2026-09-30"}}')
                """)
            )

            await connection.execute(
                text(
                    "UPDATE installments SET exclude_from_budget=true, "
                    "exclude_from_ei=true WHERE id=2"
                )
            )

            def upgrade(sync_connection):
                with Operations.context(MigrationContext.configure(sync_connection)):
                    migration.upgrade()
                    next_path = (
                        Path(__file__).parents[1]
                        / "alembic/versions"
                        / "20261006_0111_remove_installment_conversion_context.py"
                    )
                    next_spec = importlib.util.spec_from_file_location(
                        "remove_installment_conversion_context", next_path
                    )
                    next_migration = importlib.util.module_from_spec(next_spec)
                    next_spec.loader.exec_module(next_migration)
                    next_migration.upgrade()

            await connection.run_sync(upgrade)
            rows = (
                (
                    await connection.execute(
                        text("SELECT * FROM installments ORDER BY id")
                    )
                )
                .mappings()
                .all()
            )
            assert [row["total_amount"] for row in rows] == [530, 530]
            assert all(
                "origin" not in row and "origin_metadata" not in row for row in rows
            )
            assert all("conversion_context" not in row for row in rows)
            assert rows[0]["exclude_from_ei"] is False
            assert rows[1]["exclude_from_ei"] is True
            assert rows[1]["exclude_from_budget"] is True
    finally:
        await engine.dispose()
