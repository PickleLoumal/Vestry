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
from typing import Any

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
