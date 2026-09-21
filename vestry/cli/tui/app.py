"""
Textual-powered interactive Vestry CLI application.
"""

from __future__ import annotations

import asyncio
import re
import shlex
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar

from rich.panel import Panel
from rich.table import Table
from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.widgets import Footer, Input, OptionList, RichLog
from typer.testing import CliRunner

from vestry.application.services.habit import HabitService
from vestry.application.services.transaction_parse import (
    TransactionParseService,
    _fuzzy_match_account,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.cli.main import app as typer_app
from vestry.cli.tui.commands import VestryCommandProvider
from vestry.cli.tui.theme import APP_CSS
from vestry.cli.tui.widgets import StatusBar, build_transaction_table
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.db import initialize_ledger_engine
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.market.engine import MarketDataEngine


@dataclass(slots=True)
class PendingLedgerSelection:
    text: str
    ledgers: list[dict[str, Any]]


@dataclass(slots=True)
class PendingBooking:
    ledger_id: str
    ledger_name: str
    tx_type: str
    amount: Decimal
    description: str
    tx_date: date
    source_id: str
    source_name: str
    currency: str
    category_id: str | None
    category_name: str | None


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
        self._pending_booking: PendingBooking | None = None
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
        if command in {"/memory", "/forget"}:
            await self._run_memory_command(command, args)
            return

        self._write_line(f"[#ef4444]Unknown command: {command}[/]")

    async def _run_memory_command(self, command: str, args: str) -> None:
        """Dispatch ``/memory`` / ``/forget`` to the
        process-wide curated-memory services. Lazy-imports the
        provider helpers so the TUI doesn't pay the import cost on
        startup when curated memory is disabled."""
        from vestry.cli.slash_memory import (
            SlashCommandResult,
            cmd_forget,
            cmd_memory,
        )
        from vestry.config import settings as _settings
        from vestry.presentation.dependencies.providers import (
            get_curated_memory_service,
            get_memory_service,
        )

        if not _settings.use_curated_memory:
            self._write_line(
                "[#ef4444]Curated memory is disabled (use_curated_memory=False).[/]"
            )
            return

        curated = get_curated_memory_service()
        if curated is None:
            self._write_line("[#ef4444]Curated memory service is unavailable.[/]")
            return

        memory_service = get_memory_service()
        # Resolve "active user" — single-tenant deployments use the
        # memory service's default. Multi-tenant deployments set
        # ``--user`` on the underlying typer; the TUI scope here is
        # always the default for now.
        user_id = getattr(memory_service, "_default_user_id", "default")

        result: SlashCommandResult
        if command == "/memory":
            result = await cmd_memory(user_id=user_id, curated=curated, args=args)
        elif command == "/forget":
            result = await cmd_forget(user_id=user_id, curated=curated, args=args)
        else:
            raise AssertionError(f"unsupported memory command: {command}")

        colour = {
            "ok": "#22c55e",
            "noop": "#a1a1aa",
            "warn": "#facc15",
            "error": "#ef4444",
        }.get(result.status, "#a1a1aa")
        self._write_line(f"[{colour}]{result.message}[/]")

    async def _run_query_flow(self, scope: str) -> None:
        self._write_line("[#a1a1aa]Processing query...[/]")
        await initialize_ledger_engine()

        normalized_scope = (scope or "month").lower()
        today = ledger_business_date()
        if normalized_scope == "today":
            start_date, end_date, title = today, today, "Today"
        elif normalized_scope == "week":
            start_date = today - timedelta(days=today.weekday())
            end_date = today
            title = "This Week"
        else:
            start_date = today.replace(day=1)
            end_date = today
            title = "This Month"

        repo = LedgerTransactionRepository(
            ledger_id=self._active_ledger_id,
            market_data_provider=self._market_data_provider,
        )
        transactions = await repo.get_by_date_range(
            start_date=start_date, end_date=end_date
        )
        if not transactions:
            self._write_line(f"[#a1a1aa]No transactions found for {title.lower()}.[/]")
            return

        table, summary = build_transaction_table(
            transactions,
            title=f"{title} · {summary_count(len(transactions))}",
        )
        self.query_one("#output-log", RichLog).write(table)

        net_color = "#22c55e" if summary.net >= 0 else "#ef4444"
        self._write_line(
            f"[#71717a]EXPENSE[/] [#ef4444]{summary.expense:,.2f}[/]    "
            f"[#71717a]INCOME[/] [#22c55e]{summary.income:,.2f}[/]    "
            f"[#71717a]NET[/] [{net_color}]{summary.net:,.2f}[/]"
        )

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

        repo = LedgerTransactionRepository(
            ledger_id=ledger_id,
            market_data_provider=self._market_data_provider,
        )
        defaults = await HabitService(
            market_data_provider=self._market_data_provider
        ).get_defaults(text, ledger_id=ledger_id)
        parsed = await TransactionParseService(
            market_data_provider=self._market_data_provider
        ).parse(text)

        tx_type = str(parsed.get("type") or "expense")
        amount = _to_decimal(parsed.get("amount"))
        if amount <= 0:
            amount = extract_amount_from_text(text)
        if amount <= 0:
            self._write_line("[#ef4444]Unable to infer amount. Try: /book lunch 50[/]")
            return

        description = str(parsed.get("description") or text).strip()[:120]
        if not description:
            description = text.strip()[:120]

        tx_date = _coerce_date(parsed.get("date"))
        category_name = _normalize_optional_str(parsed.get("category_name"))
        if category_name is None and defaults.category_name:
            category_name = defaults.category_name
        category_id = None
        if category_name is not None:
            normalized_category = category_name.strip().casefold()
            category_matches = [
                category
                for category in await repo.get_categories()
                if category.get("type") == tx_type
                and normalized_category
                in {
                    str(category.get("name") or "").strip().casefold(),
                    str(category.get("full_path") or "").strip().casefold(),
                }
            ]
            if len(category_matches) != 1:
                self._write_line(
                    "[#ef4444]Category must resolve to one category path.[/]"
                )
                return
            category_id = str(category_matches[0]["id"])
            category_name = str(
                category_matches[0].get("full_path") or category_matches[0].get("name")
            )

        accounts = await repo.get_all_accounts()
        source_id = _normalize_optional_str(parsed.get("source_account_id"))
        if source_id is None and defaults.account_name:
            source_id = _fuzzy_match_account(defaults.account_name, accounts)
        if source_id is None and accounts:
            source_id = _normalize_optional_str(accounts[0].get("id"))

        if source_id is None:
            self._write_line("[#ef4444]Unable to determine source account.[/]")
            return

        account_row = next(
            (acc for acc in accounts if str(acc.get("id")) == source_id), None
        )
        source_name = str(account_row.get("name") if account_row else "Unknown")
        account_currency = str(
            account_row.get("currency_code") if account_row else ledger_currency
        )

        pending = PendingBooking(
            ledger_id=ledger_id,
            ledger_name=ledger_name,
            tx_type=tx_type,
            amount=amount,
            description=description,
            tx_date=tx_date,
            source_id=source_id,
            source_name=source_name,
            currency=account_currency,
            category_id=category_id,
            category_name=category_name,
        )
        self._pending_booking = pending

        self.query_one("#output-log", RichLog).write(self._build_preview_panel(pending))
        self._write_line("[#ffb000]Confirm booking? (y/n)[/]")

    async def _handle_booking_confirmation(self, answer: str) -> None:
        pending = self._pending_booking
        if pending is None:
            return

        normalized = answer.strip().lower()
        if normalized not in {"y", "yes", "n", "no"}:
            self._write_line("[#a1a1aa]Please answer with y or n.[/]")
            return

        if normalized in {"n", "no"}:
            self._pending_booking = None
            self._write_line("[#a1a1aa]Transaction cancelled.[/]")
            return

        payload = {
            "type": pending.tx_type,
            "amount": pending.amount,
            "description": pending.description,
            "date": pending.tx_date.isoformat(),
            "transaction_date": pending.tx_date.isoformat(),
            "category_id": pending.category_id,
            "tags": [],
        }
        if pending.tx_type == "income":
            payload["destination_account_id"] = pending.source_id
        else:
            payload["source_account_id"] = pending.source_id
        created = await LedgerTransactionModule(
            pending.ledger_id,
            market_data_provider=self._market_data_provider,
        ).create(payload)
        self._pending_booking = None

        if not created.get("success") or created.get("transaction") is None:
            self._write_line("[#ef4444]Create transaction failed.[/]")
            return

        self._write_line(
            f"[#22c55e]✓[/] {pending.description} "
            f"{pending.currency} {pending.amount:,.2f}"
            + (
                f" [#71717a][{pending.category_name}][/]"
                if pending.category_name
                else ""
            )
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

    def _build_preview_panel(self, pending: PendingBooking) -> Panel:
        rows = Table(box=None, show_header=False, padding=(0, 1))
        rows.add_column(style="#71717a", width=14)
        rows.add_column(style="bold #ffb000")
        rows.add_row("Ledger", pending.ledger_name)
        rows.add_row("Type", pending.tx_type)
        rows.add_row("Amount", f"{pending.currency} {pending.amount:,.2f}")
        rows.add_row("Description", pending.description)
        rows.add_row("Account", pending.source_name)
        rows.add_row("Category", pending.category_name or "-")
        rows.add_row("Date", pending.tx_date.isoformat())
        return Panel(
            rows, title="[bold #ffb000]Transaction Preview[/]", border_style="#3f3f46"
        )

    def _write_help(self) -> None:
        table = Table(show_header=True, header_style="bold #ffb000", box=None)
        table.add_column("Command", width=20)
        table.add_column("Description")
        table.add_row("/book <desc> [amount]", "Parse and preview a transaction")
        table.add_row("/query [today|week|month]", "Query transactions")
        table.add_row(
            "/memory [type]", "List curated memories (optionally filter by type)"
        )
        table.add_row(
            "/forget <id> [--force]", "Delete a curated memory by id or prefix"
        )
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


def _to_decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def _coerce_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    if not value:
        return ledger_business_date()
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return ledger_business_date()


def _normalize_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def extract_amount_from_text(text: str) -> Decimal:
    """Fallback amount parser when LLM parse returns zero."""
    numbers = re.findall(r"\d+(?:\.\d+)?", text)
    if not numbers:
        return Decimal("0")
    try:
        return Decimal(numbers[-1])
    except InvalidOperation:
        return Decimal("0")


def summary_count(count: int) -> str:
    return f"{count} transaction{'s' if count != 1 else ''}"
