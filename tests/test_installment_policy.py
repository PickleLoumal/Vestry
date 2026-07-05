from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.application.services.installment_policy import derive_fee_inputs


def test_derive_fee_inputs_accepts_one_cent_rounding_difference() -> None:
    fee_total, fee_per_period = derive_fee_inputs(
        installments_total=6,
        fee_total=Decimal("49.79"),
        fee_per_period=Decimal("8.30"),
    )

    assert fee_total == Decimal("49.79")
    assert fee_per_period == Decimal("8.30")


def test_derive_fee_inputs_rejects_fee_difference_above_tolerance() -> None:
    with pytest.raises(ValueError, match=r"differ by more than 0\.01"):
        derive_fee_inputs(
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
            installments_total=6,
            fee_total=fee_total,
            fee_per_period=fee_per_period,
        )
