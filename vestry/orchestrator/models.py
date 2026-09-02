"""Typed directives for Vestry's specialist Quant and Scout agents."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

SCOUT_MAX_TARGET_TICKERS = 25
SCOUT_MAX_TICKER_LENGTH = 32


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
            "User intent keywords for account categories, e.g., "
            "['Coffee', 'Travel', 'Rent']. "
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
            "Schema: {'amount': float, 'currency': str, "
            "'frequency': 'one-off'|'monthly'}"
        ),
    )

    shock_profile: Literal["mild", "standard", "severe"] | None = Field(
        default=None,
        description=(
            "Stress test preset for deep_scan. "
            "'mild' = small income/expense shock, 'standard' = baseline, "
            "'severe' = larger shock. If set, used when explicit shock values "
            "are omitted."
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
        description=(
            "Expense increase percentage for shock simulation (e.g., 0.15 = 15%)."
        ),
    )


class ScoutDirectives(BaseModel):
    """Directives for Scout's market and macro data responsibilities."""

    target_tickers: list[str] = Field(
        default_factory=list,
        description=(
            "Explicit financial instrument codes, e.g., "
            "['AAPL', 'USDJPY=X', 'BTC-USD']."
        ),
    )

    fetch_macro: bool = Field(
        default=False,
        description="Whether to fetch macroeconomic data (CPI, GDP, interest rates).",
    )
