"""
Orchestrator Contracts (v5.0).

Core schemas for tool routing and agent directives:
- QuantDirectives: Configuration for Quant Agent
- ScoutDirectives: Configuration for Scout Agent
- ToolCallSpec: Tool invocation request
- OrchestrationResult: Output from tool-driven orchestrator
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

# These imports are needed at runtime for Pydantic model validation
from vestry.agents.quant.models import QuantReport, SpendingSimulationReport
from vestry.domain.health import DataHealthReport
from vestry.infrastructure.rag.models import KnowledgeEntry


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
    Tool call request with optional dependency and parameter injection.

    Supports:
    - Parallel execution: Tools without depends_on run concurrently
    - Sequential execution: Tools with depends_on wait for dependencies
    - Parameter injection: inject_from maps output fields to input arguments

    Example:
        {
            "name": "quant_simulate_spending",
            "arguments": {"expense_currency": "HKD"},
            "depends_on": ["scout_web_search"],
            "inject_from": {"expense_amount": "scout_web_search.extracted_price"}
        }

    This will:
    1. Wait for scout_web_search to complete
    2. Extract `extracted_price` from scout's output
    3. Inject it as `expense_amount` argument
    4. Then execute quant_simulate_spending
    """

    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)

    depends_on: list[str] = Field(
        default_factory=list,
        description=(
            "List of tool names this tool depends on. "
            "This tool will wait for all dependencies to complete before execution."
        ),
    )

    inject_from: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Map of argument_name -> 'tool_name.output_field' for parameter injection. "
            "Example: {'expense_amount': 'scout_web_search.extracted_price'} "
            "will extract extracted_price from scout's output and inject as expense_amount."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_inject_from(cls, data: Any) -> Any:
        """Move non-injection literals from inject_from → arguments.

        LLMs sometimes put raw values (e.g. ``{"z_threshold": 2.5}``) in
        ``inject_from`` instead of ``arguments``.  A valid injection value
        must be a string matching ``"tool_name.field"`` (contains a dot).
        Anything else is a misplaced literal and gets relocated.
        """
        if not isinstance(data, dict):
            return data
        inject = data.get("inject_from")
        if not inject or not isinstance(inject, dict):
            return data

        misplaced: list[str] = []
        for key, val in inject.items():
            if not isinstance(val, str) or "." not in val:
                misplaced.append(key)

        if misplaced:
            args = data.get("arguments") or {}
            if not isinstance(args, dict):
                args = {}
            for key in misplaced:
                args[key] = inject.pop(key)
            data["arguments"] = args

        return data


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
    strategist_output: dict[str, Any] | None = None
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    reasoning: str | None = None
    cfo_knowledge: list[KnowledgeEntry] = Field(
        default_factory=list,
        description="CFO knowledge entries retrieved during orchestration (for streaming reuse).",
    )
