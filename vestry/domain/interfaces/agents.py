"""
Agent Interfaces (Protocols).

Define abstract contracts for all agents to enable:
1. Dependency Inversion (DIP) - depend on abstractions, not concretions
2. Testability - easy mocking for unit tests
3. Substitutability - swap implementations without changing consumers

Following Clean Architecture: Domain layer knows nothing about Infrastructure.
"""

from __future__ import annotations

from abc import abstractmethod
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from vestry.agents.quant.models import (
        QuantReport,
        QuantResultWithHealth,
        SpendingSimulationReport,
    )
    from vestry.agents.scout.models import IntelligencePayload, ScoutTask
    from vestry.orchestrator.models import (
        ExecutionPlan,
        QuantDirectives,
        ScoutDirectives,
    )
    from vestry.presentation.schemas.widgets import WidgetResponse


class IOrchestrator(Protocol):
    """
    Interface for the Orchestrator (Router/Planner).

    Responsibilities:
    - Analyze user intent
    - Generate ExecutionPlan with directives for Scout and Quant
    """

    @abstractmethod
    async def plan(
        self,
        user_query: str,
        account_schema: list[str] | None = None,
    ) -> ExecutionPlan:
        """
        Generate an execution plan from user query.

        Args:
            user_query: Natural language query from user.
            account_schema: Top-2 level account names from the ledger.

        Returns:
            ExecutionPlan with directives for Scout and Quant agents.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """Clean up resources (LLM clients, etc.)."""
        ...


class IScoutAgent(Protocol):
    """
    Interface for the Scout Agent.

    Responsibilities:
    - External intelligence gathering (web search, market data)
    - Macro-economic data fetching
    """

    @abstractmethod
    async def execute(self, directives: ScoutDirectives) -> IntelligencePayload:
        """
        Execute intelligence gathering based on Orchestrator directives.

        Args:
            directives: Structured directives specifying what data to fetch.

        Returns:
            IntelligencePayload with gathered intelligence.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """Clean up resources (HTTP clients, LLM clients, etc.)."""
        ...

    # Legacy method for backward compatibility
    @abstractmethod
    async def gather(
        self,
        task: ScoutTask | None = None,
        portfolio: list[str] | None = None,
    ) -> IntelligencePayload:
        """
        Legacy orchestration pipeline.

        DEPRECATED: Use execute(directives) for new code.
        """
        ...


class IQuantAgent(Protocol):
    """
    Interface for the Quant Agent.

    Responsibilities:
    - Internal ledger analysis (Beancount)
    - Financial metrics computation
    - Simulation and stress testing
    """

    @abstractmethod
    async def execute(
        self, directives: QuantDirectives
    ) -> QuantReport | SpendingSimulationReport:
        """
        Execute analysis based on directives from Orchestrator.

        Args:
            directives: Structured directives specifying analysis mode and params.

        Returns:
            QuantReport or SpendingSimulationReport depending on mode.
        """
        ...

    @abstractmethod
    async def execute_with_health(
        self, directives: QuantDirectives
    ) -> QuantResultWithHealth:
        """
        SDUI v2: Execute analysis and return result with health metadata.

        Args:
            directives: Structured directives from Orchestrator

        Returns:
            QuantResultWithHealth containing both the report and health metadata
        """
        ...

    @abstractmethod
    async def get_account_schema_summary(self) -> list[str]:
        """
        Get Top-2 Level account names for Router context injection.

        Returns:
            List of account prefixes like ["Assets:Bank", "Expenses:Food"].
        """
        ...

    @abstractmethod
    async def perform_deep_scan(
        self,
        cash_flow_series: list[float] | None = None,
        current_cash: float = 0.0,
        cash_flow_months: int = 12,
        shock_income_drop_pct: float = 0.2,
        shock_expense_increase_pct: float = 0.15,
        fx_rates: dict[str, float] | None = None,
    ) -> QuantReport:
        """Execute a full financial health scan with currency normalization."""
        ...

    @abstractmethod
    async def simulate_spending_plan(
        self,
        expense_amount: float,
        expense_currency: str = "HKD",
        fx_rate: float = 1.0,
        safety_margin_pct: float = 0.05,
    ) -> SpendingSimulationReport:
        """Simulate a specific spending plan with liquidity checks."""
        ...


class IGuardianAgent(Protocol):
    """
    Interface for the Guardian Agent.

    Responsibilities:
    - Data integrity validation
    - Anomaly detection
    - Rule-based sanity checks
    """

    @abstractmethod
    def verify_expense_summary(self, summary_rows: list[tuple[str, str]]) -> list[str]:
        """
        Verify expense summary data for anomalies.

        Args:
            summary_rows: List of (account, amount) tuples.

        Returns:
            List of warning messages.
        """
        ...

    @abstractmethod
    def guard(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        Pass-through with sanity checks.

        Args:
            payload: Quant report data.

        Returns:
            Validated payload with issues appended.
        """
        ...

    @abstractmethod
    async def audit(self, context: str, response: str) -> list[str]:
        """
        Run LLM-based audit on a response.

        Args:
            context: The context/question asked.
            response: The response to audit.

        Returns:
            List of audit findings.
        """
        ...


class IStrategistAgent(Protocol):
    """
    Interface for the Strategist Agent.

    Responsibilities:
    - CFO-level synthesis
    - Final recommendation generation
    - Cross-agent data aggregation
    """

    @abstractmethod
    async def synthesize(
        self,
        scout: dict[str, Any],
        quant: dict[str, Any],
        issues: list[str],
        user_query: str = "",
    ) -> dict[str, Any]:
        """
        Generate synthesized strategic advice.

        Args:
            scout: Scout agent output.
            quant: Quant agent output.
            issues: Data integrity issues detected.
            user_query: Original user query.

        Returns:
            Strategic synthesis with recommendations.
        """
        ...

    @abstractmethod
    async def synthesize_sdui(
        self,
        scout: dict[str, Any],
        quant: dict[str, Any],
        issues: list[str],
        user_query: str = "",
    ) -> dict[str, Any]:
        """
        SDUI v3.0: Generate semantic intent output for Presenter routing.

        Returns a dictionary with:
        - display_intent: Which Presenter to use
        - analysis_summary: One-sentence summary
        - tactical_options: List of options (if applicable)
        - data_highlights: Key metrics for UI
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """Clean up resources (LLM clients, etc.)."""
        ...


class IPipelineService(Protocol):
    """
    Interface for the Analysis Pipeline.

    Orchestrates the full multi-agent analysis flow:
    Orchestrator -> Scout + Quant (parallel) -> Guardian -> Strategist
    """

    @abstractmethod
    async def run(
        self,
        portfolio: list[str] | None = None,
        query: str = "Portfolio and macro watch",
    ) -> dict[str, Any]:
        """
        Execute the full Vestry analysis pipeline.

        Args:
            portfolio: Optional list of portfolio tickers.
            query: User query for analysis.

        Returns:
            Strategic synthesis results from the pipeline.
        """
        ...

    @abstractmethod
    async def run_sdui(
        self,
        query: str = "Portfolio and macro watch",
    ) -> WidgetResponse:
        """
        Execute the SDUI pipeline with health-based routing.

        Returns:
            WidgetResponse: Structured UI response with widgets and layout
        """
        ...
