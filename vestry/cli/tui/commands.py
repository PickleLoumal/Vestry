"""
Command palette provider for Vestry Textual app.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import click
from textual.command import DiscoveryHit, Hit, Hits, Provider
from typer.main import get_command

from vestry.cli.main import app as typer_app


@dataclass(frozen=True, slots=True)
class PaletteCommand:
    label: str
    help_text: str
    input_template: str


@runtime_checkable
class _PrefillTarget(Protocol):
    def prefill_input(self, text: str) -> None: ...


def _collect_typer_paths() -> list[PaletteCommand]:
    click_root = get_command(typer_app)
    if not isinstance(click_root, click.Group):
        return []

    out: list[PaletteCommand] = []

    def walk(group: click.Group, prefix: str = "") -> None:
        for name, command in sorted(group.commands.items(), key=lambda item: item[0]):
            full = f"{prefix} {name}".strip()
            help_text = (getattr(command, "help", "") or "").strip()
            out.append(
                PaletteCommand(
                    label=full,
                    help_text=help_text or "Typer subcommand",
                    input_template=f": {full}",
                )
            )
            if isinstance(command, click.Group):
                walk(command, full)

    walk(click_root)
    return out


def build_palette_commands() -> list[PaletteCommand]:
    slash = [
        PaletteCommand("/book", "Quick-add transaction", "/book "),
        PaletteCommand("/query", "Query transactions", "/query week"),
        PaletteCommand("/memory", "List curated memories", "/memory"),
        PaletteCommand("/forget", "Delete a curated memory", "/forget "),
        PaletteCommand("/dream", "Run memory consolidation", "/dream"),
        PaletteCommand("/help", "Show available slash commands", "/help"),
        PaletteCommand("/exit", "Quit interactive TUI", "/exit"),
    ]
    return [*slash, *_collect_typer_paths()]


class VestryCommandProvider(Provider):
    """Textual command provider for slash + Typer commands."""

    def _prefill_callback(self, value: str):
        def callback() -> None:
            app = self.app
            if isinstance(app, _PrefillTarget):
                app.prefill_input(value)

        return callback

    async def discover(self) -> Hits:
        for command in build_palette_commands():
            yield DiscoveryHit(
                command.label,
                self._prefill_callback(command.input_template),
                help=command.help_text,
            )

    async def search(self, query: str) -> Hits:
        matcher = self.matcher(query)
        for command in build_palette_commands():
            score = matcher.match(f"{command.label} {command.help_text}")
            if score <= 0:
                continue
            yield Hit(
                score,
                matcher.highlight(command.label),
                self._prefill_callback(command.input_template),
                help=command.help_text,
            )
