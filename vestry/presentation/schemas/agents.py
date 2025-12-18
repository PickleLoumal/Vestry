"""
Agent request/response schemas.

v3.0 Update:
- Added ChatStreamRequestV3 with session support
- Added ChatStreamResponseV3 with multi-format output support
- Added IntentInfo for exposing routing details
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from vestry.presentation.schemas.contracts import ResponseType


class DeepScanRequest(BaseModel):
    """Request schema for deep scan analysis."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        json_schema_extra={
            "example": {
                "portfolio": ["AAPL", "MSFT", "GOOGL"],
                "query": "Analyze my tech-heavy portfolio exposure",
            }
        },
    )

    portfolio: list[str] = Field(
        default_factory=list,
        description="List of portfolio tickers to analyze (e.g., ['AAPL', 'MSFT'])",
        max_length=50,
    )
    query: str = Field(
        default="Portfolio and macro watch",
        description="User query for Scout to determine analysis intent",
        min_length=1,
        max_length=1000,
    )


class ChatAnalysisRequest(BaseModel):
    """Request schema for chat-based spending analysis."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        json_schema_extra={
            "example": {
                "query": "Should I take a trip to Tokyo next month?",
                "proposed_expense": 50000.0,
                "expense_currency": "JPY",
                "portfolio_context": ["HKD", "USD", "JPY"],
            }
        },
    )

    query: str = Field(
        ...,
        description="User's scenario question (e.g., 'Should I take a trip to Tokyo?')",
        min_length=1,
        max_length=2000,
    )
    proposed_expense: float = Field(
        ...,
        gt=0,
        description="Amount of the proposed expense (must be positive)",
    )
    expense_currency: str = Field(
        default="HKD",
        description="Currency code for the expense (ISO 4217)",
        min_length=3,
        max_length=3,
        pattern=r"^[A-Z]{3}$",
    )
    portfolio_context: list[str] = Field(
        default_factory=lambda: ["HKD", "USD", "JPY"],
        description="List of currencies/tickers in user's portfolio",
        max_length=20,
    )


class ChatStreamRequest(BaseModel):
    """Request schema for generic chat streaming (v2.0)."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        json_schema_extra={
            "example": {
                "query": "How is my portfolio doing compared to inflation?",
            }
        },
    )

    query: str = Field(
        ...,
        description="User's question or command",
        min_length=1,
        max_length=4000,
    )


# =============================================================================
# v3.0 Schemas - Semantic Router & Multi-Format Output
# =============================================================================


class ChatStreamRequestV3(BaseModel):
    """
    Request schema for chat streaming v3.0.

    New features:
    - Session ID for context continuity
    - Memory context injection
    """

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        json_schema_extra={
            "example": {
                "query": "Should I sell my RSUs from Google?",
                "session_id": "abc-123-def-456",
            }
        },
    )

    query: str = Field(
        ...,
        description="User's question or command",
        min_length=1,
        max_length=4000,
    )
    session_id: str | None = Field(
        default=None,
        description="Optional session ID for context continuity",
        max_length=100,
    )
    memory_context: list[str] | None = Field(
        default=None,
        description="Optional memory entries from previous sessions",
        max_length=10,
    )


class IntentInfo(BaseModel):
    """Information about the detected intent."""

    model_config = ConfigDict(strict=True)

    code: str = Field(..., description="Intent code (e.g., 'rsu_vesting_strategy')")
    domain: str = Field(..., description="Intent domain (e.g., 'equity_comp')")
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Confidence score from semantic router",
    )


class ExecutionMetadata(BaseModel):
    """Metadata about the execution pipeline."""

    model_config = ConfigDict(strict=True)

    session_id: str | None = Field(default=None, description="Session identifier")
    executed_nodes: list[str] = Field(
        default_factory=list,
        description="List of graph nodes that were executed",
    )
    status: str = Field(default="completed", description="Final execution status")
    total_duration_ms: int = Field(default=0, description="Total execution time in ms")
    errors: list[str] = Field(
        default_factory=list,
        description="Any errors encountered during execution",
    )


class ChatStreamResponseV3(BaseModel):
    """
    Response schema for chat streaming v3.0.

    Supports multiple output formats:
    - tactical_action: RSU, TLH, rebalancing decisions
    - simulation_matrix: Buy vs Rent, FIRE planning
    - deep_context: Financial concept explanations
    - general_advice: Fallback for unmatched queries
    """

    model_config = ConfigDict(
        strict=True,
        json_schema_extra={
            "example": {
                "query": "Should I sell my RSUs?",
                "is_quick_reply": False,
                "response_type": "tactical_action",
                "intent": {
                    "code": "rsu_vesting_strategy",
                    "domain": "equity_comp",
                    "confidence": 0.92,
                },
                "result": {},
                "metadata": {
                    "executed_nodes": ["entry", "scout", "quant", "guardian", "strategist"],
                    "status": "completed",
                    "total_duration_ms": 1500,
                },
            }
        },
    )

    query: str = Field(..., description="Original user query")
    is_quick_reply: bool = Field(
        default=False,
        description="Whether this was a quick reply (no full analysis)",
    )
    query_type: str | None = Field(
        default=None,
        description="Quick reply type if is_quick_reply=True",
    )
    response_type: str = Field(
        default="general_advice",
        description="Type of response format",
    )
    intent: IntentInfo | None = Field(
        default=None,
        description="Detected intent information",
    )
    result: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured response matching response_type schema",
    )
    metadata: ExecutionMetadata | None = Field(
        default=None,
        description="Execution metadata",
    )
    execution_logs: list[dict[str, str]] = Field(
        default_factory=list,
        description="Execution logs for debugging",
    )
