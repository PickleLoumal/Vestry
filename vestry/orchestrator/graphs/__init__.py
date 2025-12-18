"""
LangGraph State Machines.

Financial decision graphs for structured agent orchestration.

Architecture:
- Each graph represents a specific financial decision flow
- Graphs are composed of nodes (agent actions) and edges (transitions)
- State is passed between nodes and drives conditional routing

Available Graphs:
- rsu_graph: RSU vesting and disposition decisions
- buyrent_graph: Buy vs Rent housing decisions
- general_graph: Default fallback for general queries (TODO)
"""

from vestry.orchestrator.graphs.buyrent_graph import buyrent_graph
from vestry.orchestrator.graphs.rsu_graph import rsu_graph
from vestry.orchestrator.graphs.state import (
    AgentState,
    ExecutionPlan,
    NodeResult,
    QuantDirectives,
    ScoutDirectives,
    StateStatus,
    create_initial_state,
)

__all__ = [
    # State
    "AgentState",
    "NodeResult",
    "StateStatus",
    "create_initial_state",
    # Legacy Compatibility
    "ExecutionPlan",
    "QuantDirectives",
    "ScoutDirectives",
    # Graphs
    "rsu_graph",
    "buyrent_graph",
]

