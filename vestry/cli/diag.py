"""
Diagnostic CLI: quick DB queries for debugging.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import func, select

from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.integrity import audit_ledger_integrity
from vestry.ledger.models import LedgerModel, TransactionModel
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository

app = typer.Typer(help="Diagnostic queries.")
console = Console()


async def _ledger_integrity(
    ledger_id: str,
    *,
    sample_limit: int,
    show_samples: bool,
) -> bool:
    await initialize_ledger_engine()
    report = await audit_ledger_integrity(
        ledger_id,
        sample_limit=sample_limit,
    )

    table = Table(title=f"Ledger accounting integrity: {report.ledger_id}")
    table.add_column("Severity")
    table.add_column("Check")
    table.add_column("Count", justify="right")
    table.add_column("Meaning")
    for finding in report.findings:
        if finding.count == 0:
            continue
        style = "bold red" if finding.severity == "critical" else "yellow"
        table.add_row(
            finding.severity.upper(),
            finding.code,
            str(finding.count),
            finding.description,
            style=style,
        )
    console.print(table)

    if report.issue_count == 0:
        console.print("[green]No accounting integrity issues found.[/green]")
    elif show_samples:
        for finding in report.findings:
            if not finding.samples:
                continue
            console.print(f"\n[bold]{finding.code} samples[/bold]")
            for sample in finding.samples:
                console.print(sample)
    return report.has_critical

async def _month_summary(year: int, month: int) -> None:
    await initialize_ledger_engine()
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)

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

        # ── 4. Quant SSOT comparison (FX-converted to reporting currency) ──
        quant_summary = await LedgerAnalyticsRepository().get_transaction_summary(
            start_date=start,
            end_date=end - timedelta(days=1),
        )
        qi, qe = float(quant_summary["income"]), float(quant_summary["expense"])
        base = str(quant_summary["currency"])
        t3 = Table(
            title=(
                f"Quant SSOT (FX→{base}, same SQL as get_monthly_cashflow): "
                f"{year}-{month:02d}"
            )
        )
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


@app.command("ledger-integrity")
def ledger_integrity(
    ledger_id: str = typer.Option(
        ...,
        "--ledger-id",
        help="Ledger UUID; an explicit tenant scope is required.",
    ),
    sample_limit: int = typer.Option(
        20,
        "--sample-limit",
        min=1,
        max=100,
        help="Maximum sample rows per failed check.",
    ),
    show_samples: bool = typer.Option(
        False,
        "--show-samples",
        help="Print entity IDs and structured details for failed checks.",
    ),
    fail_on_critical: bool = typer.Option(
        False,
        "--fail-on-critical",
        help="Exit non-zero when a critical issue is found.",
    ),
) -> None:
    """Run read-only professional accounting invariants for one ledger."""

    has_critical = asyncio.run(
        _ledger_integrity(
            ledger_id,
            sample_limit=sample_limit,
            show_samples=show_samples,
        )
    )
    if fail_on_critical and has_critical:
        raise typer.Exit(code=2)
