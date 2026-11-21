from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from vestry.application.services.credit_card_payment import (
    CreditCardPaymentService,
    CreditCardPaymentSnapshotConflictError,
    credit_card_payment_snapshot_fingerprint,
    validate_credit_card_payment_approval_snapshot,
)
from vestry.ledger.services.credit_card_statements import (
    classify_payment,
    remaining_statement_due,
    resolve_payment_amount,
)


def test_payment_service_money_respects_iso_minor_units() -> None:
    assert CreditCardPaymentService._money(
        Decimal("1.234"),
        currency="KWD",
        validate=True,
    ) == Decimal("1.234")
    assert CreditCardPaymentService._money(
        Decimal("1.2345"),
        currency="CLF",
        validate=True,
    ) == Decimal("1.2345")
    with pytest.raises(ValueError, match="JPY supports 0 minor units"):
        CreditCardPaymentService._money(
            Decimal("1.5"),
            currency="JPY",
            validate=True,
        )


def test_payment_snapshot_fingerprint_changes_with_fifo_settlement() -> None:
    common = {
        "account_id": "card-1",
        "statement_id": "statement-1",
        "closing_date": date(2026, 5, 31),
        "due_date": date(2026, 6, 10),
        "currency": "HKD",
        "statement_balance": Decimal("1000.00"),
        "minimum_payment_due": Decimal("200.00"),
        "remaining_due": Decimal("900.00"),
        "cash_paid_amount": Decimal("0.00"),
    }

    approved = credit_card_payment_snapshot_fingerprint(
        **common,
        settled_amount=Decimal("100.00"),
    )
    changed = credit_card_payment_snapshot_fingerprint(
        **common,
        settled_amount=Decimal("150.00"),
    )

    assert approved != changed
    cash_changed = credit_card_payment_snapshot_fingerprint(
        **{**common, "cash_paid_amount": Decimal("100.00")},
        settled_amount=Decimal("100.00"),
    )
    assert approved != cash_changed

    with pytest.raises(
        CreditCardPaymentSnapshotConflictError,
        match="statement changed",
    ):
        validate_credit_card_payment_approval_snapshot(
            current_snapshot_fingerprint=changed,
            expected_snapshot_fingerprint=approved,
            current_payment_amount=Decimal("850.00"),
            approved_payment_amount=Decimal("900.00"),
        )

    with pytest.raises(CreditCardPaymentSnapshotConflictError, match="amount changed"):
        validate_credit_card_payment_approval_snapshot(
            current_snapshot_fingerprint=approved,
            expected_snapshot_fingerprint=approved,
            current_payment_amount=Decimal("850.00"),
            approved_payment_amount=Decimal("900.00"),
        )


def test_payment_helpers_use_remaining_due_after_partial_payment() -> None:
    remaining = remaining_statement_due(
        statement_balance=Decimal("2000.00"),
        settled_amount=Decimal("1500.00"),
        currency="HKD",
    )

    assert remaining == Decimal("500.00")
    assert resolve_payment_amount(
        cash_paid_amount=Decimal("1500.00"),
        mode="full",
        custom_amount=None,
        minimum_due=Decimal("800.00"),
        statement_balance=Decimal("2000.00"),
        settled_amount=Decimal("1500.00"),
        currency="HKD",
    ) == Decimal("500.00")
    assert resolve_payment_amount(
        cash_paid_amount=Decimal("1500.00"),
        mode="minimum",
        custom_amount=None,
        minimum_due=Decimal("800.00"),
        statement_balance=Decimal("2000.00"),
        settled_amount=Decimal("1500.00"),
        currency="HKD",
    ) == Decimal("0.00")
    assert resolve_payment_amount(
        cash_paid_amount=Decimal("1500.00"),
        mode="custom",
        custom_amount=Decimal("250.00"),
        minimum_due=Decimal("800.00"),
        statement_balance=Decimal("2000.00"),
        settled_amount=Decimal("1500.00"),
        currency="HKD",
    ) == Decimal("250.00")
    assert (
        classify_payment(
            payment_amount=Decimal("250.00"),
            statement_balance=remaining,
            currency="HKD",
        )
        == "under"
    )
    assert (
        classify_payment(
            payment_amount=Decimal("500.00"),
            statement_balance=remaining,
            currency="HKD",
        )
        == "exact"
    )
    assert (
        classify_payment(
            payment_amount=Decimal("600.00"),
            statement_balance=remaining,
            currency="HKD",
        )
        == "over"
    )


def test_minimum_payment_only_collects_unpaid_minimum_portion() -> None:
    assert resolve_payment_amount(
        cash_paid_amount=Decimal("200.00"),
        mode="minimum",
        custom_amount=None,
        minimum_due=Decimal("500.00"),
        statement_balance=Decimal("2000.00"),
        settled_amount=Decimal("200.00"),
        currency="HKD",
    ) == Decimal("300.00")


def test_payment_helpers_identify_already_paid_statement() -> None:
    remaining = remaining_statement_due(
        statement_balance=Decimal("2000.00"),
        settled_amount=Decimal("2000.00"),
        currency="HKD",
    )

    assert remaining == Decimal("0.00")
    assert resolve_payment_amount(
        cash_paid_amount=Decimal("2000.00"),
        mode="full",
        custom_amount=None,
        minimum_due=Decimal("500.00"),
        statement_balance=Decimal("2000.00"),
        settled_amount=Decimal("2000.00"),
        currency="HKD",
    ) == Decimal("0.00")


def test_payment_uses_card_amount_for_same_currency_funding() -> None:
    assert CreditCardPaymentService._resolve_funding_amount(
        payment_amount=Decimal("930.00"),
        card_currency="CNY",
        funding_amount=None,
        funding_currency="CNY",
    ) == Decimal("930.00")


def test_payment_accepts_explicit_cross_currency_funding_amount() -> None:
    assert CreditCardPaymentService._resolve_funding_amount(
        payment_amount=Decimal("930.00"),
        card_currency="CNY",
        funding_amount=Decimal("128.75"),
        funding_currency="USD",
    ) == Decimal("128.75")


def test_cross_currency_payment_requires_funding_amount() -> None:
    with pytest.raises(ValueError, match="funding_amount is required"):
        CreditCardPaymentService._resolve_funding_amount(
            payment_amount=Decimal("930.00"),
            card_currency="CNY",
            funding_amount=None,
            funding_currency="USD",
        )


def test_retired_reconciliation_decision_is_rejected_by_payment_api():
    from pydantic import ValidationError

    from vestry.presentation.schemas.accounts import CreditCardStatementPaymentRequest

    with pytest.raises(ValidationError, match="over_under_decision"):
        CreditCardStatementPaymentRequest(
            mode="custom",
            custom_amount="800",
            funding_account_id="cash",
            idempotency_key="retired-command",
            over_under_decision="reconcile",
        )
