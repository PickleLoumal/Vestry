"""
Bloomberg-inspired theme tokens and Textual CSS.
"""

from __future__ import annotations

PALETTE = {
    "background": "#1a1a1a",
    "surface": "#27272a",
    "panel": "#3f3f46",
    "primary": "#ffb000",
    "success": "#22c55e",
    "error": "#ef4444",
    "muted": "#a1a1aa",
    "dim": "#71717a",
    "text": "#f4f4f5",
}

APP_CSS = """
Screen {
    background: #1a1a1a;
    color: #f4f4f5;
}

#status-bar {
    background: #27272a;
    color: #f4f4f5;
    height: 1;
    dock: top;
}

#output-log {
    background: #1a1a1a;
    color: #e4e4e7;
    border: solid #52525b;
    min-height: 6;
}

#ledger-picker {
    background: #27272a;
    border: solid #52525b;
    color: #f4f4f5;
    max-height: 12;
    display: none;
}

.booking-field {
    display: none;
    height: 3;
}

#command-input {
    height: 3;
    border: solid #52525b;
    background: #27272a;
    color: #f4f4f5;
}

Footer {
    background: #27272a;
    color: #a1a1aa;
}
"""
