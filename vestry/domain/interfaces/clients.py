"""
External client interfaces.

Define contracts for external service integrations.
"""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol

# Type aliases for market data (flexible structure from various providers)
QuoteData = dict[str, float | str | None]
MacroIndicators = dict[str, float | str | None]


@dataclass
class SearchResultDTO:
    """
    Domain transfer object for search results.

    Used by ISearchClient implementations to return standardized results.
    """

    title: str
    url: str
    content: str
    score: float = 0.0
    source: str = "web"


@dataclass
class InlineCitation:
    """Inline citation from agentic search."""

    index: int
    url: str
    source_type: str = "web"


@dataclass
class ToolCall:
    """Record of a tool call made by agent."""

    name: str
    arguments: dict[str, str]
    result: str | None = None


@dataclass
class AgentSearchResultDTO:
    """
    Extended search result for agentic clients (x.ai).

    Includes citation metadata and tool call information.
    """

    content: str
    citations: list[str]
    inline_citations: list[InlineCitation]
    tool_calls: list[ToolCall]
    usage: dict[str, int]
    turns_used: int = 0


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


class ISearchClient(Protocol):
    """
    Interface for search operations.

    Implementations may use x.ai Agent Tools, DuckDuckGo, etc.
    Provides a unified interface for search across different providers.
    """

    @abstractmethod
    async def search(
        self,
        queries: list[str],
        depth: Literal["basic", "advanced"] = "basic",
    ) -> list[SearchResultDTO]:
        """
        Execute search queries.

        Args:
            queries: List of search queries.
            depth: Search depth - "basic" for quick results, "advanced" for deeper analysis.

        Returns:
            List of SearchResultDTO objects.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """Clean up resources."""
        ...


class IAgenticSearchClient(Protocol):
    """
    Interface for agentic search with multi-turn tool execution.

    Implementations use x.ai Agent Tools for autonomous research tasks.
    Supports parallel tool calls, inline citations, and progress tracking.
    """

    @abstractmethod
    async def execute_agentic(
        self,
        query: str,
        tools: list[str] | None = None,
        max_turns: int | None = None,
        enable_citations: bool = True,
        on_progress: Callable[[str], None] | None = None,
    ) -> AgentSearchResultDTO:
        """
        Execute an agentic search task.

        Args:
            query: The search/research query.
            tools: List of tools to enable (e.g., ["web_search", "x_search"]).
            max_turns: Maximum agent turns (None for server default).
            enable_citations: Include inline citations in response.
            on_progress: Optional callback for progress updates.

        Returns:
            AgentSearchResultDTO with full response and metadata.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """Clean up resources."""
        ...
