"""Regression assertions over the real-PostgreSQL ablation scenarios."""

import os
from decimal import Decimal

import pytest

from scripts.experiments.open_cycle_correction_ablation import run_case
from vestry.ledger.db import close_ledger_engine

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run open-cycle correction tests.",
)


@pytest.mark.parametrize("grace_window", [False, True])
@pytest.mark.parametrize(
    "currency,amount",
    [
        ("HKD", "800"),
        ("HKD", "1200"),
        ("JPY", "800"),
        ("JPY", "1200"),
        ("KWD", "800.123"),
        ("KWD", "1200.123"),
    ],
)
async def test_open_correction_refresh_carry_delete_and_retry(
    currency, amount, grace_window
):
    amount = Decimal(amount)
    try:
        result = await run_case(
            "current", amount, currency=currency, grace_window=grace_window,
            minimum_rule=None,
        )
        assert "error" not in result
        for phase in ("immediate", "refresh"):
            assert Decimal(result[phase]["remaining_due"]) == 0
            assert Decimal(result[phase]["signed_remainder"]) == 0
            assert Decimal(result[phase]["card_balance"]) == 0
            assert result[phase]["is_open"] == "True"
            assert result[phase]["is_confirmed"] == "False"
            assert result[phase]["source"] == "derived"
        later = result["later_purchase"]
        assert Decimal(later["new_charges"]) == 50
        assert Decimal(later["statement_credit_amount"]) == 0
        assert Decimal(later["remaining_due"]) == 50
        assert Decimal(later["signed_remainder"]) == 50
        assert Decimal(later["card_balance"]) == -50
        assert result["retry_same_transaction"]
        assert result["active_transactions_after_retry"] == 3
        assert Decimal(result["next_cycle_previous_balance"]) == 50
        for phase in ("delete_correction", "replay_after_delete"):
            assert Decimal(result[phase]["signed_remainder"]) == 1050 - amount
            assert Decimal(result[phase]["card_balance"]) == amount - 1050
        assert result["correction_status_after_replay"] == "voided"
        assert Decimal(result["funding_balance"]) == 5000 - amount
    finally:
        await close_ledger_engine()
