"""
Ledger CLI commands.
"""

from __future__ import annotations

import typer

from vestry.cli._runner import echo_json, fail, run
from vestry.ledger.repositories.ledger import LedgerRepository

app = typer.Typer(help="Manage ledgers.")


@app.command("list")
def list_ledgers() -> None:
    """List all ledgers."""
    try:
        echo_json(run(LedgerRepository().list_ledgers()))
    except Exception as exc:
        fail("Failed to list ledgers.", details=str(exc))


@app.command("get")
def get_ledger(
    ledger_id: str = typer.Argument(..., help="Ledger ID."),
) -> None:
    """Get one ledger by ID."""
    try:
        item = run(LedgerRepository().get_ledger(ledger_id))
        if item is None:
            fail("Ledger not found.")
        echo_json(item)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to fetch ledger.", details=str(exc))


@app.command("update")
def update_ledger(
    ledger_id: str = typer.Argument(..., help="Ledger ID."),
    name: str | None = typer.Option(None, "--name", help="New ledger name."),
    reporting_currency: str | None = typer.Option(
        None, "--reporting-currency", help="New three-letter reporting currency."
    ),
) -> None:
    """Update ledger fields."""
    if name is None and reporting_currency is None:
        fail("No update fields provided.")

    try:
        updated = run(
            LedgerRepository().update_ledger(
                ledger_id=ledger_id,
                name=name,
                reporting_currency=reporting_currency,
            )
        )
        if updated is None:
            fail("Ledger not found.")
        echo_json(updated)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to update ledger.", details=str(exc))
