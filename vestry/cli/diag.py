"""
Diagnostic CLI: quick DB queries for debugging.
"""

from __future__ import annotations

import asyncio
from datetime import date

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import case, func, select

from vestry.config import settings
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import LedgerModel, TransactionModel

app = typer.Typer(help="Diagnostic queries.")
console = Console()


def _fx_expr():
    """SQL CASE expression converting amount to base currency."""
    rates = settings.default_rates
    whens = [
        (TransactionModel.currency == cur, TransactionModel.amount * rate)
        for cur, rate in rates.items()
        if rate != 1.0
    ]
    return case(*whens, else_=TransactionModel.amount)


async def _month_summary(year: int, month: int) -> None:
    await initialize_ledger_engine()
    start = date(year, month, 1)
    if month == 12:
        end = date(year + 1, 1, 1)
    else:
        end = date(year, month + 1, 1)

    fx = _fx_expr()

    async with session_scope() as session:
        # ── 1. Per-type totals ──
        rows = (
            await session.execute(
                select(
                    TransactionModel.type,
                    func.count(TransactionModel.id).label("cnt"),
                    func.sum(TransactionModel.amount).label("total"),
                )
                .where(
                    TransactionModel.date >= start,
                    TransactionModel.date < end,
                )
                .group_by(TransactionModel.type)
                .order_by(TransactionModel.type)
            )
        ).all()

        t = Table(title=f"DB Transaction Summary: {year}-{month:02d}")
        t.add_column("Type", style="cyan")
        t.add_column("Count", justify="right")
        t.add_column("Sum", justify="right", style="bold")
        grand_income = 0.0
        grand_expense = 0.0
        for tx_type, cnt, total in rows:
            amt = float(total or 0)
            t.add_row(tx_type, str(cnt), f"{amt:,.2f}")
            if tx_type == "income":
                grand_income = amt
            elif tx_type == "expense":
                grand_expense = amt
        t.add_section()
        t.add_row("NET (income-expense)", "", f"{grand_income - grand_expense:,.2f}")
        console.print(t)

        # ── 2. Per-ledger breakdown ──
        ledger_rows = (
            await session.execute(
                select(
                    LedgerModel.name,
                    TransactionModel.type,
                    func.count(TransactionModel.id).label("cnt"),
                    func.sum(TransactionModel.amount).label("total"),
                )
                .select_from(TransactionModel)
                .join(LedgerModel, TransactionModel.ledger_id == LedgerModel.id)
                .where(
                    TransactionModel.date >= start,
                    TransactionModel.date < end,
                )
                .group_by(LedgerModel.name, TransactionModel.type)
                .order_by(LedgerModel.name, TransactionModel.type)
            )
        ).all()

        t2 = Table(title=f"Per-Ledger Breakdown: {year}-{month:02d}")
        t2.add_column("Ledger", style="green")
        t2.add_column("Type", style="cyan")
        t2.add_column("Count", justify="right")
        t2.add_column("Sum", justify="right", style="bold")
        for name, tx_type, cnt, total in ledger_rows:
            t2.add_row(name, tx_type, str(cnt), f"{float(total or 0):,.2f}")
        console.print(t2)

        # ── 3. Per-currency breakdown ──
        currency_rows = (
            await session.execute(
                select(
                    TransactionModel.type,
                    TransactionModel.currency,
                    func.count(TransactionModel.id).label("cnt"),
                    func.sum(TransactionModel.amount).label("total"),
                )
                .where(
                    TransactionModel.date >= start,
                    TransactionModel.date < end,
                )
                .group_by(TransactionModel.type, TransactionModel.currency)
                .order_by(TransactionModel.type, TransactionModel.currency)
            )
        ).all()

        t_cur = Table(title=f"Per-Currency Breakdown: {year}-{month:02d}")
        t_cur.add_column("Type", style="cyan")
        t_cur.add_column("Currency", style="yellow")
        t_cur.add_column("Count", justify="right")
        t_cur.add_column("Sum (original)", justify="right", style="bold")
        for tx_type, currency, cnt, total in currency_rows:
            t_cur.add_row(tx_type, currency, str(cnt), f"{float(total or 0):,.2f}")
        console.print(t_cur)

        # ── 4. Quant SSOT comparison (FX-converted to base currency) ──
        quant_row = (
            await session.execute(
                select(
                    func.coalesce(
                        func.sum(case((TransactionModel.type == "income", fx), else_=0)), 0
                    ).label("income"),
                    func.coalesce(
                        func.sum(case((TransactionModel.type == "expense", fx), else_=0)), 0
                    ).label("expense"),
                )
                .where(
                    TransactionModel.date >= start,
                    TransactionModel.date < end,
                )
            )
        ).one()

        qi, qe = float(quant_row.income), float(quant_row.expense)
        base = settings.default_base_currency
        t3 = Table(title=f"Quant SSOT (FX→{base}, same SQL as get_monthly_cashflow): {year}-{month:02d}")
        t3.add_column("Metric", style="cyan")
        t3.add_column(f"Value ({base})", justify="right", style="bold")
        t3.add_row("Income", f"{qi:,.2f}")
        t3.add_row("Expense", f"{qe:,.2f}")
        t3.add_row("Net", f"{qi - qe:,.2f}")
        console.print(t3)


@app.command("month")
def month_summary(
    year: int = typer.Option(2026, "--year", help="Year"),
    month: int = typer.Option(2, "--month", help="Month (1-12)"),
) -> None:
    """Show DB transaction summary for a given month."""
    asyncio.run(_month_summary(year, month))
