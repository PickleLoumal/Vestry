from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from vestry.application.services.installment_policy import (
    InstallmentAmountBasis,
    InstallmentFeeBasis,
    derive_fee_inputs,
    derive_first_due_date,
    normalize_installment_terms,
    resolve_installment_payment,
    validate_installment_contract,
)


@pytest.mark.parametrize(
    ("next_due", "frequency", "paid", "expected"),
    [
        (date(2026, 4, 30), "monthly", 3, date(2026, 1, 31)),
        (date(2028, 2, 29), "yearly", 2, date(2026, 2, 28)),
        (date(2026, 4, 22), "weekly", 3, date(2026, 4, 1)),
        (date(2026, 4, 15), "monthly", 0, date(2026, 4, 15)),
    ],
)
def test_derive_first_due_date_reconstructs_original_anchor(
    next_due: date,
    frequency: str,
    paid: int,
    expected: date,
) -> None:
    assert (
        derive_first_due_date(
            next_due_date=next_due,
            frequency=frequency,
            installments_paid=paid,
        )
        == expected
    )


def test_derive_fee_inputs_accepts_one_cent_rounding_difference() -> None:
    fee_total, fee_per_period = derive_fee_inputs(
        currency="USD",
        installments_total=6,
        fee_total=Decimal("49.79"),
        fee_per_period=Decimal("8.30"),
    )

    assert fee_total == Decimal("49.79")
    assert fee_per_period == Decimal("8.30")


def test_derive_fee_inputs_rejects_fee_difference_above_tolerance() -> None:
    with pytest.raises(ValueError, match=r"differ by more than 0\.01"):
        derive_fee_inputs(
            currency="USD",
            installments_total=6,
            fee_total=Decimal("49.79"),
            fee_per_period=Decimal("8.31"),
        )


