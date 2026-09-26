"""Thin CLI Adapter for the tenant-scoped Ledger reset Module."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer

from vestry.application.admin.reset_ledger import reset_from_cookie_csv
from vestry.cli._runner import echo_json, fail, require_confirmation
from vestry.config import settings
from vestry.market.engine import MarketDataEngine

app = typer.Typer(no_args_is_help=True, help="Reset one owned ledger from CSV.")


@app.command("run")
def run(
    csv_path: Path = typer.Argument(..., help="Path to Cookie CSV file"),
    owner_user_id: str = typer.Option(
        ...,
        "--owner-user-id",
        help="Owner user ID for the exact ledger being reset.",
    ),
    ledger_id: str = typer.Option(
        ...,
        "--ledger-id",
        help="Exact owned ledger ID to reset.",
    ),
    apply: bool = typer.Option(False, "--apply", help="Execute the reset."),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="Skip confirmation when --apply is used.",
    ),
) -> None:
    """Delegate to the sole reset Implementation."""
    if not csv_path.exists():
        fail("CSV file not found.", details=str(csv_path))
    if not settings.admin_destructive_reset_enabled:
        fail(
            "Destructive ledger reset is disabled.",
            details=(
                "Set VESTRY_ADMIN_DESTRUCTIVE_RESET_ENABLED=true only for an "
                "explicitly supervised maintenance window."
            ),
        )
    if apply:
        require_confirmation(
            yes=yes,
            action=f"Reset ledger {ledger_id} owned by {owner_user_id}",
        )
    echo_json(
        asyncio.run(
            reset_from_cookie_csv(
                csv_path,
                apply=apply,
                owner_user_id=owner_user_id,
                ledger_id=ledger_id,
                market_data_provider=MarketDataEngine(),
            )
        )
    )
