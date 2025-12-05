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
