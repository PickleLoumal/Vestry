"""CLI Adapters for canonical diagnostic Modules."""

from __future__ import annotations

import asyncio

import typer
from rich.console import Console
from rich.table import Table

from vestry.application.admin.diag import month_summary as load_month_summary
from vestry.ledger.db import initialize_ledger_engine
from vestry.ledger.integrity import audit_ledger_integrity
from vestry.market.engine import MarketDataEngine

app = typer.Typer(help="Diagnostic queries.")
console = Console()


async def _ledger_integrity(
    ledger_id: str,
    *,
    sample_limit: int,
    show_samples: bool,
) -> bool:
    await initialize_ledger_engine()
    report = await audit_ledger_integrity(ledger_id, sample_limit=sample_limit)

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
    payload = await load_month_summary(
        year,
        month,
        market_data_provider=MarketDataEngine(),
    )

    by_type = Table(title=f"DB Transaction Summary: {year}-{month:02d}")
    by_type.add_column("Type", style="cyan")
    by_type.add_column("Count", justify="right")
    by_type.add_column("Sum", justify="right", style="bold")
    for row in payload["per_type"]:
        by_type.add_row(row["type"], str(row["count"]), f"{row['sum']:,.2f}")
    by_type.add_section()
    by_type.add_row("NET (income-expense)", "", f"{payload['net']:,.2f}")
    console.print(by_type)

    by_ledger = Table(title=f"Per-Ledger Breakdown: {year}-{month:02d}")
    by_ledger.add_column("Ledger", style="green")
    by_ledger.add_column("Type", style="cyan")
    by_ledger.add_column("Count", justify="right")
    by_ledger.add_column("Sum", justify="right", style="bold")
    for row in payload["per_ledger"]:
        by_ledger.add_row(
            row["ledger"], row["type"], str(row["count"]), f"{row['sum']:,.2f}"
        )
    console.print(by_ledger)

    by_currency = Table(title=f"Per-Currency Breakdown: {year}-{month:02d}")
    by_currency.add_column("Type", style="cyan")
    by_currency.add_column("Currency", style="yellow")
    by_currency.add_column("Count", justify="right")
    by_currency.add_column("Sum (original)", justify="right", style="bold")
    for row in payload["per_currency"]:
        by_currency.add_row(
            row["type"], row["currency"], str(row["count"]), f"{row['sum']:,.2f}"
        )
    console.print(by_currency)

    totals = payload["reporting_totals"]
    reporting_currency = totals["reporting_currency"]
    reporting_table = Table(title=f"Ledger totals (FX→{reporting_currency})")
    reporting_table.add_column("Metric", style="cyan")
    reporting_table.add_column(
        f"Value ({reporting_currency})", justify="right", style="bold"
    )
    for label, key in (("Income", "income"), ("Expense", "expense"), ("Net", "net")):
        reporting_table.add_row(label, f"{totals[key]:,.2f}")
    console.print(reporting_table)


@app.command("month")
def month_summary(
    year: int = typer.Option(2026, "--year", help="Year"),
    month: int = typer.Option(2, "--month", help="Month (1-12)"),
) -> None:
    """Show canonical transaction diagnostics for a month."""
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
    """Run read-only accounting invariants for one ledger."""
    has_critical = asyncio.run(
        _ledger_integrity(
            ledger_id,
            sample_limit=sample_limit,
            show_samples=show_samples,
        )
    )
    if fail_on_critical and has_critical:
        raise typer.Exit(code=2)
