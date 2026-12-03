"""Read and render the ledger's transaction window for terminal clients."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from rich.console import Group
from rich.table import Table
from rich.text import Text

from vestry.attribution.financial_evidence import format_currency
from vestry.domain.entities.transaction import Transaction
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.db import initialize_ledger_engine
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.market.tools import MarketDataProvider


async def query_transactions(
    scope: str, ledger_id: str | None, *, market_data_provider: MarketDataProvider
) -> Group | Text:
    today = ledger_business_date()
    match scope.lower():
        case "today":
            start, title = today, "Today"
        case "week":
            start, title = today - timedelta(days=today.weekday()), "This week"
        case _:
            start, title = today.replace(day=1), "This month"

    await initialize_ledger_engine()
    repo = LedgerTransactionRepository(
        ledger_id=ledger_id, market_data_provider=market_data_provider
    )
    transactions = await repo.get_by_date_range(start_date=start, end_date=today)
    if not transactions:
        return Text(f"No transactions for {title}", style="dim")
    return render_transactions(transactions, title=title)


def render_transactions(transactions: list[Transaction], *, title: str) -> Group:
    count = len(transactions)
    table = Table(
        title=f"{title} · {count} transaction{'s' if count != 1 else ''}",
        header_style="bold #ffb000",
        border_style="#3f3f46",
        pad_edge=False,
        expand=True,
    )
    table.add_column("DATE", style="#a1a1aa")
    table.add_column("DESCRIPTION", ratio=1)
    table.add_column("TYPE", style="#71717a")
    table.add_column("AMOUNT", justify="right")
    table.add_column("ACCOUNT", style="#71717a")
    table.add_column("CATEGORY", style="#71717a")

    expenses: dict[str, Decimal] = defaultdict(Decimal)
    incomes: dict[str, Decimal] = defaultdict(Decimal)
    for tx in transactions:
        if tx.is_expense():
            expenses[tx.currency] += tx.amount
            color = "#ef4444"
        elif tx.is_income():
            incomes[tx.currency] += tx.amount
            color = "#22c55e"
        else:
            color = "#a1a1aa"
        table.add_row(
            tx.date.isoformat(),
            Text(tx.description),
            tx.transaction_type.value.upper(),
            Text(format_currency(tx.amount, tx.currency), style=color),
            Text(tx.source_account or "-"),
            Text(tx.category or "-"),
        )

    summaries = []
    for currency in sorted({tx.currency for tx in transactions}):
        expense, income = expenses[currency], incomes[currency]
        net = income - expense
        summaries.append(
            Text.assemble(
                ("EXPENSE ", "dim"),
                (format_currency(expense, currency), "#ef4444"),
                ("    INCOME ", "dim"),
                (format_currency(income, currency), "#22c55e"),
                ("    NET ", "dim"),
                (format_currency(net, currency), "#22c55e" if net >= 0 else "#ef4444"),
            )
        )
    return Group(table, *summaries)
