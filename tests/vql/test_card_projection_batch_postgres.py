"""Statement projections share reads without mixing card histories or currencies."""

import os
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import selectinload

from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import AccountModel, CreditCardProfileModel

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_hundred_cards_share_projection_basis(card_case):
    case = card_case
    async with session_scope() as session:
        accounts = [
            AccountModel(
                ledger_id=case["ledger"],
                name=f"Batch card {index}",
                type="credit_card",
                currency=("HKD", "CNY", "USD")[index % 3],
                opening_balance=Decimal(-100 - index),
                opening_balance_as_of=date(2026, 9, 20),
                created_at=datetime(2026, 9, 20),
            )
            for index in range(99)
        ]
        session.add_all(accounts)
        await session.flush()
        session.add_all(
            [
                CreditCardProfileModel(
                    account_id=account.id,
                    statement_day=(14, 28, 30)[index % 3],
                    payment_due_day=8,
                    credit_limit=Decimal(10000),
                )
                for index, account in enumerate(accounts)
            ]
        )
        expected_balances = {
            account.id: -account.opening_balance for account in accounts
        }

    # Keep one real posting/payment history among the cards with only opening balances.
    await case["payment"].pay_statement(
        account_id=case["card"],
        statement_id=case["statement"],
        funding_account_id=case["cash"],
        mode="custom",
        custom_amount=Decimal(200),
        payment_date=TODAY,
        idempotency_key="batch-projection-payment",
    )
    db = await initialize_ledger_engine()
    statements = []

    def observe(_conn, _cursor, sql, _params, _context, _many):
        statements.append(sql)

    async with session_scope() as session:
        cards = list(
            await session.scalars(
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(
                    AccountModel.ledger_id == case["ledger"],
                    AccountModel.type == "credit_card",
                )
            )
        )
        event.listen(db.sync_engine, "before_cursor_execute", observe)
        try:
            projected = await case["repo"].project_statements(session, cards, TODAY)
        finally:
            event.remove(db.sync_engine, "before_cursor_execute", observe)
        assert len(projected) == 100
        assert (
            len(statements) == 4
        )  # Statements, payment membership, flows, balance basis.
        assert not any(
            sql.startswith(("INSERT", "UPDATE", "DELETE")) for sql in statements
        )
        for identifier, amount in expected_balances.items():
            current = next(draft for draft in projected[identifier] if draft.is_open)
            assert current.statement_balance - current.settled_amount == amount
            assert current.payments_credits == 0
        current = next(
            draft for draft in projected[UUID(case["card"])] if draft.is_open
        )
        assert current.statement_balance - current.settled_amount == 800
        assert current.payments_credits == 200
        # Scalar callers consume the same batch API and complete projections.
        for card in (
            cards[0],
            cards[-1],
            next(c for c in cards if str(c.id) == case["card"]),
        ):
            singleton = await case["repo"].project_statements(session, [card], TODAY)
            assert singleton[card.id] == projected[card.id]


async def test_projection_reused_across_sessions_and_refreshed_after_payment(card_case):
    from vestry.query_session import QuerySession, query_session_scope, writing_scope

    case = card_case
    await case["transactions"].create(
        {
            "type": "expense",
            "source_account_id": case["card"],
            "amount": "12",
            "currency": "HKD",
            "date": "2026-09-22",
            "description": "Dated statement charge",
            "category_id": case["expense_category"],
            "tags": ["Daily Expenses"],
        }
    )
    engine = await initialize_ledger_engine()
    reads = []

    def observe(_conn, _cursor, sql, _params, _context, _many):
        if "credit_card_statements" in sql and sql.lstrip().startswith("SELECT"):
            reads.append(sql)

    async def project(day=TODAY):
        async with session_scope() as session:
            accounts = list(
                await session.scalars(
                    select(AccountModel)
                    .options(selectinload(AccountModel.credit_card_profile))
                    .where(AccountModel.id == UUID(case["card"]))
                )
            )
            return (await case["repo"].project_statements(session, accounts, day))[
                UUID(case["card"])
            ]

    event.listen(engine.sync_engine, "before_cursor_execute", observe)
    try:
        with query_session_scope(QuerySession(), (case["owner"], case["ledger"])):
            first = await project()
            count = len(reads)
            assert count > 0
            repeated = await project()
            assert repeated == first
            assert len(reads) == count
            # Mutable presentation containers cannot change the captured basis.
            first[0].activity_amounts["not-a-transaction"] = Decimal(999)
            first.clear()
            assert await project() == repeated
            assert len(reads) == count
            historic = await project(date(2026, 9, 21))
            assert len(reads) > count
            assert historic != repeated
            with writing_scope():
                await case["payment"].pay_statement(
                    account_id=case["card"],
                    statement_id=case["statement"],
                    funding_account_id=case["cash"],
                    mode="custom",
                    custom_amount=Decimal(200),
                    payment_date=TODAY,
                    idempotency_key="projection-refresh-payment",
                )
            before = len(reads)
            changed = await project()
            assert changed != repeated
            assert len(reads) > before
            before = len(reads)
            assert await project() == changed
            assert len(reads) == before
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", observe)


