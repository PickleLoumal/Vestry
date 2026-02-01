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
        yield ResultChunk(data=final_response).model_dump_json() + "\\n"

Dual-Path Response Architecture (v2.0):
    ResultChunk now supports two rendering paths:
    1. SDUI Path: `data` field contains widget layout (WidgetResponse)
    2. Contract Path: `contract_response` field contains typed contract (StrategicSimulationMatrix, etc.)

    Frontend routing:
    - response_type == "simulation_matrix" → Use `contract_response` with ContractRenderer
    - Other response types → Use `data` with LayoutRenderer
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field

from vestry.presentation.schemas.base import STRICT_CONFIG
from vestry.presentation.schemas.registry import agent_event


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
        description="Elapsed time since stream start in milliseconds",
    )

    phase: Literal["init", "memory", "tools", "synthesis", "complete"] | None = Field(
        default=None,
        description="Pipeline phase for UI grouping",
    )

    elapsed_ms: int | None = Field(
        default=None,
        description="Elapsed time in milliseconds since stream start, for UI timing display",
    )

    phase: Literal["init", "memory", "tools", "synthesis", "complete"] | None = Field(
        default=None,
        description="Pipeline phase for UI grouping in collapsible thinking chain",
    )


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
    Final result chunk containing the response payload.

    This is the last chunk emitted in a streaming response.
    Supports dual-path rendering for different response types.

    Frontend Handling:
        When type="result" is received, stop the loading state
        and route to the appropriate renderer:
        - simulation_matrix → ContractRenderer (use contract_response)
        - Other types → LayoutRenderer (use data)

    Dual-Path Architecture:
        - `data`: SDUI widget layout (WidgetResponse) - for general_advice, tactical_action, deep_context
        - `contract_response`: Typed contract object - for simulation_matrix (and future contract types)

        Only one of `data` or `contract_response` will be populated based on response_type.
    """

    type: Literal["result"] = Field(
        default="result",
        description="Chunk type discriminator",
    )

    response_type: Literal[
        "tactical_action",
        "simulation_matrix",
        "deep_context",
        "general_advice",
    ] = Field(
        description="Type of the response payload for frontend routing",
    )

    data: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "SDUI widget response payload for LayoutRenderer. "
            "Populated when response_type is NOT simulation_matrix. "
            "Structure: WidgetResponse with sections and widgets."
        ),
    )

    contract_response: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Typed contract response for ContractRenderer. "
            "Populated when response_type is simulation_matrix. "
            "Structure: StrategicSimulationMatrix contract object. "
            "Future: Will support TacticalActionProtocol, DeepContextFramework, etc."
        ),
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
            ErrorChunkSchema,
        ])
    """

    chunk: Annotated[
        Union[LogChunk, ProgressChunk, ResultChunk, ErrorChunk],
        Field(discriminator="type"),
    ]

