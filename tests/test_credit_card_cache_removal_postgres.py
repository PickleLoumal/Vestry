"""Physical cache removal, migration preservation, and no-write projection checks."""

import importlib.util
import os
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.test_credit_card_lifecycle_postgres import TODAY
from vestry.ledger.db import session_scope
from vestry.ledger.models import CreditCardStatementModel

pytest_plugins = ["tests.test_credit_card_lifecycle_postgres"]
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)

REMOVED = {
    "previous_balance",
    "new_charges",
    "payments_credits",
    "statement_balance",
    "minimum_payment_due",
    "paid_amount",
    "cash_paid_amount",
    "statement_credit_amount",
    "balance_correction_amount",
    "status",
    "source",
    "is_confirmed",
}


async def test_payment_changes_projection_without_updating_statement_record(card_case):
    c = card_case
    async with session_scope() as db:
        before = dict(
            (
                await db.execute(
                    text("SELECT * FROM credit_card_statements WHERE id = :id"),
                    {"id": uuid.UUID(c["statement"])},
                )
            )
            .mappings()
            .one()
        )
        columns = set(
            (
                await db.scalars(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema='public' "
                        "AND table_name='credit_card_statements'"
                    )
                )
            ).all()
        )
        assert REMOVED.isdisjoint(columns)
        assert set(CreditCardStatementModel.__table__.columns.keys()) == columns
    payment = await c["payment"].pay_statement(
        account_id=c["card"],
        statement_id=c["statement"],
        funding_account_id=c["cash"],
        mode="custom",
        custom_amount=Decimal(200),
        payment_date=TODAY,
        idempotency_key=str(uuid.uuid4()),
    )
    assert payment["statement"]["remaining_due"] == 800
    assert payment["statement"]["cycle_cash_payments"] == 200
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    assert rows[0]["remaining_due"] == 800
    async with session_scope() as db:
        after = dict(
            (
                await db.execute(
                    text("SELECT * FROM credit_card_statements WHERE id = :id"),
                    {"id": uuid.UUID(c["statement"])},
                )
            )
            .mappings()
            .one()
        )
    assert after == before  # Includes updated_at; payment is not a statement write.


async def test_close_validates_projected_calendar_before_any_statement_refresh(
    card_case,
):
    c = card_case
    # The stored October identity still has the old September 14 cycle start.
    await c["accounts"].update_account(c["card"], credit_card={"statement_day": 28})
    with pytest.raises(ValueError, match="precede cycle start"):
        await c["repo"].update_manual_close(
            account_id=c["card"],
            statement_id=c["statement"],
            closed=True,
            close_date=date(2026, 9, 20),
            as_of=TODAY,
        )
    closed = await c["repo"].update_manual_close(
        account_id=c["card"],
        statement_id=c["statement"],
        closed=True,
        close_date=TODAY,
        as_of=TODAY,
    )
    assert closed["cycle_start_date"] == "2026-09-28"
    assert closed["manually_closed"]