async def test_account_snapshot_statement_uses_selected_business_date(
    card_case, monkeypatch
):
    case = card_case
    monkeypatch.setattr(
        "vestry.ledger.repositories.account.ledger_business_date",
        lambda: date(2026, 10, 15),
    )
    repository = case["accounts"]
    historical = next(
        row
        for row in await repository.list_accounts(balance_as_of=date(2026, 9, 21))
        if row["id"] == case["card"]
    )
    today = next(
        row
        for row in await repository.list_accounts(balance_as_of=date(2026, 10, 15))
        if row["id"] == case["card"]
    )
    assert historical["credit_card"]["next_statement_cycle_end"] == "2026-10-14"
    assert today["credit_card"]["next_statement_cycle_end"] == "2026-11-14"


async def test_statement_identity_reads_do_not_scale_with_cycle_count(card_case):
    """One card's longer history must not become one SELECT per statement."""
    case = card_case
    db = await initialize_ledger_engine()
    statements = []

    def observe(_conn, _cursor, sql, _params, _context, _many):
        statements.append(sql)

    event.listen(db.sync_engine, "before_cursor_execute", observe)
    try:
        short = await case["repo"].list_statements(case["card"], as_of=TODAY)
        short_reads = sum(
            sql.startswith("SELECT credit_card_statements.") for sql in statements
        )
        async with session_scope() as session:
            account = await session.get(AccountModel, UUID(case["card"]))
            account.opening_balance_as_of = date(2023, 1, 1)
        statements.clear()
        long = await case["repo"].list_statements(case["card"], as_of=TODAY)
        long_reads = sum(
            sql.startswith("SELECT credit_card_statements.") for sql in statements
        )
    finally:
        event.remove(db.sync_engine, "before_cursor_execute", observe)
    assert len(long) > len(short) + 30
    assert long_reads == short_reads
    assert not any("AND credit_card_statements.id =" in sql for sql in statements)
    assert len({row["id"] for row in long}) == len(long)
    assert (
        next(row for row in long if row["id"] == short[0]["id"])["closing_date"]
        == short[0]["closing_date"]
    )
    print(
        {
            "short_cycles": len(short),
            "long_cycles": len(long),
            "short_identity_reads": short_reads,
            "long_identity_reads": long_reads,
        }
    )


async def test_complete_statement_read_reuses_scope_and_refreshes_on_write(card_case):
    from vestry.query_session import QuerySession, query_session_scope, writing_scope

    case = card_case
    db = await initialize_ledger_engine()
    statements = []

    def observe(_conn, _cursor, sql, _params, _context, _many):
        statements.append(sql)

    event.listen(db.sync_engine, "before_cursor_execute", observe)
    try:
        with query_session_scope(QuerySession(), (case["owner"], case["ledger"])):
            first = await case["repo"].list_statements(case["card"], as_of=TODAY)
            count = len(statements)
            repeated = await case["repo"].list_statements(case["card"], as_of=TODAY)
            assert first == repeated
            assert len(statements) == count
            first[0]["statement_balance"] = Decimal(999999)
            first[0]["activity_amounts"]["not-a-transaction"] = Decimal(999999)
            assert (
                await case["repo"].list_statements(case["card"], as_of=TODAY)
                == repeated
            )
            with writing_scope():
                await case["payment"].pay_statement(
                    account_id=case["card"],
                    statement_id=case["statement"],
                    funding_account_id=case["cash"],
                    mode="custom",
                    custom_amount=Decimal(200),
                    payment_date=TODAY,
                    idempotency_key="complete-statement-refresh",
                )
            changed = await case["repo"].list_statements(case["card"], as_of=TODAY)
            assert changed != repeated
            row = next(row for row in changed if row["id"] == case["statement"])
            assert row["remaining_due"] == 800
            assert row["cycle_cash_payments"] == 200
            assert row["cash_paid_amount"] == 0  # This is an open-cycle prepayment.
            count = len(statements)
            assert (
                await case["repo"].list_statements(case["card"], as_of=TODAY) == changed
            )
            assert len(statements) == count
    finally:
        event.remove(db.sync_engine, "before_cursor_execute", observe)
