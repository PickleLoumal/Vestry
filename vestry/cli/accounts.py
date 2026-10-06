"""
Account CLI commands.
"""

from __future__ import annotations

from decimal import Decimal

import typer

from vestry.cli._runner import (
    echo_json,
    fail,
    parse_decimal,
    require_confirmation,
    run,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.market.engine import MarketDataEngine
from vestry.market.tools import MarketDataProvider

app = typer.Typer(help="Manage ledger accounts.")


def _repo(
    ledger_id: str | None,
    *,
    market_data_provider: MarketDataProvider,
) -> LedgerAccountRepository:
    return LedgerAccountRepository(
        ledger_id=ledger_id,
        market_data_provider=market_data_provider,
    )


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
        echo_json(
            run(
                _repo(
                    ledger_id,
                    market_data_provider=MarketDataEngine(),
                ).list_accounts(account_type=account_type)
            )
        )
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
            _repo(
                ledger_id,
                market_data_provider=MarketDataEngine(),
            ).create_account(
                name=name,
                account_type=account_type,
                currency_code=currency_code,
                opening_balance=opening_balance_decimal,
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
        account = run(
            _repo(
                ledger_id,
                market_data_provider=MarketDataEngine(),
            ).get_account_by_id(account_id)
        )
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
            _repo(
                ledger_id,
                market_data_provider=MarketDataEngine(),
            ).update_account(
                account_id=account_id,
                name=name,
                currency_code=currency_code,
                account_type=account_type,
                include_net_worth=include_net_worth,
                **({"notes": notes} if notes is not None else {}),
            )
        )
        if updated is None:
            fail("Account not found.")
        echo_json(updated)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to update account.", details=str(exc))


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
        deleted = run(
            _repo(
                ledger_id,
                market_data_provider=MarketDataEngine(),
            ).delete_account(account_id)
        )
        if not deleted:
            fail("Account not found.")
        echo_json({"success": True, "message": "Account deleted."})
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to delete account.", details=str(exc))
