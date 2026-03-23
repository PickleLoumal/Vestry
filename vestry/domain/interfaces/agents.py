"""
Agent Interfaces (Protocols).

Define abstract contracts for all agents to enable:
1. Dependency Inversion (DIP) - depend on abstractions, not concretions
2. Testability - easy mocking for unit tests
3. Substitutability - swap implementations without changing consumers

Following Clean Architecture: Domain layer knows nothing about Infrastructure.

v6.2 Update:
- Strategist supports both blocking and streaming markdown synthesis
- Pipeline interface is streaming-first (NDJSON events + final result payload)
- Legacy non-stream `deep_scan()` contract removed from IPipelineService

v6.3 Contract note:
- Pipelines may emit native SSE (when wired at the presentation layer) using the same
  logical chunk shapes as NDJSON; final `ResultChunk` may carry structured fields
  (`facts`, `document`, `formulas`, `formula_fact_ids`, `stream_version`, etc.)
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
    from vestry.agents.strategist.models import StrategistOutput
    from vestry.infrastructure.rag.models import KnowledgeEntry, MemoryContext
    from vestry.orchestrator.models import OrchestrationResult, QuantDirectives, ScoutDirectives


class IOrchestrator(Protocol):
    """
    Interface for the Orchestrator (Router/Planner).

    Responsibilities:
    - Select tools dynamically
    - Return OrchestrationResult for downstream rendering
    """

    @abstractmethod
    async def run(
        self,
        user_query: str,
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ],
        account_schema: list[str] | None = None,
        memory_context: MemoryContext | None = None,
    ) -> OrchestrationResult:
        """
        Execute tool-driven orchestration from user query.

        Args:
            user_query: Natural language query from user.
            on_event: Callback for streaming events to the presentation layer.
            account_schema: Top-2 level account names from the ledger.
            memory_context: Optional conversation history context for follow-up handling.

        Returns:
            OrchestrationResult with tool outputs and routing metadata.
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


class IStrategistAgent(Protocol):
    """
    Interface for the Strategist Agent.

    v5.0 Architecture:
    - synthesize() returns markdown-first content
    - Generates content only, no UI routing decisions

    v5.1 Memory Integration:
    - memory_context provides conversation history for contextual responses

    v6.4 Streaming:
    - default stream is compact structured opcode lines for native SSE translation
    - `markdown_compat=True` switches to legacy markdown delta streaming
    - `facts` exposes the finite fact catalog available for `fact` opcodes
    """

    @abstractmethod
    async def synthesize(
        self,
        scout: dict[str, Any] | None,
        quant: dict[str, Any],
        issues: list[str],
        user_query: str = "",
        memory_context: Any | None = None,
        cfo_knowledge: list[KnowledgeEntry] | None = None,
    ) -> StrategistOutput:
        """
        Generate markdown CFO analysis (blocking, returns complete output).

        Args:
            scout: Scout agent output (may be None if scout not required).
            quant: Quant agent output.
            issues: Data integrity issues detected.
            user_query: Original user query.
            memory_context: MemoryContext with conversation history (optional).
            cfo_knowledge: Retrieved CFO knowledge entries (optional).

        Returns:
            StrategistOutput: Markdown response for frontend rendering.
        """
        ...

    @abstractmethod
    def synthesize_stream(
        self,
        scout: dict[str, Any] | None,
        quant: dict[str, Any],
        issues: list[str],
        user_query: str = "",
        memory_context: Any | None = None,
        cfo_knowledge: list[KnowledgeEntry] | None = None,
        facts: list[Any] | None = None,
        markdown_compat: bool = False,
    ) -> AsyncGenerator[str, None]:
        """
        Stream Strategist output for either structured SSE translation or markdown fallback.

        Default mode:
            yields newline-delimited compact opcode JSON lines (`open`, `txt`, `fact`,
            `close`) for backend validation / translation into native SSE events.

        Compatibility mode:
            when `markdown_compat=True`, yields legacy markdown deltas for NDJSON
            clients or safe fallback behavior.

        Args:
            scout: Scout agent output (may be None if scout not required).
            quant: Quant agent output.
            issues: Data integrity issues detected.
            user_query: Original user query.
            memory_context: MemoryContext with conversation history (optional).
            cfo_knowledge: Retrieved CFO knowledge entries (optional).
            facts: Structured fact catalog available for `fact` opcode references.
            markdown_compat: Switch to legacy markdown delta streaming.

        Yields:
            str: Compact opcode lines by default, or markdown deltas in compat mode.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """Clean up resources (LLM clients, etc.)."""
        ...


class IPipelineService(Protocol):
    """
    Interface for the Analysis Pipeline.

    v6.2 Architecture:
    - deep_scan_stream() emits NDJSON progress + final result chunk
    - Session-based conversation memory for context continuity
    - Provider override supported for orchestrator + strategist

    Streaming contract:
    - Event lines serialize presentation-layer chunk models (e.g. LogChunk,
      TextStreamChunk, ResultChunk). A native Server-Sent Events transport is
      allowed to carry the same payloads; the final result may include structured
      artifacts (facts, narrative document, formula maps) as defined on
      `ResultChunk` in presentation schemas, in addition to markdown.
    - In Task 5+, native SSE may additionally emit incremental narrative events
      (`narrative_open`, `narrative_text`, `narrative_fact`, `narrative_close`)
      before the terminal `document_commit`.
    - `deep_scan_sse()` exposes the native SSE transport directly for routes that
      need `text/event-stream` without dropping to `Any`.
    """

    @abstractmethod
    def deep_scan_stream(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Execute the analysis pipeline with streaming events.

        Args:
            query: User query for analysis.
            session_id: Optional session identifier for conversation memory.
            provider: Optional LLM provider override for orchestrator + strategist.

        Returns:
            AsyncGenerator yielding newline-delimited JSON chunk strings (and, when
            the HTTP layer uses SSE, the same serialized objects as event data).
            The terminal chunk is a `ResultChunk` that may include structured fields
            beyond `markdown` (facts, document, formulas, stream_version, etc.).
        """
        ...

    @abstractmethod
    def deep_scan_sse(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Execute the analysis pipeline using native SSE framing.

        Args:
            query: User query for analysis.
            session_id: Optional session identifier for conversation memory.
            provider: Optional LLM provider override for orchestrator + strategist.

        Returns:
            AsyncGenerator yielding `text/event-stream` frames. Event types may
            include `log`, `fact_upsert`, `narrative_open`, `narrative_text`,
            `narrative_fact`, `narrative_close`, terminal `document_commit`, and
            `error`.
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
