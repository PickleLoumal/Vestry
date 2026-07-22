"""
Account CLI commands.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import typer

from vestry.cli._runner import (
    echo_json,
    fail,
    parse_decimal,
    require_confirmation,
    run,
)
from vestry.ledger.repositories.account import LedgerAccountRepository

app = typer.Typer(help="Manage ledger accounts.")


def _repo(ledger_id: str | None) -> LedgerAccountRepository:
    return LedgerAccountRepository(ledger_id=ledger_id)


def _load_reconcile_targets(
    target_file: Path,
) -> dict[str, tuple[Decimal, str]]:
    payload = json.loads(target_file.read_text(encoding="utf-8"))
    raw_targets = payload.get("targets") if isinstance(payload, dict) else None
    if not isinstance(raw_targets, list) or not raw_targets:
        raise ValueError("targets file must contain a non-empty targets list")

    targets: dict[str, tuple[Decimal, str]] = {}
    for raw_target in raw_targets:
        if not isinstance(raw_target, dict):
            raise ValueError("each target must be an object")
        account_id = str(UUID(str(raw_target.get("account_id"))))
        if account_id in targets:
            raise ValueError(f"duplicate target account: {account_id}")
        amount = Decimal(str(raw_target.get("amount")))
        currency = str(raw_target.get("currency") or "").strip().upper()
        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("currency must be a three-letter ISO code")
        targets[account_id] = (amount, currency)
    return targets


@app.command("list")
def list_accounts(
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    account_type: str | None = typer.Option(
        None, "--type", help="Optional account type filter."
    ),
) -> None:
    """List accounts."""
    try:
        echo_json(run(_repo(ledger_id).list_accounts(account_type=account_type)))
    except Exception as exc:
        fail("Failed to list accounts.", details=str(exc))


@app.command("create")
def create_account(
    name: str = typer.Option(..., "--name", help="Account name."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    account_type: str = typer.Option("asset", "--account-type", help="Account type."),
    currency_code: str = typer.Option(
        ..., "--currency-code", help="Account currency code."
    ),
    opening_balance: str = typer.Option(
        "0", "--opening-balance", help="Opening balance."
    ),
    include_net_worth: bool = typer.Option(
        True,
        "--include-net-worth/--no-include-net-worth",
        help="Include in net-worth calculation.",
    ),
    notes: str | None = typer.Option(None, "--notes", help="Optional notes."),
    display_order: int = typer.Option(0, "--display-order", help="Display order."),
) -> None:
    """Create an account."""
    opening_balance_decimal = parse_decimal(
        opening_balance, field_name="opening_balance"
    ) or Decimal("0")

    try:
        created = run(
            _repo(ledger_id).create_account(
                name=name,
                account_type=account_type,
                currency_code=currency_code,
                opening_balance=float(opening_balance_decimal),
                include_net_worth=include_net_worth,
                notes=notes,
                display_order=display_order,
            )
        )
        echo_json(created)
    except Exception as exc:
        fail("Failed to create account.", details=str(exc))


@app.command("get")
def get_account(
    account_id: str = typer.Argument(..., help="Account ID."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
) -> None:
    """Get one account by ID."""
    try:
        account = run(_repo(ledger_id).get_account_by_id(account_id))
        if account is None:
            fail("Account not found.")
        echo_json(account)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to fetch account.", details=str(exc))


@app.command("update")
def update_account(
    account_id: str = typer.Argument(..., help="Account ID."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    name: str | None = typer.Option(None, "--name", help="New account name."),
    currency_code: str | None = typer.Option(
        None, "--currency-code", help="New currency code."
    ),
    account_type: str | None = typer.Option(
        None, "--account-type", help="New primary account type."
    ),
    include_net_worth: bool | None = typer.Option(
        None,
        "--include-net-worth/--no-include-net-worth",
        help="Toggle net-worth inclusion.",
    ),
    notes: str | None = typer.Option(None, "--notes", help="New notes."),
) -> None:
    """Update account fields."""
    if (
        name is None
        and currency_code is None
        and account_type is None
        and include_net_worth is None
        and notes is None
    ):
        fail("No update fields provided.")

    try:
        updated = run(
            _repo(ledger_id).update_account(
                account_id=account_id,
                name=name,
                currency_code=currency_code,
                account_type=account_type,
                include_net_worth=include_net_worth,
                notes=notes,
            )
        )
        if updated is None:
            fail("Account not found.")
        echo_json(updated)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to update account.", details=str(exc))


@app.command("reconcile-opening")
def reconcile_opening(
    owner_user_id: str = typer.Option(
        ...,
        "--owner-user-id",
        help="Owner user ID for the target ledger.",
    ),
    ledger_id: str = typer.Option(
        ...,
        "--ledger-id",
        help="Exact ledger ID to reconcile.",
    ),
    targets_file: Path = typer.Option(
        ...,
        "--targets-file",
        exists=True,
        dir_okay=False,
        readable=True,
        help="JSON file containing explicit account_id, amount, and currency targets.",
    ),
) -> None:
    """Reconcile explicitly selected accounts in one owned ledger."""
    try:
        from vestry.ledger.reconcile import reconcile_opening_balances

        targets = _load_reconcile_targets(targets_file)
        result = run(
            reconcile_opening_balances(
                targets,
                owner_user_id=owner_user_id,
                ledger_id=ledger_id,
            )
        )
        echo_json(result)
    except Exception as exc:
        fail("Reconcile failed.", details=str(exc))


@app.command("delete")
def delete_account(
    account_id: str = typer.Argument(..., help="Account ID."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    yes: bool = typer.Option(
        False, "--yes", help="Skip confirmation prompt for delete."
    ),
) -> None:
    """Delete an account."""
    require_confirmation(yes=yes, action=f"Delete account {account_id}")

    try:
        deleted = run(_repo(ledger_id).delete_account(account_id))
        if not deleted:
            fail("Account not found.")
        echo_json({"success": True, "message": "Account deleted."})
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to delete account.", details=str(exc))
