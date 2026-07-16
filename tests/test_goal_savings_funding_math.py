from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.application.services.goal_funding_math import (
    allocate_proportional_release,
)


def test_proportional_release_preserves_source_shares() -> None:
    allocation = allocate_proportional_release(
        {
            "account-a": Decimal("60.00"),
            "account-b": Decimal("40.00"),
        },
        Decimal("25.00"),
    )

    assert allocation == {
        "account-a": Decimal("15.00"),
        "account-b": Decimal("10.00"),
    }


def test_proportional_release_assigns_rounding_cent_by_largest_remainder() -> None:
    allocation = allocate_proportional_release(
        {
            "account-a": Decimal("10.00"),
            "account-b": Decimal("20.00"),
        },
        Decimal("10.00"),
    )

    assert allocation == {
        "account-a": Decimal("3.33"),
        "account-b": Decimal("6.67"),
    }
    assert sum(allocation.values()) == Decimal("10.00")


def test_proportional_release_breaks_equal_remainders_by_source_id() -> None:
    allocation = allocate_proportional_release(
        {
            "account-c": Decimal("1.00"),
            "account-a": Decimal("1.00"),
            "account-b": Decimal("1.00"),
        },
        Decimal("1.00"),
    )

    assert allocation == {
        "account-a": Decimal("0.34"),
        "account-b": Decimal("0.33"),
        "account-c": Decimal("0.33"),
    }


@pytest.mark.parametrize(
    ("quantum", "source_balances", "release_amount", "expected"),
    [
        (
            Decimal("1"),
            {"account-a": Decimal("1"), "account-b": Decimal("2")},
            Decimal("2"),
            {"account-a": Decimal("1"), "account-b": Decimal("1")},
        ),
        (
            Decimal("0.001"),
            {"account-a": Decimal("1.000"), "account-b": Decimal("2.000")},
            Decimal("1.000"),
            {"account-a": Decimal("0.333"), "account-b": Decimal("0.667")},
        ),
        (
            Decimal("0.0001"),
            {"account-a": Decimal("1.0000"), "account-b": Decimal("2.0000")},
            Decimal("1.0000"),
            {"account-a": Decimal("0.3333"), "account-b": Decimal("0.6667")},
        ),
    ],
)
def test_proportional_release_respects_currency_quantum(
    quantum: Decimal,
    source_balances: dict[str, Decimal],
    release_amount: Decimal,
    expected: dict[str, Decimal],
) -> None:
    allocation = allocate_proportional_release(
        source_balances,
        release_amount,
        quantum=quantum,
    )

    assert allocation == expected
    assert sum(allocation.values()) == release_amount


def test_proportional_release_rejects_amount_above_provenance_balance() -> None:
    with pytest.raises(ValueError, match="exceeds total source balance"):
        allocate_proportional_release(
            {"account-a": Decimal("9.99")},
            Decimal("10.00"),
        )


@pytest.mark.parametrize(
    ("source_balances", "release_amount", "message"),
    [
        ({"account-a": Decimal("-0.01")}, Decimal("0.01"), "non-negative"),
        ({"account-a": Decimal("1.00")}, Decimal("0.00"), "positive"),
        ({"account-a": Decimal("1.001")}, Decimal("0.01"), "currency precision"),
        ({"account-a": Decimal("1.00")}, Decimal("0.001"), "currency precision"),
    ],
)
def test_proportional_release_rejects_invalid_money_inputs(
    source_balances: dict[str, Decimal],
    release_amount: Decimal,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        allocate_proportional_release(source_balances, release_amount)
