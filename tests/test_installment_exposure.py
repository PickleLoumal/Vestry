from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from vestry.ledger.models import InstallmentModel
from vestry.ledger.services.installment_exposure import (
    compute_contractual_remaining_amount,
    compute_credit_card_current_balance,
    load_active_installment_exposures,
)


def test_compute_credit_card_current_balance_includes_installment_commitments() -> None:
    balance = compute_credit_card_current_balance(
        currency="USD",
        ledger_balance=Decimal("-123.69"),
        installment_outstanding_amount=Decimal("5923.00"),
    )

    assert balance == Decimal("-6046.69")


def test_adjusted_card_balance_plus_future_exposure_equals_contract_total() -> None:
    """The original purchase principal must not be counted twice after conversion."""

    balance = compute_credit_card_current_balance(
        currency="USD",
        ledger_balance=Decimal("-1033.00"),
        installment_outstanding_amount=Decimal("2066.00"),
    )

    assert balance == Decimal("-3099.00")


@pytest.mark.parametrize(
    ("currency", "ledger_balance", "outstanding", "expected"),
    [
        ("JPY", "-334", "667", "-1001"),
        ("KWD", "-0.334", "0.667", "-1.001"),
        ("CLF", "-0.3334", "0.6667", "-1.0001"),
    ],
)
def test_credit_card_exposure_uses_iso_currency_minor_units(
    currency: str,
    ledger_balance: str,
    outstanding: str,
    expected: str,
) -> None:
    assert compute_credit_card_current_balance(
        ledger_balance=Decimal(ledger_balance),
        installment_outstanding_amount=Decimal(outstanding),
        currency=currency,
    ) == Decimal(expected)


def test_compute_contractual_remaining_amount_for_active_plan() -> None:
    row = InstallmentModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="Kyoto/2026",
        total_amount=Decimal("7107.57"),
        original_amount=Decimal("6888.51"),
        currency="HKD",
        frequency="monthly",
        installments_total=6,
        installments_paid=1,
        installment_amount=Decimal("1184.57"),
        fee_total=Decimal("219.06"),
        fee_per_period=Decimal("36.51"),
        start_date=date(2026, 3, 16),
        next_due_date=date(2026, 4, 16),
        account_id=uuid.uuid4(),
        category_id=uuid.uuid4(),
        source_transaction_id=uuid.uuid4(),
        status="active",
        auto_post=True,
        exclude_from_budget=True,
        exclude_from_ei=True,
        notes=None,
    )

    assert compute_contractual_remaining_amount(row) == Decimal("5923.00")


def test_compute_contractual_remaining_amount_never_goes_negative() -> None:
    row = InstallmentModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="Settled",
        total_amount=Decimal("1000.00"),
        original_amount=Decimal("1000.00"),
        currency="HKD",
        frequency="monthly",
        installments_total=3,
        installments_paid=4,
        installment_amount=Decimal("333.33"),
        fee_total=Decimal("0"),
        fee_per_period=Decimal("0"),
        start_date=date(2026, 1, 1),
        next_due_date=None,
        account_id=uuid.uuid4(),
        category_id=None,
        source_transaction_id=None,
        status="completed",
        auto_post=False,
        exclude_from_budget=False,
        exclude_from_ei=False,
        notes=None,
    )

    assert compute_contractual_remaining_amount(row) == Decimal("0.00")


@pytest.mark.asyncio
async def test_historical_exposure_reconstructs_paid_count_from_payment_events() -> None:
    installment = InstallmentModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="Historical plan",
        total_amount=Decimal("1000.00"),
        original_amount=Decimal("1000.00"),
        currency="HKD",
        frequency="monthly",
        installments_total=4,
        installments_paid=3,
        installment_amount=Decimal("250.00"),
        fee_total=Decimal("0"),
        fee_per_period=Decimal("0"),
        start_date=date(2026, 1, 1),
        next_due_date=None,
        account_id=uuid.uuid4(),
        category_id=None,
        source_transaction_id=None,
        status="completed",
        auto_post=False,
        exclude_from_budget=False,
        exclude_from_ei=False,
        notes=None,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    payment_events = [
        SimpleNamespace(
            installment_id=installment.id,
            payment_number=2,
            payment_date=date(2026, 2, 1),
        ),
        SimpleNamespace(
            installment_id=installment.id,
            payment_number=3,
            payment_date=date(2026, 3, 1),
        ),
    ]

    class _Scalars:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return _Scalars(self._rows)

    class _Session:
        def __init__(self):
            self._results = iter(
                [_Result([installment]), _Result(payment_events)]
            )

        async def execute(self, _statement):
            return next(self._results)

    exposures = await load_active_installment_exposures(
        session=_Session(),
        ledger_id=installment.ledger_id,
        account_ids={installment.account_id},
        as_of=date(2026, 2, 15),
    )

    assert len(exposures) == 1
    assert exposures[0].contractual_remaining_amount == Decimal("500.00")
