from __future__ import annotations

import os
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.credit_card_payment import CreditCardPaymentService
from vestry.application.services.proposals import ProposalService
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.db import (
    close_ledger_engine,
    ledger_unit_of_work_scope,
    session_scope,
)
from vestry.ledger.maintenance import purge_ledger_contents
from vestry.ledger.models import (
    AccountModel,
    AccountReconciliationModel,
    CreditCardProfileModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
    CurrentTransactionModel,
    FxExecutionContextModel,
    FxRateModel,
    InstallmentModel,
    LedgerModel,
    PostingModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.proposal_store import PostgresProposalStore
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
        owner_user_id = await db.scalar(
            select(LedgerModel.owner_user_id).where(LedgerModel.id == ledger_id)
        )
        if owner_user_id is None:
            return
        await purge_ledger_contents(
            db,
            ledger_id=ledger_id,
            owner_user_id=owner_user_id,
        )
        await db.execute(delete(LedgerModel).where(LedgerModel.id == ledger_id))


async def _create_reconciliation_payment_case(
    db,
    *,
    ledger_id,
    closing_date: date,
    currency: str,
    card_opening_balance: Decimal,
    statement_balance: Decimal,
    installment_remaining: Decimal | None,
) -> tuple[str, str, str]:
    funding = AccountModel(
        ledger_id=ledger_id,
        name=f"{currency} correction funding",
        type="asset",
        currency=currency,
        opening_balance=Decimal("5000"),
        opening_balance_as_of=closing_date - timedelta(days=1),
    )
    card = AccountModel(
        ledger_id=ledger_id,
        name=f"{currency} correction card",
        type="credit_card",
        currency=currency,
        opening_balance=card_opening_balance,
        opening_balance_as_of=closing_date - timedelta(days=1),
    )
    db.add_all([funding, card])
    await db.flush()
    db.add(
        CreditCardProfileModel(
            account_id=card.id,
            statement_day=closing_date.day,
            payment_due_day=(closing_date + timedelta(days=25)).day,
            minimum_payment_rule="fixed_amount",
            minimum_payment_fixed_amount=statement_balance / Decimal("10"),
            default_funding_account_id=funding.id,
        )
    )
    if installment_remaining is not None and installment_remaining > 0:
        db.add(
            InstallmentModel(
                ledger_id=ledger_id,
                name="Remaining contractual installment",
                total_amount=installment_remaining * Decimal("6"),
                original_amount=installment_remaining * Decimal("6"),
                currency=currency,
                frequency="monthly",
                installments_total=6,
                installments_paid=5,
                installment_amount=installment_remaining,
                fee_total=Decimal("0"),
                fee_per_period=Decimal("0"),
                amount_basis="repayment_total",
                input_amount=installment_remaining * Decimal("6"),
                fee_basis="none",
                fee_amount=None,
                contract_version=2,
                origin="manual",
                origin_metadata={},
                progress_basis="historical_reported",
                start_date=closing_date - timedelta(days=150),
                next_due_date=closing_date + timedelta(days=30),
                account_id=card.id,
                category_id=None,
                source_transaction_id=None,
                tags=[],
                status="active",
                auto_post=False,
                exclude_from_budget=True,
                exclude_from_ei=True,
                notes=None,
            )
        )
    statement = CreditCardStatementModel(
        account_id=card.id,
        ledger_id=ledger_id,
        cycle_start_date=closing_date - timedelta(days=30),
        closing_date=closing_date,
        due_date=closing_date + timedelta(days=25),
        previous_balance=Decimal("0"),
        new_charges=statement_balance,
        payments_credits=Decimal("0"),
        statement_balance=statement_balance,
        confirmed_balance=statement_balance,
        minimum_payment_due=statement_balance / Decimal("10"),
        confirmed_minimum_payment_due=statement_balance / Decimal("10"),
        paid_amount=Decimal("0"),
        cash_paid_amount=Decimal("0"),
        status="unpaid",
        source="confirmed",
        is_confirmed=True,
    )
    db.add(statement)
    await db.flush()
    return str(card.id), str(funding.id), str(statement.id)


async def test_proposal_approval_persists_credit_card_payment_result_as_json() -> None:
    owner_user_id = f"card-payment-proposal-{uuid.uuid4().hex[:12]}"
    idempotency_key = f"card-payment-proposal-{uuid.uuid4()}"

    with ledger_owner_scope(owner_user_id):
        async with session_scope() as db:
            try:
                with ledger_unit_of_work_scope(db):
                    ledger_id = await LedgerRepository(
                        owner_user_id=owner_user_id
                    ).ensure_primary_ledger()
                    closing_date = date.today() - timedelta(days=1)
                    (
                        card_id,
                        funding_id,
                        statement_id,
                    ) = await _create_reconciliation_payment_case(
                        db,
                        ledger_id=ledger_id,
                        closing_date=closing_date,
                        currency="HKD",
                        card_opening_balance=Decimal("-1000.00"),
                        statement_balance=Decimal("1000.00"),
                        installment_remaining=None,
                    )

                    async def _pay_statement(
                        _payload: dict[str, object],
                    ) -> dict[str, object]:
                        return await CreditCardPaymentService(
                            owner_user_id=owner_user_id,
                            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                        ).pay_statement(
                            account_id=card_id,
                            statement_id=statement_id,
                            mode="full",
                            funding_account_id=funding_id,
                            idempotency_key=idempotency_key,
                        )

                    service = ProposalService(
                        store=PostgresProposalStore(),
                        executors={"pay_credit_card_statement": _pay_statement},
                    )
                    created = await service.create_single_item_group(
                        session_id=f"card-payment-session-{uuid.uuid4()}",
                        actor=owner_user_id,
                        action_type="pay_credit_card_statement",
                        title="Pay credit-card statement",
                        summary="Pay the latest statement in full",
                        payload={
                            "account_id": card_id,
                            "statement_id": statement_id,
                            "funding_account_id": funding_id,
                        },
                    )
                    await db.flush()

                    approved = await service.approve_all(
                        created.group_id,
                        actor=owner_user_id,
                        expected_version=created.version,
                    )
                    await db.flush()
                    reloaded = await service.get_group_document(
                        created.group_id,
                        actor=owner_user_id,
                    )

                    assert approved.status == "approved"
                    assert reloaded is not None
                    assert reloaded.status == "approved"
                    execution_result = reloaded.items[0].execution_result
                    assert execution_result is not None
                    statement_result = execution_result["statement"]
                    assert isinstance(statement_result, dict)
                    statement_balance = statement_result["statement_balance"]
                    assert isinstance(statement_balance, str)
                    assert Decimal(statement_balance) == Decimal("1000.00")

                    payment_count = await db.scalar(
                        select(func.count(CreditCardStatementPaymentModel.id)).where(
                            CreditCardStatementPaymentModel.statement_id
                            == uuid.UUID(statement_id)
                        )
                    )
                    assert payment_count == 1
            finally:
                # Exercise a real PostgreSQL flush/read without leaving fixtures
                # behind in an integration database.
                await db.rollback()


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
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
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
                    type="credit_card",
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
                    confirmed_balance=Decimal("1000.00"),
                    minimum_payment_due=Decimal("100.00"),
                    confirmed_minimum_payment_due=Decimal("100.00"),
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

            await CreditCardPaymentService(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).pay_statement(
                account_id=card_id,
                statement_id=str(statement_id),
                mode="custom",
                custom_amount=Decimal("780.00"),
                funding_account_id=funding_id,
                funding_amount=Decimal("100.00"),
                idempotency_key=idempotency_key,
            )

            async with session_scope() as db:
                transaction = await db.scalar(
                    select(CurrentTransactionModel).where(
                        CurrentTransactionModel.ledger_id == ledger_id,
                        CurrentTransactionModel.idempotency_key == idempotency_key,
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
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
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
                    type="credit_card",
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
                    confirmed_balance=Decimal("1000.00"),
                    minimum_payment_due=Decimal("100.00"),
                    confirmed_minimum_payment_due=Decimal("100.00"),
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

            service = CreditCardPaymentService(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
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
                    select(CurrentTransactionModel).where(
                        CurrentTransactionModel.ledger_id == ledger_id,
                        CurrentTransactionModel.idempotency_key == idempotency_key,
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


async def test_installment_card_payment_keeps_unpaid_debt_without_correction() -> None:
    owner_user_id = f"card-payment-correction-{uuid.uuid4().hex[:12]}"
    idempotency_key = f"card-payment-correction-{uuid.uuid4()}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
            closing_date = date.today() - timedelta(days=1)
            async with session_scope() as db:
                (
                    card_id,
                    funding_id,
                    statement_id,
                ) = await _create_reconciliation_payment_case(
                    db,
                    ledger_id=ledger_id,
                    closing_date=closing_date,
                    currency="HKD",
                    card_opening_balance=Decimal("-1000.00"),
                    statement_balance=Decimal("1000.00"),
                    installment_remaining=Decimal("200.00"),
                )
                row = await db.get(CreditCardStatementModel, uuid.UUID(statement_id))
                row.minimum_payment_due = Decimal("1000")
                row.confirmed_minimum_payment_due = Decimal("1000")

            service = CreditCardPaymentService(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            first = await service.pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="custom",
                custom_amount=Decimal("800.00"),
                funding_account_id=funding_id,
                idempotency_key=idempotency_key,
            )
            retried = await service.pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="custom",
                custom_amount=Decimal("800.00"),
                funding_account_id=funding_id,
                idempotency_key=idempotency_key,
            )

            account = await LedgerAccountRepository(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).get_account_by_id(card_id)
            reconciliations = await AccountReconciliationService(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).list_reconciliations(account_id=card_id)

            assert first["transaction"]["id"] == retried["transaction"]["id"]
            assert first["statement"]["statement_balance"] == 1000.0
            assert first["statement"]["remaining_due"] == 200.0
            assert retried["statement"]["statement_balance"] == 1000.0
            assert retried["statement"]["minimum_payment_due"] == 1000.0
            assert retried["statement"]["balance_correction_amount"] == 0.0
            assert retried["statement"]["signed_remainder"] == 200.0
            assert retried["statement"]["is_confirmed"] is True
            assert retried["statement"]["source"] == "confirmed"
            assert account is not None
            assert account["current_balance"] == -400.0
            assert reconciliations == []
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_payment_idempotency_rejects_a_different_amount() -> None:
    owner_user_id = f"card-payment-action-id-{uuid.uuid4().hex[:12]}"
    ledger_id = None
    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
            closing_date = date.today() - timedelta(days=1)
            async with session_scope() as db:
                (
                    card_id,
                    funding_id,
                    statement_id,
                ) = await _create_reconciliation_payment_case(
                    db,
                    ledger_id=ledger_id,
                    closing_date=closing_date,
                    currency="HKD",
                    card_opening_balance=Decimal("-1000.00"),
                    statement_balance=Decimal("1000.00"),
                    installment_remaining=Decimal("200.00"),
                )
            key = f"card-payment-action-{uuid.uuid4()}"
            service = CreditCardPaymentService(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            await service.pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="custom",
                custom_amount=Decimal("800.00"),
                funding_account_id=funding_id,
                idempotency_key=key,
            )
            with pytest.raises(ValueError, match="different payload"):
                await service.pay_statement(
                    account_id=card_id,
                    statement_id=statement_id,
                    mode="custom",
                    custom_amount=Decimal("700.00"),
                    funding_account_id=funding_id,
                    idempotency_key=key,
                )
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_backdated_payment_posts_only_one_transfer_on_actual_date() -> None:
    owner_user_id = f"card-payment-date-{uuid.uuid4().hex[:12]}"
    ledger_id = None
    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
            payment_date = date.today() - timedelta(days=3)
            async with session_scope() as db:
                (
                    card_id,
                    funding_id,
                    statement_id,
                ) = await _create_reconciliation_payment_case(
                    db,
                    ledger_id=ledger_id,
                    closing_date=payment_date,
                    currency="HKD",
                    card_opening_balance=Decimal("-1000.00"),
                    statement_balance=Decimal("1000.00"),
                    installment_remaining=Decimal("200.00"),
                )
            await CreditCardPaymentService(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="custom",
                custom_amount=Decimal("800.00"),
                funding_account_id=funding_id,
                payment_date=payment_date,
                idempotency_key=f"card-payment-date-{uuid.uuid4()}",
            )
            async with session_scope() as db:
                dates = list(
                    (
                        await db.execute(
                            select(CurrentTransactionModel.date).where(
                                CurrentTransactionModel.ledger_id == ledger_id,
                                CurrentTransactionModel.entry_kind.in_(
                                    ("transfer", "reconciliation")
                                ),
                            )
                        )
                    ).scalars()
                )
            assert dates == [payment_date]
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_payment_baseline_unions_date_owned_and_explicit_transactions() -> None:
    owner_user_id = f"card-payment-union-{uuid.uuid4().hex[:12]}"
    ledger_id = None
    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
            closing_date = date.today() - timedelta(days=40)
            async with session_scope() as db:
                (
                    card_id,
                    funding_id,
                    statement_id,
                ) = await _create_reconciliation_payment_case(
                    db,
                    ledger_id=ledger_id,
                    closing_date=closing_date,
                    currency="HKD",
                    card_opening_balance=Decimal("-1000.00"),
                    statement_balance=Decimal("1000.00"),
                    installment_remaining=Decimal("0.00"),
                )
                statement = await db.get(
                    CreditCardStatementModel, uuid.UUID(statement_id)
                )
                assert statement is not None
                await LedgerTransactionModule(
                    ledger_id=str(ledger_id),
                    market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                ).create(
                    {
                        "type": "transfer",
                        "source_account_id": funding_id,
                        "destination_account_id": card_id,
                        "amount": "300.00",
                        "currency": "HKD",
                        "date": closing_date.isoformat(),
                        "description": "Date-owned repayment",
                    },
                    session=db,
                    ledger_id=ledger_id,
                )
                explicit = await LedgerTransactionModule(
                    ledger_id=str(ledger_id),
                    market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                ).create(
                    {
                        "type": "transfer",
                        "source_account_id": funding_id,
                        "destination_account_id": card_id,
                        "amount": "500.00",
                        "currency": "HKD",
                        "date": (statement.due_date + timedelta(days=1)).isoformat(),
                        "description": "Late explicit statement payment",
                        "source_type": "credit_card_payment",
                        "source_id": statement_id,
                        "idempotency_key": f"explicit-payment-{uuid.uuid4()}",
                    },
                    session=db,
                    ledger_id=ledger_id,
                )
                db.add(
                    CreditCardStatementPaymentModel(
                        statement_id=statement.id,
                        transaction_id=uuid.UUID(explicit["transaction"]["id"]),
                        amount=Decimal("500.00"),
                        request_fingerprint="a" * 64,
                        request_payload={"contract_version": "test-fixture"},
                    )
                )

            result = await CreditCardPaymentService(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="full",
                funding_account_id=funding_id,
                idempotency_key=f"union-payment-{uuid.uuid4()}",
            )

            assert Decimal(str(result["transaction"]["amount"])) == Decimal("200.00")
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_consecutive_late_statement_payments_are_not_double_counted() -> None:
    owner_user_id = f"card-payment-late-{uuid.uuid4().hex[:12]}"
    ledger_id = None
    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
            async with session_scope() as db:
                (
                    card_id,
                    funding_id,
                    statement_id,
                ) = await _create_reconciliation_payment_case(
                    db,
                    ledger_id=ledger_id,
                    closing_date=date.today() - timedelta(days=40),
                    currency="HKD",
                    card_opening_balance=Decimal("-1000.00"),
                    statement_balance=Decimal("1000.00"),
                    installment_remaining=Decimal("0.00"),
                )
                statement = await db.get(
                    CreditCardStatementModel,
                    uuid.UUID(statement_id),
                )
                assert statement is not None
                late_payment_date = statement.due_date + timedelta(days=1)

            service = CreditCardPaymentService(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            first = await service.pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="custom",
                custom_amount=Decimal("300.00"),
                funding_account_id=funding_id,
                payment_date=late_payment_date,
                idempotency_key=f"late-payment-one-{uuid.uuid4()}",
            )
            second = await service.pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="full",
                funding_account_id=funding_id,
                payment_date=late_payment_date,
                idempotency_key=f"late-payment-two-{uuid.uuid4()}",
            )

            assert Decimal(str(first["transaction"]["amount"])) == Decimal("300.00")
            assert Decimal(str(second["transaction"]["amount"])) == Decimal("700.00")
            async with session_scope() as db:
                statement = await db.get(
                    CreditCardStatementModel,
                    uuid.UUID(statement_id),
                )
                assert statement is not None
                assert statement.cash_paid_amount == Decimal("1000.00")
                assert statement.paid_amount == Decimal("1000.00")
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_kwd_overpayment_preserves_card_credit_and_installment_exposure() -> None:
    owner_user_id = f"card-payment-correction-kwd-{uuid.uuid4().hex[:12]}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
            closing_date = date.today() - timedelta(days=1)
            async with session_scope() as db:
                (
                    card_id,
                    funding_id,
                    statement_id,
                ) = await _create_reconciliation_payment_case(
                    db,
                    ledger_id=ledger_id,
                    closing_date=closing_date,
                    currency="KWD",
                    card_opening_balance=Decimal("-1.000"),
                    statement_balance=Decimal("1.000"),
                    installment_remaining=Decimal("0.200"),
                )

            result = await CreditCardPaymentService(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="custom",
                custom_amount=Decimal("1.123"),
                funding_account_id=funding_id,
                idempotency_key=f"card-payment-correction-kwd-{uuid.uuid4()}",
            )
            account = await LedgerAccountRepository(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).get_account_by_id(card_id)
            reconciliations = await AccountReconciliationService(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).list_reconciliations(account_id=card_id)

            assert Decimal(str(result["statement"]["statement_balance"])) == Decimal(
                "1.000"
            )
            assert Decimal(str(result["statement"]["signed_remainder"])) == Decimal(
                "-0.123"
            )
            assert account is not None
            assert Decimal(str(account["current_balance"])) == Decimal("-0.077")
            assert reconciliations == []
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
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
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
                    type="credit_card",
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
                    confirmed_balance=Decimal("1.234"),
                    minimum_payment_due=Decimal("0.100"),
                    confirmed_minimum_payment_due=Decimal("0.100"),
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
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).pay_statement(
                account_id=card_id,
                statement_id=str(statement_id),
                mode="custom",
                custom_amount=Decimal("0.123"),
                funding_account_id=funding_id,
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
                    CurrentTransactionModel,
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
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
            closing_date = date.today() - timedelta(days=1)
            async with session_scope() as db:
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="CLF integration credit card",
                    type="credit_card",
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
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
            closing_date = date.today() - timedelta(days=1)
            async with session_scope() as db:
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="JPY integration credit card",
                    type="credit_card",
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
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
            async with session_scope() as db:
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="Schedule transition card",
                    type="credit_card",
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
            async with session_scope() as db:
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=base,
                            quote_currency="HKD",
                            rate=rate,
                            as_of=datetime.now(UTC) - timedelta(days=1),
                            source="test_fixture",
                        )
                        for base, rate in (
                            ("USD", Decimal("7.8")),
                            ("KWD", Decimal("25.4")),
                        )
                    ]
                )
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
                    type="credit_card",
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