@pytest.mark.usefixtures("card_case")
async def test_cache_migration_preserves_bank_facts_ids_controls_and_payment_links():
    # A transaction-local old-schema table exercises the real Alembic migration
    # with populated rows without downgrading or changing the validation schema.
    spec = importlib.util.spec_from_file_location(
        "remove_statement_caches",
        Path(__file__).parents[1]
        / "alembic/versions/20261010_0115_remove_statement_amount_caches.py",
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    async with session_scope() as db:
        await db.execute(
            text("""
            CREATE TEMP TABLE credit_card_statements (
                id uuid PRIMARY KEY,
                previous_balance numeric(24,4) NOT NULL,
                new_charges numeric(24,4) NOT NULL,
                payments_credits numeric(24,4) NOT NULL,
                statement_balance numeric(24,4) NOT NULL,
                minimum_payment_due numeric(24,4) NOT NULL,
                paid_amount numeric(24,4) NOT NULL,
                cash_paid_amount numeric(24,4) NOT NULL,
                statement_credit_amount numeric(24,4) NOT NULL,
                balance_correction_amount numeric(24,4) NOT NULL,
                status text NOT NULL, source text NOT NULL,
                is_confirmed boolean NOT NULL,
                confirmed_balance numeric(24,4),
                confirmed_minimum_payment_due numeric(24,4),
                manual_close_date date, carry_forward_disabled boolean,
                CONSTRAINT ck_credit_card_statements_amounts_valid CHECK
                    (minimum_payment_due >= 0
                     AND minimum_payment_due <= greatest(statement_balance, 0)),
                CONSTRAINT ck_credit_card_statements_payment_amounts_non_negative CHECK
                    (paid_amount >= 0 AND cash_paid_amount >= 0
                     AND statement_credit_amount >= 0),
                CONSTRAINT ck_credit_card_statements_status_valid CHECK
                    (status IN
                     ('open','closed','unpaid','partially_paid','paid','overdue'))
            ) ON COMMIT DROP
        """)
        )
        await db.execute(
            text("""
            CREATE TEMP TABLE statement_links (
                statement_id uuid REFERENCES credit_card_statements(id),
                amount numeric(24,4)
            ) ON COMMIT DROP
        """)
        )
        bank, derived = uuid.uuid4(), uuid.uuid4()
        for key, confirmed in ((bank, True), (derived, False)):
            await db.execute(
                text("""
                INSERT INTO credit_card_statements VALUES
                (:id,116,1977.3,116,1981.3,300,999,888,0,0,'partially_paid','derived',false,
                 :balance,:minimum,'2026-10-10',true)
            """),
                {
                    "id": key,
                    "balance": Decimal("2069.1") if confirmed else None,
                    "minimum": Decimal(300) if confirmed else None,
                },
            )
            await db.execute(
                text("INSERT INTO statement_links VALUES (:id,116)"), {"id": key}
            )
        connection = await db.connection()

        def upgrade(sync_connection):
            with Operations.context(MigrationContext.configure(sync_connection)):
                migration.upgrade()

        # A legacy confirmation flag must never be silently discarded when its
        # bank amount has not been preserved in the canonical input column.
        for flag in ("is_confirmed = true", "source = 'reconciled'"):
            with pytest.raises(DBAPIError, match="lack confirmed_balance"):
                async with db.begin_nested():
                    await db.execute(
                        text(
                            f"UPDATE credit_card_statements SET {flag} WHERE id = :id"
                        ),
                        {"id": derived},
                    )
                    await connection.run_sync(upgrade)
            columns = set(
                (
                    await db.scalars(
                        text("""
                            SELECT attname FROM pg_attribute
                            WHERE attrelid = 'credit_card_statements'::regclass
                              AND attnum > 0 AND NOT attisdropped
                        """)
                    )
                ).all()
            )
            assert columns >= REMOVED
            assert "confirmed_previous_balance" not in columns

        await connection.run_sync(upgrade)
        rows = {
            row["id"]: dict(row)
            for row in (
                await db.execute(text("SELECT * FROM credit_card_statements"))
            ).mappings()
        }
        assert REMOVED.isdisjoint(rows[bank])
        assert rows[bank]["confirmed_balance"] == Decimal("2069.1")
        assert rows[bank]["confirmed_minimum_payment_due"] == 300
        assert rows[bank]["confirmed_previous_balance"] == 116
        assert rows[derived]["confirmed_previous_balance"] is None
        assert rows[bank]["manual_close_date"] == date(2026, 10, 10)
        assert rows[derived]["carry_forward_disabled"]
        assert set(
            (await db.scalars(text("SELECT statement_id FROM statement_links"))).all()
        ) == {bank, derived}
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await db.execute(
                    text("""
                        UPDATE credit_card_statements
                        SET confirmed_minimum_payment_due = 3000 WHERE id = :id
                    """),
                    {"id": bank},
                )
        # A real issuer credit balance remains legal, with no minimum payable.
        await db.execute(
            text("""
                UPDATE credit_card_statements
                SET confirmed_balance = -20, confirmed_minimum_payment_due = 0
                WHERE id = :id
            """),
            {"id": bank},
        )
