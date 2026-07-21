"""
Agent Interfaces (Protocols).

Define abstract contracts for all agents to enable:
1. Dependency Inversion (DIP) - depend on abstractions, not concretions
2. Testability - easy mocking for unit tests
3. Substitutability - swap implementations without changing consumers

Following Clean Architecture: Domain layer knows nothing about Infrastructure.

The public chat runtime is defined by ``vestry.runtime`` and orchestrated by
LangGraph. This module contains agent dependencies only; it does not define a
second presentation streaming protocol.
"""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from vestry.agents.quant.models import (
        QuantReport,
        QuantResultWithHealth,
        SpendingSimulationReport,
    )
    from vestry.agents.scout.models import IntelligencePayload
    from vestry.attribution.contracts import AttributedAnswer
    from vestry.attribution.validation import AttributionValidationReport
    from vestry.infrastructure.rag.models import MemoryContext
    from vestry.orchestrator.models import (
        QuantDirectives,
        ScoutDirectives,
    )
    from vestry.orchestrator.responses_loop import RuntimeEvent


class IOrchestrator(Protocol):
    """
    Interface for the Orchestrator (Router/Planner).

    Responsibilities:
    - Select tools dynamically
    - Execute the unified Responses-native analysis loop
    """

    @abstractmethod
    def run(
        self,
        user_query: str,
        account_schema: list[str] | None = None,
        memory_context: MemoryContext | None = None,
        model: str | None = None,
        provider: str | None = None,
    ) -> AsyncGenerator[RuntimeEvent, None]:
        """
        Execute unified analysis from the user query.

        Args:
            user_query: Natural language query from user.
            account_schema: Top-2 level account names from the ledger.
            memory_context: Optional conversation history context for follow-up
                handling.
            model: Optional model override.
            provider: LLM provider ("xai" or "gemini"). Defaults to xAI.

        Returns:
            Async generator of runtime events for the pipeline.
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


class IQuantAgent(Protocol):
    """
    Interface for the Quant Agent.

    Responsibilities:
    - Internal ledger analysis (PostgreSQL)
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
        Execute analysis and return result with health metadata.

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
        cash_flow_months: int = 3,
        shock_income_drop_pct: float = 0.2,
        shock_expense_increase_pct: float = 0.15,
        fx_rates: dict[str, float] | None = None,
        use_sql: bool = True,
        account_id: str | None = None,
        account_activity_days: int = 30,
        tag: str | None = None,
        overview_anchor_date: str | None = None,
        overview_range_start: str | None = None,
        background_historical_drawdown: bool = False,
    ) -> QuantReport:
        """Execute a full financial health scan with currency normalization."""
        ...

    @abstractmethod
    async def simulate_spending_plan(
        self,
        expense_amount: float,
        expense_currency: str | None = None,
        fx_rate: float = 1.0,
        safety_margin_pct: float = 0.05,
    ) -> SpendingSimulationReport:
        """Simulate a specific spending plan with liquidity checks."""
        ...


class IGuardianAgent(Protocol):
    """
    Interface for the Guardian Agent.

    Responsibilities:
    - Rule-based financial sanity checks
    - Deterministic answer-to-evidence contract validation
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
    def validate(self, answer: AttributedAnswer) -> AttributionValidationReport:
        """Validate an already explicit attributed answer without guessing links."""
        ...
