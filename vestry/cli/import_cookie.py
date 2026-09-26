"""Thin CLI Adapter for the canonical Cookie import Module."""

from __future__ import annotations

from pathlib import Path

import typer

from vestry.application.admin.import_cookie import import_cookie_csv
from vestry.cli._runner import echo_json, fail, run
from vestry.market.engine import MarketDataEngine

app = typer.Typer(help="Import data into Vestry ledger.")


@app.command("cookie")
def import_cookie_cmd(
    path: Path = typer.Argument(
        ...,
        path_type=Path,
        help="Path to Cookie 账单 CSV file.",
    ),
) -> None:
    """Delegate Cookie import to the sole backend Implementation."""
    if not path.exists():
        fail(f"File not found: {path}")
    try:
        echo_json(
            run(
                import_cookie_csv(
                    path,
                    market_data_provider=MarketDataEngine(),
                )
            )
        )
    except Exception as exc:
        fail("Import failed.", details=str(exc))
