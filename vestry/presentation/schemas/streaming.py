"""
Streaming Response Schemas.

Defines the contract for NDJSON streaming responses used by Agent endpoints.
All models are decorated with @agent_event to ensure OpenAPI exposure.

These schemas enable the "Anti-Dopamine UX" transparency mechanism
by providing type-safe real-time agent execution logs.

Frontend Integration:
    After running `npm run codegen`, these types will be available as:
    - components['schemas']['LogChunk']
    - components['schemas']['ProgressChunk']
    - components['schemas']['ResultChunk']
    - components['schemas']['ErrorChunk']
    - components['schemas']['StreamChunk']

Usage in Backend:
    async def generate():
        yield LogChunk(agent="scout", action="Fetching market data").model_dump_json() + "\\n"
        yield LogChunk(agent="quant", action="Analyzing cash flow").model_dump_json() + "\\n"
        yield ResultChunk(markdown=final_response).model_dump_json() + "\\n"

Markdown Response Architecture (v3.0):
    ResultChunk carries markdown content with optional source URLs.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

from vestry.presentation.schemas.base import STRICT_CONFIG
from vestry.presentation.schemas.registry import agent_event


# =============================================================================
# Data Reference (Citation Provenance Tracking)
# =============================================================================


@agent_event
class DataReference(BaseModel):
    """
    Individual data source reference with provenance metadata.
    
    Used by the citation reference system to track the origin of 
    data points displayed in [[label:value:source]] citations.
    Backend injects these; frontend matches by (label, value, source) tuple.
    """

    model_config = STRICT_CONFIG

    id: int = Field(
        description="Reference number (1, 2, 3...) - assigned by collector",
    )

    source: Literal["quant", "calc", "scout"] = Field(
        description="Data source type: quant (ledger), calc (computed), scout (market)",
    )

    label: str = Field(
        description="Human-readable label (e.g., 'Net Worth', 'Runway')",
        examples=["Net Worth", "Runway", "Burn Rate", "AAPL Price"],
    )

    value: str = Field(
        description="Formatted value string (e.g., 'HKD 3.48M', '6.2 months')",
        examples=["HKD 3.48M", "6.2 months", "USD 182.52"],
    )

    # Provenance metadata (source-dependent, optional)
    api_endpoint: str | None = Field(
        default=None,
        description="API endpoint or query that produced this data (e.g., 'ledger_sql/get_net_worth')",
    )

    query_timestamp: str | None = Field(
        default=None,
        description="ISO timestamp when the data was queried",
    )

    calculation_method: str | None = Field(
        default=None,
        description="For calc sources: description of calculation (e.g., 'Cashflow DAG projection')",
    )

    raw_fields: list[str] | None = Field(
        default=None,
        description="Raw database fields used in this data point",
    )

    url: str | None = Field(
        default=None,
        description="For scout sources: external URL where data was fetched",
    )

    confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Confidence score (0-1) for calculated values",
    )


# =============================================================================
# Structured facts & narrative (schema-guided SSE contract)
# =============================================================================


@agent_event
class FactRow(BaseModel):
    """
    Single fact row for structured provenance alongside markdown.

    Identifiers link to `ResultChunk.formula_fact_ids` and client-side rendering.
    """

    model_config = STRICT_CONFIG

    id: str = Field(
        description=(
            "Stable fact identifier for cross-references (e.g. formula_fact_ids)"
        ),
    )

    source: Literal["quant", "calc", "scout"] = Field(
        description=(
            "Data source: quant (ledger), calc (computed), scout (market/external)"
        ),
    )

    kind: Literal["metric", "price", "ratio", "cashflow", "simulation", "derived"] = (
        Field(
            description="Fact category for structured rendering and grouping",
        )
    )

    label: str = Field(
        description="Human-readable label (e.g., 'Net Worth', 'Runway')",
    )

    numeric_value: float | None = Field(
        default=None,
        description="Numeric value when the fact has machine-readable magnitude",
    )

    display_value: str = Field(
        description="Formatted value string for display surfaces",
    )

    unit: str | None = Field(
        default=None,
        description="Unit label such as percent, months, shares, or currency",
    )

    currency: str | None = Field(
        default=None,
        description="Currency code when the fact is currency-denominated",
    )

    query_timestamp: str = Field(
        description="ISO timestamp when the underlying data was fetched or derived",
    )

    tool_name: str | None = Field(
        default=None,
        description="Tool or workflow name that produced this fact",
    )

    api_endpoint: str | None = Field(
        default=None,
        description="Endpoint or internal query identifier for provenance",
    )

    field_path: str | None = Field(
        default=None,
        description="Path to the originating field in the source payload",
    )

    raw_fields: list[str] | None = Field(
        default=None,
        description="Raw source fields used to construct this fact",
    )

    url: str | None = Field(
        default=None,
        description="External URL for scout facts when applicable",
    )

    calculation_method: str | None = Field(
        default=None,
        description="Human-readable derivation note for calculated facts",
    )

    confidence: float | None = Field(
        default=None,
        description="Optional confidence score for non-deterministic facts",
    )

    fact_scope: Literal["user_financial", "external_market", "derived"] = Field(
        description="Scope of the fact for downstream display and trust semantics",
    )

    group: str | None = Field(
        default=None,
        description="Optional UI grouping key",
    )

    display_order: int | None = Field(
        default=None,
        description="Optional stable ordering within a group or section",
    )


@agent_event
class AnalysisTextPart(BaseModel):
    """Flat text fragment for the simplified analysis stream."""

    model_config = ConfigDict(
        **{k: v for k, v in STRICT_CONFIG.items() if k != "str_strip_whitespace"},
        str_strip_whitespace=False,
    )

    type: Literal["text"] = Field(
        default="text",
        description="Inline analysis part discriminator",
    )
    text: str = Field(description="Natural-language text fragment")


@agent_event
class AnalysisRefPart(BaseModel):
    """Structured fact reference for the simplified analysis stream."""

    model_config = STRICT_CONFIG

    type: Literal["ref"] = Field(
        default="ref",
        description="Inline analysis part discriminator",
    )
    fact_id: str = Field(
        min_length=1,
        description="FactRow.id already emitted to the client",
    )


AnalysisPart = Annotated[
    Union[AnalysisTextPart, AnalysisRefPart],
    Field(discriminator="type"),
]


# =============================================================================
# Native SSE event payloads (parallel to NDJSON chunks; event name = SSE `event:`)
# =============================================================================
# Note: `SseLogPayload` is defined after `LogChunk` (subclass).


@agent_event
class SseFactPayload(BaseModel):
    """SSE `fact`: one structured fact available to the client."""

    model_config = STRICT_CONFIG

    fact: FactRow = Field(description="Fact row for client-side fact map")


@agent_event
class SourceRow(BaseModel):
    """Structured external source surfaced by native xAI tools."""

    model_config = STRICT_CONFIG

    url: str = Field(description="Canonical source URL")
    title: str | None = Field(default=None, description="Optional source title")
    source_type: str = Field(default="web", description="Source family such as web or x")


@agent_event
class UsageSummary(BaseModel):
    """Compact token accounting for the final Responses turn."""

    model_config = STRICT_CONFIG

    input_tokens: int = Field(default=0)
    output_tokens: int = Field(default=0)
    reasoning_tokens: int = Field(default=0)


@agent_event
class SseThinkingPayload(BaseModel):
    """SSE `thinking`: reasoning-token progress or reasoning text delta."""

    model_config = STRICT_CONFIG

    reasoning_tokens: int = Field(default=0, ge=0, description="Reasoning tokens used so far")
    text: str | None = Field(default=None, description="Streaming reasoning summary text delta")


@agent_event
class SseToolStartPayload(BaseModel):
    """SSE `tool_start`: local or native tool invocation started."""

    model_config = STRICT_CONFIG

    call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    is_native: bool = Field(description="Whether xAI executed the tool server-side")


@agent_event
class SseToolEndPayload(BaseModel):
    """SSE `tool_end`: tool finished with optional structured evidence."""

    model_config = STRICT_CONFIG

    call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    summary: str = Field(description="One-line summary of tool result")
    duration_ms: int = Field(ge=0, description="Tool runtime in milliseconds")
    evidence: list[FactRow] | None = Field(
        default=None,
        description="Optional fact rows emitted by this tool invocation",
    )


@agent_event
class SseTextPayload(BaseModel):
    """SSE `text`: one streamed prose fragment."""

    model_config = ConfigDict(
        **{k: v for k, v in STRICT_CONFIG.items() if k != "str_strip_whitespace"},
        str_strip_whitespace=False,
    )

    text: str = Field(description="Text fragment to append to the flat parts buffer")


@agent_event
class SseRefPayload(BaseModel):
    """SSE `ref`: one streamed fact reference."""

    model_config = STRICT_CONFIG

    fact_id: str = Field(
        min_length=1,
        description="FactRow.id already emitted via `fact`",
    )


@agent_event
class SseApprovalPayload(BaseModel):
    """SSE `approval`: a pending ledger mutation awaiting user confirmation."""

    model_config = STRICT_CONFIG

    proposal_id: str = Field(min_length=1)
    action_type: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)
    impact: dict[str, Any] | None = Field(default=None)


@agent_event
class SseDonePayload(BaseModel):
    """SSE `done`: terminal flat artifact for the Responses-native stream."""

    model_config = STRICT_CONFIG

    response_id: str = Field(description="Final xAI response id")
    parts: list[AnalysisPart] = Field(
        default_factory=list,
        description="Ordered flat parts composing the final analysis",
    )
    facts: list[FactRow] = Field(
        default_factory=list,
        description="Full fact table snapshot aligned with `parts`",
    )
    sources: list[SourceRow] = Field(
        default_factory=list,
        description="External sources gathered during native tool execution",
    )
    approvals: list[SseApprovalPayload] = Field(
        default_factory=list,
        description="Pending approval cards surfaced during the turn",
    )
    usage: UsageSummary = Field(
        default_factory=UsageSummary,
        description="Final token usage summary",
    )
    duration_ms: int = Field(
        ge=0,
        description="End-to-end pipeline duration in milliseconds",
    )
    formulas: dict[str, str] = Field(
        default_factory=dict,
        description="Optional LaTeX keyed formulas from Quant",
    )
    formula_fact_ids: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Optional formula-to-fact linkage for structured replay",
    )
    stream_version: str = Field(
        description="Contract version for client feature detection",
    )
    markdown_compat: str | None = Field(
        default=None,
        description="Optional markdown mirror for fallback / legacy clients",
    )


@agent_event
class SseErrorPayload(BaseModel):
    """SSE `error`: terminal or inline failure envelope."""

    model_config = STRICT_CONFIG

    detail: str = Field(description="Human-readable error message")
    code: str | None = Field(default=None, description="Machine-readable error code")
    recoverable: bool = Field(default=True, description="Whether the client may retry")


@agent_event
class SseSourcePayload(SourceRow):
    """SSE `source`: one external source surfaced during streaming."""


# =============================================================================
# Base Chunk (Abstract)
# =============================================================================


class BaseStreamChunk(BaseModel):
    """Base class for all streaming chunks."""

    model_config = STRICT_CONFIG


# =============================================================================
# Log Chunk - Real-time Agent Activity
# =============================================================================


@agent_event
class LogChunk(BaseStreamChunk):
    """
    Agent execution log entry for real-time UI updates.

    Emitted during agent pipeline execution to show users
    what the AI is currently doing (Anti-Dopamine UX).

    Frontend Rendering:
        Display as a timestamped activity feed, e.g.:
        "[Scout] Fetching AAPL market data..."
        "[Quant] Analyzing 12-month cash flow..."

    OpenAI-style Thinking Chain:
        Use elapsed_ms and phase fields to render a collapsible
        "Thought for Xs" UI component that groups steps by phase.
    """

    type: Literal["log"] = Field(
        default="log",
        description="Chunk type discriminator for frontend routing",
    )

    agent: Literal[
        "orchestrator",
        "scout",
        "quant",
        "guardian",
        "strategist",
    ] = Field(
        description="Agent emitting this log entry",
    )

    action: str = Field(
        description="Human-readable action description",
        examples=[
            "Classifying user intent",
            "Fetching AAPL market data",
            "Analyzing 12-month cash flow",
            "Verifying compliance rules",
        ],
    )

    timestamp: float | None = Field(
        default=None,
        description="Unix timestamp in milliseconds (optional)",
    )

    metadata: dict[str, Any] | None = Field(
        default=None,
        description="Optional structured metadata for debugging",
    )

    elapsed_ms: int | None = Field(
        default=None,
        description="Elapsed time in milliseconds since stream start",
    )

    phase: Literal["init", "memory", "tools", "synthesis", "complete"] | None = Field(
        default=None,
        description="Pipeline phase for UI grouping",
    )


@agent_event
class SseLogPayload(LogChunk):
    """JSON body for SSE event `log` (thinking-chain parity with NDJSON `LogChunk`)."""

    pass


# =============================================================================
# Progress Chunk - Long-running Operations
# =============================================================================


@agent_event
class ProgressChunk(BaseStreamChunk):
    """
    Progress update for long-running operations.

    Used when an agent performs multi-step work that takes time,
    such as Monte Carlo simulations or batch API calls.

    Frontend Rendering:
        Display as a progress bar with percentage.
    """

    type: Literal["progress"] = Field(
        default="progress",
        description="Chunk type discriminator",
    )

    agent: str = Field(
        description="Agent performing the operation",
    )

    step: int = Field(
        ge=0,
        description="Current step number (0-indexed)",
    )

    total_steps: int = Field(
        ge=1,
        description="Total number of steps",
    )

    message: str = Field(
        description="Human-readable progress message",
        examples=[
            "Running Monte Carlo iteration 500/1000",
            "Fetching historical data for AAPL (3/5)",
        ],
    )


# =============================================================================
# Result Chunk - Final Response
# =============================================================================


@agent_event
class ResultChunk(BaseStreamChunk):
    """
    Final result chunk containing the markdown response.

    This is the last chunk emitted in a streaming response.
    Frontend should render markdown and optional source URLs.

    Native SSE / structured artifacts:
        Prefer `facts` and `parts` for structured clients; `markdown_compat` may
        mirror legacy markdown when migrating.

    Citation Reference System (legacy):
        The `references` field is a deprecated compatibility surface for
        [[label:value:source]] citations; new emitters should prefer `facts` where
        possible. Frontend may still match citations to `references` by
        (label, value, source) tuple.
    """

    type: Literal["result"] = Field(
        default="result",
        description="Chunk type discriminator",
    )

    markdown: str = Field(
        description="Full markdown response with inline [[citations]]",
    )

    markdown_compat: str | None = Field(
        default=None,
        description=(
            "Optional markdown mirror for clients expecting a legacy-only shape"
        ),
    )

    source_urls: list[str] = Field(
        default_factory=list,
        description="Reference links collected from Scout/web search",
    )

    formulas: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "LaTeX formulas from Quant (e.g. opportunity_cost, concentration_ratio)"
        ),
    )

    formula_fact_ids: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Maps formula keys to FactRow.id values used in their derivation",
    )

    references: list[DataReference] = Field(
        default_factory=list,
        description=(
            "Deprecated compatibility: DataReference list for legacy citation UI; "
            "prefer structured `facts` when emitting native SSE."
        ),
    )

    facts: list[FactRow] = Field(
        default_factory=list,
        description="Structured facts backing numeric claims in markdown or `parts`",
    )

    sources: list[SourceRow] = Field(
        default_factory=list,
        description="External sources gathered during native tool execution",
    )

    approvals: list[SseApprovalPayload] = Field(
        default_factory=list,
        description="Pending approval cards surfaced during the turn",
    )

    usage: UsageSummary | None = Field(
        default=None,
        description="Optional final token usage summary",
    )

    duration_ms: int | None = Field(
        default=None,
        description="Optional end-to-end pipeline duration in milliseconds",
    )

    parts: list[AnalysisPart] | None = Field(
        default=None,
        description="Flat structured analysis parts for tool-calling/native SSE clients",
    )

    stream_version: str | None = Field(
        default=None,
        description="Optional stream or contract version for client feature detection",
    )


# =============================================================================
# Text Stream Chunk - Token-by-token LLM Output
# =============================================================================


@agent_event
class TextStreamChunk(BaseStreamChunk):
    """
    Streaming text token from Strategist LLM synthesis.

    Emitted during Strategist markdown generation to enable
    token-by-token display (typewriter effect).

    Each chunk contains a small piece of the final markdown response.
    Frontend should append chunk.content to the current message buffer.

    Frontend Rendering:
        Append content to growing markdown string, re-render on each chunk.
        When ResultChunk arrives, replace accumulated text with final version
        (ensures citations/formulas are correct).

    Example stream:
        TextStreamChunk(content="## Financial")
        TextStreamChunk(content=" Overview\\n\\nYour")
        TextStreamChunk(content=" net worth...")
        ...
        ResultChunk(markdown=<final markdown with citations>)
    """

    # Override: LLM tokens have meaningful leading spaces (e.g., ' Strategic')
    # that MUST be preserved for correct markdown reconstruction.
    # STRICT_CONFIG sets str_strip_whitespace=True which strips them.
    model_config = ConfigDict(
        **{k: v for k, v in STRICT_CONFIG.items() if k != "str_strip_whitespace"},
        str_strip_whitespace=False,
    )

    type: Literal["text_stream"] = Field(
        default="text_stream",
        description="Chunk type discriminator for frontend routing",
    )

    content: str = Field(
        description="Markdown text fragment (one or more tokens)",
    )


# =============================================================================
# Error Chunk - Error Handling
# =============================================================================


@agent_event
class ErrorChunk(BaseStreamChunk):
    """
    Error chunk for graceful error handling in streams.

    Emitted when an error occurs during agent pipeline execution.
    Allows frontend to display user-friendly error messages
    without breaking the streaming connection.

    Frontend Handling:
        Display error message and allow retry.
    """

    type: Literal["error"] = Field(
        default="error",
        description="Chunk type discriminator",
    )

    detail: str = Field(
        description="Human-readable error message",
        examples=[
            "Failed to fetch market data: API timeout",
            "Invalid query: missing required parameter",
        ],
    )

    code: str | None = Field(
        default=None,
        description="Machine-readable error code for frontend handling",
        examples=["MARKET_API_TIMEOUT", "INVALID_QUERY", "RATE_LIMITED"],
    )

    recoverable: bool = Field(
        default=True,
        description="Whether the user can retry this operation",
    )


# =============================================================================
# Union Type for Discriminated Union
# =============================================================================


@agent_event
class StreamChunk(BaseModel):
    """
    Discriminated union of all streaming chunk types.

    This model exists primarily for OpenAPI documentation.
    In practice, use the specific chunk types (LogChunk, etc.)
    for type-safe serialization.

    Frontend Usage (Zod):
        const StreamChunkSchema = z.discriminatedUnion('type', [
            LogChunkSchema,
            ProgressChunkSchema,
            ResultChunkSchema,
            TextStreamChunkSchema,
            ErrorChunkSchema,
        ])
    """

    chunk: Annotated[
        Union[LogChunk, ProgressChunk, ResultChunk, TextStreamChunk, ErrorChunk],
        Field(discriminator="type"),
    ]

