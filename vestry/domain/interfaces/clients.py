"""
External client interfaces.

Define contracts for external service integrations.
"""

from __future__ import annotations

from abc import abstractmethod
from decimal import Decimal
from typing import Protocol

# Type aliases for market data (flexible structure from various providers)
QuoteData = dict[str, float | str | None]
MacroIndicators = dict[str, float | str | None]


class IMarketDataClient(Protocol):
    """
    Interface for market data access.

    Implementations may use yfinance, OpenBB, or other data providers.
    """

    @abstractmethod
    async def get_quote(self, symbol: str) -> QuoteData:
        """
        Get current quote for a symbol.

        Args:
            symbol: Ticker symbol (e.g., "AAPL", "BTC-USD").

        Returns:
            Quote data including price, change, volume, etc.
        """
        ...

    @abstractmethod
    async def get_quotes(self, symbols: list[str]) -> dict[str, QuoteData]:
        """
        Get current quotes for multiple symbols.

        Args:
            symbols: List of ticker symbols.

        Returns:
            Dictionary mapping symbols to their quote data.
        """
        ...

    @abstractmethod
    async def get_exchange_rate(
        self,
        from_currency: str,
        to_currency: str,
    ) -> Decimal:
        """
        Get exchange rate between two currencies.

        Args:
            from_currency: Source currency code (e.g., "USD").
            to_currency: Target currency code (e.g., "HKD").

        Returns:
            Exchange rate as Decimal.
        """
        ...

    @abstractmethod
    async def get_macro_indicators(self) -> MacroIndicators:
        """
        Get macroeconomic indicators.

        Returns:
            Dictionary of macro indicators (GDP, inflation, etc.).
        """
        ...


class ILLMClient(Protocol):
    """
    Interface for LLM (Large Language Model) interactions.

    Implementations may use OpenAI, Anthropic, local models, etc.
    """

    @abstractmethod
    async def complete(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 1000,
    ) -> str:
        """
        Generate a completion from the LLM.

        Args:
            prompt: The user prompt.
            system_prompt: Optional system/context prompt.
            temperature: Sampling temperature (0-1).
            max_tokens: Maximum tokens in response.

        Returns:
            Generated text response.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """Clean up resources."""
        ...
