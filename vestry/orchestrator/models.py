"""
Orchestrator Contracts (v5.0).

Core Pydantic schemas for inter-agent communication:
- QuantDirectives: Configuration for Quant Agent
- ScoutDirectives: Configuration for Scout Agent
- ExecutionPlan: Master execution blueprint with Intent routing

These schemas define the "contracts" between Orchestrator and Agents.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from vestry.orchestrator.taxonomy import Intent


class QuantDirectives(BaseModel):
    """
    Directives for Quant Agent to perform ledger analysis.

    SECURITY NOTE: `target_categories_intent` stores user intent keywords,
    NOT final BQL paths. Quant Agent MUST fuzzy-match these against real accounts.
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
            "Do NOT generate full BQL paths. Quant Agent will fuzzy-match these."
        ),
    )

    time_window_months: int = Field(
        default=12,
        ge=1,
        le=60,
        description="Time window in months to look back for historical data.",
    )

    simulation_params: dict | None = Field(
        default=None,
        description=(
            "Simulation parameters when mode is 'simulation'. "
            "Schema: {'amount': float, 'currency': str, 'frequency': 'one-off'|'monthly'}"
        ),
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


class ExecutionPlan(BaseModel):
    """
    Master execution blueprint output by the Orchestrator.

    This is the single source of truth for what Scout and Quant should do.
    Includes the classified Intent for routing decisions (required_agents, output_schema).
    """

    model_config = {"arbitrary_types_allowed": True}

    intent_summary: str = Field(
        ..., description="One-sentence technical summary of user intent."
    )

    intent_code: str = Field(
        ..., description="Intent code from taxonomy (e.g., 'affordability_check')."
    )

    required_agents: list[str] = Field(
        default_factory=lambda: ["scout", "quant", "strategist"],
        description="List of agents required for this intent (from taxonomy).",
    )

    output_schema: str = Field(
        default="general_advice",
        description="Output schema type from taxonomy (ResponseType value).",
    )

    current_date_context: str = Field(
        ..., description="System date when this plan was generated (YYYY-MM-DD format)."
    )

    quant_config: QuantDirectives = Field(
        ..., description="Configuration for Quant Agent."
    )

    scout_config: ScoutDirectives = Field(
        ..., description="Configuration for Scout Agent."
    )

    reasoning: str = Field(
        ..., description="Chain of Thought: Why was this execution path chosen?"
    )

    @classmethod
    def fallback_default(
        cls, reason: str = "Fallback due to planning failure"
    ) -> ExecutionPlan:
        """
        Create a safe default plan for graceful degradation.

        Used when Orchestrator encounters errors (JSON parse failure, LLM timeout, etc.).
        Defaults to Deep Scan mode with no external searches.
        """
        return cls(
            intent_summary="Fallback: Default financial health scan.",
            intent_code="general_advice",
            required_agents=["scout", "quant", "strategist"],
            output_schema="general_advice",
            current_date_context=datetime.now().strftime("%Y-%m-%d"),
            quant_config=QuantDirectives(
                analysis_mode="deep_scan",
                target_categories_intent=[],
                time_window_months=12,
                simulation_params=None,
            ),
            scout_config=ScoutDirectives(
                should_search=False,
                search_topic="",
                target_tickers=[],
                fetch_macro=False,
                use_x_search=False,
                x_search_focus="",
                use_agentic_mode=False,
                max_turns=5,
            ),
            reasoning=reason,
        )
