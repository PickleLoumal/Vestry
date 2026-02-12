"""
Orchestrator contracts for LangGraph tool execution.

Core schemas:
- QuantDirectives: Quant agent execution directives
- ScoutDirectives: Scout agent execution directives
- ToolCallRecord: Executed tool call result
- OrchestrationResult: Data collection output for streaming synthesis
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

# These imports are needed at runtime for Pydantic model validation
from vestry.agents.quant.models import QuantReport, SpendingSimulationReport
from vestry.domain.health import DataHealthReport
from vestry.infrastructure.rag.models import KnowledgeEntry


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


class ToolCallSpec(BaseModel):
    """
    Legacy tool call request shape.

    LangGraph ReAct now owns tool ordering and argument decisions at runtime.
    We keep this lightweight model for compatibility with remaining call sites.
    """

    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)

    @property
    def depends_on(self) -> list[str]:
        """Compatibility shim for legacy scheduler code."""
        return []

    @property
    def inject_from(self) -> dict[str, str]:
        """Compatibility shim for legacy scheduler code."""
        return {}


class ToolCallRecord(BaseModel):
    """Recorded tool call with output or error."""

    name: str
    ok: bool
    output: dict[str, Any] | None = None
    error: str | None = None


class OrchestrationResult(BaseModel):
    """
    Result of tool-driven orchestration.

    Contains tool outputs and routing information for Presenter.
    """

    model_config = {"arbitrary_types_allowed": True}

    output_schema: str = Field(
        default="general_advice",
        description="ResponseType value for output tool selection.",
    )
    quant_report: QuantReport | SpendingSimulationReport | None = None
    scout_payload: dict[str, Any] | None = None
    health: DataHealthReport | None = None
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    reasoning: str | None = None
    cfo_knowledge: list[KnowledgeEntry] = Field(
        default_factory=list,
        description="CFO knowledge entries retrieved during orchestration (for streaming reuse).",
    )
