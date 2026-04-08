"""
Piggy bank CLI commands.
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
from vestry.ledger.repositories.piggy_bank import LedgerPiggyBankRepository

app = typer.Typer(help="Manage piggy banks.")


def _repo(ledger_id: str | None) -> LedgerPiggyBankRepository:
    return LedgerPiggyBankRepository(ledger_id=ledger_id)


@app.command("list")
def list_piggy_banks(
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
    account_id: str | None = typer.Option(
        None, "--account-id", help="Optional account filter."
    ),
) -> None:
    """List piggy banks."""
    repo = _repo(ledger_id)
    try:
        if account_id is not None:
            echo_json(run(repo.get_by_account(account_id)))
            return
        echo_json(run(repo.get_all()))
    except Exception as exc:
        fail("Failed to list piggy banks.", details=str(exc))


@app.command("create")
def create_piggy_bank(
    name: str = typer.Option(..., "--name", help="Piggy bank name."),
    account_id: str | None = typer.Option(
        None, "--account-id", help="Single linked account ID (legacy)."
    ),
    account_ids: str | None = typer.Option(
        None,
        "--account-ids",
        help="Comma-separated asset account UUIDs (same currency). Overrides --account-id when set.",
    ),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
    target_amount: str | None = typer.Option(
        None, "--target-amount", help="Optional target amount."
    ),
    current_amount: str | None = typer.Option(
        None, "--current-amount", help="Optional initial amount."
    ),
    start_date: date | None = typer.Option(None, "--start-date", click_type=DATE_TYPE, help="Optional start date (YYYY-MM-DD)."),
    target_date: date | None = typer.Option(None, "--target-date", click_type=DATE_TYPE, help="Optional target date (YYYY-MM-DD)."),
    notes: str | None = typer.Option(None, "--notes", help="Optional notes."),
    object_group_title: str | None = typer.Option(
        None, "--group-title", help="Optional group title."
    ),
) -> None:
    """Create a piggy bank."""
    target_amount_decimal = parse_decimal(target_amount, field_name="target_amount")
    current_amount_decimal = parse_decimal(current_amount, field_name="current_amount")
    if target_amount_decimal is not None and target_amount_decimal < 0:
        fail("Target amount cannot be negative.")
    if current_amount_decimal is not None and current_amount_decimal < 0:
        fail("Current amount cannot be negative.")

    id_list: list[str] = []
    if account_ids:
        id_list.extend(x.strip() for x in account_ids.split(",") if x.strip())
    if account_id:
        if account_id.strip() not in id_list:
            id_list.insert(0, account_id.strip())
    if not id_list:
        fail("Provide --account-id and/or --account-ids.")

    try:
        created = run(
            _repo(ledger_id).create(
                name=name,
                account_ids=id_list,
                target_amount=target_amount_decimal,
                current_amount=current_amount_decimal,
                start_date=start_date,
                target_date=target_date,
                notes=notes,
                object_group_title=object_group_title,
            )
        )
        if created is None:
            fail("Piggy bank could not be created. Validate account and ledger IDs.")
        echo_json(created)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to create piggy bank.", details=str(exc))


@app.command("deposit")
def deposit_to_piggy_bank(
    piggy_bank_id: str = typer.Argument(..., help="Piggy bank ID."),
    amount: str = typer.Option(..., "--amount", help="Deposit amount."),
    from_account_id: str = typer.Option(
        ...,
        "--from-account-id",
        help="Asset account debited (funding source).",
    ),
    to_account_id: str = typer.Option(
        ...,
        "--to-account-id",
        help="Linked asset account that receives the deposit.",
    ),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
) -> None:
    """Deposit into a goal: books a ledger transfer into a linked account."""
    amount_decimal = parse_decimal(amount, field_name="amount") or Decimal("0")
    if amount_decimal <= 0:
        fail("Amount must be greater than 0.")

    try:
        updated = run(
            _repo(ledger_id).add_money(
                piggy_bank_id,
                amount_decimal,
                from_account_id=from_account_id,
                to_account_id=to_account_id,
            )
        )
        if updated is None:
            fail("Piggy bank not found.")
        echo_json(updated)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to deposit money.", details=str(exc))


@app.command("withdraw")
def withdraw_from_piggy_bank(
    piggy_bank_id: str = typer.Argument(..., help="Piggy bank ID."),
    amount: str = typer.Option(..., "--amount", help="Withdrawal amount."),
    from_account_id: str = typer.Option(
        ...,
        "--from-account-id",
        help="Linked asset account debited.",
    ),
    to_account_id: str = typer.Option(
        ...,
        "--to-account-id",
        help="Asset account that receives the withdrawal.",
    ),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
) -> None:
    """Withdraw from a goal: books a transfer out of a linked account."""
    amount_decimal = parse_decimal(amount, field_name="amount") or Decimal("0")
    if amount_decimal <= 0:
        fail("Amount must be greater than 0.")

    try:
        updated = run(
            _repo(ledger_id).remove_money(
                piggy_bank_id,
                amount_decimal,
                from_account_id=from_account_id,
                to_account_id=to_account_id,
            )
        )
        if updated is None:
            fail("Piggy bank not found.")
        echo_json(updated)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to withdraw money.", details=str(exc))


@app.command("delete")
def delete_piggy_bank(
    piggy_bank_id: str = typer.Argument(..., help="Piggy bank ID."),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
    yes: bool = typer.Option(
        False, "--yes", help="Skip confirmation prompt for delete."
    ),
) -> None:
    """Delete a piggy bank."""
    require_confirmation(yes=yes, action=f"Delete piggy bank {piggy_bank_id}")

    try:
        deleted = run(_repo(ledger_id).delete(piggy_bank_id))
        if not deleted:
            fail("Piggy bank not found.")
        echo_json({"success": True, "message": "Piggy bank deleted."})
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to delete piggy bank.", details=str(exc))
