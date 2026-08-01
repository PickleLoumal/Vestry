from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from vestry.application.services.credit_card_payment import (
    CreditCardPaymentService,
    CreditCardPaymentSnapshotConflictError,
    credit_card_payment_snapshot_fingerprint,
    validate_credit_card_payment_approval_snapshot,
)
from vestry.ledger.models import CreditCardStatementModel
from vestry.ledger.services.credit_card_statements import (
    classify_payment,
    remaining_statement_due,
    resolve_payment_amount,
)


def test_payment_service_aggregates_statement_status() -> None:
    assert (
        CreditCardPaymentService._status_for_paid_amount(
            paid_amount=Decimal("0.00"),
            statement_balance=Decimal("2000.00"),
        )
        == "closed"
    )
    assert (
        CreditCardPaymentService._status_for_paid_amount(
            paid_amount=Decimal("500.00"),
            statement_balance=Decimal("2000.00"),
        )
        == "partially_paid"
    )
    assert (
        CreditCardPaymentService._status_for_paid_amount(
            paid_amount=Decimal("2000.00"),
            statement_balance=Decimal("2000.00"),
        )
        == "paid"
    )
    assert (
        CreditCardPaymentService._status_for_paid_amount(
            paid_amount=Decimal("500.00"),
            statement_balance=Decimal("2000.00"),
            is_open=True,
        )
        == "open"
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


def test_payment_service_response_wraps_statement_and_transaction() -> None:
    statement = CreditCardStatementModel(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        cycle_start_date=date(2026, 7, 1),
        closing_date=date(2026, 8, 1),
        due_date=date(2026, 8, 8),
        previous_balance=Decimal("0.00"),
        statement_balance=Decimal("2000.00"),
        minimum_payment_due=Decimal("500.00"),
        paid_amount=Decimal("500.00"),
        cash_paid_amount=Decimal("500.00"),
        statement_credit_amount=Decimal("25.00"),
        status="partially_paid",
        manual_close_date=date(2026, 7, 18),
    )

    response = CreditCardPaymentService._statement_payment_response(
        statement,
        {"id": "tx-1"},
        as_of=date(2026, 7, 20),
        currency="HKD",
    )

    assert response["statement"]["id"] == str(statement.id)
    assert response["statement"]["paid_amount"] == 500.0
    assert response["statement"]["cash_paid_amount"] == 500.0
    assert response["statement"]["statement_credit_amount"] == 25.0
    assert response["statement"]["remaining_due"] == 1500.0
    assert response["statement"]["payment_progress_label"] == "25% paid"
    assert response["statement"]["payment_progress_kind"] == "paid"
    assert response["statement"]["payment_progress_paid_percent"] == 25
    assert response["statement"]["payment_progress_overpaid_percent"] == 0
    assert response["statement"]["status"] == "partially_paid"
    assert response["statement"]["is_open"] is False
    assert response["statement"]["manually_closed"] is True
    assert response["statement"]["manual_close_actionable"] is True
    assert response["transaction"]["id"] == "tx-1"


def test_future_manual_close_does_not_finalize_statement_early() -> None:
    statement = CreditCardStatementModel(
        closing_date=date(2026, 8, 1),
        manual_close_date=date(2026, 7, 25),
    )

    assert CreditCardPaymentService._statement_is_open(statement, date(2026, 7, 20))
    assert not CreditCardPaymentService._statement_is_open(statement, date(2026, 7, 25))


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
    }

    approved = credit_card_payment_snapshot_fingerprint(
        **common,
        effective_paid_amount=Decimal("100.00"),
    )
    changed = credit_card_payment_snapshot_fingerprint(
        **common,
        effective_paid_amount=Decimal("150.00"),
    )

    assert approved != changed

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
        paid_amount=Decimal("1500.00"),
        currency="HKD",
    )

    assert remaining == Decimal("500.00")
    assert resolve_payment_amount(
        mode="full",
        custom_amount=None,
        minimum_due=Decimal("800.00"),
        statement_balance=Decimal("2000.00"),
        paid_amount=Decimal("1500.00"),
        currency="HKD",
    ) == Decimal("500.00")
    assert resolve_payment_amount(
        mode="minimum",
        custom_amount=None,
        minimum_due=Decimal("800.00"),
        statement_balance=Decimal("2000.00"),
        paid_amount=Decimal("1500.00"),
        currency="HKD",
    ) == Decimal("0.00")
    assert resolve_payment_amount(
        mode="custom",
        custom_amount=Decimal("250.00"),
        minimum_due=Decimal("800.00"),
        statement_balance=Decimal("2000.00"),
        paid_amount=Decimal("1500.00"),
        currency="HKD",
    ) == Decimal("250.00")
    assert (
        classify_payment(
            paid_amount=Decimal("250.00"),
            statement_balance=remaining,
            currency="HKD",
        )
        == "under"
    )
    assert (
        classify_payment(
            paid_amount=Decimal("500.00"),
            statement_balance=remaining,
            currency="HKD",
        )
        == "exact"
    )
    assert (
        classify_payment(
            paid_amount=Decimal("600.00"),
            statement_balance=remaining,
            currency="HKD",
        )
        == "over"
    )


