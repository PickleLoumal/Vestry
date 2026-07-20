"""
Installment CLI commands.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import typer

from vestry.cli._runner import (
    DATE_TYPE,
    echo_json,
    fail,
    parse_decimal,
    require_confirmation,
    run,
)
from vestry.ledger.repositories.installment import LedgerInstallmentRepository

app = typer.Typer(help="Manage installments.")


def _repo(ledger_id: str | None) -> LedgerInstallmentRepository:
    return LedgerInstallmentRepository(ledger_id=ledger_id)


@app.command("list")
def list_installments(
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
) -> None:
    """List installment plans."""
    try:
        echo_json(run(_repo(ledger_id).list()))
    except Exception as exc:
        fail("Failed to list installments.", details=str(exc))


@app.command("create")
def create_installment(
    name: str = typer.Option(..., "--name", help="Installment plan name."),
    total_amount: str = typer.Option(..., "--total-amount", help="Total amount."),
    installments_total: int = typer.Option(
        ..., "--installments-total", min=1, help="Total number of installments."
    ),
    installment_amount: str = typer.Option(
        ..., "--installment-amount", help="Per-installment amount."
    ),
    start_date: date = typer.Option(
        ..., "--start-date", click_type=DATE_TYPE, help="Start date (YYYY-MM-DD)."
    ),
    account_id: str = typer.Option(..., "--account-id", help="Account ID."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    currency: str = typer.Option(..., "--currency", help="Currency code."),
    next_due_date: date | None = typer.Option(
        None,
        "--next-due-date",
        click_type=DATE_TYPE,
        help="Next due date (YYYY-MM-DD).",
    ),
    category_id: str | None = typer.Option(
        None, "--category-id", help="Optional category ID."
    ),
) -> None:
    """Create an installment plan."""
    total_amount_decimal = parse_decimal(
        total_amount, field_name="total_amount"
    ) or Decimal("0")
    installment_amount_decimal = parse_decimal(
        installment_amount, field_name="installment_amount"
    ) or Decimal("0")
    if total_amount_decimal <= 0:
        fail("Total amount must be greater than 0.")
    if installment_amount_decimal <= 0:
        fail("Installment amount must be greater than 0.")

    try:
        created = run(
            _repo(ledger_id).create(
                name=name,
                total_amount=total_amount_decimal,
                currency=currency,
                installments_total=installments_total,
                installment_amount=installment_amount_decimal,
                start_date=start_date,
                next_due_date=next_due_date,
                account_id=account_id,
                category_id=category_id,
            )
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
    next_due_date: date | None = typer.Option(
        None,
        "--next-due-date",
        click_type=DATE_TYPE,
        help="Override next due date (YYYY-MM-DD).",
    ),
) -> None:
    """Record one installment payment."""
    try:
        updated = run(
            _repo(ledger_id).pay(
                installment_id=installment_id,
                payment_date=payment_date,
                next_due_date=next_due_date,
            )
        )
        if updated is None:
            fail("Installment not found or already fully paid.")
        echo_json(updated)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to pay installment.", details=str(exc))


@app.command("delete")
def delete_installment(
    installment_id: str = typer.Argument(..., help="Installment ID."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    yes: bool = typer.Option(
        False, "--yes", help="Skip confirmation prompt for delete."
    ),
) -> None:
    """Delete an installment plan."""
    require_confirmation(yes=yes, action=f"Delete installment {installment_id}")

    try:
        deleted = run(_repo(ledger_id).delete(installment_id))
        if not deleted:
            fail("Installment not found.")
        echo_json({"success": True, "message": "Installment deleted."})
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to delete installment.", details=str(exc))
