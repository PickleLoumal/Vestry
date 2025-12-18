"""
Orchestrator Module (v3.0 - Semantic Router & LangGraph).

The brain of Vestry: translates user intent into structured agent directives.

v3.0 Update:
- Added IntentTaxonomy for financial domain classification
- Added SemanticRouter using Voyage AI embeddings
- LangGraph state machines for decision flows (RSU, Buy/Rent)
- Legacy router.py retained for backward compatibility

v2.1 Legacy:
- Quick reply detection for greetings and casual messages
- Skips full pipeline for instant responses on non-analytical queries
"""

# Legacy imports (from models.py - DEPRECATED, use graphs.state)
from vestry.orchestrator.models import ExecutionPlan, QuantDirectives, ScoutDirectives
from vestry.orchestrator.quick_reply import (
    QuickReplyResult,
    QueryType,
    detect_quick_reply,
)
from vestry.orchestrator.router import Orchestrator
from vestry.orchestrator.semantic_router import (
    RouteResult,
    SemanticRouter,
    get_semantic_router,
    initialize_router,
)
from vestry.orchestrator.taxonomy import (
    INTENT_REGISTRY,
    Intent,
    IntentDomain,
    get_intent_by_code,
    get_intents_by_domain,
)

# NEW v3.0: LangGraph State and Graphs
from vestry.orchestrator.graphs import (
    AgentState,
    NodeResult,
    StateStatus,
    buyrent_graph,
    create_initial_state,
    rsu_graph,
)

__all__ = [
    # Legacy Orchestrator (DEPRECATED - use LangGraph graphs)
    "ExecutionPlan",
    "Orchestrator",
    "QuantDirectives",
    "ScoutDirectives",
    # Quick Reply
    "QuickReplyResult",
    "QueryType",
    "detect_quick_reply",
    # Intent Taxonomy (NEW v3.0)
    "Intent",
    "IntentDomain",
    "INTENT_REGISTRY",
    "get_intent_by_code",
    "get_intents_by_domain",
    # Semantic Router (NEW v3.0)
    "RouteResult",
    "SemanticRouter",
    "get_semantic_router",
    "initialize_router",
    # LangGraph State (NEW v3.0)
    "AgentState",
    "NodeResult",
    "StateStatus",
    "create_initial_state",
    # LangGraph Graphs (NEW v3.0)
    "rsu_graph",
    "buyrent_graph",
]