@pytest.mark.parametrize("legacy_state", [None, "reopened", "closed"])
async def test_payment_close_reopen_close_preserves_binding_and_next_cycle(
    monkeypatch,
    legacy_state,
) -> None:
    from datetime import datetime

    import vestry.ledger.repositories.account as account_module
    import vestry.ledger.repositories.credit_card_statement as statement_module

    today = date(2026, 9, 17)
    monkeypatch.setattr(statement_module, "ledger_business_date", lambda: today)
    monkeypatch.setattr(account_module, "ledger_business_date", lambda: today)
    owner = f"close-reopen-{uuid.uuid4().hex}"
    ledger_id = None
    with ledger_owner_scope(owner):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner
            ).ensure_primary_ledger()
            async with session_scope() as db:
                card = AccountModel(
                    ledger_id=ledger_id,
                    name="Close/reopen card",
                    type="credit_card",
                    currency="HKD",
                    opening_balance=Decimal("-1485.01"),
                    opening_balance_as_of=date(2026, 8, 19),
                    created_at=datetime(2026, 8, 20),
                )
                funding = AccountModel(
                    ledger_id=ledger_id,
                    name="Close/reopen funding",
                    type="asset",
                    currency="HKD",
                    opening_balance=Decimal("5000"),
                    opening_balance_as_of=date(2026, 8, 19),
                )
                db.add_all([card, funding])
                await db.flush()
                db.add(
                    CreditCardProfileModel(
                        account_id=card.id,
                        statement_day=19,
                        payment_due_day=3,
                        minimum_payment_rule="issuer_default",
                    )
                )
                card_id, funding_id = str(card.id), str(funding.id)
            repo = CreditCardStatementRepository(owner_user_id=owner)
            september = (await repo.list_statements(card_id, as_of=today))[0]
            statement_id = september["id"]
            payment = await CreditCardPaymentService(
                owner_user_id=owner,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).pay_statement(
                account_id=card_id,
                statement_id=statement_id,
                mode="custom",
                custom_amount=Decimal("893.71"),
                funding_account_id=funding_id,
                payment_date=today,
                idempotency_key=f"close-reopen-{uuid.uuid4()}",
            )
            tx_id = payment["transaction"]["id"]
            if legacy_state:
                # Persisted shape left by the old close -> reopen bug.
                async with session_scope() as db:
                    row = await db.get(
                        CreditCardStatementModel, uuid.UUID(statement_id)
                    )
                    row.status = "partially_paid"
                    row.cash_paid_amount = Decimal("0")
                    row.payments_credits = Decimal("0")
                    row.manual_close_date = today if legacy_state == "closed" else None
            for closed in (False, True, False, True):
                await repo.update_manual_close(
                    account_id=card_id,
                    statement_id=statement_id,
                    closed=closed,
                    close_date=today,
                    as_of=today,
                )
                rows = await repo.list_statements(card_id, as_of=today)
                original = next(row for row in rows if row["id"] == statement_id)
                assert original["cash_paid_amount"] == Decimal("893.71")
                assert original["payments_credits"] == Decimal("893.71")
                assert original["payment_progress_paid_percent"] == 60
                assert original["remaining_due"] == Decimal("591.30")
                assert original["credit_transaction_ids"] == [tx_id]
                if closed:
                    next_cycle = rows[0]
                    assert next_cycle["id"] != statement_id
                    assert next_cycle["statement_balance"] == Decimal("591.30")
                    assert next_cycle["cash_paid_amount"] == 0
                    assert next_cycle["payment_progress_paid_percent"] == 0
                    assert next_cycle["credit_transaction_ids"] == []
                    async with session_scope() as db:
                        card = await repo._load_credit_card_account(db, card_id)
                        summary = await LedgerAccountRepository(
                            owner_user_id=owner,
                            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                        )._statement_summary_for_accounts_batch(db, [card])
                        assert Decimal(
                            str(summary[card.id]["next_statement_amount"])
                        ) == Decimal("591.30")
            async with session_scope() as db:
                links = (
                    (
                        await db.execute(
                            select(CreditCardStatementPaymentModel).where(
                                CreditCardStatementPaymentModel.statement_id
                                == uuid.UUID(statement_id)
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                assert len(links) == 1
                assert str(links[0].transaction_id) == tx_id
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


@pytest.mark.parametrize("currency,amount", [("HKD", "100.00"), ("JPY", "100")])
async def test_zero_due_can_record_an_actual_custom_payment(currency, amount):
    owner = f"zero-due-payment-{uuid.uuid4().hex}"
    ledger_id = None
    with ledger_owner_scope(owner):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner
            ).ensure_primary_ledger()
            async with session_scope() as db:
                if currency != "HKD":
                    db.add(
                        FxRateModel(
                            ledger_id=ledger_id,
                            base_currency=currency,
                            quote_currency="HKD",
                            rate=Decimal("0.05"),
                            as_of=datetime.now(UTC),
                            source="test",
                        )
                    )
                card, funding, statement = await _create_reconciliation_payment_case(
                    db,
                    ledger_id=ledger_id,
                    closing_date=date.today() - timedelta(days=1),
                    currency=currency,
                    card_opening_balance=Decimal("0"),
                    statement_balance=Decimal("0"),
                    installment_remaining=None,
                )
            service = CreditCardPaymentService(
                owner_user_id=owner,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            for mode in ("full", "minimum"):
                with pytest.raises(ValueError, match="fully paid"):
                    await service.preview_payment(
                        account_id=card,
                        statement_id=statement,
                        mode=mode,
                        funding_account_id=funding,
                    )
            preview = await service.preview_payment(
                account_id=card,
                statement_id=statement,
                mode="custom",
                custom_amount=Decimal(amount),
                funding_account_id=funding,
            )
            assert Decimal(preview["remaining_due"]) == 0
            assert Decimal(preview["card_credit"]) == Decimal(amount)
            command = {
                "account_id": card,
                "statement_id": statement,
                "mode": "custom",
                "custom_amount": Decimal(amount),
                "funding_account_id": funding,
                "expected_snapshot_fingerprint": preview["snapshot_fingerprint"],
                "approved_payment_amount": Decimal(amount),
                "idempotency_key": f"zero-due-{uuid.uuid4()}",
            }
            posted = await service.pay_statement(**command)
            retry = await service.pay_statement(**command)
            assert retry["transaction"]["id"] == posted["transaction"]["id"]
            assert posted["statement"]["remaining_due"] == 0
            assert posted["statement"]["cash_paid_amount"] == Decimal(amount)
            assert posted["statement"]["carry_forward_balance"] == Decimal(amount)
            assert posted["statement"]["full_payment_available"] is False
            async with session_scope() as db:
                assert (
                    await db.scalar(
                        select(func.count(CurrentTransactionModel.id)).where(
                            CurrentTransactionModel.ledger_id == ledger_id
                        )
                    )
                    == 1
                )
                assert (
                    await db.scalar(
                        select(func.count(AccountReconciliationModel.id)).where(
                            AccountReconciliationModel.ledger_id == ledger_id
                        )
                    )
                    == 0
                )
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)


async def test_server_preview_stale_approval_and_retry_do_not_create_corrections():
    from vestry.application.services.credit_card_payment import (
        CreditCardPaymentSnapshotConflictError,
    )

    owner = f"card-preview-{uuid.uuid4().hex}"
    ledger_id = None
    with ledger_owner_scope(owner):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner
            ).ensure_primary_ledger()
            async with session_scope() as db:
                card, funding, statement = await _create_reconciliation_payment_case(
                    db,
                    ledger_id=ledger_id,
                    closing_date=date.today() - timedelta(days=1),
                    currency="HKD",
                    card_opening_balance=Decimal("-1000"),
                    statement_balance=Decimal("1000"),
                    installment_remaining=None,
                )
            service = CreditCardPaymentService(
                owner_user_id=owner,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            preview = await service.preview_payment(
                account_id=card,
                statement_id=statement,
                mode="custom",
                custom_amount=Decimal("800"),
                funding_account_id=funding,
            )
            assert preview["remaining_due"] == "200.00"
            assert preview["funding_amount"] == preview["payment_amount"] == "800.00"
            over = await service.preview_payment(
                account_id=card,
                statement_id=statement,
                mode="custom",
                custom_amount=Decimal("1200"),
                funding_account_id=funding,
            )
            assert over["remaining_due"] == "0.00" and over["card_credit"] == "200.00"
            with pytest.raises(ValueError, match="minor units"):
                await service.preview_payment(
                    account_id=card,
                    statement_id=statement,
                    mode="custom",
                    custom_amount=Decimal("1.001"),
                    funding_account_id=funding,
                )
            command = {
                "account_id": card,
                "statement_id": statement,
                "mode": "custom",
                "custom_amount": Decimal("100"),
                "funding_account_id": funding,
                "idempotency_key": "preview-test-" + uuid.uuid4().hex,
            }
            first = await service.pay_statement(**command)
            with pytest.raises(CreditCardPaymentSnapshotConflictError):
                await service.pay_statement(
                    account_id=card,
                    statement_id=statement,
                    mode="custom",
                    custom_amount=Decimal("800"),
                    funding_account_id=funding,
                    approved_payment_amount=Decimal(preview["payment_amount"]),
                    expected_snapshot_fingerprint=preview["snapshot_fingerprint"],
                )
            retry = await service.pay_statement(**command)
            assert retry["transaction"]["id"] == first["transaction"]["id"]
            assert retry["statement"]["remaining_due"] == Decimal("900")
            correction = await AccountReconciliationService(
                owner_user_id=owner,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).preview_target_balance(account_id=card, target_balance="-800")
            assert correction == {
                "amount": "100.00",
                "direction": "increase",
                "current_balance": "-900.00",
            }
            async with session_scope() as db:
                assert (
                    await db.scalar(
                        select(func.count(CurrentTransactionModel.id)).where(
                            CurrentTransactionModel.ledger_id == ledger_id
                        )
                    )
                    == 1
                )
                assert (
                    await db.scalar(
                        select(func.count(AccountReconciliationModel.id)).where(
                            AccountReconciliationModel.ledger_id == ledger_id
                        )
                    )
                    == 0
                )
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)
