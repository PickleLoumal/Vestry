from __future__ import annotations

from decimal import Decimal

from vestry.ledger.repositories.analytics import _split_net_worth_balance


def test_split_net_worth_balance_for_asset_credit_balance() -> None:
    assets, liabilities = _split_net_worth_balance(
        account_type="asset",
        balance=Decimal("123.45"),
    )

    assert assets == Decimal("123.45")
    assert liabilities == Decimal("0")


def test_split_net_worth_balance_for_overdrawn_asset() -> None:
    assets, liabilities = _split_net_worth_balance(
        account_type="asset",
        balance=Decimal("-123.45"),
    )

    assert assets == Decimal("0")
    assert liabilities == Decimal("123.45")


def test_split_net_worth_balance_for_credit_card_liability() -> None:
    assets, liabilities = _split_net_worth_balance(
        account_type="liability",
        balance=Decimal("-5000"),
    )

    assert assets == Decimal("0")
    assert liabilities == Decimal("5000")


def test_split_net_worth_balance_for_positive_liability_credit_balance() -> None:
    assets, liabilities = _split_net_worth_balance(
        account_type="liability",
        balance=Decimal("200"),
    )

    assert assets == Decimal("200")
    assert liabilities == Decimal("0")
