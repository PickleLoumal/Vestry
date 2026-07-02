from __future__ import annotations

import pytest
from pydantic import ValidationError

from vestry.presentation.schemas.reconciliations import TargetBalanceReconcileRequest


def test_reconcile_request_accepts_decimal_strings() -> None:
    m = TargetBalanceReconcileRequest(
        target_balance="2661.79",
        currency="CNY",
        expected_current_balance="2,787.26",
        idempotency_key="abcd1234ef",
    )
    assert m.target_balance == "2661.79"
    assert m.expected_current_balance == "2787.26"


def test_reconcile_request_rejects_float_json_shape() -> None:
    with pytest.raises(ValidationError):
        TargetBalanceReconcileRequest(
            target_balance=2661.79,  # type: ignore[arg-type]
            currency="CNY",
            expected_current_balance="2787.26",
            idempotency_key="abcd1234ef",
        )


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "-Infinity", "1e999999"])
def test_reconcile_request_rejects_non_finite_or_unquantizable_amounts(
    amount: str,
) -> None:
    with pytest.raises(ValidationError):
        TargetBalanceReconcileRequest(
            target_balance=amount,
            currency="CNY",
            expected_current_balance="2787.26",
            idempotency_key="abcd1234ef",
        )