@pytest.mark.parametrize(
    ("fee_total", "fee_per_period", "message"),
    [
        (Decimal("-0.01"), None, "fee_total must be non-negative"),
        (None, Decimal("-0.01"), "fee_per_period must be non-negative"),
        (
            Decimal("49.79"),
            Decimal("-0.01"),
            "fee_per_period must be non-negative",
        ),
    ],
)
def test_derive_fee_inputs_rejects_negative_fees(
    fee_total: Decimal | None,
    fee_per_period: Decimal | None,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        derive_fee_inputs(
            currency="USD",
            installments_total=6,
            fee_total=fee_total,
            fee_per_period=fee_per_period,
        )


def test_contract_total_must_equal_principal_plus_fee() -> None:
    validated = validate_installment_contract(
        currency="USD",
        installments_total=3,
        total_amount=Decimal("3099.00"),
        original_amount=Decimal("3000.00"),
        installment_amount=Decimal("1033.00"),
        fee_total=Decimal("99.00"),
        fee_per_period=Decimal("33.00"),
    )

    assert validated.total_amount == Decimal("3099.00")
    assert validated.original_amount == Decimal("3000.00")

    with pytest.raises(
        ValueError,
        match="total_amount must equal original_amount plus fee_total",
    ):
        validate_installment_contract(
            currency="USD",
            installments_total=3,
            total_amount=Decimal("3000.00"),
            original_amount=Decimal("3000.00"),
            installment_amount=Decimal("1033.00"),
            fee_total=Decimal("99.00"),
            fee_per_period=Decimal("33.00"),
        )


def test_contract_derives_principal_when_only_total_and_fee_are_known() -> None:
    validated = validate_installment_contract(
        currency="USD",
        installments_total=3,
        total_amount=Decimal("3099.00"),
        original_amount=None,
        installment_amount=Decimal("1033.00"),
        fee_total=Decimal("99.00"),
        fee_per_period=Decimal("33.00"),
    )

    assert validated.original_amount == Decimal("3000.00")


@pytest.mark.parametrize(
    (
        "amount_basis",
        "amount",
        "fee_basis",
        "fee_amount",
        "expected_total",
        "expected_principal",
        "expected_regular",
    ),
    [
        (
            InstallmentAmountBasis.REPAYMENT_TOTAL,
            "2963.80",
            InstallmentFeeBasis.PER_PERIOD,
            "8.30",
            "2963.80",
            "2914.00",
            "493.97",
        ),
        (
            InstallmentAmountBasis.REPAYMENT_PER_PERIOD,
            "493.97",
            InstallmentFeeBasis.PER_PERIOD,
            "8.30",
            "2963.82",
            "2914.02",
            "493.97",
        ),
        (
            InstallmentAmountBasis.PRINCIPAL_TOTAL,
            "2963.80",
            InstallmentFeeBasis.PER_PERIOD,
            "8.30",
            "3013.60",
            "2963.80",
            "502.27",
        ),
        (
            InstallmentAmountBasis.PRINCIPAL_PER_PERIOD,
            "485.67",
            InstallmentFeeBasis.PER_PERIOD,
            "8.30",
            "2963.82",
            "2914.02",
            "493.97",
        ),
        (
            InstallmentAmountBasis.PRINCIPAL_PER_PERIOD,
            "485.67",
            InstallmentFeeBasis.TOTAL,
            "49.79",
            "2963.81",
            "2914.02",
            "493.96",
        ),
    ],
)
def test_terms_normalization_supports_each_user_amount_contract(
    amount_basis: InstallmentAmountBasis,
    amount: str,
    fee_basis: InstallmentFeeBasis,
    fee_amount: str,
    expected_total: str,
    expected_principal: str,
    expected_regular: str,
) -> None:
    contract = normalize_installment_terms(
        amount_basis=amount_basis,
        amount=Decimal(amount),
        currency="HKD",
        installments_total=6,
        fee_basis=fee_basis,
        fee_amount=Decimal(fee_amount),
    )

    assert contract.total_amount == Decimal(expected_total)
    assert contract.original_amount == Decimal(expected_principal)
    assert contract.installment_amount == Decimal(expected_regular)


def test_terms_normalization_rejects_conflicting_regular_payment() -> None:
    with pytest.raises(
        ValueError,
        match="regular_payment_amount conflicts with the normalized contract",
    ):
        normalize_installment_terms(
            amount_basis=InstallmentAmountBasis.REPAYMENT_TOTAL,
            amount=Decimal("2963.80"),
            currency="HKD",
            installments_total=6,
            fee_basis=InstallmentFeeBasis.PER_PERIOD,
            fee_amount=Decimal("8.30"),
            regular_payment_amount=Decimal("502.27"),
        )


def test_payment_split_keeps_principal_and_fee_separate_through_last_period() -> None:
    payments = [
        resolve_installment_payment(
            currency="USD",
            total_amount=Decimal("3013.59"),
            regular_amount=Decimal("502.27"),
            installments_total=6,
            payment_number=payment_number,
            fee_total=Decimal("49.79"),
            fee_per_period=Decimal("8.30"),
        )
        for payment_number in range(1, 7)
    ]

    assert sum((item.total for item in payments), Decimal("0")) == Decimal("3013.59")
    assert sum((item.principal for item in payments), Decimal("0")) == Decimal(
        "2963.80"
    )
    assert sum((item.fee for item in payments), Decimal("0")) == Decimal("49.79")
    assert payments[-1].total == Decimal("502.24")
    assert payments[-1].fee == Decimal("8.29")


@pytest.mark.parametrize(
    (
        "currency",
        "total",
        "principal",
        "fee_total",
        "regular",
        "expected_last",
        "expected_last_fee",
    ),
    [
        ("JPY", "1001", "1000", "1", "334", "333", "1"),
        ("KWD", "1.001", "1.000", "0.001", "0.334", "0.333", "0.001"),
        (
            "CLF",
            "1.0001",
            "1.0000",
            "0.0001",
            "0.3334",
            "0.3333",
            "0.0001",
        ),
    ],
)
def test_contract_and_payment_allocation_use_iso_currency_minor_units(
    currency: str,
    total: str,
    principal: str,
    fee_total: str,
    regular: str,
    expected_last: str,
    expected_last_fee: str,
) -> None:
    validated = validate_installment_contract(
        installments_total=3,
        total_amount=Decimal(total),
        original_amount=Decimal(principal),
        installment_amount=Decimal(regular),
        fee_total=Decimal(fee_total),
        fee_per_period=None,
        currency=currency,
    )
    payments = [
        resolve_installment_payment(
            total_amount=validated.total_amount,
            regular_amount=validated.installment_amount,
            installments_total=3,
            payment_number=payment_number,
            fee_total=validated.fee_total,
            fee_per_period=validated.fee_per_period,
            currency=currency,
        )
        for payment_number in range(1, 4)
    ]

    assert payments[-1].total == Decimal(expected_last)
    assert payments[-1].fee == Decimal(expected_last_fee)
    assert sum((payment.total for payment in payments), Decimal("0")) == Decimal(total)
    assert sum((payment.principal for payment in payments), Decimal("0")) == Decimal(
        principal
    )
