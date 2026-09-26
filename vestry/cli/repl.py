"""
Vestry CLI — 1:1 Cursor-style REPL.

Input box with thin border, slash panel directly below (no gap).
Uses non-full-screen Application so layout renders at cursor — natural flow.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from prompt_toolkit.application import Application
from prompt_toolkit.auto_suggest import AutoSuggest, AutoSuggestFromHistory, Suggestion
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import (
    ConditionalContainer,
    HSplit,
    VSplit,
    Window,
)
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.processors import Processor, Transformation
from prompt_toolkit.shortcuts import PromptSession
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import Frame
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from vestry.application.services.habit import HabitService
from vestry.application.services.transaction_parse import (
    TransactionParseService,
    _fuzzy_match_account,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.db import initialize_ledger_engine
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.market.engine import MarketDataEngine
from vestry.market.tools import MarketDataProvider


class _InlineSuggest(AutoSuggest):
    """Inline ghost-text suggestions (like Cursor / fish shell).

    Shows the first matching option as dim grey text after the cursor.
    Press → or Tab to accept.

    Matching priority:
    1. Prefix match (case-insensitive)
    2. Substring match anywhere in the option
    3. Alias match: e.g. "hsbc" matches "汇丰ONE(3197)"
    """

    def __init__(
        self,
        options: list[str],
        aliases: dict[str, str] | None = None,
        default: str | None = None,
    ) -> None:
        self.options = options
        # aliases: {"hsbc": "汇丰ONE(3197)", "boc": "中银(1234)", ...}
        self.aliases = aliases or {}
        default_text = (default or "").strip()
        if default_text:
            # Exact match first, then substring
            self.default = next(
                (opt for opt in options if opt.lower() == default_text.lower()),
                next(
                    (opt for opt in options if default_text.lower() in opt.lower()),
                    None,
                ),
            )
        else:
            self.default = None

    def get_suggestion(self, _buffer, document):  # type: ignore[override]
        text = document.text.strip().lower()
        if not text:
            if self.default:
                return Suggestion(self.default)
            if self.options:
                return Suggestion(self.options[0])
            return None

        # 1. Prefix match
        for opt in self.options:
            if opt.lower().startswith(text) and opt.lower() != text:
                return Suggestion(opt[len(text) :])

        # 2. Substring match
        for opt in self.options:
            if text in opt.lower() and opt.lower() != text:
                return Suggestion(f" → {opt}")

        # 3. Alias match (e.g. "hsbc" → "汇丰ONE(3197)")
        for alias, full_name in self.aliases.items():
            if text in alias.lower() and full_name.lower() != text:
                return Suggestion(f" → {full_name}")

        return None


# ── Constants ──────────────────────────────────────────────────────────

_COMMANDS: list[tuple[str, str, str]] = [
    ("/book", "/book <desc> [amount]", "Quick-add transaction"),
    ("/query", "/query [today|week|month]", "Query transactions"),
    ("/memory", "/memory [type]", "List curated memories"),
    ("/forget", "/forget <id> [--force]", "Delete a curated memory"),
    ("/help", "/help", "Show help"),
    ("/exit", "/exit", "Quit"),
]

_STYLE = Style.from_dict(
    {
        "prompt": "#ffb000",  # Bloomberg Amber
        "frame.border": "#3f3f46",
        "slash.sel": "bg:#ffb000 #000000 bold",
        "slash.dim": "#71717a",
        "slash.desc": "#52525b",
        "success": "#00ff00",
        "error": "#ff0000",
        "dim": "#52525b",
        "header": "#ffb000 bold",
        "meta": "#71717a",
        "placeholder": "#52525b",  # Ghost placeholder text
        "auto-suggestion": "#52525b",  # Ghost auto-suggest text
    }
)

console = Console()


# ── Helpers ────────────────────────────────────────────────────────────


def _match(buf: str) -> list[tuple[str, str, str]]:
    s = buf.strip()
    if not s.startswith("/"):
        return []
    tok = s.split(maxsplit=1)[0].lower()
    if tok in ("", "/"):
        return _COMMANDS
    return [c for c in _COMMANDS if c[0].startswith(tok)]


# ── Commands ───────────────────────────────────────────────────────────


def _help_text() -> str:
    lines = [f"  {sig:<28} {desc}" for _, sig, desc in _COMMANDS]
    lines.append("\n  Or type directly: lunch 50 (= /book lunch 50)")
    return "\n".join(lines)


def _select_keybindings(default_value: str | None = None) -> KeyBindings:
    """Tab accepts inline suggestion or placeholder, like Cursor / fish shell."""
    kb = KeyBindings()

    @kb.add("tab")
    def _tab(event) -> None:
        b = event.app.current_buffer
        suggestion = b.suggestion
        if suggestion:
            sug_text = suggestion.text
            if " → " in sug_text:
                full_name = sug_text.split(" → ", 1)[1]
                b.text = full_name
                b.cursor_position = len(full_name)
            else:
                b.insert_text(sug_text)
        elif not b.text.strip() and default_value:
            # Empty buffer + placeholder visible → accept placeholder
            b.text = default_value
            b.cursor_position = len(default_value)

    return kb


async def _ask_select(
    prompt_text: str,
    options: list[str],
    _history: FileHistory,
    aliases: dict[str, str] | None = None,
    default: str | None = None,
) -> str | None:
    """Prompt with inline ghost-text suggestions (Cursor / fish style).

    - Empty input: show `default` (or first option) as dim placeholder
    - While typing: show auto-suggest ghost-text after cursor
    - Tab: accept suggestion
    """
    suggest = _InlineSuggest(options, aliases=aliases, default=default)

    # Resolve placeholder text (shown when buffer is empty)
    placeholder_text = default
    if not placeholder_text and options:
        placeholder_text = options[0]
    placeholder = (
        FormattedText([("class:placeholder", placeholder_text)])
        if placeholder_text
        else None
    )

    session = PromptSession(
        message=[("class:prompt", f"   {prompt_text} ")],
        auto_suggest=suggest,
        placeholder=placeholder,
        key_bindings=_select_keybindings(default_value=placeholder_text),
        style=_STYLE,
    )
    try:
        result = await session.prompt_async()
        if not result:
            # User pressed Enter on empty input → accept the placeholder default
            if placeholder_text:
                return placeholder_text
            return None
        # If user accepted a suggestion like " → 汇丰ONE(3197)", extract the actual name
        if " → " in result:
            result = result.split(" → ", 1)[1].strip()
        return result
    except (EOFError, KeyboardInterrupt):
        return None


async def _ask_input(prompt_text: str, history: FileHistory) -> str | None:
    """Simple text input prompt (no completions)."""
    session = PromptSession(
        message=[("class:prompt", f"   {prompt_text} ")],
        history=history,
        style=_STYLE,
    )
    try:
        return await session.prompt_async()
    except (EOFError, KeyboardInterrupt):
        return None


async def _cmd_book(
    text: str,
    ledger_id: str | None,
    history: FileHistory,
    *,
    market_data_provider: MarketDataProvider,
) -> str:
    await initialize_ledger_engine()
    repo = LedgerTransactionRepository(
        ledger_id=ledger_id,
        market_data_provider=market_data_provider,
    )
    clean_text = text.split("@", 1)[0].strip() if "@" in text else text.strip()
    habit_defaults = await HabitService(
        market_data_provider=market_data_provider
    ).get_defaults(clean_text, ledger_id=ledger_id)

    # ── Step 1: Ledger ──────────────────────────────────────────────────
    effective_ledger_id = ledger_id
    ledgers = await LedgerRepository().list_ledgers()

    if not effective_ledger_id:
        if len(ledgers) == 1:
            effective_ledger_id = ledgers[0].get("id")
        else:
            return "  [red]Canonical ledger is unavailable[/]"

    # Scope repo to selected ledger
    repo = LedgerTransactionRepository(
        ledger_id=effective_ledger_id,
        market_data_provider=market_data_provider,
    )

    # ── Step 2: AI Parse (with correct ledger context) ──────────────────
    svc = TransactionParseService(market_data_provider=market_data_provider)
    p = await svc.parse(clean_text)

    tx_type = p.get("type", "expense")
    amount = Decimal(str(p.get("amount", 0)))
    desc = p.get("description", "")
    date_str = p.get("date", ledger_business_date().isoformat())
    src_id = p.get("source_account_id")
    cat_name = p.get("category_name")

    # ── Step 3: Fill missing fields interactively ───────────────────────
    selected_ledger = next(
        (ledger for ledger in ledgers if ledger.get("id") == effective_ledger_id),
        None,
    )
    if not selected_ledger or not selected_ledger.get("reporting_currency"):
        raise RuntimeError("Selected ledger Settings currency is missing")
    ledger_ccy = str(selected_ledger["reporting_currency"])
    # Amount
    while amount <= 0:
        res = await _ask_input(f"Amount ({ledger_ccy}):", history)
        if not res:
            return "  [red]Cancelled[/]"
        with suppress(Exception):
            amount = Decimal(res)

    # Description
    if not desc or not desc.strip():
        res = await _ask_input("Description:", history)
        if not res:
            return "  [red]Cancelled[/]"
        desc = res

    # Account (with inline ghost-text + alias matching)
    accs = await repo.get_all_accounts()
    if not src_id:
        acc_names = [a.get("name") for a in accs if a.get("name")]
        # Build aliases: common English abbreviations → full Chinese name
        # e.g. "hsbc" → "汇丰ONE(3197)", extract from parentheses or known patterns
        acc_aliases: dict[str, str] = {}
        for a in accs:
            name = a.get("name", "")
            if not name:
                continue
            # Use lowercase full name as alias too
            acc_aliases[name.lower()] = name
            # Extract content in parentheses as alias: "汇丰ONE(3197)" → "3197"
            import re as _re

            paren = _re.search(r"\(([^)]+)\)", name)
            if paren:
                acc_aliases[paren.group(1).lower()] = name
            # Common bank abbreviations
            _bank_map = {
                "hsbc": "汇丰",
                "boc": "中银",
                "icbc": "工商",
                "ccb": "建设",
                "cmb": "招商",
                "citi": "花旗",
                "sc": "渣打",
                "hang seng": "恒生",
                "dbs": "星展",
            }
            for abbr, cn in _bank_map.items():
                if cn in name.lower() or abbr in name.lower():
                    acc_aliases[abbr] = name
        res = await _ask_select(
            "Account:",
            acc_names,
            history,
            aliases=acc_aliases,
            default=habit_defaults.account_name,
        )
        if not res:
            return "  [red]Cancelled[/]"
        src_id = _fuzzy_match_account(res, accs)
        if not src_id:
            return "  [red]Invalid account[/]"

    # Category (with fuzzy auto-complete from real DB)
    cats = [
        category
        for category in await repo.get_categories()
        if category.get("type") == tx_type
    ]
    cat_options = [
        str(category.get("full_path") or category.get("name"))
        for category in cats
        if category.get("name")
    ]
    if not cat_name:
        res = await _ask_select(
            "Category:",
            cat_options,
            history,
            default=habit_defaults.category_name,
        )
        if not res:
            return "  [red]Cancelled[/]"
        cat_name = res
    normalized_category = str(cat_name or "").strip().casefold()
    category_matches = [
        category
        for category in cats
        if normalized_category
        in {
            str(category.get("name") or "").strip().casefold(),
            str(category.get("full_path") or "").strip().casefold(),
        }
    ]
    if len(category_matches) != 1:
        return "  [red]Category must resolve to one category path[/]"
    selected_category = category_matches[0]
    category_id = str(selected_category["id"])
    cat_name = str(selected_category.get("full_path") or selected_category["name"])

    # ── Step 4: Confirmation Card ───────────────────────────────────────
    try:
        tx_date = date.fromisoformat(date_str)
    except Exception:
        tx_date = ledger_business_date()

    acc_name = next((a.get("name") for a in accs if a.get("id") == src_id), "Unknown")
    selected_account = next((a for a in accs if a.get("id") == src_id), None)
    if not selected_account or not selected_account.get("currency_code"):
        raise RuntimeError("Selected account currency is missing")
    acc_ccy = str(selected_account["currency_code"])
    ledger_name = next(
        (
            ledger.get("name")
            for ledger in ledgers
            if ledger.get("id") == effective_ledger_id
        ),
        "Default",
    )

    confirm_table = Table(box=None, show_header=False, padding=(0, 2))
    confirm_table.add_column(style="#71717a", width=15)
    confirm_table.add_column(style="bold #ffb000")
    confirm_table.add_row("Ledger", ledger_name.capitalize())
    confirm_table.add_row("Type", tx_type.capitalize())
    confirm_table.add_row("Amount", f"{acc_ccy} {amount:,.2f}")
    confirm_table.add_row("Description", desc.capitalize())
    confirm_table.add_row("Account", acc_name.capitalize())
    confirm_table.add_row("Category", cat_name.capitalize() if cat_name else "None")
    confirm_table.add_row("Date", tx_date.isoformat())

    console.print("\n")
    console.print(
        Panel(
            confirm_table,
            title="[bold #ffb000] Transaction preview [/]",
            border_style="#3f3f46",
            padding=(1, 2),
            width=60,
        )
    )
    console.print("\n")

    # ── Step 5: Confirm & Execute ───────────────────────────────────────
    ans = await _ask_input("Confirm? (y/n):", history)
    if not ans or ans.lower() not in ("y", "yes"):
        return "  [red]Transaction cancelled[/]"

    payload = {
        "type": tx_type,
        "amount": amount,
        "description": desc,
        "date": tx_date.isoformat(),
        "transaction_date": tx_date.isoformat(),
        "category_id": category_id,
        "tags": [],
    }
    if tx_type == "income":
        payload["destination_account_id"] = src_id
    else:
        payload["source_account_id"] = src_id
    result = await LedgerTransactionModule(
        effective_ledger_id,
        market_data_provider=market_data_provider,
    ).create(payload)
    if not result.get("success") or result.get("transaction") is None:
        return "  [red]Create failed[/]"

    cat_disp = f" [dim][{cat_name.capitalize()}][/]" if cat_name else ""
    return f"\n\n  [green]✓[/] {desc.capitalize()} {acc_ccy} {amount:,.2f}{cat_disp}"


async def _cmd_query(
    scope: str,
    ledger_id: str | None,
    *,
    market_data_provider: MarketDataProvider,
) -> str:
    today = ledger_business_date()
    lo = scope.lower() if scope else ""
    if lo == "today":
        s = e = today
        title = "Today"
    elif lo == "week":
        s = today - timedelta(days=today.weekday())
        e = today
        title = "This week"
    else:
        s = today.replace(day=1)
        e = today
        title = "This month"

    await initialize_ledger_engine()
    repo = LedgerTransactionRepository(
        ledger_id=ledger_id,
        market_data_provider=market_data_provider,
    )
    items = await repo.get_by_date_range(start_date=s, end_date=e)
    if not items:
        return f"No transactions for {title}"

    # Inner table: no box, Bloomberg data density
    HEADER_LINE = box.Box("    \n    \n────\n    \n    \n    \n    \n    \n")
    tbl = Table(
        show_header=True,
        header_style="bold #ffb000",
        border_style="#3f3f46",
        box=HEADER_LINE,
        padding=(0, 2),
        pad_edge=False,
        show_edge=False,
        show_lines=False,
        collapse_padding=True,
        expand=True,
    )
    tbl.add_column("DATE", width=12, style="#a1a1aa")
    tbl.add_column("DESCRIPTION", ratio=1, style="#ffffff")
    tbl.add_column("AMOUNT", justify="right", width=16)
    tbl.add_column("ACCOUNT", width=20, style="#71717a")

    te = ti = Decimal("0")
    for tx in items:
        dt = tx.date.isoformat() if hasattr(tx.date, "isoformat") else str(tx.date)
        tp = getattr(tx, "transaction_type", None) or getattr(tx, "type", "expense")
        ts = getattr(tp, "value", str(tp))
        am = getattr(tx, "amount", Decimal("0"))
        ds = (getattr(tx, "description", "") or "")[:30].upper()
        ac = (getattr(tx, "source_account", "") or "")[:20].upper()

        if ts.lower() in ("expense", "支出"):
            te += am
            a = f"[#ef4444]{am:,.2f}[/]"
        elif ts.lower() in ("income", "收入"):
            ti += am
            a = f"[#22c55e]{am:,.2f}[/]"
        else:
            a = f"{am:,.2f}"

        tbl.add_row(dt, ds, a, ac)

    # Panel with data table
    console.print("")
    console.print(
        Panel(
            tbl,
            title=f"[bold #ffb000] {title} · {len(items)} transactions [/]",
            border_style="#3f3f46",
            padding=(1, 2),
        )
    )

    # Summary bar below panel — right-aligned to match AMOUNT column
    n = ti - te
    net_color = "#22c55e" if n >= 0 else "#ef4444"
    console.print(
        f"    [#52525b]EXPENSE[/] [#ef4444]{te:,.2f}[/]"
        f"    [#52525b]INCOME[/] [#22c55e]{ti:,.2f}[/]"
        f"    [#52525b]NET[/] [{net_color}]{n:,.2f}[/]\n"
    )
    return ""


async def _dispatch(
    line: str,
    ledger_id: str | None,
    history: FileHistory,
    *,
    market_data_provider: MarketDataProvider,
) -> str | None:
    """None → exit, str → response."""
    raw = line.strip()
    if not raw:
        return ""
    parts = raw.split(maxsplit=1)
    cmd, rest = parts[0].lower(), (parts[1].strip() if len(parts) > 1 else "")
    if cmd == "/help":
        return f"\n{_help_text()}\n"
    if cmd in ("/exit", "/quit", "/q"):
        return None
    if cmd == "/query":
        return await _cmd_query(
            rest or "month",
            ledger_id,
            market_data_provider=market_data_provider,
        )
    if cmd == "/book":
        if not rest:
            return "\n  [yellow]Usage: /book lunch 50[/]\n"
        return await _cmd_book(
            rest,
            ledger_id,
            history,
            market_data_provider=market_data_provider,
        )
    if cmd in ("/memory", "/forget"):
        return await _cmd_memory_dispatch(cmd, rest)
    if not raw.startswith("/"):
        return await _cmd_book(
            raw,
            ledger_id,
            history,
            market_data_provider=market_data_provider,
        )
    return f"\n  [red]Unknown command: {cmd}[/]\n"


async def _cmd_memory_dispatch(cmd: str, args: str) -> str:
    """Dispatch ``/memory`` / ``/forget`` from the REPL.

    Lazy-imports the curated-memory wiring so single-tenant operators
    who never enable the feature don't pay the extra cold-start cost.
    Returns a Rich-formatted line ready for ``console.print``.
    """
    from vestry.cli.slash_memory import (
        cmd_forget,
        cmd_memory,
    )
    from vestry.config import settings as _settings
    from vestry.presentation.dependencies.providers import (
        get_curated_memory_service,
        get_memory_service,
    )

    if not _settings.use_curated_memory:
        return "\n  [red]Curated memory is disabled (use_curated_memory=False)[/]\n"

    curated = get_curated_memory_service()
    if curated is None:
        return "\n  [red]Curated memory service is unavailable[/]\n"

    memory_service = get_memory_service()
    user_id = getattr(memory_service, "_default_user_id", "default")

    if cmd == "/memory":
        result = await cmd_memory(user_id=user_id, curated=curated, args=args)
    elif cmd == "/forget":
        result = await cmd_forget(user_id=user_id, curated=curated, args=args)
    else:
        raise AssertionError(f"unsupported memory command: {cmd}")

    colour = {
        "ok": "green",
        "noop": "dim",
        "warn": "yellow",
        "error": "red",
    }.get(result.status, "dim")
    return f"\n  [{colour}]{result.message}[/]\n"


# ── One-shot input app (input + slash panel, no gap) ────────────────────


async def _run_input_app(history: FileHistory) -> str | None:
    """Run the bordered input and slash panel, returning submitted text if any."""
    buf = Buffer(
        multiline=False, history=history, auto_suggest=AutoSuggestFromHistory()
    )
    sel = {"i": 0}
    show_slash = Condition(lambda: buf.text.strip().startswith("/"))

    def _slash_text() -> FormattedText:
        items = _match(buf.text)
        if not items:
            sel["i"] = 0
            return FormattedText([])
        sel["i"] = max(0, min(sel["i"], len(items) - 1))
        cmd_w = 34  # Min width for "/query [today|week|month]"
        fs: list[tuple[str, str]] = []
        fs.append(("", "\n"))  # Compact top padding
        for i, (_, sig, desc) in enumerate(items):
            if i == sel["i"]:
                arrow = "→"
                fs.append(("class:slash.dim", f"{arrow} "))
                fs.append(("class:slash.sel", sig))
                pad_w = max(0, cmd_w - len(sig) - 2)
                fs.append(("", " " * pad_w))
            else:
                arrow = " "
                left = f"{arrow} {sig}".ljust(cmd_w)
                fs.append(("class:slash.dim", left))
            fs.append(("class:slash.desc", f"{desc}\n"))
            fs.append(("", "\n"))
        if len(items) >= 8:
            fs.append(("class:slash.dim", " ↓ more below\n\n"))
        return FormattedText(fs)

    kb = KeyBindings()

    @kb.add("enter")
    def _enter(ev) -> None:
        raw = buf.text.strip()
        items = _match(raw)
        if raw.startswith("/") and items:
            base = items[sel["i"]][0]
            tok = raw.split(maxsplit=1)[0].lower()
            has_args = " " in raw
            if not has_args and tok != base:
                buf.text = base + (" " if base in ("/book", "/query") else "")
                buf.cursor_position = len(buf.text)
                return
            if not has_args and base in ("/book", "/query"):
                buf.text = base + " "
                buf.cursor_position = len(buf.text)
                return
        sel["i"] = 0
        ev.app.exit(result=buf.text)

    @kb.add("up", filter=show_slash)
    def _up(_e) -> None:
        items = _match(buf.text)
        if items:
            sel["i"] = (sel["i"] - 1) % len(items)

    @kb.add("down", filter=show_slash)
    def _dn(_e) -> None:
        items = _match(buf.text)
        if items:
            sel["i"] = (sel["i"] + 1) % len(items)

    @kb.add("escape")
    def _esc(_ev) -> None:
        buf.reset()
        sel["i"] = 0

    @kb.add("c-d")
    def _quit(ev) -> None:
        ev.app.exit(result=None)

    class _DimSlashProcessor(Processor):
        """Dims the /command portion once a space is typed after it."""

        def apply_transformation(self, transformation_input):
            fragments = transformation_input.fragments
            text = transformation_input.document.text
            # Check if text starts with /command and has a space after it
            if text.startswith("/") and " " in text:
                cmd_end = text.index(" ")
                # Rebuild fragments: dim the command part, keep rest normal
                new_frags = []
                pos = 0
                for style, frag_text, *rest in fragments:
                    frag_end = pos + len(frag_text)
                    if frag_end <= cmd_end:
                        # Entirely within command → dim
                        new_frags.append(("class:dim", frag_text, *rest))
                    elif pos >= cmd_end:
                        # Entirely after command → normal
                        new_frags.append((style, frag_text, *rest))
                    else:
                        # Spans the boundary → split
                        split = cmd_end - pos
                        new_frags.append(("class:dim", frag_text[:split]))
                        new_frags.append((style, frag_text[split:]))
                    pos = frag_end
                return Transformation(new_frags)
            return Transformation(fragments)

    # Layout: Frame(input) + slash panel — directly stacked, no gap
    # Use VSplit for precise "px-like" padding instead of spaces
    input_content = VSplit(
        [
            Window(width=1, char=" "),  # Reduced inner padding
            Window(width=1, content=FormattedTextControl([("class:prompt", "→")])),
            Window(width=1, char=" "),  # Gap after arrow
            Window(
                content=BufferControl(buf, input_processors=[_DimSlashProcessor()]),
                height=1,
            ),
        ],
        height=1,
    )

    slash_win = Window(
        FormattedTextControl(_slash_text),
        dont_extend_height=True,
        wrap_lines=False,
    )

    # Align slash panel with the arrow inside the frame
    # Frame border (1) + Inner padding (1) = 2 spaces offset
    root = HSplit(
        [
            Frame(
                input_content, height=3
            ),  # Fixed height for input box (1 line + 2 borders)
            ConditionalContainer(
                VSplit(
                    [
                        Window(width=2, char=" "),
                        slash_win,
                    ]
                ),
                filter=show_slash,
            ),
        ]
    )

    app: Application[str | None] = Application(
        layout=Layout(container=root, focused_element=buf),
        key_bindings=kb,
        style=_STYLE,
        full_screen=False,
        erase_when_done=True,
    )
    return await app.run_async()


# ── REPL loop ──────────────────────────────────────────────────────────


async def _repl(ledger_id: str | None) -> None:
    history = FileHistory(str(Path.home() / ".vestry_cli_history"))
    market_data_provider = MarketDataEngine()

    # Header (printed once)
    cwd = Path.cwd()
    git = "Git" if (cwd / ".git").exists() else "No-git"

    # Bloomberg-style top bar
    from vestry._version import __version__

    console.print(
        f"\n\n[bg:#ffb000] [#000000] Vestry Terminal v{__version__} [/] [/] "
        f"[bg:#3f3f46] [#ffffff] {cwd} [/] [/] "
        f"[bg:#52525b] [#ffffff] {git} [/] [/]\n"
    )

    console.print(" [yellow]>[/] [bold]Ready for financial operations[/]\n\n")
    console.print(
        " [dim]Help: type / for command list · Ctrl-D to terminate session[/]\n"
    )

    while True:
        try:
            line = await _run_input_app(history)
        except (EOFError, KeyboardInterrupt):
            break

        if line is None:
            break

        raw = line.strip()
        if not raw:
            continue

        # Sent message: slash command portion fades to dim
        parts = raw.split(maxsplit=1)
        if raw.startswith("/") and len(parts) > 1:
            display = f" [dim]{parts[0]}[/] {parts[1]}"
        elif raw.startswith("/"):
            display = f" [dim]{raw}[/]"
        else:
            display = f" {raw}"
        console.print(Panel(display, border_style="#3f3f46", padding=(0, 0)))
        print()  # Single blank line before response

        try:
            result = await _dispatch(
                raw,
                ledger_id,
                history,
                market_data_provider=market_data_provider,
            )
        except Exception as exc:
            result = f"Error: {exc}"

        if result is None:
            break
        if result:
            # Daytona style: success checkmark
            if result.startswith("✓"):
                console.print(f" [green]✓[/]{result[1:]}\n")
            else:
                console.print(f"  {result}\n\n\n")


# ── Public API ─────────────────────────────────────────────────────────


def run_repl(ledger_id: str | None = None) -> None:
    asyncio.run(_repl(ledger_id))


def run_slash_command(line: str, ledger_id: str | None = None) -> None:
    history = FileHistory(str(Path.home() / ".vestry_cli_history"))

    async def _once() -> None:
        r = await _dispatch(
            line,
            ledger_id,
            history,
            market_data_provider=MarketDataEngine(),
        )
        if r:
            console.print(r)

    asyncio.run(_once())