def test_minimum_payment_only_collects_unpaid_minimum_portion() -> None:
    assert resolve_payment_amount(
        mode="minimum",
        custom_amount=None,
        minimum_due=Decimal("500.00"),
        statement_balance=Decimal("2000.00"),
        paid_amount=Decimal("200.00"),
        currency="HKD",
    ) == Decimal("300.00")


def test_payment_helpers_identify_already_paid_statement() -> None:
    remaining = remaining_statement_due(
        statement_balance=Decimal("2000.00"),
        paid_amount=Decimal("2000.00"),
        currency="HKD",
    )

    assert remaining == Decimal("0.00")
    assert resolve_payment_amount(
        mode="full",
        custom_amount=None,
        minimum_due=Decimal("500.00"),
        statement_balance=Decimal("2000.00"),
        paid_amount=Decimal("2000.00"),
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


def test_reconcile_target_preserves_unrelated_open_cycle_balance() -> None:
    assert CreditCardPaymentService._reconcile_target_balance(
        current_balance=Decimal("500.00"),
        original_statement_balance=Decimal("2000.00"),
        paid_amount=Decimal("3000.00"),
        currency="HKD",
    ) == Decimal("-500.00")
    assert CreditCardPaymentService._reconcile_target_balance(
        current_balance=Decimal("-1000.00"),
        original_statement_balance=Decimal("2000.00"),
        paid_amount=Decimal("1500.00"),
        currency="HKD",
    ) == Decimal("-500.00")
    assert CreditCardPaymentService._reconcile_target_balance(
        current_balance=Decimal("1000.00"),
        original_statement_balance=Decimal("2000.00"),
        paid_amount=Decimal("3000.00"),
        currency="HKD",
    ) == Decimal("0.00")


def test_effective_paid_baseline_takes_max_of_inflows_and_explicit() -> None:
    # Open cycle with organic inflows already applied (date-allocated) but no
    # explicit statement-payment record yet -> must count the inflows so we never
    # overpay.
    assert CreditCardPaymentService._effective_paid_baseline(
        draft_paid=Decimal("300.00"),
        explicit_paid=Decimal("0.00"),
        currency="HKD",
    ) == Decimal("300.00")
    # Closed statement paid late (transfer dated outside the cycle window, so it
    # is not date-allocated to the cycle) -> the explicit record must count so we
    # never double-pay.
    assert CreditCardPaymentService._effective_paid_baseline(
        draft_paid=Decimal("0.00"),
        explicit_paid=Decimal("500.00"),
        currency="HKD",
    ) == Decimal("500.00")
    # An in-window payment is in both; max collapses the overlap (no double count).
    assert CreditCardPaymentService._effective_paid_baseline(
        draft_paid=Decimal("500.00"),
        explicit_paid=Decimal("500.00"),
        currency="HKD",
    ) == Decimal("500.00")
    assert CreditCardPaymentService._effective_paid_baseline(
        draft_paid=None,
        explicit_paid=None,
        currency="HKD",
    ) == Decimal("0.00")


def test_protect_reconciled_statement_from_derived_overwrite() -> None:
    statement = CreditCardStatementModel(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        cycle_start_date=date(2026, 4, 16),
        closing_date=date(2026, 5, 16),
        due_date=date(2026, 6, 8),
        previous_balance=Decimal("0.00"),
        statement_balance=Decimal("2000.00"),
        minimum_payment_due=Decimal("500.00"),
        paid_amount=Decimal("3000.00"),
        status="paid",
        source="derived",
        is_confirmed=False,
    )

    CreditCardPaymentService._protect_reconciled_statement(
        statement,
        paid_amount=Decimal("3000.00"),
        currency="HKD",
    )

    assert statement.statement_balance == Decimal("3000.00")
    assert statement.source == "reconciled"
    assert statement.is_confirmed is True
