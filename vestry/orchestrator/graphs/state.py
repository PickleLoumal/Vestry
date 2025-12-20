"""
LangGraph State Definitions.

Defines the shared state object passed between graph nodes.
Migrated from orchestrator/models.py with enhancements for graph-based routing.

Key Changes from v2.x:
- State is now a TypedDict for LangGraph compatibility
- Added node execution tracking
- Integrated compliance audit state
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, TypedDict

from vestry.orchestrator.taxonomy import Intent, IntentDomain
from vestry.presentation.schemas.contracts import (
    ComplianceAudit,
    ResponseType,
)


class StateStatus(str, Enum):
    """Status of the agent state machine."""

    PENDING = "pending"
    """Initial state, waiting for processing."""

    ROUTING = "routing"
    """Determining which graph/intent to use."""

    GATHERING = "gathering"
    """Scout is gathering context data."""

    COMPUTING = "computing"
    """Quant is running calculations."""

    AUDITING = "auditing"
    """Guardian is verifying compliance."""

    SYNTHESIZING = "synthesizing"
    """Strategist is generating output."""

    COMPLETED = "completed"
    """Successfully generated response."""

    FAILED = "failed"
    """Error occurred during processing."""

    BLOCKED = "blocked"
    """Guardian blocked the request."""


class NodeResult(TypedDict, total=False):
    """Result from a single node execution."""

    success: bool
    node_name: str
    data: dict[str, Any]
    error: str | None
    duration_ms: int


class ScoutData(TypedDict, total=False):
    """Data gathered by Scout agent."""

    market_data: dict[str, Any]
    account_data: dict[str, Any]
    external_research: dict[str, Any]
    raw_context: str


class QuantData(TypedDict, total=False):
    """Data computed by Quant agent."""

    metrics: dict[str, Any]
    simulations: dict[str, Any]
    calculations: dict[str, Any]
    recommendations: list[str]


class GuardianData(TypedDict, total=False):
    """Data from Guardian agent compliance check."""

    audit: ComplianceAudit | None
    warnings: list[str]
    blocked: bool
    block_reason: str | None


class StrategistData(TypedDict, total=False):
    """Data from Strategist agent synthesis."""

    response_type: ResponseType
    structured_output: dict[str, Any]
    narrative: str


# =============================================================================
# Main Agent State (LangGraph Compatible)
# =============================================================================


class AgentState(TypedDict, total=False):
    """
    Shared state for LangGraph agent orchestration.

    This TypedDict is passed between all nodes in the graph.
    Each node reads from and writes to this state.

    Lifecycle:
    1. User query arrives, state is initialized
    2. Router determines intent and required agents
    3. Agents execute in order, populating their sections
    4. Final output is assembled from state
    """

    # -------------------------------------------------------------------------
    # Input
    # -------------------------------------------------------------------------

    user_query: str
    """Original user query."""

    session_id: str
    """Session identifier for context tracking."""

    current_date: str
    """Current date for temporal context (ISO format)."""

    # -------------------------------------------------------------------------
    # Routing
    # -------------------------------------------------------------------------

    intent: Intent | None
    """Detected intent from semantic router."""

    intent_code: str
    """Intent code for serialization."""

    intent_domain: IntentDomain | None
    """High-level domain classification."""

    route_confidence: float
    """Confidence score from semantic router (0-1)."""

    output_schema: ResponseType
    """Expected output format."""

    # -------------------------------------------------------------------------
    # Execution Tracking
    # -------------------------------------------------------------------------

    status: StateStatus
    """Current status of the state machine."""

    required_agents: list[str]
    """Ordered list of agents to execute."""

    executed_nodes: list[str]
    """Nodes that have been executed."""

    node_results: list[NodeResult]
    """Results from each node execution."""

    # -------------------------------------------------------------------------
    # Agent Outputs
    # -------------------------------------------------------------------------

    scout_data: ScoutData | None
    """Data gathered by Scout."""

    quant_data: QuantData | None
    """Data computed by Quant."""

    guardian_data: GuardianData | None
    """Compliance check results from Guardian."""

    strategist_data: StrategistData | None
    """Final synthesis from Strategist."""

    # -------------------------------------------------------------------------
    # Memory & Context
    # -------------------------------------------------------------------------

    memory_context: list[str]
    """Retrieved memory entries from previous sessions."""

    account_schema: list[str] | None
    """Account structure from Firefly/Ledger."""

    # -------------------------------------------------------------------------
    # Output
    # -------------------------------------------------------------------------

    final_response: dict[str, Any] | None
    """Final structured response matching output_schema."""

    response_stream: list[str]
    """Streaming response chunks (for SSE)."""

    # -------------------------------------------------------------------------
    # Error Handling
    # -------------------------------------------------------------------------

    errors: list[str]
    """Accumulated error messages."""

    last_error: str | None
    """Most recent error for debugging."""


# =============================================================================
# State Factory
# =============================================================================


def create_initial_state(
    user_query: str,
    session_id: str | None = None,
    memory_context: list[str] | None = None,
    account_schema: list[str] | None = None,
) -> AgentState:
    """
    Create an initial agent state for a new query.

    Args:
        user_query: The user's input query
        session_id: Optional session ID for tracking
        memory_context: Optional memory from previous sessions
        account_schema: Optional account structure

    Returns:
        Initialized AgentState ready for processing
    """
    import uuid

    return AgentState(
        # Input
        user_query=user_query,
        session_id=session_id or str(uuid.uuid4()),
        current_date=datetime.now().isoformat()[:10],
        # Routing (to be filled by router)
        intent=None,
        intent_code="",
        intent_domain=None,
        route_confidence=0.0,
        output_schema=ResponseType.GENERAL_ADVICE,
        # Execution
        status=StateStatus.PENDING,
        required_agents=[],
        executed_nodes=[],
        node_results=[],
        # Agent data
        scout_data=None,
        quant_data=None,
        guardian_data=None,
        strategist_data=None,
        # Context
        memory_context=memory_context or [],
        account_schema=account_schema,
        # Output
        final_response=None,
        response_stream=[],
        # Errors
        errors=[],
        last_error=None,
    )



