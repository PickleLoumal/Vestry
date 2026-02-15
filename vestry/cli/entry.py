"""
Vestry CLI entry.

  vestry                 -> Interactive Textual TUI
  vestry /book lunch 50  -> Textual TUI with auto-run command
  vestry ledger list     -> Standard Typer subcommands
"""

from __future__ import annotations

import logging
import sys

# ── Silence all application logs ──
# CLI is a professional tool: only Rich console output, zero log noise.
logging.disable(logging.CRITICAL)

import structlog  # noqa: E402

structlog.configure(
    wrapper_class=structlog.make_filtering_bound_logger(logging.CRITICAL),
)


def main() -> None:
    argv = sys.argv[1:]

    if not argv or argv[0].startswith("/"):
        from vestry.cli.tui.app import VestryApp

        VestryApp(initial_command=" ".join(argv) if argv else None).run()
        return

    from vestry.cli.main import app

    app()


if __name__ == "__main__":
    main()
