"""
Orchestrator Module (v3.0 - Deterministic Intent Classification & LangGraph).

The brain of Vestry: translates user intent into structured agent directives.

v3.0 Architecture:
- Orchestrator: Main class integrating IntentClassifier + DirectiveBuilder
- IntentClassifier: Voyage AI embeddings for intent classification (no LLM)
- IntentTaxonomy: 19+ financial intents across 6 domains
- LangGraph: State machines for decision flows (RSU, Buy/Rent, etc.)

Key Design:
- NO LLM calls for planning (deterministic, fast, predictable)
- Semantic similarity for intent classification
- Rule-based directive generation based on intent code
"""

# Orchestrator (main entry point)
from vestry.orchestrator.orchestrator import Orchestrator

# Models (Pydantic schemas for agent directives)
from vestry.orchestrator.models import ExecutionPlan, QuantDirectives, ScoutDirectives

# Quick Reply Detection
from vestry.orchestrator.quick_reply import (
    QuickReplyResult,
    QueryType,
    detect_quick_reply,
)

# Intent Classifier (primary classification mechanism)
from vestry.orchestrator.intent_classifier import (
    ClassificationResult,
    IntentClassifier,
    get_intent_classifier,
    initialize_classifier,
    # Backward compatibility aliases (DEPRECATED)
    RouteResult,
    SemanticRouter,
    get_semantic_router,
    initialize_router,
)

# Intent Taxonomy
from vestry.orchestrator.taxonomy import (
    INTENT_REGISTRY,
    Intent,
    IntentDomain,
    get_intent_by_code,
    get_intents_by_domain,
)

# LangGraph State and Graphs
from vestry.orchestrator.graphs import (
    AgentState,
    NodeResult,
    StateStatus,
    buyrent_graph,
    create_initial_state,
    rsu_graph,
)

__all__ = [
    # Orchestrator (main entry point)
    "Orchestrator",
    # Models
    "ExecutionPlan",
    "QuantDirectives",
    "ScoutDirectives",
    # Quick Reply
    "QuickReplyResult",
    "QueryType",
    "detect_quick_reply",
    # Intent Taxonomy
    "Intent",
    "IntentDomain",
    "INTENT_REGISTRY",
    "get_intent_by_code",
    "get_intents_by_domain",
    # Intent Classifier (primary)
    "ClassificationResult",
    "IntentClassifier",
    "get_intent_classifier",
    "initialize_classifier",
    # Backward compatibility aliases (DEPRECATED - use above instead)
    "RouteResult",
    "SemanticRouter",
    "get_semantic_router",
    "initialize_router",
    # LangGraph State
    "AgentState",
    "NodeResult",
    "StateStatus",
    "create_initial_state",
    # LangGraph Graphs
    "rsu_graph",
    "buyrent_graph",
]
