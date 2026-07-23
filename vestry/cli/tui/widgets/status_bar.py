"""
Top status bar widget for the Vestry Textual app.
"""

from __future__ import annotations

from datetime import date

from rich.text import Text
from textual.widgets import Static
from vestry._version import __version__
from vestry.ledger.business_date import ledger_business_date


class StatusBar(Static):
    """Single-line status bar with ledger, date, and app status."""

    def __init__(
        self,
        *,
        ledger_name: str = "All Ledgers",
        currency: str = "—",
        connected: bool = True,
        version: str = f"v{__version__}",
    ) -> None:
        super().__init__("", id="status-bar")
        self._ledger_name = ledger_name
        self._currency = currency
        self._connected = connected
        self._version = version

    def set_status(
        self,
        *,
        ledger_name: str | None = None,
        currency: str | None = None,
        connected: bool | None = None,
    ) -> None:
        """Update status details and re-render."""
        if ledger_name is not None:
            self._ledger_name = ledger_name
        if currency is not None:
            self._currency = currency
        if connected is not None:
            self._connected = connected
        self.refresh()

    def render(self) -> Text:
        left = f"LEDGER {self._ledger_name} [{self._currency}]"
        center = ledger_business_date().isoformat()
        right = f"{self._version} | {'ONLINE' if self._connected else 'OFFLINE'}"

        width = max(self.size.width, len(left) + len(center) + len(right) + 4)
        side_room = max(1, (width - len(center)) // 2)

        left_chunk = left[:side_room].ljust(side_room)
        right_chunk = right[-side_room:].rjust(side_room)

        text = Text()
        text.append(left_chunk, style="bold #ffb000")
        text.append(center, style="bold #a1a1aa")
        text.append(right_chunk, style="bold #a1a1aa")
        return text
