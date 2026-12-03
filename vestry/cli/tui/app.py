"""
Textual-powered interactive Vestry CLI application.
"""

from __future__ import annotations

import asyncio
import shlex
from dataclasses import dataclass
from typing import Any, ClassVar

from rich.panel import Panel
from rich.table import Table
from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.widgets import Footer, Input, OptionList, RichLog, Select
from typer.testing import CliRunner

from vestry.cli.booking import BookingDraft, prepare_booking
from vestry.ledger.tag_query import CANONICAL_LEDGER_TAGS
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.cli.main import app as typer_app
from vestry.cli.transaction_query import query_transactions
from vestry.cli.tui.commands import VestryCommandProvider
from vestry.cli.tui.theme import APP_CSS
from vestry.cli.tui.widgets import StatusBar
from vestry.ledger.db import initialize_ledger_engine
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.market.engine import MarketDataEngine


@dataclass(slots=True)
class PendingLedgerSelection:
    text: str
    ledgers: list[dict[str, Any]]


class VestryApp(App[None]):
    """Single-screen TUI for interactive booking and querying."""

    CSS = APP_CSS
    COMMANDS = App.COMMANDS | {VestryCommandProvider}
    BINDINGS: ClassVar[list[tuple[str, str, str]]] = [
        ("ctrl+p", "command_palette", "Palette"),
        ("ctrl+l", "clear_log", "Clear"),
        ("ctrl+c", "quit", "Quit"),
    ]

    def __init__(self, *, initial_command: str | None = None) -> None:
        super().__init__()
        self._initial_command = initial_command.strip() if initial_command else None
        self._market_data_provider = MarketDataEngine()

        self._active_ledger_id: str | None = None
        self._active_ledger_name: str = "All Ledgers"
        self._active_currency: str = "—"

        self._pending_ledger: PendingLedgerSelection | None = None
        self._pending_booking: BookingDraft | None = None
        self._ledger_index_map: dict[int, dict[str, Any]] = {}

    def compose(self) -> ComposeResult:
        yield StatusBar(
            ledger_name=self._active_ledger_name,
            currency=self._active_currency,
            connected=True,
        )
        with Vertical():
            yield RichLog(id="output-log", markup=True, wrap=True)
            yield OptionList(id="ledger-picker")
            for name, label in (
                ("account", "Account"),
                ("destination", "To account"),
                ("category", "Category"),
                ("tag", "Budget tag"),
            ):
                yield Select(
                    [], id=f"booking-{name}", classes="booking-field", prompt=label
                )
        yield Input(placeholder="Type a command or description...", id="command-input")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#command-input", Input).focus()
        # Defer welcome write until after first layout (RichLog needs non-zero width)
        self.call_after_refresh(self._write_welcome)
        if self._initial_command:
            self.call_after_refresh(self._run_initial_command)

    def prefill_input(self, text: str) -> None:
        """Used by command palette callbacks."""
        command_input = self.query_one("#command-input", Input)
        command_input.value = text
        command_input.focus()

    def action_clear_log(self) -> None:
        self.query_one("#output-log", RichLog).clear()
        self._write_line("[#a1a1aa]Output cleared.[/]")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        line = event.value.strip()
        event.input.value = ""
        if not line:
            return
        self._write_line(f"[#71717a]›[/] {line}")  # noqa: RUF001
        self.run_worker(self._handle_line(line), exclusive=True)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id != "ledger-picker":
            return
        if self._pending_ledger is None:
            return

        selected = self._ledger_index_map.get(event.option_index)
        self._hide_ledger_picker()
        self.query_one("#command-input", Input).focus()

        if not selected:
            self._write_line("[#ef4444]Invalid ledger selection.[/]")
            self._pending_ledger = None
            return

        pending = self._pending_ledger
        self._pending_ledger = None
        self.run_worker(
            self._prepare_booking(
                text=pending.text,
                ledger=selected,
            ),
            exclusive=True,
        )

    async def _handle_line(self, line: str) -> None:
        if self._pending_booking is not None:
            await self._handle_booking_confirmation(line)
            return

        if line.startswith(":"):
            command_line = line[1:].strip()
            if not command_line:
                self._write_line("[#a1a1aa]Usage: : <typer-subcommand>[/]")
                return
            await self._run_typer_command(command_line)
            return

        if line.startswith("/"):
            await self._run_slash_command(line)
            return

        await self._run_book_flow(line)

    async def _run_slash_command(self, line: str) -> None:
        command, _, rest = line.partition(" ")
        command = command.lower()
        args = rest.strip()

        if command == "/help":
            self._write_help()
            return
        if command in {"/exit", "/quit", "/q"}:
            self.exit()
            return
        if command == "/query":
            await self._run_query_flow(args or "month")
            return
        if command == "/book":
            if not args:
                self._write_line("[#a1a1aa]Usage: /book <description> [amount][/]")
                return
            await self._run_book_flow(args)
            return

        self._write_line(f"[#ef4444]Unknown command: {command}[/]")

    async def _run_query_flow(self, scope: str) -> None:
        self._write_line("[#a1a1aa]Processing query...[/]")
        result = await query_transactions(
            scope,
            self._active_ledger_id,
            market_data_provider=self._market_data_provider,
        )
        self.query_one("#output-log", RichLog).write(result, expand=True)

    async def _run_book_flow(self, text: str) -> None:
        self._write_line("[#a1a1aa]Processing booking request...[/]")
        await initialize_ledger_engine()

        ledgers = await LedgerRepository().list_ledgers()
        if not ledgers:
            self._write_line("[#ef4444]Canonical ledger is unavailable.[/]")
            return

        selected = self._resolve_default_ledger(ledgers)
        if selected is None:
            self._pending_ledger = PendingLedgerSelection(text=text, ledgers=ledgers)
            self._show_ledger_picker(ledgers)
            return

        await self._prepare_booking(text=text, ledger=selected)

    async def _prepare_booking(self, *, text: str, ledger: dict[str, Any]) -> None:
        ledger_id = str(ledger.get("id"))
        ledger_name = str(ledger.get("name") or "Default")
        ledger_currency = str(ledger["reporting_currency"])
        self._set_active_ledger(
            ledger_id=ledger_id, ledger_name=ledger_name, currency=ledger_currency
        )

        draft = await prepare_booking(text, ledger, self._market_data_provider)
        entry = draft.entry
        accounts = [(a.name, a.id) for a in draft.context.accounts]
        if not accounts or (entry.type != "transfer" and not draft.categories):
            self._write_line(
                "[#ef4444]The ledger needs an account and a category for this transaction type.[/]"
            )
            return
        self._pending_booking = draft

        def show(name, options, selected):
            field = self.query_one(f"#booking-{name}", Select)
            field.set_options(options)
            field.value = selected if selected is not None else Select.NULL
            field.display = True

        show("account", accounts, entry.source_account_id)
        if entry.type == "transfer":
            show("destination", accounts, entry.destination_account_id)
        else:
            show(
                "category",
                [(c.full_path, c.id) for c in draft.categories],
                entry.category_id,
            )
            show("tag", [(tag, tag) for tag in CANONICAL_LEDGER_TAGS], draft.budget_tag)
        self.query_one("#output-log", RichLog).write(self._build_preview_panel(draft))
        self._write_line("[#ffb000]Review your selections. Confirm booking? (y/n)[/]")

    def _close_booking(self) -> None:
        self._pending_booking = None
        for widget in self.query(".booking-field"):
            widget.display = False

    async def _handle_booking_confirmation(self, answer: str) -> None:
        draft = self._pending_booking
        if draft is None:
            return
        normalized = answer.strip().lower()
        if normalized in {"n", "no"}:
            self._close_booking()
            self._write_line("[#a1a1aa]Transaction cancelled.[/]")
            return
        if normalized not in {"y", "yes"}:
            self._write_line("[#a1a1aa]Please answer with y or n.[/]")
            return

        def selected(name):
            value = self.query_one(f"#booking-{name}", Select).value
            return value if isinstance(value, str) else None

        entry = draft.entry
        entry.source_account_id = selected("account")
        if not entry.source_account_id:
            self._write_line("[#ef4444]Select the account.[/]")
            return
        if entry.type == "transfer":
            entry.destination_account_id = selected("destination")
            if (
                not entry.destination_account_id
                or entry.source_account_id == entry.destination_account_id
            ):
                self._write_line("[#ef4444]Select two distinct transfer accounts.[/]")
                return
        else:
            entry.category_id = selected("category")
            draft.budget_tag = selected("tag")
            if not entry.category_id or (
                entry.type == "expense" and not draft.budget_tag
            ):
                self._write_line(
                    "[#ef4444]Select a category. Expenses also need one budget tag.[/]"
                )
                return
        created = await LedgerTransactionModule(
            draft.ledger_id, market_data_provider=self._market_data_provider
        ).create(draft.payload())
        self._close_booking()
        if not created.get("success") or created.get("transaction") is None:
            self._write_line("[#ef4444]Create transaction failed.[/]")
            return
        self._write_line(
            f"[#22c55e]✓[/] {entry.description} {entry.currency} {entry.amount_decimal}"
        )

    async def _run_typer_command(self, command_line: str) -> None:
        self._write_line(f"[#71717a]$ vestry {command_line}[/]")

        def _invoke() -> tuple[str, int]:
            runner = CliRunner()
            result = runner.invoke(
                typer_app, shlex.split(command_line), catch_exceptions=False
            )
            return result.output, result.exit_code

        try:
            output, exit_code = await asyncio.to_thread(_invoke)
        except Exception as exc:  # pragma: no cover - defensive branch
            self._write_line(f"[#ef4444]Typer command failed: {exc}[/]")
            return

        text = output.strip()
        if text:
            for line in text.splitlines():
                self._write_line(line)
        if exit_code != 0:
            self._write_line(f"[#ef4444]Command exited with code {exit_code}.[/]")

    def _run_initial_command(self) -> None:
        if not self._initial_command:
            return
        initial = self._initial_command
        self._initial_command = None
        self._write_line(f"[#71717a]Auto-running:[/] {initial}")
        self.run_worker(self._handle_line(initial), exclusive=True)

    def _resolve_default_ledger(
        self, ledgers: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        if self._active_ledger_id:
            active = next(
                (
                    ledger
                    for ledger in ledgers
                    if str(ledger.get("id")) == self._active_ledger_id
                ),
                None,
            )
            if active is not None:
                return active
        if len(ledgers) == 1:
            return ledgers[0]
        return None

    def _set_active_ledger(
        self, *, ledger_id: str, ledger_name: str, currency: str
    ) -> None:
        self._active_ledger_id = ledger_id
        self._active_ledger_name = ledger_name
        self._active_currency = currency
        self.query_one(StatusBar).set_status(
            ledger_name=ledger_name,
            currency=currency,
            connected=True,
        )

    def _show_ledger_picker(self, ledgers: list[dict[str, Any]]) -> None:
        picker = self.query_one("#ledger-picker", OptionList)
        clear_options = getattr(picker, "clear_options", None)
        if callable(clear_options):
            clear_options()
        else:
            remove_options = getattr(picker, "remove_options", None)
            existing_options = getattr(picker, "options", ())
            if callable(remove_options) and existing_options:
                remove_options(range(len(existing_options)))
        self._ledger_index_map.clear()

        for index, ledger in enumerate(ledgers):
            name = str(ledger.get("name") or "Unnamed")
            currency = str(ledger["reporting_currency"])
            picker.add_option(f"{name} [{currency}]")
            self._ledger_index_map[index] = ledger

        picker.styles.display = "block"
        picker.focus()
        self._write_line(
            "[#ffb000]Multiple ledgers found. Select one below and press Enter.[/]"
        )

    def _hide_ledger_picker(self) -> None:
        picker = self.query_one("#ledger-picker", OptionList)
        picker.styles.display = "none"

    def _build_preview_panel(self, draft: BookingDraft) -> Panel:
        rows = Table(box=None, show_header=False, padding=(0, 1))
        rows.add_column(style="#71717a", width=14)
        rows.add_column(style="bold #ffb000")
        rows.add_row("Ledger", draft.ledger_name)
        rows.add_row("Type", draft.entry.type)
        rows.add_row("Amount", f"{draft.entry.currency} {draft.entry.amount_decimal}")
        rows.add_row("Description", draft.entry.description)
        rows.add_row("Date", draft.entry.date)
        return Panel(
            rows, title="[bold #ffb000]Transaction Preview[/]", border_style="#3f3f46"
        )

    def _write_help(self) -> None:
        table = Table(show_header=True, header_style="bold #ffb000", box=None)
        table.add_column("Command", width=20)
        table.add_column("Description")
        table.add_row("/book <desc> [amount]", "Parse and preview a transaction")
        table.add_row("/query [today|week|month]", "Query transactions")
        table.add_row(": <typer command>", "Run existing Typer subcommands")
        table.add_row("/help", "Show command help")
        table.add_row("/exit", "Exit the TUI")
        self.query_one("#output-log", RichLog).write(table)

    def _write_welcome(self) -> None:
        self.query_one("#output-log", RichLog).write(
            Panel(
                "[bold #ffb000]VESTRY TERMINAL[/]\n"
                "[#a1a1aa]Type /help or press Ctrl+P for command palette.[/]",
                border_style="#3f3f46",
            )
        )

    def _write_line(self, message: str) -> None:
        self.query_one("#output-log", RichLog).write(message)
