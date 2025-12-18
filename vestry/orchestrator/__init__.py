"""
Orchestrator Module (v3.1 - Intent Classification + LLM Query Analysis).

The brain of Vestry: translates user intent into structured agent directives.

v3.1 Architecture:
- Orchestrator: Main class integrating IntentClassifier + DirectiveBuilder
- IntentClassifier: Voyage AI embeddings for intent classification
- QueryAnalyzer: LLM-powered analysis to determine Scout directives
- IntentTaxonomy: 19+ financial intents across 6 domains
- LangGraph: State machines for decision flows (RSU, Buy/Rent, etc.)

Key Design:
- Semantic similarity for intent classification (fast, no LLM)
- LLM-powered query analysis for Scout directives (intelligent web search decisions)
- Rule-based Quant directive generation (internal data only)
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

# Query Analyzer (LLM-powered Scout directive generation)
from vestry.orchestrator.query_analyzer import (
    QueryAnalyzer,
    QueryAnalysisResult,
    get_query_analyzer,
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
    # Query Analyzer
    "QueryAnalyzer",
    "QueryAnalysisResult",
    "get_query_analyzer",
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
