"""Typed directives for Vestry's specialist Quant and Scout agents."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class QuantDirectives(BaseModel):
    """
    Directives for Quant Agent to perform ledger analysis.

    SECURITY NOTE: `target_categories_intent` stores user intent keywords,
    NOT canonical category names. Quant Agent fuzzy-matches these against
    real ledger categories.
    """

    analysis_mode: Literal[
        "deep_scan", "specific_query", "simulation", "balance_check"
    ] = Field(
        ...,
        description=(
            "Analysis mode. "
            "'deep_scan': Full financial health scan. "
            "'specific_query': Query specific categories. "
            "'simulation': Future scenario projection. "
            "'balance_check': Simple current balance lookup."
        ),
    )

    target_categories_intent: list[str] = Field(
        default_factory=list,
        description=(
            "User intent keywords for account categories, e.g., ['Coffee', 'Travel', 'Rent']. "
            "Do NOT generate canonical DB keys. Quant Agent will fuzzy-match these."
        ),
    )

    time_window_months: int = Field(
        default=3,
        ge=1,
        le=60,
        description="Time window in months to look back for historical data.",
    )

    as_of: date | None = Field(
        default=None,
        description=(
            "User-local position date anchoring every ledger read in this analysis."
        ),
    )

    simulation_params: dict | None = Field(
        default=None,
        description=(
            "Simulation parameters when mode is 'simulation'. "
            "Schema: {'amount': float, 'currency': str, 'frequency': 'one-off'|'monthly'}"
        ),
    )

    shock_profile: Literal["mild", "standard", "severe"] | None = Field(
        default=None,
        description=(
            "Stress test preset for deep_scan. "
            "'mild' = small income/expense shock, 'standard' = baseline, "
            "'severe' = larger shock. If set, used when explicit shock values are omitted."
        ),
    )

    shock_income_drop_pct: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description="Income drop percentage for shock simulation (e.g., 0.2 = 20%).",
    )

    shock_expense_increase_pct: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description="Expense increase percentage for shock simulation (e.g., 0.15 = 15%).",
    )


class ScoutDirectives(BaseModel):
    """
    Directives for Scout Agent to gather external intelligence.

    COST NOTE: Set `should_search=False` to skip search API calls entirely.

    x.ai Integration:
    - When `use_x_search=True`, will include X/Twitter search for real-time sentiment.
    - `x_search_focus` can specify Twitter-specific search syntax (e.g., 'from:elonmusk $TSLA').
    """

    should_search: bool = Field(
        default=False,
        description="Whether to invoke external search engine API. False = no API cost.",
    )

    search_topic: str = Field(
        default="",
        description="Exact query string for the search engine. Only used if should_search=True.",
    )

    target_tickers: list[str] = Field(
        default_factory=list,
        description="Explicit financial instrument codes, e.g., ['AAPL', 'USDJPY=X', 'BTC-USD'].",
    )

    fetch_macro: bool = Field(
        default=False,
        description="Whether to fetch macroeconomic data (CPI, GDP, interest rates).",
    )

    # Phase 2: X/Twitter Search Integration
    use_x_search: bool = Field(
        default=False,
        description=(
            "Whether to search X/Twitter for real-time market sentiment. "
            "Requires xai_x_search_enabled in settings. Adds social signals to analysis."
        ),
    )

    x_search_focus: str = Field(
        default="",
        description=(
            "Optional X/Twitter-specific search focus. "
            "Supports Twitter search syntax like '$AAPL earnings', 'from:elonmusk crypto', etc. "
            "If empty, will derive focus from search_topic and target_tickers."
        ),
    )

    # Phase 4: Agentic Mode
    use_agentic_mode: bool = Field(
        default=False,
        description=(
            "Enable full agentic multi-turn execution for complex research tasks. "
            "Agent will autonomously decide which tools to use and how many turns. "
            "Higher cost but deeper analysis."
        ),
    )

    max_turns: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Maximum agent turns when use_agentic_mode=True. More turns = deeper research.",
    )
