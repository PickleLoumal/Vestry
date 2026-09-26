"""Canonical ledger reads and stable financial metrics."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .agent import QuantAgent


def __getattr__(name: str) -> Any:
    if name == "QuantAgent":
        from .agent import QuantAgent

        return QuantAgent
    raise AttributeError(name)


__all__ = ["QuantAgent"]
