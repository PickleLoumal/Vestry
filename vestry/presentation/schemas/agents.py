"""
Agent request/response schemas.

SDUI v3.0:
- ChatStreamRequest: Main request schema for SDUI endpoints
- IntentInfo: Routing details
- ExecutionMetadata: Pipeline execution metadata
- ChatStreamResponseV3: Structured multi-format output
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatStreamRequest(BaseModel):
    """Request schema for SDUI chat streaming."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        json_schema_extra={
            "example": {
                "query": "How is my portfolio doing compared to inflation?",
                "session_id": "550e8400-e29b-41d4-a716-446655440000",
                "model": "reasoning",
            }
        },
    )

    query: str = Field(
        ...,
        description="User's question or command",
        min_length=1,
        max_length=4000,
    )

    session_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Session identifier for conversation memory. Auto-generated if not provided.",
    )

    provider: Literal["xai", "gemini", "deepseek"] | None = Field(
        default=None,
        description="LLM provider for the unified Responses-native pipeline (xAI, Gemini, or DeepSeek adapter).",
    )

    model: Literal["fast", "reasoning"] | None = Field(
        default=None,
        description="Preferred Grok lane. `fast` uses the standard xAI chat model; `reasoning` uses the Responses-native reasoning model.",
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


class VerifyRequest(BaseModel):
    """Request schema for POST /agents/verify."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        json_schema_extra={
            "example": {
                "session_id": "550e8400-e29b-41d4-a716-446655440000",
                "markdown": "Your net worth is HKD 2,450,000 with a runway of 18.3 months.",
            }
        },
    )

    session_id: str = Field(
        ...,
        description="Session identifier to look up cached verification context.",
        min_length=1,
    )

    markdown: str = Field(
        ...,
        description="The markdown response to verify numbers in.",
        min_length=1,
    )


class VerifiedClaimSchema(BaseModel):
    """A single verified number claim for the frontend annotation engine."""

    model_config = ConfigDict(strict=True)

    text: str = Field(description="Exact substring in rendered text")
    label: str = Field(description="Ground truth label")
    ground_truth: float | str = Field(description="Canonical value from ground truth")
    source: str = Field(description="Data origin: quant, calc, or scout")
    match_type: str = Field(description="exact, fuzzy, or semantic")
    confidence: float = Field(ge=0.0, le=1.0, description="Match confidence")
    reference_id: int | None = Field(default=None, description="DataReference.id cross-ref")
    tooltip: str = Field(description="Hover tooltip text")


class VerifyResponse(BaseModel):
    """Response schema for POST /agents/verify."""

    model_config = ConfigDict(strict=True)

    claims: list[VerifiedClaimSchema] = Field(default_factory=list)
    total_numbers_found: int = Field(description="Total numeric substrings extracted")
    total_verified: int = Field(description="Numbers matched against ground truth")
    total_unverified: int = Field(description="Numbers with no ground truth match")
    verification_time_ms: int = Field(description="Wall-clock time in milliseconds")
    layer_used: str = Field(
        default="deterministic",
        description="Which verification layers were invoked",
    )


class ProposalDecisionRequest(BaseModel):
    """Request schema for POST /agents/approve."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )

    proposal_id: str = Field(min_length=1)
    approved: bool


class ProposalResponse(BaseModel):
    """API-safe projection of a proposal record."""

    model_config = ConfigDict(strict=True)

    proposal_id: str
    session_id: str
    actor: str
    action_type: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    impact_snapshot: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)
    status: str
    created_at: str
    approved_at: str | None = None
    executed_at: str | None = None
    execution_result: dict[str, Any] | None = None


class ProposalDecisionResponse(BaseModel):
    """Response schema for proposal approve/reject endpoint."""

    model_config = ConfigDict(strict=True)

    proposal: ProposalResponse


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


class SessionTitleLookupRequest(BaseModel):
    """Request body for POST /agents/session-titles."""

    model_config = ConfigDict(strict=True, extra="forbid")

    session_ids: list[str] = Field(..., max_length=2000)


class SessionTitleLookupResponse(BaseModel):
    """Custom titles keyed by session_id."""

    model_config = ConfigDict(strict=True)

    titles: dict[str, str] = Field(default_factory=dict)


class SessionTitleUpdate(BaseModel):
    """Request body for PATCH /agents/sessions/{session_id}."""

    model_config = ConfigDict(strict=True, extra="forbid")

    title: str = Field(..., min_length=1, max_length=200)


class SessionDeleteResponse(BaseModel):
    """Response for DELETE /agents/sessions/{session_id}."""

    model_config = ConfigDict(strict=True)

    deleted: int = Field(..., ge=0, description="Rows removed from rag_conversations")


# Rebuild models to ensure all forward references are resolved
ChatStreamRequest.model_rebuild()
