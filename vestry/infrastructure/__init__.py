"""Infrastructure adapters for external clients and storage services."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vestry.infrastructure.clients.market import MarketDataClient


def __getattr__(name: str) -> Any:
    if name == "MarketDataClient":
        from vestry.infrastructure.clients.market import MarketDataClient

        globals()[name] = MarketDataClient
        return MarketDataClient
    raise AttributeError(name)

__all__ = ["MarketDataClient"]
