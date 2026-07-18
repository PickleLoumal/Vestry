"""
Agent Interfaces (Protocols).

Define abstract contracts for all agents to enable:
1. Dependency Inversion (DIP) - depend on abstractions, not concretions
2. Testability - easy mocking for unit tests
3. Substitutability - swap implementations without changing consumers

Following Clean Architecture: Domain layer knows nothing about Infrastructure.

v7.0 Update:
- Unified Responses-native orchestrator streams directly to the pipeline
- Pipeline interface is streaming-first (NDJSON/SSE events + final result payload)
- Legacy non-stream `deep_scan()` contract removed from IPipelineService

v6.3 Contract note:
- Pipelines emit native SSE at the presentation layer; terminal chat payloads are
  structured around `parts`, `facts`, `sources`, `approvals`, and formula metadata.
"""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, AsyncGenerator, Callable, Literal, Protocol

if TYPE_CHECKING:
    from vestry.agents.guardian.verification import VerificationMap
    from vestry.agents.quant.models import (
        QuantReport,
        QuantResultWithHealth,
        SpendingSimulationReport,
    )
    from vestry.agents.scout.models import IntelligencePayload, ScoutTask
    from vestry.infrastructure.rag.models import MemoryContext
    from vestry.orchestrator.models import OrchestrationResult, QuantDirectives, ScoutDirectives
    from vestry.orchestrator.responses_loop import RuntimeEvent
    from vestry.presentation.schemas.streaming import FactRow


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
            memory_context: Optional conversation history context for follow-up handling.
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
    - Deterministic fact-id verification for structured answers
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
    async def verify_facts(
        self,
        answer_text: str,
        facts: Sequence["FactRow" | Mapping[str, Any]],
    ) -> "VerificationMap":
        """
        Verify structured answer text against collected fact rows.

        Args:
            answer_text: Final answer text containing optional `{{FACT:id}}` markers.
            facts: Structured fact rows carried through LangGraph state.

        Returns:
            Verification result containing deterministic claim matches and issues.
        """
        ...


class IPipelineService(Protocol):
    """
    Interface for the Analysis Pipeline.

    Streaming contract:
    - `deep_scan_sse()` is the only chat transport entrypoint.
    - The stream yields `text/event-stream` frames with logical event types
      `thinking`, `tool_start`, `tool_end`, `text`, `ref`, `source`,
      `approval`, terminal `done`, and `error`.
    - The terminal `done` payload may include structured artifacts such as
      `parts`, `facts`, `sources`, `approvals`, `formulas`, and
      `formula_fact_ids`.
    """

    @abstractmethod
    def deep_scan_sse(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
        model: Literal["fast", "reasoning"] | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Execute the analysis pipeline using native SSE framing.

        Args:
            query: User query for analysis.
            session_id: Optional session identifier for conversation memory.
            provider: Optional provider override for the legacy SSE runtime.
            model: Optional Grok model lane. `fast` uses `xai_model`; `reasoning`
                uses `xai_reasoning_model`.

        Returns:
            AsyncGenerator yielding `text/event-stream` frames. Event types may
            include `thinking`, `tool_start`, `tool_end`, `text`, `ref`, `source`,
            terminal `done`, and `error`.
        """
        ...

    @abstractmethod
    async def get_sessions(self, limit: int = 100) -> list[str]:
        """
        Get list of active session IDs.

        Args:
            limit: Maximum number of sessions to return.

        Returns:
            List of session IDs.
        """
        ...

    @abstractmethod
    async def get_session_history(
        self,
        session_id: str,
        limit: int = 50,
    ) -> list[dict]:
        """
        Get conversation history for a specific session.

        Args:
            session_id: The session identifier.
            limit: Maximum number of interactions to return.

        Returns:
            List of interaction dicts with query and response_summary.
        """
        ...

    @abstractmethod
    async def delete_session(self, session_id: str) -> int:
        """Delete all stored data for a session. Returns rag_conversations row count removed."""
        ...

    @abstractmethod
    async def set_session_title(self, session_id: str, title: str) -> None:
        """Persist a user-visible session title."""
        ...

    @abstractmethod
    async def get_session_titles(self, session_ids: list[str]) -> dict[str, str]:
        """Map session_id to custom title for ids that have one."""
        ...

    @abstractmethod
    async def get_session_title_statuses(
        self,
        session_ids: list[str],
    ) -> dict[str, dict[str, str | None]]:
        """Map session_id to title metadata for ids that have one."""
        ...
