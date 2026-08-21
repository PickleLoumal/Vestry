from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from vestry.ledger.models import (
    CreditCardProfileModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
)


def test_statement_model_defaults() -> None:
    statement = CreditCardStatementModel(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        cycle_start_date=date(2026, 4, 16),
        closing_date=date(2026, 5, 16),
        due_date=date(2026, 6, 8),
        previous_balance=Decimal("1000.00"),
        statement_balance=Decimal("1500.00"),
        minimum_payment_due=Decimal("400.00"),
    )

    assert statement.paid_amount == Decimal("0")
    assert statement.status == "closed"
    assert statement.source == "derived"
    assert statement.is_confirmed is False
    assert statement.carry_forward_disabled is False
    assert statement.carry_forward_note is None
    assert statement.carry_forward_updated_at is None
    assert statement.reminder_disposition == "active"
    assert statement.reminder_suppression_reason is None
    assert statement.reminder_disposition_updated_at is None
    assert statement.reminder_suppressed_by_actor is None


def test_statement_payment_model_links_statement_and_transaction() -> None:
    statement_id = uuid.uuid4()
    transaction_id = uuid.uuid4()
    payment = CreditCardStatementPaymentModel(
        id=uuid.uuid4(),
        statement_id=statement_id,
        transaction_id=transaction_id,
        amount=Decimal("400.00"),
        request_fingerprint="a" * 64,
        request_payload={"contract_version": "3"},
    )

    assert payment.statement_id == statement_id
    assert payment.transaction_id == transaction_id
    assert payment.amount == Decimal("400.00")


def test_profile_has_default_funding_account_id_column() -> None:
    assert hasattr(CreditCardProfileModel, "default_funding_account_id")
