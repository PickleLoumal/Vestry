from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from vestry.ledger.business_date import ledger_business_date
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
    assert m.date == ledger_business_date()


def test_reconcile_request_accepts_an_explicit_transaction_date() -> None:
    request = TargetBalanceReconcileRequest(
        target_balance="2661.79",
        currency="CNY",
        expected_current_balance="2787.26",
        idempotency_key="abcd1234ef",
        date=date(2026, 7, 18),
    )

    assert request.date == date(2026, 7, 18)


def test_reconcile_request_parses_the_json_date_shape() -> None:
    request = TargetBalanceReconcileRequest.model_validate_json(
        '{"target_balance":"2661.79","currency":"CNY",'
        '"expected_current_balance":"2787.26","idempotency_key":"abcd1234ef",'
        '"date":"2026-07-18"}'
    )

    assert request.date == date(2026, 7, 18)


def test_reconcile_http_request_accepts_the_frontend_iso_date_shape() -> None:
    app = FastAPI()

    @app.post("/reconcile")
    async def reconcile(
        request: TargetBalanceReconcileRequest,
    ) -> dict[str, object]:
        return request.model_dump(mode="json")

    response = TestClient(app).post(
        "/reconcile",
        json={
            "target_balance": "0",
            "currency": "HKD",
            "expected_current_balance": "78888.00",
            "idempotency_key": "34e3e5e3-f155-4ad4-af41-77244b508a54",
            "date": "2026-07-29",
            "notes": None,
        },
    )

    assert response.status_code == 200
    assert response.json()["date"] == "2026-07-29"


@pytest.mark.parametrize(
    ("currency", "amount", "expected"),
    [
        ("JPY", "2662", "2662"),
        ("KWD", "2661.793", "2661.793"),
        ("CLF", "2661.7934", "2661.7934"),
    ],
)
def test_reconcile_request_preserves_supported_currency_precision(
    currency: str,
    amount: str,
    expected: str,
) -> None:
    request = TargetBalanceReconcileRequest(
        target_balance=amount,
        currency=currency.lower(),
        expected_current_balance=amount,
        idempotency_key="abcd1234ef",
    )

    assert request.currency == currency
    assert request.target_balance == expected
    assert request.expected_current_balance == expected


@pytest.mark.parametrize(
    ("currency", "amount"),
    [
        ("JPY", "2661.1"),
        ("CNY", "2661.791"),
        ("KWD", "2661.7934"),
        ("CLF", "2661.79345"),
    ],
)
def test_reconcile_request_rejects_precision_the_currency_cannot_represent(
    currency: str,
    amount: str,
) -> None:
    with pytest.raises(ValidationError, match="minor units"):
        TargetBalanceReconcileRequest(
            target_balance=amount,
            currency=currency,
            expected_current_balance="1",
            idempotency_key="abcd1234ef",
        )


def test_reconcile_request_rejects_unsupported_currency() -> None:
    with pytest.raises(ValidationError, match="Unsupported currency code"):
        TargetBalanceReconcileRequest(
            target_balance="1",
            currency="ZZZ",
            expected_current_balance="1",
            idempotency_key="abcd1234ef",
        )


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
