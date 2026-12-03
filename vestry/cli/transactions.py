"""
Transaction CLI commands.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import typer

from vestry.application.services.transaction_semantics import (
    require_bookkeeping_classification,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.cli._runner import (
    DATE_TYPE,
    echo_json,
    fail,
    parse_decimal,
    require_confirmation,
    run,
)
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    normalize_transaction_tags_for_write,
)
from vestry.market.engine import MarketDataEngine
from vestry.market.tools import MarketDataProvider

app = typer.Typer(help="Manage transactions.")


def _repo(
    ledger_id: str | None,
    *,
    market_data_provider: MarketDataProvider,
) -> LedgerTransactionRepository:
    return LedgerTransactionRepository(
        ledger_id=ledger_id,
        market_data_provider=market_data_provider,
    )


def _map_request_type(tx_type: str) -> str:
    normalized = tx_type.lower().strip()
    mapping = {
        "expense": "expense",
        "income": "income",
        "transfer": "transfer",
    }
    mapped = mapping.get(normalized)
    if mapped is None:
        fail("Transaction type must be one of: expense, income, transfer.")
    return mapped


@app.command("list")
def list_transactions(
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    page: int = typer.Option(1, "--page", min=1, help="Page number."),
    limit: int = typer.Option(50, "--limit", min=1, help="Records per page."),
    start_date: date | None = typer.Option(
        None, "--start-date", click_type=DATE_TYPE, help="Start date (YYYY-MM-DD)."
    ),
    end_date: date | None = typer.Option(
        None, "--end-date", click_type=DATE_TYPE, help="End date (YYYY-MM-DD)."
    ),
) -> None:
    """List transactions with optional date filtering."""
    if (start_date is None) != (end_date is None):
        fail("Both --start-date and --end-date are required together.")

    repo = _repo(ledger_id, market_data_provider=MarketDataEngine())
    try:
        if start_date is not None and end_date is not None:
            items = run(
                repo.get_by_date_range(start_date=start_date, end_date=end_date)
            )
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
    description: str = typer.Option(
        ..., "--description", help="Transaction description."
    ),
    source_account_id: str | None = typer.Option(
        None, "--source-account-id", help="Source account ID."
    ),
    destination_account_id: str | None = typer.Option(
        None, "--destination-account-id", help="Destination account ID."
    ),
    transaction_date: date | None = typer.Option(
        None,
        "--date",
        click_type=DATE_TYPE,
        help="Transaction date (YYYY-MM-DD). Defaults to today.",
    ),
    category_id: str | None = typer.Option(
        None, "--category-id", help="Required for expenses and income."
    ),
    tag: list[str] | None = typer.Option(
        None,
        "--tag",
        help=f"Expenses require one of {', '.join(CANONICAL_LEDGER_TAGS)}. Repeat for additional labels.",
    ),
    notes: str | None = typer.Option(None, "--notes", help="Optional notes."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
) -> None:
    """Create a transaction."""
    amount_decimal = parse_decimal(amount, field_name="amount") or Decimal("0")
    if amount_decimal <= 0:
        fail("Amount must be greater than 0.")

    mapped_type = _map_request_type(transaction_type)
    if mapped_type == "transfer":
        if source_account_id is None or destination_account_id is None:
            fail(
                "Transfer requires both --source-account-id and "
                "--destination-account-id."
            )
    elif source_account_id is None and destination_account_id is None:
        fail("Provide at least one of --source-account-id or --destination-account-id.")

    try:
        tx_date = transaction_date or ledger_business_date()
        payload = {
            "type": mapped_type,
            "amount": amount_decimal,
            "description": description or notes or "",
            "date": tx_date.isoformat(),
            "source_account_id": source_account_id,
            "destination_account_id": destination_account_id,
            "category_id": category_id,
            "tags": normalize_transaction_tags_for_write(tag or []),
        }
        require_bookkeeping_classification(payload)
        created = run(
            LedgerTransactionModule(
                ledger_id, market_data_provider=MarketDataEngine()
            ).create(payload)
        )
        if not created.get("success") or created.get("transaction") is None:
            fail("Transaction could not be created. Validate account/category inputs.")
        echo_json(created["transaction"])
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
    category_id: str | None = typer.Option(
        None, "--category-id", help="Updated category ID."
    ),
    tag: list[str] | None = typer.Option(
        None, "--tag", help="Updated repeatable tags."
    ),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
) -> None:
    """Update a transaction."""
    if (
        transaction_type is None
        and amount is None
        and description is None
        and source_account_id is None
        and destination_account_id is None
        and transaction_date is None
        and category_id is None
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
        payload: dict[str, object] = {}
        if mapped_type is not None:
            payload["type"] = mapped_type
        if amount_decimal is not None:
            payload["amount"] = amount_decimal
        if description is not None:
            payload["description"] = description
        if transaction_date is not None:
            payload["date"] = transaction_date.isoformat()
            payload["transaction_date"] = transaction_date.isoformat()
        if source_account_id is not None:
            payload["source_account_id"] = source_account_id
        if destination_account_id is not None:
            payload["destination_account_id"] = destination_account_id
        if category_id is not None:
            payload["category_id"] = category_id
        if tag is not None:
            payload["tags"] = tag
        updated = run(
            LedgerTransactionModule(
                ledger_id,
                market_data_provider=MarketDataEngine(),
            ).revise(transaction_id, payload)
        )
        if not updated.get("success") or updated.get("transaction") is None:
            fail("Transaction not found or update payload is invalid.")
        echo_json(updated["transaction"])
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to update transaction.", details=str(exc))


@app.command("delete")
def delete_transaction(
    transaction_id: str = typer.Argument(..., help="Transaction ID."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    yes: bool = typer.Option(
        False, "--yes", help="Skip confirmation prompt for delete."
    ),
) -> None:
    """Delete a transaction."""
    require_confirmation(yes=yes, action=f"Delete transaction {transaction_id}")

    try:
        deleted = run(
            LedgerTransactionModule(
                ledger_id,
                market_data_provider=MarketDataEngine(),
            ).void(transaction_id)
        )
        if not deleted:
            fail("Transaction not found.")
        echo_json({"success": True, "message": "Transaction deleted."})
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to delete transaction.", details=str(exc))
