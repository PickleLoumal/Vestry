"""
Vestry CLI entry point.
"""

from __future__ import annotations

import typer

from . import (
    accounts,
    budgets,
    categories,
    diag,
    installments,
    ledgers,
    subscriptions,
    transactions,
)

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="Vestry ledger CLI.",
)

app.add_typer(ledgers.app, name="ledger")
app.add_typer(accounts.app, name="account")
app.add_typer(categories.app, name="category")
app.add_typer(transactions.app, name="tx")
app.add_typer(budgets.app, name="budget")
app.add_typer(subscriptions.app, name="sub")
app.add_typer(installments.app, name="installment")
app.add_typer(diag.app, name="diag")


if __name__ == "__main__":
    app()
