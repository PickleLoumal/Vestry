"""
Market Data Client.

Implements IMarketDataClient using yfinance and other data providers.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import yfinance as yf


class MarketDataClient:
    """
    Client for fetching market data.

    Implements IMarketDataClient protocol using yfinance.
    """

    async def get_quote(self, symbol: str) -> dict[str, Any]:
        """Get current quote for a symbol."""
        ticker = yf.Ticker(symbol)
        info = ticker.info

        return {
            "symbol": symbol,
            "price": info.get("regularMarketPrice") or info.get("previousClose"),
            "change": info.get("regularMarketChange"),
            "change_percent": info.get("regularMarketChangePercent"),
            "volume": info.get("regularMarketVolume"),
            "market_cap": info.get("marketCap"),
            "currency": info.get("currency", "USD"),
        }

    async def get_quotes(self, symbols: list[str]) -> dict[str, dict[str, Any]]:
        """Get current quotes for multiple symbols."""
        results: dict[str, dict[str, Any]] = {}

        for symbol in symbols:
            try:
                results[symbol] = await self.get_quote(symbol)
            except Exception as e:
                results[symbol] = {"symbol": symbol, "error": str(e)}

        return results

    async def get_exchange_rate(
        self,
        from_currency: str,
        to_currency: str,
    ) -> Decimal:
        """Get exchange rate between two currencies."""
        if from_currency == to_currency:
            return Decimal("1")

        # yfinance format for currency pairs
        symbol = f"{from_currency}{to_currency}=X"

        try:
            ticker = yf.Ticker(symbol)
            info = ticker.info
            rate = info.get("regularMarketPrice") or info.get("previousClose")
            return Decimal(str(rate)) if rate else Decimal("1")
        except Exception:
            return Decimal("1")

    async def get_macro_indicators(self) -> dict[str, Any]:
        """Get macroeconomic indicators."""
        indicators: dict[str, Any] = {}

        # Treasury yields
        treasury_symbols = {
            "^TNX": "us_10y_yield",
            "^FVX": "us_5y_yield",
            "^IRX": "us_3m_yield",
        }

        for symbol, name in treasury_symbols.items():
            try:
                ticker = yf.Ticker(symbol)
                info = ticker.info
                indicators[name] = {
                    "value": info.get("regularMarketPrice"),
                    "change": info.get("regularMarketChange"),
                }
            except Exception:
                indicators[name] = {"value": None, "error": "Failed to fetch"}

        # Major indices
        index_symbols = {
            "^GSPC": "sp500",
            "^DJI": "dow",
            "^IXIC": "nasdaq",
            "^VIX": "vix",
        }

        for symbol, name in index_symbols.items():
            try:
                ticker = yf.Ticker(symbol)
                info = ticker.info
                indicators[name] = {
                    "value": info.get("regularMarketPrice"),
                    "change_percent": info.get("regularMarketChangePercent"),
                }
            except Exception:
                indicators[name] = {"value": None, "error": "Failed to fetch"}

        return indicators

