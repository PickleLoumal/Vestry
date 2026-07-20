"""
Transaction CLI commands.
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
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.business_date import ledger_business_date

app = typer.Typer(help="Manage transactions.")


def _repo(ledger_id: str | None) -> LedgerTransactionRepository:
    return LedgerTransactionRepository(ledger_id=ledger_id)


def _map_request_type(tx_type: str) -> str:
    normalized = tx_type.lower().strip()
    mapping = {
        "expense": "withdrawal",
        "income": "deposit",
        "transfer": "transfer",
    }
    mapped = mapping.get(normalized)
    if mapped is None:
        fail("Transaction type must be one of: expense, income, transfer.")
    return mapped


@app.command("list")
def list_transactions(
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
    page: int = typer.Option(1, "--page", min=1, help="Page number."),
    limit: int = typer.Option(50, "--limit", min=1, help="Records per page."),
    start_date: date | None = typer.Option(None, "--start-date", click_type=DATE_TYPE, help="Start date (YYYY-MM-DD)."),
    end_date: date | None = typer.Option(None, "--end-date", click_type=DATE_TYPE, help="End date (YYYY-MM-DD)."),
) -> None:
    """List transactions with optional date filtering."""
    if (start_date is None) != (end_date is None):
        fail("Both --start-date and --end-date are required together.")

    repo = _repo(ledger_id)
    try:
        if start_date is not None and end_date is not None:
            items = run(repo.get_by_date_range(start_date=start_date, end_date=end_date))
            total = len(items)
            start_idx = (page - 1) * limit
            paged_items = items[start_idx : start_idx + limit]
            echo_json(
                {
                    "items": paged_items,
                    "total": total,
                    "page": page,
                    "limit": limit,
                    "start_date": start_date,
                    "end_date": end_date,
                }
            )
            return

        items, total = run(repo.get_page(page=page, limit=limit))
        echo_json({"items": items, "total": total, "page": page, "limit": limit})
    except Exception as exc:
        fail("Failed to list transactions.", details=str(exc))


@app.command("create")
def create_transaction(
    transaction_type: str = typer.Option(
        ..., "--type", help="Transaction type: expense, income, transfer."
    ),
    amount: str = typer.Option(..., "--amount", help="Transaction amount."),
    description: str = typer.Option(..., "--description", help="Transaction description."),
    source_account_id: str | None = typer.Option(
        None, "--source-account-id", help="Source account ID."
    ),
    destination_account_id: str | None = typer.Option(
        None, "--destination-account-id", help="Destination account ID."
    ),
    transaction_date: date | None = typer.Option(
        None, "--date", click_type=DATE_TYPE, help="Transaction date (YYYY-MM-DD). Defaults to today."
    ),
    category_name: str | None = typer.Option(
        None, "--category-name", help="Category name."
    ),
    tag: list[str] | None = typer.Option(None, "--tag", help="Repeatable tag."),
    notes: str | None = typer.Option(None, "--notes", help="Optional notes."),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
) -> None:
    """Create a transaction."""
    amount_decimal = parse_decimal(amount, field_name="amount") or Decimal("0")
    if amount_decimal <= 0:
        fail("Amount must be greater than 0.")

    mapped_type = _map_request_type(transaction_type)
    if mapped_type == "transfer":
        if source_account_id is None or destination_account_id is None:
            fail("Transfer requires both --source-account-id and --destination-account-id.")
    elif source_account_id is None and destination_account_id is None:
        fail(
            "Provide at least one of --source-account-id or --destination-account-id."
        )

    try:
        created = run(
            _repo(ledger_id).create_transaction(
                transaction_type=mapped_type,
                amount=amount_decimal,
                description=description,
                tx_date=transaction_date or ledger_business_date(),
                source_id=source_account_id,
                destination_id=destination_account_id,
                category_name=category_name,
                tags=tag,
                notes=notes,
            )
        )
        if created is None:
            fail("Transaction could not be created. Validate account/category inputs.")
        echo_json(created)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to create transaction.", details=str(exc))


@app.command("update")
def update_transaction(
    transaction_id: str = typer.Argument(..., help="Transaction ID."),
    transaction_type: str | None = typer.Option(
        None, "--type", help="Transaction type: expense, income, transfer."
    ),
    amount: str | None = typer.Option(None, "--amount", help="Updated amount."),
    description: str | None = typer.Option(
        None, "--description", help="Updated description."
    ),
    source_account_id: str | None = typer.Option(
        None, "--source-account-id", help="Updated source account ID."
    ),
    destination_account_id: str | None = typer.Option(
        None, "--destination-account-id", help="Updated destination account ID."
    ),
    transaction_date: date | None = typer.Option(
        None, "--date", click_type=DATE_TYPE, help="Updated date (YYYY-MM-DD)."
    ),
    category_name: str | None = typer.Option(
        None, "--category-name", help="Updated category name."
    ),
    tag: list[str] | None = typer.Option(None, "--tag", help="Updated repeatable tags."),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
) -> None:
    """Update a transaction."""
    if (
        transaction_type is None
        and amount is None
        and description is None
        and source_account_id is None
        and destination_account_id is None
        and transaction_date is None
        and category_name is None
        and tag is None
    ):
        fail("No update fields provided.")

    amount_decimal = parse_decimal(amount, field_name="amount")
    if amount_decimal is not None and amount_decimal <= 0:
        fail("Amount must be greater than 0.")

    mapped_type: str | None = None
    if transaction_type is not None:
        mapped_type = _map_request_type(transaction_type)

    try:
        updated = run(
            _repo(ledger_id).update_transaction(
                transaction_id=transaction_id,
                transaction_type=mapped_type,
                amount=amount_decimal,
                description=description,
                tx_date=transaction_date,
                source_id=source_account_id,
                destination_id=destination_account_id,
                category_name=category_name,
                tags=tag,
            )
        )
        if updated is None:
            fail("Transaction not found or update payload is invalid.")
        echo_json(updated)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to update transaction.", details=str(exc))


@app.command("delete")
def delete_transaction(
    transaction_id: str = typer.Argument(..., help="Transaction ID."),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
    yes: bool = typer.Option(
        False, "--yes", help="Skip confirmation prompt for delete."
    ),
) -> None:
    """Delete a transaction."""
    require_confirmation(yes=yes, action=f"Delete transaction {transaction_id}")

    try:
        deleted = run(_repo(ledger_id).delete_transaction(transaction_id))
        if not deleted:
            fail("Transaction not found.")
        echo_json({"success": True, "message": "Transaction deleted."})
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to delete transaction.", details=str(exc))
