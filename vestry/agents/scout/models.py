"""Typed market and macro data contracts for Scout."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class MarketDataSnapshot(BaseModel):
    """Standardized market quote."""

    ticker: str
    price: float
    currency: str
    pe_ratio: float | None = None
    volatility_30d: float | None = None
    change_percent: float | None = None
    source: str


class Signal(BaseModel):
    """Deterministic signal derived from a market quote."""

    type: Literal["risk", "opportunity", "info"]
    level: Literal["low", "medium", "high"]
    description: str
    citation: str | None = None


class IntelligencePayload(BaseModel):
    """Scout's market and macro output contract."""

    source: str = "scout:market"
    timestamp: str
    summary: str
    signals: list[Signal]
    requested_tickers: list[str] = Field(default_factory=list)
    requested_macro: bool = False
    market_data: dict[str, MarketDataSnapshot] = Field(default_factory=dict)
    macro_data: dict[str, Any] = Field(default_factory=dict)
