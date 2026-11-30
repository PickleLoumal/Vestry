"""
Rich table builder for transaction query output.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from rich.table import Table
from rich.text import Text

from vestry.domain.entities.transaction import Transaction, TransactionType


@dataclass(slots=True)
class QuerySummary:
    """Aggregate totals for a query window."""

    expense: Decimal
    income: Decimal
    net: Decimal
    count: int


def build_transaction_table(
    transactions: list[Transaction],
    *,
    title: str,
) -> tuple[Table, QuerySummary]:
    """Build Bloomberg-style transaction table plus totals."""
    table = Table(
        title=title,
        show_header=True,
        header_style="bold #ffb000",
        border_style="#3f3f46",
        pad_edge=False,
        expand=True,
    )
    table.add_column("DATE", width=12, style="#a1a1aa")
    table.add_column("DESCRIPTION", ratio=1)
    table.add_column("TYPE", width=10, style="#71717a")
    table.add_column("AMOUNT", width=16, justify="right")
    table.add_column("ACCOUNT", width=22, style="#71717a")
    table.add_column("CATEGORY", width=16, style="#71717a")

    total_expense = Decimal("0")
    total_income = Decimal("0")

    for tx in transactions:
        tx_type = tx.transaction_type
        amount_style = "#f4f4f5"
        amount_value = tx.amount

        if tx_type == TransactionType.EXPENSE:
            total_expense += tx.amount
            amount_style = "#ef4444"
        elif tx_type == TransactionType.INCOME:
            total_income += tx.amount
            amount_style = "#22c55e"
        elif tx_type == TransactionType.TRANSFER:
            amount_style = "#a1a1aa"

        table.add_row(
            tx.date.isoformat(),
            Text((tx.description or "")[:42]),
            tx_type.value.upper(),
            f"[{amount_style}]{amount_value:,.2f}[/]",
            Text((tx.source_account or "-")[:22]),
            Text((tx.category or "-")[:16]),
        )

    summary = QuerySummary(
        expense=total_expense,
        income=total_income,
        net=total_income - total_expense,
        count=len(transactions),
    )
    return table, summary
