"""
Orchestrator Module (v4.0) - Intent Classification and Agent Routing.

The brain of Vestry: translates natural language user queries into structured
agent directives. This is where "understanding" happens before execution.

Processing Pipeline:
    ```
    User Query
        ↓
    QuickReplyDetector → (If simple query, return cached response)
        ↓
    IntentClassifier → (Voyage AI embeddings → Intent code)
        ↓
    EntityExtractor → (LLM with CoT → Raw entities)
        ↓
    EntityValidator → (Whitelist validation → Trusted entities)
        ↓
    DirectiveBuilder → (Pure functions → Agent directives)
        ↓
    [LangGraph] → (Optional: Complex decision flows like buy-vs-rent)
    ```

Layer Architecture (v4.0):
    Layer 1 - Intent Classification:
        `IntentClassifier` uses Voyage AI embeddings to match queries
        against a taxonomy of known intents (see `taxonomy.py`).

    Layer 2 - Entity Extraction:
        `EntityExtractor` uses LLM with Chain-of-Thought prompting to
        identify tickers, amounts, time ranges, and product mentions.

    Layer 3 - Entity Validation:
        `EntityValidator` applies deterministic whitelist checks to
        prevent false positives (e.g., "FIRE" as a movement, not ticker).

    Layer 4 - Directive Building:
        `build_scout_directives()` and `build_quant_directives()` are
        pure functions that construct agent directives from validated entities.

    Layer 5 - Decision Flows:
        LangGraph state machines for multi-step decisions
        (e.g., `rsu_graph`, `buyrent_graph`).

Key Components:
    Orchestrator:
        Main entry point. Coordinates all layers and returns ExecutionPlan.

    IntentClassifier:
        Semantic similarity classifier using embedding vectors.

    EntityExtractor:
        LLM-powered named entity recognition with reasoning traces.

    EntityValidator:
        Deterministic validation against ticker whitelists.

    DirectiveBuilder:
        Pure functions for constructing ScoutDirectives/QuantDirectives.

    QuickReplyDetector:
        Regex-based detection of simple queries (greetings, thanks).

Models:
    ExecutionPlan:
        Complete routing decision with directives for all agents.

    ScoutDirectives, QuantDirectives:
        Agent-specific instruction sets.

    Intent, IntentDomain:
        Taxonomy types for classification.

Example:
    Full orchestration flow::

        from vestry.orchestrator import Orchestrator

        orch = Orchestrator()
        plan = await orch.route("What's my AAPL position worth?")

        # plan.intent = Intent(code="portfolio_check", domain="quant")
        # plan.quant_directives = QuantDirectives(mode="balance_check", ...)
        # plan.scout_directives = ScoutDirectives(tickers=["AAPL"], ...)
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
