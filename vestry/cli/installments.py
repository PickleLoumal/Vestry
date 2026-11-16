"""
Installment CLI commands.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import typer

from vestry.application.services.installments import (
    InstallmentCommand,
    InstallmentLifecycle,
)
from vestry.cli._runner import (
    DATE_TYPE,
    echo_json,
    fail,
    parse_decimal,
    run,
)
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.market.engine import MarketDataEngine
from vestry.market.tools import MarketDataProvider

app = typer.Typer(help="Manage installments.")


def _repo(
    ledger_id: str | None,
    *,
    market_data_provider: MarketDataProvider,
) -> LedgerInstallmentRepository:
    return LedgerInstallmentRepository(
        ledger_id=ledger_id,
        market_data_provider=market_data_provider,
    )


@app.command("list")
def list_installments(
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
) -> None:
    """List installment plans."""
    try:
        echo_json(
            run(
                _repo(
                    ledger_id,
                    market_data_provider=MarketDataEngine(),
                ).list()
            )
        )
    except Exception as exc:
        fail("Failed to list installments.", details=str(exc))


@app.command("create")
def create_installment(
    name: str = typer.Option(..., "--name", help="Installment plan name."),
    amount_basis: str = typer.Option(
        ...,
        "--amount-basis",
        help=(
            "Meaning of --amount: repayment_total, repayment_per_period, "
            "principal_total, or principal_per_period."
        ),
    ),
    amount: str = typer.Option(..., "--amount", help="Authoritative user amount."),
    fee_basis: str = typer.Option(
        "none",
        "--fee-basis",
        help="Meaning of --fee-amount: none, total, or per_period.",
    ),
    fee_amount: str | None = typer.Option(
        None,
        "--fee-amount",
        help="The one fee amount described by --fee-basis.",
    ),
    installments_total: int = typer.Option(
        ...,
        "--installments-total",
        help="Contract tenor (3, 6, 12, or 24).",
    ),
    start_date: date = typer.Option(
        ...,
        "--start-date",
        click_type=DATE_TYPE,
        help="First contractual due date (YYYY-MM-DD).",
    ),
    account_id: str = typer.Option(..., "--account-id", help="Account ID."),
    idempotency_key: str = typer.Option(
        ...,
        "--idempotency-key",
        help="Stable 8-255 character request key for safe retries.",
    ),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    currency: str = typer.Option(..., "--currency", help="Currency code."),
    frequency: str = typer.Option(
        "monthly",
        "--frequency",
        help="Payment frequency: weekly, monthly, or yearly.",
    ),
    adjustment_date: date | None = typer.Option(
        None,
        "--adjustment-date",
        click_type=DATE_TYPE,
        help="Principal conversion date; defaults to the ledger business date.",
    ),
    first_payment_date: date | None = typer.Option(
        None,
        "--first-payment-date",
        click_type=DATE_TYPE,
        help="Optionally post payment 1 atomically on this date.",
    ),
    category_id: str | None = typer.Option(
        None, "--category-id", help="Optional category ID."
    ),
    source_transaction_id: str | None = typer.Option(
        None,
        "--source-transaction-id",
        help="Optional source purchase/statement transaction ID.",
    ),
    tag: list[str] | None = typer.Option(
        None,
        "--tag",
        help="Repeat for each installment tag.",
    ),
    auto_post: bool = typer.Option(
        False,
        "--auto-post/--no-auto-post",
        help="Enable deterministic due-payment posting.",
    ),
    exclude_from_budget: bool = typer.Option(
        False,
        "--exclude-from-budget/--include-in-budget",
    ),
    exclude_from_ei: bool = typer.Option(
        False,
        "--exclude-from-ei/--include-in-ei",
    ),
    notes: str | None = typer.Option(None, "--notes"),
) -> None:
    """Create one canonical installment contract."""
    amount_decimal = parse_decimal(amount, field_name="amount") or Decimal("0")
    parsed_fee = parse_decimal(fee_amount, field_name="fee_amount")
    if amount_decimal <= 0:
        fail("Amount must be greater than 0.")

    try:
        command = InstallmentCommand.from_mapping(
            {
                "name": name,
                "amount_basis": amount_basis,
                "amount": amount_decimal,
                "fee_basis": fee_basis,
                "fee_amount": parsed_fee,
                "currency": currency,
                "frequency": frequency,
                "installments_total": installments_total,
                "start_date": start_date,
                "adjustment_date": adjustment_date,
                "first_payment_date": first_payment_date,
                "account_id": account_id,
                "category_id": category_id,
                "source_transaction_id": source_transaction_id,
                "tags": tag or [],
                "auto_post": auto_post,
                "exclude_from_budget": exclude_from_budget,
                "exclude_from_ei": exclude_from_ei,
                "notes": notes,
                "idempotency_key": idempotency_key,
            }
        )
        market_data_provider = MarketDataEngine()
        created = run(
            InstallmentLifecycle(
                market_data_provider=market_data_provider,
                repository=_repo(
                    ledger_id,
                    market_data_provider=market_data_provider,
                ),
            ).create(command)
        )
        echo_json(created)
    except Exception as exc:
        fail("Failed to create installment.", details=str(exc))


@app.command("pay")
def pay_installment(
    installment_id: str = typer.Argument(..., help="Installment ID."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    payment_date: date | None = typer.Option(
        None, "--payment-date", click_type=DATE_TYPE, help="Payment date (YYYY-MM-DD)."
    ),
    expected_payment_number: int = typer.Option(
        ...,
        "--expected-payment-number",
        min=1,
        help="The next unpaid payment number; rejects stale clients.",
    ),
    idempotency_key: str = typer.Option(
        ...,
        "--idempotency-key",
        help="Stable 8-255 character request key for safe retries.",
    ),
) -> None:
    """Record one installment payment."""
    try:
        updated = run(
            _repo(
                ledger_id,
                market_data_provider=MarketDataEngine(),
            ).pay(
                installment_id=installment_id,
                expected_payment_number=expected_payment_number,
                idempotency_key=idempotency_key,
                payment_date=payment_date,
            )
        )
        if updated is None:
            fail("Installment not found or already fully paid.")
        echo_json(updated)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to pay installment.", details=str(exc))
