from __future__ import annotations

from decimal import Decimal

from vestry.ledger.repositories.analytics import _split_net_worth_balance


def test_split_net_worth_balance_for_asset_credit_balance() -> None:
    assets, liabilities, kind = _split_net_worth_balance(
        account_type="asset",
        balance=Decimal("123.45"),
    )

    assert assets == Decimal("123.45")
    assert liabilities == Decimal("0")
    assert kind == "asset_balance"


def test_split_net_worth_balance_for_overdrawn_asset() -> None:
    assets, liabilities, kind = _split_net_worth_balance(
        account_type="asset",
        balance=Decimal("-123.45"),
    )

    assert assets == Decimal("0")
    assert liabilities == Decimal("123.45")
    assert kind == "overdraft_liability"


def test_split_net_worth_balance_for_credit_card_liability() -> None:
    assets, liabilities, kind = _split_net_worth_balance(
        account_type="liability",
        balance=Decimal("-5000"),
    )

    assert assets == Decimal("0")
    assert liabilities == Decimal("5000")
    assert kind == "liability_balance"


def test_split_net_worth_balance_for_positive_liability_credit_balance() -> None:
    assets, liabilities, kind = _split_net_worth_balance(
        account_type="liability",
        balance=Decimal("200"),
    )

    assert assets == Decimal("200")
    assert liabilities == Decimal("0")
    assert kind == "credit_balance_asset"


def test_credit_card_positive_balance_remains_asset_independent_of_statement() -> None:
    assets, liabilities, kind = _split_net_worth_balance(
        account_type="credit_card", balance=Decimal("300")
    )
    assert (assets, liabilities, kind) == (
        Decimal("300"), Decimal("0"), "credit_balance_asset"
    )
    assets, liabilities, kind = _split_net_worth_balance(
        account_type="credit_card", balance=Decimal("-300")
    )
    assert (assets, liabilities, kind) == (
        Decimal("0"), Decimal("300"), "card_debt"
    )


def test_zero_balance_has_no_asset_or_liability() -> None:
    assert _split_net_worth_balance(account_type="asset", balance=Decimal("0")) == (
        Decimal("0"), Decimal("0"), "zero_balance"
    )
