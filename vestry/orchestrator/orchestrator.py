"""
Orchestrator - The Brain of Vestry (v4.0).

Translates user intent into structured agent directives using:
1. IntentClassifier: Voyage AI embeddings for intent classification
2. EntityExtractor: LLM-powered entity extraction with CoT
3. EntityValidator: Zero-trust validation with whitelists
4. DirectiveBuilder: Pure functions for directive construction

Architecture (v4.0):
- Layered approach: Extract -> Validate -> Build
- Single source of truth for directive building
- No code duplication with chat.py
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from vestry.logging import get_logger
from vestry.orchestrator.directive_builder import (
    build_quant_directives,
    build_scout_directives,
)
from vestry.orchestrator.entity_extractor import (
    ExtractedEntities,
    get_entity_extractor,
)
from vestry.orchestrator.entity_validator import (
    ValidatedEntities,
    get_entity_validator,
)
from vestry.orchestrator.intent_classifier import (
    ClassificationResult,
    get_intent_classifier,
)
from vestry.orchestrator.models import (
    ExecutionPlan,
    QuantDirectives,
    ScoutDirectives,
)
from vestry.orchestrator.taxonomy import Intent

logger = get_logger(__name__)


class Orchestrator:
    """
    Vestry's Brain: Translates user intent into structured agent directives.

    v4.0 Flow:
    1. IntentClassifier.classify(query) -> ClassificationResult
    2. EntityExtractor.extract(query, intent) -> ExtractedEntities
    3. EntityValidator.validate(extracted) -> ValidatedEntities
    4. build_*_directives(validated, intent) -> ExecutionPlan
    5. Return ExecutionPlan for Pipeline execution

    Key Design Principles:
    - Layered extraction and validation
    - Zero-trust ticker validation
    - Single source of truth for directive building
    """

    def __init__(self) -> None:
        """Initialize the Orchestrator."""
        self._classifier = get_intent_classifier()
        self._extractor = get_entity_extractor()
        self._validator = get_entity_validator()

    async def plan(
        self,
        user_query: str,
        account_schema: list[str] | None = None,
    ) -> ExecutionPlan:
        """
        Generate an execution plan from user query.

        Args:
            user_query: Natural language query from user.
            account_schema: Top-2 level account names from the ledger (optional).

        Returns:
            ExecutionPlan with directives for Scout and Quant agents.
        """
        try:
            # Phase 1: Classify intent (Voyage AI embeddings, ~50ms)
            classification = await self._classifier.classify(user_query)

            logger.info(
                "orchestrator_intent_classified",
                intent=classification.intent.code,
                confidence=classification.confidence,
                domain=classification.intent.domain.value,
            )

            # Phase 2: Extract entities (LLM with CoT, ~1-2s)
            extracted = await self._extractor.extract(user_query, classification.intent)

            logger.info(
                "orchestrator_entities_extracted",
                ticker_candidates=len(extracted.ticker_candidates),
                amounts=len(extracted.amounts),
                products=len(extracted.products),
                needs_search=extracted.needs_web_search,
            )

            # Phase 3: Validate entities (deterministic, ~0ms)
            validated = self._validator.validate(extracted)

            logger.info(
                "orchestrator_entities_validated",
                valid_tickers=len(validated.tickers),
                rejected_tickers=len(validated.rejected_tickers),
            )

            # Phase 4: Build directives (pure functions, ~0ms)
            plan = self._build_execution_plan(
                user_query=user_query,
                classification=classification,
                validated=validated,
            )

            logger.info(
                "orchestrator_plan_generated",
                intent=classification.intent.code,
                scout_search=plan.scout_config.should_search,
                scout_tickers=plan.scout_config.target_tickers,
                quant_mode=plan.quant_config.analysis_mode,
            )

            return plan

        except Exception as e:
            logger.exception("orchestrator_plan_failed", error=str(e))
            return ExecutionPlan.fallback_default(f"Planning failed: {e}")

    def _build_execution_plan(
        self,
        user_query: str,
        classification: ClassificationResult,
        validated: ValidatedEntities,
    ) -> ExecutionPlan:
        """
        Build ExecutionPlan from classification and validated entities.

        Uses the centralized directive_builder module.
        Includes intent metadata for downstream routing (required_agents, output_schema).
        """
        intent = classification.intent

        # Use centralized directive builders
        scout_config = build_scout_directives(validated, intent, user_query)
        quant_config = build_quant_directives(validated, intent, user_query)

        return ExecutionPlan(
            intent_summary=f"{intent.description} (intent: {intent.code})",
            intent_code=intent.code,
            required_agents=intent.required_agents,
            output_schema=intent.output_schema.value,  # Convert enum to string
            current_date_context=datetime.now().strftime("%Y-%m-%d"),
            quant_config=quant_config,
            scout_config=scout_config,
            reasoning=(
                f"Intent classified as '{intent.code}' with {classification.confidence:.2f} confidence. "
                f"Domain: {intent.domain.value}. "
                f"Agents: {intent.required_agents}. "
                f"Output: {intent.output_schema.value}. "
                f"Extracted {len(validated.tickers)} valid tickers, "
                f"rejected {len(validated.rejected_tickers)} candidates."
            ),
        )

    async def close(self) -> None:
        """Clean up resources (required by IOrchestrator interface)."""
        if self._extractor:
            await self._extractor.close()
