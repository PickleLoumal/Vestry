"""
Data models for Scout Agent.
Enforces strict schema for Intent, Tasks, and Output Payload.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ScoutTask(BaseModel):
    """Input task from User or System."""

    query: str
    context: list[str] = Field(default_factory=list)
    depth: Literal["shallow", "deep"] = "shallow"

    def cache_key(self) -> str:
        """Generates a normalized cache key."""
        ctx_str = "-".join(sorted(self.context))
        # Normalize query: lowercase and strip
        q_str = self.query.lower().strip()
        return f"scout:v1:{q_str}:{ctx_str}:{self.depth}"


class ScoutIntent(BaseModel):
    """The planner's output: execution plan."""

    intent_type: Literal["macro", "company", "crypto", "general", "simulation"] = Field(
        default="general", description="Primary category of the request"
    )
    search_queries: list[str] = Field(
        default_factory=list, description="Specific queries for web search engine"
    )
    tickers: list[str] = Field(
        default_factory=list,
        description="Financial tickers to fetch market data for (e.g., AAPL, BTC-USD)",
    )
    requires_macro: bool = Field(
        default=False,
        description="Whether to fetch macro-economic indicators (CPI, GDP)",
    )
    # New field for simulation parameters
    simulation_params: dict[str, Any] | None = Field(
        default=None,
        description="Parameters for spending simulation (amount, currency, etc.)",
    )


class SearchResult(BaseModel):
    """Raw result from a search engine."""

    title: str
    url: str
    content: str
    score: float = 0.0
    source: str = "web"


class MarketDataSnapshot(BaseModel):
    """Standardized market data entry."""

    ticker: str
    price: float
    currency: str
    pe_ratio: float | None = None
    volatility_30d: float | None = None
    change_percent: float | None = None
    source: str


class Signal(BaseModel):
    """A distilled insight signal."""

    type: Literal["risk", "opportunity", "info"]
    level: Literal["low", "medium", "high"]
    description: str
    citation: str | None = None

    # Phase 3: Enhanced citation fields for x.ai integration
    citation_url: str | None = None
    citation_type: Literal["web", "x", None] = None
    citation_id: str | None = None  # Corresponds to [[N]] in x.ai inline citations


class SocialSignal(BaseModel):
    """
    Signal derived from X/Twitter social media.

    Captures real-time market sentiment from social media discussions.
    Used when x_search is enabled in ScoutDirectives.
    """

    type: Literal["sentiment", "news", "rumor", "analysis"]
    level: Literal["low", "medium", "high"]
    description: str
    source_url: str | None = None
    author: str | None = None
    engagement_score: float = 0.0  # Normalized engagement (likes, retweets)
    timestamp: str | None = None  # ISO format tweet timestamp


class IntelligencePayload(BaseModel):
    """The final output contract for Scout."""

    source: str = "scout:hybrid"
    timestamp: str
    query: str
    intent: ScoutIntent
    summary: str
    signals: list[Signal]
    market_data: dict[str, MarketDataSnapshot] = Field(default_factory=dict)
    macro_data: dict[str, Any] = Field(default_factory=dict)
    source_urls: list[str] = Field(default_factory=list)

    # Phase 2: Social signals from X/Twitter
    social_signals: list[SocialSignal] = Field(
        default_factory=list,
        description="Signals derived from X/Twitter search (requires use_x_search=True)",
    )

    # Phase 3: Structured citations from x.ai
    structured_citations: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Parsed inline citations from x.ai agent responses",
    )

    # Phase 4: Price extraction for affordability queries
    extracted_price: float | None = Field(
        default=None,
        description="Normalized total price extracted from search results",
    )
    price_currency: str | None = Field(
        default=None,
        description="ISO currency for extracted_price and price_breakdown",
    )
    price_breakdown: dict[str, float] | None = Field(
        default=None,
        description="Breakdown of costs by component (e.g., {'flights': 50000, 'hotels': 200000})",
    )
