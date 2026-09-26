"""
Budget CLI commands.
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
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.market.engine import MarketDataEngine
from vestry.market.tools import MarketDataProvider

app = typer.Typer(help="Manage budgets.")

_VALID_LIST_PERIOD_TYPES = {"week", "month", "year"}
_VALID_COMPARISON_PERIOD_TYPES = {"day", "week", "month", "quarter", "year"}
_VALID_WRITABLE_PERIOD_TYPES = {"month"}


def _repo(
    ledger_id: str | None,
    *,
    market_data_provider: MarketDataProvider,
) -> LedgerBudgetRepository:
    return LedgerBudgetRepository(
        ledger_id=ledger_id,
        market_data_provider=market_data_provider,
    )


def _normalize_period_type(period_type: str, *, valid_values: set[str]) -> str:
    normalized = period_type.lower().strip()
    if normalized not in valid_values:
        fail(f"Period type must be one of: {', '.join(sorted(valid_values))}.")
    return normalized


@app.command("list")
def list_budgets(
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    period_type: str | None = typer.Option(
        None, "--period-type", help="Optional period filter: week|month|year."
    ),
) -> None:
    """List budgets."""
    normalized_period_type: str | None = None
    if period_type is not None:
        normalized_period_type = _normalize_period_type(
            period_type, valid_values=_VALID_LIST_PERIOD_TYPES
        )

    try:
        echo_json(
            run(
                _repo(
                    ledger_id,
                    market_data_provider=MarketDataEngine(),
                ).list(period_type=normalized_period_type)
            )
        )
    except Exception as exc:
        fail("Failed to list budgets.", details=str(exc))


@app.command("create")
def create_budget(
    period_type: str = typer.Option(..., "--period-type", help="month."),
    period_value: str = typer.Option(..., "--period-value", help="Period value."),
    amount: str = typer.Option(..., "--amount", help="Budget amount."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    currency: str = typer.Option(
        ..., "--currency", help="Settings reporting currency."
    ),
    category_id: str | None = typer.Option(
        None, "--category-id", help="Optional category ID."
    ),
) -> None:
    """Create or update a budget target (upsert)."""
    normalized_period_type = _normalize_period_type(
        period_type, valid_values=_VALID_WRITABLE_PERIOD_TYPES
    )
    amount_decimal = parse_decimal(amount, field_name="amount") or Decimal("0")
    if amount_decimal <= 0:
        fail("Amount must be greater than 0.")

    try:
        row = run(
            _repo(
                ledger_id,
                market_data_provider=MarketDataEngine(),
            ).upsert(
                period_type=normalized_period_type,
                period_value=period_value,
                amount=amount_decimal,
                currency=currency,
                category_id=category_id,
            )
        )
        echo_json(row)
    except ValueError as exc:
        fail("Invalid budget payload.", details=str(exc))
    except Exception as exc:
        fail("Failed to create budget.", details=str(exc))


@app.command("compare")
def compare_budget(
    period_type: str = typer.Option(
        ..., "--period-type", help="day|week|month|quarter|year."
    ),
    period_value: str = typer.Option(..., "--period-value", help="Period value."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
) -> None:
    """Compare budgets against spending."""
    normalized_period_type = _normalize_period_type(
        period_type, valid_values=_VALID_COMPARISON_PERIOD_TYPES
    )

    try:
        payload = run(
            _repo(
                ledger_id,
                market_data_provider=MarketDataEngine(),
            ).get_budget_vs_spending(
                period_type=normalized_period_type,
                period_value=period_value,
            )
        )
        echo_json(payload)
    except ValueError as exc:
        fail("Invalid compare parameters.", details=str(exc))
    except Exception as exc:
        fail("Failed to compare budget vs spending.", details=str(exc))


@app.command("delete")
def delete_budget(
    budget_id: str = typer.Argument(..., help="Budget ID."),
    ledger_id: str | None = typer.Option(
        None, "--ledger-id", help="Optional ledger ID."
    ),
    yes: bool = typer.Option(
        False, "--yes", help="Skip confirmation prompt for delete."
    ),
) -> None:
    """Delete a budget."""
    require_confirmation(yes=yes, action=f"Delete budget {budget_id}")

    try:
        deleted = run(
            _repo(
                ledger_id,
                market_data_provider=MarketDataEngine(),
            ).delete(budget_id)
        )
        if not deleted:
            fail("Budget not found.")
        echo_json({"success": True, "message": "Budget deleted."})
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to delete budget.", details=str(exc))
