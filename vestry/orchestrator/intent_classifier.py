"""
Intent Classifier using Semantic Embeddings.

Uses Voyage AI embeddings for fast, stable intent classification.
Falls back to keyword-based classification if Voyage is not configured.

Architecture:
- Embeds all example queries from IntentTaxonomy at startup
- Uses cosine similarity to match user queries to intents
- Caches embeddings to avoid re-computation
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from vestry.config import get_settings
from vestry.logging import get_logger
from vestry.orchestrator.taxonomy import (
    INTENT_REGISTRY,
    Intent,
    IntentDomain,
    get_all_example_queries,
    get_intent_by_code,
)

logger = get_logger(__name__)


@dataclass
class ClassificationResult:
    """Result of intent classification."""

    intent: Intent
    confidence: float
    matched_example: str | None = None


# Backward compatibility alias (DEPRECATED - will be removed)
RouteResult = ClassificationResult


@dataclass
class IntentClassifier:
    """
    Intent Classifier using Voyage AI embeddings.

    Classifies user queries into predefined intents using semantic similarity.
    This is NOT a router - it only classifies intent, not route requests.

    Attributes:
        _client: VoyageAI client instance
        _embeddings: Cached embeddings for all example queries
        _examples: List of (query, intent_code) pairs
        _initialized: Whether the classifier has been initialized
    """

    _client: object | None = field(default=None, init=False)
    _embeddings: NDArray[np.float32] | None = field(default=None, init=False)
    _examples: list[tuple[str, str]] = field(default_factory=list, init=False)
    _initialized: bool = field(default=False, init=False)
    _model: str = field(default="voyage-3", init=False)

    async def initialize(self) -> None:
        """
        Initialize the classifier by embedding all example queries.

        This should be called once at application startup.
        """
        if self._initialized:
            return

        settings = get_settings()

        if not settings.is_voyage_configured:
            logger.warning(
                "voyage_not_configured",
                message="Voyage AI not configured, intent classifier will use fallback",
            )
            self._initialized = True
            return

        try:
            import voyageai

            self._client = voyageai.Client(api_key=settings.voyage_api_key)
            self._model = settings.voyage_model
            self._examples = get_all_example_queries()

            # Embed all example queries
            queries = [q for q, _ in self._examples]

            logger.info(
                "embedding_examples",
                count=len(queries),
                model=self._model,
            )

            result = self._client.embed(
                texts=queries,
                model=self._model,
                input_type="query",
            )

            self._embeddings = np.array(result.embeddings, dtype=np.float32)
            self._initialized = True

            logger.info(
                "intent_classifier_initialized",
                num_examples=len(self._examples),
                embedding_dim=self._embeddings.shape[1] if self._embeddings is not None else 0,
            )

        except Exception as e:
            logger.exception(
                "intent_classifier_init_failed",
                error=str(e),
            )
            self._initialized = True  # Mark as initialized to prevent retry loops

    async def classify(
        self,
        query: str,
        min_confidence: float = 0.5,
    ) -> ClassificationResult:
        """
        Classify a user query to the most appropriate intent.

        Args:
            query: User's natural language query
            min_confidence: Minimum confidence threshold (0-1)

        Returns:
            ClassificationResult with matched intent and confidence score
        """
        if not self._initialized:
            await self.initialize()

        # Fallback if Voyage not configured
        if self._client is None or self._embeddings is None:
            return await self._fallback_route(query)

        try:
            # Embed the user query
            result = self._client.embed(
                texts=[query],
                model=self._model,
                input_type="query",
            )
            query_embedding = np.array(result.embeddings[0], dtype=np.float32)

            # Calculate cosine similarities
            similarities = self._cosine_similarity(query_embedding, self._embeddings)

            # Find best match
            best_idx = int(np.argmax(similarities))
            best_score = float(similarities[best_idx])
            matched_query, intent_code = self._examples[best_idx]

            intent = get_intent_by_code(intent_code)

            if intent is None or best_score < min_confidence:
                # Fall back to general advice
                intent = get_intent_by_code("general_advice")
                if intent is None:
                    # Should never happen, but safety first
                    intent = INTENT_REGISTRY[-1]

                logger.info(
                    "classify_fallback",
                    query=query[:100],
                    best_score=best_score,
                    threshold=min_confidence,
                )

                return ClassificationResult(
                    intent=intent,
                    confidence=best_score,
                    matched_example=None,
                )

            logger.info(
                "classify_success",
                query=query[:100],
                intent=intent.code,
                confidence=best_score,
                matched_example=matched_query[:50],
            )

            return ClassificationResult(
                intent=intent,
                confidence=best_score,
                matched_example=matched_query,
            )

        except Exception as e:
            logger.exception(
                "classify_failed",
                error=str(e),
                query=query[:100],
            )
            return await self._fallback_classify(query)

    async def classify_batch(
        self,
        queries: list[str],
        min_confidence: float = 0.5,
    ) -> list[ClassificationResult]:
        """
        Classify multiple queries in batch (more efficient).

        Args:
            queries: List of user queries
            min_confidence: Minimum confidence threshold

        Returns:
            List of ClassificationResults
        """
        if not self._initialized:
            await self.initialize()

        if self._client is None or self._embeddings is None:
            # Fallback for all queries
            return [await self._fallback_classify(q) for q in queries]

        try:
            # Embed all queries at once
            result = self._client.embed(
                texts=queries,
                model=self._model,
                input_type="query",
            )
            query_embeddings = np.array(result.embeddings, dtype=np.float32)

            results = []
            for i, query in enumerate(queries):
                similarities = self._cosine_similarity(
                    query_embeddings[i], self._embeddings
                )
                best_idx = int(np.argmax(similarities))
                best_score = float(similarities[best_idx])
                matched_query, intent_code = self._examples[best_idx]

                intent = get_intent_by_code(intent_code)

                if intent is None or best_score < min_confidence:
                    intent = get_intent_by_code("general_advice")
                    if intent is None:
                        intent = INTENT_REGISTRY[-1]
                    results.append(
                        ClassificationResult(intent=intent, confidence=best_score)
                    )
                else:
                    results.append(
                        ClassificationResult(
                            intent=intent,
                            confidence=best_score,
                            matched_example=matched_query,
                        )
                    )

            return results

        except Exception as e:
            logger.exception(
                "classify_batch_failed",
                error=str(e),
            )
            return [await self._fallback_classify(q) for q in queries]

    async def _fallback_classify(self, query: str) -> ClassificationResult:
        """
        Fallback classification using keyword matching.

        Used when Voyage AI is not configured or fails.
        """
        query_lower = query.lower()

        # Keyword-based fallback classification
        keyword_map: list[tuple[list[str], str]] = [
            # Income/Expense queries (high priority - check first)
            (["income", "earn", "salary", "收入", "赚", "工资"], "check_income"),
            (["expense", "spending", "spent", "支出", "花费", "消费"], "check_expenses"),
            # Equity compensation
            (["rsu", "restricted stock", "vesting", "归属"], "rsu_vesting_strategy"),
            (["iso", "option", "exercise", "行权", "期权"], "iso_exercise_decision"),
            # Liquidity
            (["burn rate", "burning", "烧钱"], "analyze_burn_rate"),
            (["runway", "survive", "存活", "跑道"], "check_runway"),
            (["afford", "买得起", "负担"], "affordability_check"),
            # Tax optimization
            (["tax loss", "harvest", "亏损收割", "tlh"], "tax_loss_harvesting"),
            (["backdoor roth", "后门"], "mega_backdoor_roth"),
            # Investment
            (["rebalance", "再平衡", "重新配置"], "portfolio_rebalance"),
            (["buy or rent", "rent or buy", "买房租房", "租还是买"], "buy_vs_rent"),
            (["fire", "retire", "退休", "财务自由"], "fire_planning"),
            # Concepts
            (["qsbs"], "explain_qsbs"),
            (["wash sale", "洗售"], "explain_wash_sale"),
            (["amt", "alternative minimum"], "explain_amt"),
            (["concentration", "集中", "分散"], "concentration_risk"),
        ]

        for keywords, intent_code in keyword_map:
            if any(kw in query_lower for kw in keywords):
                intent = get_intent_by_code(intent_code)
                if intent:
                    logger.info(
                        "fallback_classify_keyword",
                        query=query[:100],
                        intent=intent.code,
                    )
                    return ClassificationResult(
                        intent=intent,
                        confidence=0.7,  # Fixed confidence for keyword match
                        matched_example=None,
                    )

        # Default to general advice
        intent = get_intent_by_code("general_advice")
        if intent is None:
            intent = INTENT_REGISTRY[-1]

        logger.info(
            "fallback_classify_default",
            query=query[:100],
        )

        return ClassificationResult(
            intent=intent,
            confidence=0.3,
            matched_example=None,
        )

    @staticmethod
    def _cosine_similarity(
        query: NDArray[np.float32],
        corpus: NDArray[np.float32],
    ) -> NDArray[np.float32]:
        """
        Calculate cosine similarity between query and all corpus vectors.

        Args:
            query: Single query embedding (D,)
            corpus: Matrix of corpus embeddings (N, D)

        Returns:
            Array of similarity scores (N,)
        """
        # Normalize
        query_norm = query / (np.linalg.norm(query) + 1e-10)
        corpus_norm = corpus / (np.linalg.norm(corpus, axis=1, keepdims=True) + 1e-10)

        # Dot product
        return np.dot(corpus_norm, query_norm)


# Singleton instance
_classifier_instance: IntentClassifier | None = None


def get_intent_classifier() -> IntentClassifier:
    """Get or create the singleton IntentClassifier instance."""
    global _classifier_instance
    if _classifier_instance is None:
        _classifier_instance = IntentClassifier()
    return _classifier_instance


async def initialize_classifier() -> None:
    """Initialize the intent classifier (call at app startup)."""
    classifier = get_intent_classifier()
    await classifier.initialize()


# =============================================================================
# Backward Compatibility Aliases (DEPRECATED - will be removed in v4.0)
# =============================================================================
# These aliases exist only to prevent import errors during migration.
# Do NOT use these in new code.

SemanticRouter = IntentClassifier
get_semantic_router = get_intent_classifier
initialize_router = initialize_classifier

