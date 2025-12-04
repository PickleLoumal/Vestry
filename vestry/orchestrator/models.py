"""
Orchestrator Contracts (v2.0 - Hardened).

These are the legal documents for inter-agent communication.
All fields have strict types and descriptions to guide LLM output.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class QuantDirectives(BaseModel):
    """
    Directives for Quant Agent to perform ledger analysis.
    
    SECURITY NOTE: `target_categories_intent` stores user intent keywords,
    NOT final BQL paths. Quant Agent MUST fuzzy-match these against real accounts.
    """
    
    analysis_mode: Literal["deep_scan", "specific_query", "simulation", "balance_check"] = Field(
        ...,
        description=(
            "Analysis mode. "
            "'deep_scan': Full financial health scan. "
            "'specific_query': Query specific categories. "
            "'simulation': Future scenario projection. "
            "'balance_check': Simple current balance lookup."
        )
    )
    
    target_categories_intent: List[str] = Field(
        default_factory=list,
        description=(
            "User intent keywords for account categories, e.g., ['Coffee', 'Travel', 'Rent']. "
            "Do NOT generate full BQL paths. Quant Agent will fuzzy-match these."
        )
    )
    
    time_window_months: int = Field(
        default=12,
        ge=1,
        le=60,
        description="Time window in months to look back for historical data."
    )
    
    simulation_params: Optional[dict] = Field(
        default=None,
        description=(
            "Simulation parameters when mode is 'simulation'. "
            "Schema: {'amount': float, 'currency': str, 'frequency': 'one-off'|'monthly'}"
        )
    )


class ScoutDirectives(BaseModel):
    """
    Directives for Scout Agent to gather external intelligence.
    
    COST NOTE: Set `should_search=False` to skip Tavily API calls entirely.
    """
    
    should_search: bool = Field(
        default=False,
        description="Whether to invoke external search engine API. False = no API cost."
    )
    
    search_topic: str = Field(
        default="",
        description="Exact query string for the search engine. Only used if should_search=True."
    )
    
    target_tickers: List[str] = Field(
        default_factory=list,
        description="Explicit financial instrument codes, e.g., ['AAPL', 'USDJPY=X', 'BTC-USD']."
    )
    
    fetch_macro: bool = Field(
        default=False,
        description="Whether to fetch macroeconomic data (CPI, GDP, interest rates)."
    )


class ExecutionPlan(BaseModel):
    """
    Master execution blueprint output by the Orchestrator.
    
    This is the single source of truth for what Scout and Quant should do.
    """
    
    intent_summary: str = Field(
        ...,
        description="One-sentence technical summary of user intent."
    )
    
    current_date_context: str = Field(
        ...,
        description="System date when this plan was generated (YYYY-MM-DD format)."
    )
    
    quant_config: QuantDirectives = Field(
        ...,
        description="Configuration for Quant Agent."
    )
    
    scout_config: ScoutDirectives = Field(
        ...,
        description="Configuration for Scout Agent."
    )
    
    reasoning: str = Field(
        ...,
        description="Chain of Thought: Why was this execution path chosen?"
    )
    
    @classmethod
    def fallback_default(cls, reason: str = "Fallback due to planning failure") -> "ExecutionPlan":
        """
        Create a safe default plan for graceful degradation.
        
        Used when Orchestrator encounters errors (JSON parse failure, LLM timeout, etc.).
        Defaults to Deep Scan mode with no external searches.
        """
        return cls(
            intent_summary="Fallback: Default financial health scan.",
            current_date_context=datetime.now().strftime("%Y-%m-%d"),
            quant_config=QuantDirectives(
                analysis_mode="deep_scan",
                target_categories_intent=[],
                time_window_months=12,
                simulation_params=None
            ),
            scout_config=ScoutDirectives(
                should_search=False,
                search_topic="",
                target_tickers=[],
                fetch_macro=False
            ),
            reasoning=reason
        )

