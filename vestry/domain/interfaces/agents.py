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
- Pipelines may emit native SSE (when wired at the presentation layer) using the same
  logical chunk shapes as NDJSON; final `ResultChunk` may carry structured fields
  (`facts`, `parts`, `formulas`, `formula_fact_ids`, `stream_version`, etc.)
  alongside `markdown` without changing these interface method names.
"""

from __future__ import annotations

from abc import abstractmethod
from typing import TYPE_CHECKING, Any, AsyncGenerator, Callable, Literal, Protocol

if TYPE_CHECKING:
    from vestry.agents.quant.models import (
        QuantReport,
        QuantResultWithHealth,
        SpendingSimulationReport,
    )
    from vestry.agents.scout.models import IntelligencePayload, ScoutTask
    from vestry.infrastructure.rag.models import MemoryContext
    from vestry.orchestrator.models import OrchestrationResult, QuantDirectives, ScoutDirectives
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
    ) -> AsyncGenerator[RuntimeEvent, None]:
        """
        Execute unified analysis from the user query.

        Args:
            user_query: Natural language query from user.
            account_schema: Top-2 level account names from the ledger.
            memory_context: Optional conversation history context for follow-up handling.
            model: Optional model override.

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
    - Number verification against ground truth (Phase 2)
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

    @abstractmethod
    async def verify(
        self,
        markdown: str,
        quant_data: dict[str, Any] | None = None,
        scout_data: dict[str, Any] | None = None,
        references: list[Any] | None = None,
    ) -> Any:
        """
        Verify numbers in rendered markdown against ground truth data.

        Layer 1 (deterministic): extract numbers, match against Quant/Scout data.
        Returns VerificationMap for frontend annotation engine.

        Args:
            markdown: The markdown response to verify.
            quant_data: Serialized QuantReport dict.
            scout_data: Serialized IntelligencePayload dict.
            references: DataReference list for cross-referencing.

        Returns:
            VerificationMap with verified claims and statistics.
        """
        ...


class IPipelineService(Protocol):
    """
    Interface for the Analysis Pipeline.

    v6.2 Architecture:
    - deep_scan_stream() emits NDJSON progress + final result chunk
    - Session-based conversation memory for context continuity
    - Grok model selection supported for the unified Responses pipeline

    Streaming contract:
    - Event lines serialize presentation-layer chunk models (e.g. LogChunk,
      TextStreamChunk, ResultChunk). A native Server-Sent Events transport is
      allowed to carry the same payloads; the final result may include structured
      artifacts (facts, flat parts, formula maps) as defined on
      `ResultChunk` in presentation schemas, in addition to markdown.
    - Native SSE emits incremental `thinking`, `tool_start`, `tool_end`, `text`,
      `ref`, and `source` events before the terminal `done`.
    - `deep_scan_sse()` exposes the native SSE transport directly for routes that
      need `text/event-stream` without dropping to `Any`.
    """

    @abstractmethod
    def deep_scan_stream(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
        model: Literal["fast", "reasoning"] | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Execute the analysis pipeline with streaming events.

        Args:
            query: User query for analysis.
            session_id: Optional session identifier for conversation memory.
            provider: Deprecated provider override kept for backward compatibility.
            model: Optional Grok model lane. `fast` uses `xai_model`; `reasoning`
                uses `xai_reasoning_model`.

        Returns:
            AsyncGenerator yielding newline-delimited JSON chunk strings (and, when
            the HTTP layer uses SSE, the same serialized objects as event data).
            The terminal chunk is a `ResultChunk` that may include structured fields
            beyond `markdown` (facts, parts, formulas, stream_version, etc.).
        """
        ...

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
            provider: Deprecated provider override kept for backward compatibility.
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
