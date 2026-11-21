from __future__ import annotations

import json
from decimal import Decimal
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from vestry.cli import installments
from vestry.cli._runner import parse_decimal


@pytest.mark.parametrize("value", ["NaN", "sNaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize("field_name", ["amount", "fee_amount"])
def test_installment_cli_rejects_nonfinite_money_before_creation(
    monkeypatch, value: str, field_name: str
) -> None:
    create_command = Mock(wraps=installments.InstallmentCommand.from_mapping)
    monkeypatch.setattr(installments.InstallmentCommand, "from_mapping", create_command)
    market = Mock(side_effect=AssertionError("must reject before repository setup"))
    monkeypatch.setattr(installments, "MarketDataEngine", market)
    args = [
        "create",
        "--name",
        "Input validation",
        "--amount-basis",
        "principal_total",
        "--amount",
        value if field_name == "amount" else "1200.00",
        "--installments-total",
        "6",
        "--start-date",
        "2026-09-29",
        "--account-id",
        "account-test",
        "--idempotency-key",
        "installment-cli-test",
        "--currency",
        "HKD",
    ]
    if field_name == "fee_amount":
        args.extend(["--fee-basis", "total", "--fee-amount", value])

    result = CliRunner().invoke(installments.app, args)

    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert json.loads(result.output) == {
        "error": "Failed to create installment.",
        "details": "Money amount must be finite",
    }
    create_command.assert_called_once()
    market.assert_not_called()


@pytest.mark.parametrize(
    "value", ["0", "-12.50", "1e-8", "12345678901234567890.123456789"]
)
def test_parse_decimal_preserves_finite_values(value: str) -> None:
    result = parse_decimal(value, field_name="amount")

    assert result is not None
    assert result.as_tuple() == Decimal(value).as_tuple()


def test_parse_decimal_preserves_absent_optional_value() -> None:
    assert parse_decimal(None, field_name="fee_amount") is None
