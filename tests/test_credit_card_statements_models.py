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
    )
    assert statement.carry_forward_disabled is False
    assert statement.confirmed_balance is None
    assert statement.confirmed_previous_balance is None
    forbidden = {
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
    assert forbidden.isdisjoint(CreditCardStatementModel.__table__.columns.keys())
    for name in forbidden:
        assert not hasattr(statement, name)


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
