from __future__ import annotations

import os
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select

from vestry.application.services.credit_card_payment import CreditCardPaymentService
from vestry.ledger.db import close_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    CreditCardProfileModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
    FxExecutionContextModel,
    JournalEntryModel,
    LedgerModel,
    PostingModel,
    TransactionModel,
)
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.services.credit_card_statements import CardCycle, DraftStatement
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL card-payment integration.",
)


@pytest.fixture(autouse=True)
async def _dispose_shared_engine_after_test():
    yield
    await close_ledger_engine()


async def _delete_test_ledger(ledger_id) -> None:
    async with session_scope() as db:
        await db.execute(
            delete(CreditCardStatementPaymentModel).where(
                CreditCardStatementPaymentModel.transaction_id.in_(
                    select(TransactionModel.id).where(
                        TransactionModel.ledger_id == ledger_id
                    )
                )
            )
        )
        await db.execute(
            delete(TransactionModel).where(TransactionModel.ledger_id == ledger_id)
        )
        await db.execute(
            delete(JournalEntryModel).where(JournalEntryModel.ledger_id == ledger_id)
        )
        await db.execute(
            delete(CreditCardProfileModel).where(
                CreditCardProfileModel.account_id.in_(
                    select(AccountModel.id).where(AccountModel.ledger_id == ledger_id)
                )
            )
        )
        await db.execute(delete(LedgerModel).where(LedgerModel.id == ledger_id))


