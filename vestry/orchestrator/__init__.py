"""
Orchestrator Module (v4.0 - Entity Extraction + Validation Architecture).

The brain of Vestry: translates user intent into structured agent directives.

v4.0 Architecture:
- IntentClassifier: Voyage AI embeddings for intent classification (Layer 1)
- EntityExtractor: LLM-powered entity extraction with CoT reasoning (Layer 2)
- EntityValidator: Deterministic validation with whitelists (Layer 3)
- DirectiveBuilder: Pure functions for directive construction (Layer 4)
- LangGraph: State machines for decision flows (Layer 5)

Key Design Changes from v3.x:
- Separated extraction (LLM) from validation (deterministic)
- Chain-of-Thought prompting for better disambiguation
- Ticker whitelist to prevent false positives
- Single source of truth for directive building (no code duplication)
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

# Entity Extraction (v4.0 - CoT-based extraction)
from vestry.orchestrator.entity_extractor import (
    EntityExtractor,
    ExtractedEntities,
    TickerCandidate,
    MonetaryAmount,
    ProductMention,
    get_entity_extractor,
)

# Entity Validation (v4.0 - Zero-trust validation)
from vestry.orchestrator.entity_validator import (
    EntityValidator,
    ValidatedEntities,
    ValidatedTicker,
    ValidationStatus,
    get_entity_validator,
    TICKER_WHITELIST,
)

# Directive Builder (v4.0 - Single source of truth)
from vestry.orchestrator.directive_builder import (
    build_scout_directives,
    build_quant_directives,
    extract_time_window,
    get_fx_pair_for_currency,
)

# Intent Classifier (primary classification mechanism)
from vestry.orchestrator.intent_classifier import (
    ClassificationResult,
    IntentClassifier,
    get_intent_classifier,
    initialize_classifier,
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
    # Entity Extraction (v4.0)
    "EntityExtractor",
    "ExtractedEntities",
    "TickerCandidate",
    "MonetaryAmount",
    "ProductMention",
    "get_entity_extractor",
    # Entity Validation (v4.0)
    "EntityValidator",
    "ValidatedEntities",
    "ValidatedTicker",
    "ValidationStatus",
    "get_entity_validator",
    "TICKER_WHITELIST",
    # Directive Builder (v4.0)
    "build_scout_directives",
    "build_quant_directives",
    "extract_time_window",
    "get_fx_pair_for_currency",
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
    # LangGraph State
    "AgentState",
    "NodeResult",
    "StateStatus",
    "create_initial_state",
    # LangGraph Graphs
    "rsu_graph",
    "buyrent_graph",
]
