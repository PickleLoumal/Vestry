from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.ledger.repositories.goal import LedgerGoalRepository


def test_goal_transfer_fee_is_one_complete_money_value() -> None:
    repo = LedgerGoalRepository()

    assert repo._validate_fx_fee_pair({}) == (Decimal("0"), None)
    assert repo._validate_fx_fee_pair(
        {"fx_fee_amount": "1.25", "fx_fee_currency": "hkd"}
    ) == (Decimal("1.25"), "HKD")
    with pytest.raises(ValueError, match="provided together"):
        repo._validate_fx_fee_pair({"fx_fee_amount": "1.25"})


def test_goal_transfer_fee_must_use_debited_currency() -> None:
    repo = LedgerGoalRepository()
    payload = {"fx_fee_amount": "1.25", "fx_fee_currency": "USD"}

    with pytest.raises(ValueError, match="Goal account currency"):
        repo._normalize_transfer_fee(
            payload,
            debit_currency="HKD",
            currency_error="FX fee must use the Goal account currency",
        )


def test_goal_transfer_fee_is_quantized_in_debited_currency() -> None:
    repo = LedgerGoalRepository()
    payload = {"fx_fee_amount": "1.25", "fx_fee_currency": "HKD"}

    result = repo._normalize_transfer_fee(
        payload,
        debit_currency="HKD",
        currency_error="wrong currency",
    )

    assert result == Decimal("1.25")
    assert payload == {"fx_fee_amount": Decimal("1.25"), "fx_fee_currency": "HKD"}