async def test_cross_currency_statement_payment_records_sent_and_received_money() -> (
    None
):
    owner_user_id = f"card-payment-fx-{uuid.uuid4().hex[:12]}"
    idempotency_key = f"card-payment-fx-{uuid.uuid4()}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            closing_date = date.today() - timedelta(days=1)
            async with session_scope() as db:
                funding = AccountModel(
                    ledger_id=ledger_id,
                    name="USD repayment funding",
                    type="asset",
                    currency="USD",
                    opening_balance=Decimal("1000.00"),
                    opening_balance_as_of=closing_date,
                )
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="HKD repayment card",
                    type="liability",
                    subtype="credit_card",
                    currency="HKD",
                    opening_balance=Decimal("-1000.00"),
                    opening_balance_as_of=closing_date,
                )
                db.add_all([funding, card])
                await db.flush()
                statement = CreditCardStatementModel(
                    account_id=card.id,
                    ledger_id=ledger_id,
                    cycle_start_date=closing_date - timedelta(days=30),
                    closing_date=closing_date,
                    due_date=closing_date + timedelta(days=25),
                    previous_balance=Decimal("0.00"),
                    new_charges=Decimal("1000.00"),
                    payments_credits=Decimal("0.00"),
                    statement_balance=Decimal("1000.00"),
                    minimum_payment_due=Decimal("100.00"),
                    paid_amount=Decimal("0.00"),
                    cash_paid_amount=Decimal("0.00"),
                    status="unpaid",
                    source="confirmed",
                    is_confirmed=True,
                )
                db.add(statement)
                await db.flush()
                card_id = str(card.id)
                funding_id = str(funding.id)
                statement_id = statement.id

            await CreditCardPaymentService(owner_user_id=owner_user_id).pay_statement(
                account_id=card_id,
                statement_id=str(statement_id),
                mode="custom",
                custom_amount=Decimal("780.00"),
                funding_account_id=funding_id,
                funding_amount=Decimal("100.00"),
                decision="carry",
                idempotency_key=idempotency_key,
            )

            async with session_scope() as db:
                transaction = await db.scalar(
                    select(TransactionModel).where(
                        TransactionModel.ledger_id == ledger_id,
                        TransactionModel.idempotency_key == idempotency_key,
                    )
                )
                payment = await db.scalar(
                    select(CreditCardStatementPaymentModel).where(
                        CreditCardStatementPaymentModel.statement_id == statement_id
                    )
                )
                assert transaction is not None
                fx_context = await db.scalar(
                    select(FxExecutionContextModel).where(
                        FxExecutionContextModel.journal_entry_id
                        == transaction.journal_entry_id
                    )
                )
            assert transaction.amount == Decimal("100.00")
            assert transaction.currency == "USD"
            assert payment is not None
            assert payment.amount == Decimal("780.00")
            assert fx_context is not None
            assert fx_context.original_amount == Decimal("100.000000")
            assert fx_context.original_currency == "USD"
            assert fx_context.settled_amount == Decimal("780.000000")
            assert fx_context.settled_currency == "HKD"
            assert fx_context.executed_rate == Decimal("7.8000000000")
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_statement_payment_posts_once_through_real_journal_on_retry() -> None:
    owner_user_id = f"card-payment-integration-{uuid.uuid4().hex[:12]}"
    idempotency_key = f"card-payment-{uuid.uuid4()}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            closing_date = date.today() - timedelta(days=1)
            async with session_scope() as db:
                funding = AccountModel(
                    ledger_id=ledger_id,
                    name="Integration funding",
                    type="asset",
                    currency="HKD",
                    opening_balance=Decimal("5000.00"),
                    opening_balance_as_of=date.today(),
                )
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="Integration credit card",
                    type="liability",
                    subtype="credit_card",
                    currency="HKD",
                    opening_balance=Decimal("-1000.00"),
                    opening_balance_as_of=date.today(),
                )
                db.add_all([funding, card])
                await db.flush()
                db.add(
                    CreditCardProfileModel(
                        account_id=card.id,
                        statement_day=closing_date.day,
                        payment_due_day=(closing_date + timedelta(days=25)).day,
                        minimum_payment_rule="fixed_amount",
                        minimum_payment_fixed_amount=Decimal("100.00"),
                        default_funding_account_id=funding.id,
                    )
                )
                statement = CreditCardStatementModel(
                    account_id=card.id,
                    ledger_id=ledger_id,
                    cycle_start_date=closing_date - timedelta(days=30),
                    closing_date=closing_date,
                    due_date=closing_date + timedelta(days=25),
                    previous_balance=Decimal("0.00"),
                    new_charges=Decimal("1000.00"),
                    payments_credits=Decimal("0.00"),
                    statement_balance=Decimal("1000.00"),
                    minimum_payment_due=Decimal("100.00"),
                    paid_amount=Decimal("0.00"),
                    status="unpaid",
                    source="confirmed",
                    is_confirmed=True,
                )
                db.add(statement)
                await db.flush()
                card_id = str(card.id)
                funding_id = str(funding.id)
                statement_id = str(statement.id)

            service = CreditCardPaymentService(owner_user_id=owner_user_id)
            first = await service.pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="full",
                funding_account_id=funding_id,
                idempotency_key=idempotency_key,
            )
            retried = await service.pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="full",
                funding_account_id=funding_id,
                idempotency_key=idempotency_key,
            )

            async with session_scope() as db:
                transaction = await db.scalar(
                    select(TransactionModel).where(
                        TransactionModel.ledger_id == ledger_id,
                        TransactionModel.idempotency_key == idempotency_key,
                    )
                )
                payment_count = await db.scalar(
                    select(func.count(CreditCardStatementPaymentModel.id)).where(
                        CreditCardStatementPaymentModel.statement_id
                        == uuid.UUID(statement_id)
                    )
                )
                posting_count = await db.scalar(
                    select(func.count(PostingModel.id)).where(
                        PostingModel.journal_entry_id == transaction.journal_entry_id
                    )
                )

            assert first["transaction"]["id"] == retried["transaction"]["id"]
            assert transaction is not None
            assert transaction.source_type == "credit_card_payment"
            assert transaction.source_id == statement_id
            assert payment_count == 1
            assert posting_count == 2
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_kwd_custom_payment_persists_three_minor_units_and_remaining_due() -> (
    None
):
    owner_user_id = f"card-payment-kwd-{uuid.uuid4().hex[:12]}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            closing_date = date.today() - timedelta(days=1)
            async with session_scope() as db:
                funding = AccountModel(
                    ledger_id=ledger_id,
                    name="KWD integration funding",
                    type="asset",
                    currency="KWD",
                    opening_balance=Decimal("50.000"),
                    opening_balance_as_of=closing_date,
                )
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="KWD integration credit card",
                    type="liability",
                    subtype="credit_card",
                    currency="KWD",
                    opening_balance=Decimal("-1.234"),
                    opening_balance_as_of=closing_date,
                )
                db.add_all([funding, card])
                await db.flush()
                db.add(
                    CreditCardProfileModel(
                        account_id=card.id,
                        statement_day=closing_date.day,
                        payment_due_day=(closing_date + timedelta(days=25)).day,
                        minimum_payment_rule="fixed_amount",
                        minimum_payment_fixed_amount=Decimal("0.100"),
                        default_funding_account_id=funding.id,
                    )
                )
                statement = CreditCardStatementModel(
                    account_id=card.id,
                    ledger_id=ledger_id,
                    cycle_start_date=closing_date - timedelta(days=30),
                    closing_date=closing_date,
                    due_date=closing_date + timedelta(days=25),
                    previous_balance=Decimal("0.000"),
                    new_charges=Decimal("1.234"),
                    payments_credits=Decimal("0.000"),
                    statement_balance=Decimal("1.234"),
                    minimum_payment_due=Decimal("0.100"),
                    paid_amount=Decimal("0.000"),
                    cash_paid_amount=Decimal("0.000"),
                    statement_credit_amount=Decimal("0.000"),
                    status="unpaid",
                    source="confirmed",
                    is_confirmed=True,
                )
                db.add(statement)
                await db.flush()
                card_id = str(card.id)
                funding_id = str(funding.id)
                statement_id = statement.id

            result = await CreditCardPaymentService(
                owner_user_id=owner_user_id
            ).pay_statement(
                account_id=card_id,
                statement_id=str(statement_id),
                mode="custom",
                custom_amount=Decimal("0.123"),
                funding_account_id=funding_id,
                decision="carry",
                idempotency_key=f"card-payment-kwd-{uuid.uuid4()}",
            )
            refreshed = next(
                row
                for row in await CreditCardStatementRepository(
                    owner_user_id=owner_user_id
                ).list_statements(card_id)
                if row["id"] == str(statement_id)
            )

            async with session_scope() as db:
                persisted_statement = await db.get(
                    CreditCardStatementModel,
                    statement_id,
                )
                persisted_payment = await db.scalar(
                    select(CreditCardStatementPaymentModel).where(
                        CreditCardStatementPaymentModel.statement_id == statement_id
                    )
                )
                persisted_transaction = await db.get(
                    TransactionModel,
                    uuid.UUID(result["transaction"]["id"]),
                )

            assert persisted_statement is not None
            assert persisted_payment is not None
            assert persisted_transaction is not None
            assert persisted_payment.amount == Decimal("0.123")
            assert persisted_transaction.amount == Decimal("0.123")
            assert persisted_statement.cash_paid_amount == Decimal("0.123")
            assert (
                persisted_statement.statement_balance
                - persisted_statement.cash_paid_amount
                == Decimal("1.111")
            )
            assert Decimal(str(result["statement"]["remaining_due"])) == Decimal(
                "1.111"
            )
            assert Decimal(str(refreshed["remaining_due"])) == Decimal("1.111")
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_clf_confirmed_statement_persists_four_minor_units() -> None:
    owner_user_id = f"card-statement-clf-{uuid.uuid4().hex[:12]}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            closing_date = date.today() - timedelta(days=1)
            async with session_scope() as db:
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="CLF integration credit card",
                    type="liability",
                    subtype="credit_card",
                    currency="CLF",
                    opening_balance=Decimal("-12.3456"),
                    opening_balance_as_of=closing_date,
                )
                db.add(card)
                await db.flush()
                db.add(
                    CreditCardProfileModel(
                        account_id=card.id,
                        statement_day=closing_date.day,
                        payment_due_day=(closing_date + timedelta(days=25)).day,
                        minimum_payment_rule="fixed_amount",
                        minimum_payment_fixed_amount=Decimal("1.2345"),
                    )
                )
                await db.flush()
                card_id = str(card.id)

            created = await CreditCardStatementRepository(
                owner_user_id=owner_user_id
            ).create_confirmed_statement(
                account_id=card_id,
                statement_balance=Decimal("12.3456"),
                closing_date=closing_date,
                due_date=closing_date + timedelta(days=25),
                minimum_payment_due=Decimal("1.2345"),
                previous_balance=Decimal("0.0001"),
            )

            async with session_scope() as db:
                persisted = await db.get(
                    CreditCardStatementModel,
                    uuid.UUID(created["id"]),
                )

            assert persisted is not None
            assert persisted.previous_balance == Decimal("0.0001")
            assert persisted.new_charges == Decimal("12.3456")
            assert persisted.statement_balance == Decimal("12.3456")
            assert persisted.minimum_payment_due == Decimal("1.2345")
            assert Decimal(str(created["statement_balance"])) == Decimal("12.3456")
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_jpy_fractional_statement_is_rejected_without_persisting_a_row() -> None:
    owner_user_id = f"card-statement-jpy-{uuid.uuid4().hex[:12]}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            closing_date = date.today() - timedelta(days=1)
            async with session_scope() as db:
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="JPY integration credit card",
                    type="liability",
                    subtype="credit_card",
                    currency="JPY",
                    opening_balance=Decimal("-1000"),
                    opening_balance_as_of=closing_date,
                )
                db.add(card)
                await db.flush()
                db.add(
                    CreditCardProfileModel(
                        account_id=card.id,
                        statement_day=closing_date.day,
                        payment_due_day=(closing_date + timedelta(days=25)).day,
                        minimum_payment_rule="fixed_amount",
                        minimum_payment_fixed_amount=Decimal("100"),
                    )
                )
                await db.flush()
                card_id = str(card.id)
                card_uuid = card.id

            with pytest.raises(ValueError, match="JPY supports 0 minor units"):
                await CreditCardStatementRepository(
                    owner_user_id=owner_user_id
                ).create_confirmed_statement(
                    account_id=card_id,
                    statement_balance=Decimal("1000.5"),
                    closing_date=closing_date,
                    due_date=closing_date + timedelta(days=25),
                    minimum_payment_due=Decimal("100"),
                )

            async with session_scope() as db:
                statement_count = await db.scalar(
                    select(func.count(CreditCardStatementModel.id)).where(
                        CreditCardStatementModel.account_id == card_uuid
                    )
                )

            assert statement_count == 0
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_statement_day_change_preserves_closed_and_replaces_open() -> None:
    owner_user_id = f"card-schedule-integration-{uuid.uuid4().hex[:12]}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            async with session_scope() as db:
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="Schedule transition card",
                    type="liability",
                    subtype="credit_card",
                    currency="HKD",
                    opening_balance=Decimal("-400.00"),
                    opening_balance_as_of=date.today(),
                )
                db.add(card)
                await db.flush()
                db.add(
                    CreditCardProfileModel(
                        account_id=card.id,
                        statement_day=28,
                        payment_due_day=25,
                        minimum_payment_rule="fixed_amount",
                        minimum_payment_fixed_amount=Decimal("100.00"),
                    )
                )
                closed = CreditCardStatementModel(
                    account_id=card.id,
                    ledger_id=ledger_id,
                    cycle_start_date=date(2026, 4, 16),
                    closing_date=date(2026, 5, 16),
                    due_date=date(2026, 6, 8),
                    previous_balance=Decimal("0.00"),
                    new_charges=Decimal("400.00"),
                    payments_credits=Decimal("0.00"),
                    statement_balance=Decimal("400.00"),
                    minimum_payment_due=Decimal("100.00"),
                    paid_amount=Decimal("0.00"),
                    status="unpaid",
                    source="derived",
                )
                superseded_open = CreditCardStatementModel(
                    account_id=card.id,
                    ledger_id=ledger_id,
                    cycle_start_date=date(2026, 5, 16),
                    closing_date=date(2026, 6, 16),
                    due_date=date(2026, 7, 8),
                    previous_balance=Decimal("400.00"),
                    new_charges=Decimal("0.00"),
                    payments_credits=Decimal("0.00"),
                    statement_balance=Decimal("400.00"),
                    minimum_payment_due=Decimal("100.00"),
                    paid_amount=Decimal("0.00"),
                    status="open",
                    source="derived",
                )
                db.add_all([closed, superseded_open])
                await db.flush()
                card_id = str(card.id)
                closed_id = str(closed.id)

            statements = await CreditCardStatementRepository(
                owner_user_id=owner_user_id
            ).list_statements(card_id, as_of=date(2026, 5, 20))

            assert [row["closing_date"] for row in statements] == [
                "2026-05-28",
                "2026-05-16",
            ]
            preserved = next(row for row in statements if row["id"] == closed_id)
            assert preserved["statement_balance"] == 400.0
            assert preserved["due_date"] == "2026-06-08"
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_overdue_status_persists_through_real_statement_constraint() -> None:
    owner_user_id = f"card-overdue-integration-{uuid.uuid4().hex[:12]}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            closing_date = date.today() - timedelta(days=30)
            due_date = closing_date + timedelta(days=21)
            draft = DraftStatement(
                cycle=CardCycle(
                    cycle_start=closing_date - timedelta(days=30),
                    closing_date=closing_date,
                    due_date=due_date,
                ),
                previous_balance=Decimal("0.00"),
                new_charges=Decimal("500.00"),
                payments_credits=Decimal("0.00"),
                statement_balance=Decimal("500.00"),
                minimum_payment_due=Decimal("100.00"),
                is_open=False,
                paid_amount=Decimal("0.00"),
            )
            status = CreditCardStatementRepository._derived_status(
                draft,
                date.today(),
            )

            async with session_scope() as db:
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="Overdue constraint card",
                    type="liability",
                    subtype="credit_card",
                    currency="HKD",
                    opening_balance=Decimal("-500.00"),
                    opening_balance_as_of=closing_date,
                )
                db.add(card)
                await db.flush()
                statement = CreditCardStatementModel(
                    account_id=card.id,
                    ledger_id=ledger_id,
                    cycle_start_date=draft.cycle.cycle_start,
                    closing_date=closing_date,
                    due_date=due_date,
                    previous_balance=draft.previous_balance,
                    new_charges=draft.new_charges,
                    payments_credits=draft.payments_credits,
                    statement_balance=draft.statement_balance,
                    minimum_payment_due=draft.minimum_payment_due,
                    paid_amount=draft.paid_amount,
                    status=status,
                    source="derived",
                )
                db.add(statement)
                await db.flush()
                statement_id = statement.id

            async with session_scope() as db:
                persisted = await db.get(CreditCardStatementModel, statement_id)

            assert status == "overdue"
            assert persisted is not None
            assert persisted.status == "overdue"
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)
