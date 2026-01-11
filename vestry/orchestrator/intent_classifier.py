"""
Intent Classifier using LLM or Semantic Embeddings.

Supports two classification strategies:
1. LLM-based (Grok): Fast, no rate limits, uses existing API key
2. Embedding-based (Voyage AI): Semantic similarity matching

Architecture:
- Primary: LLM-based classification using Grok (grok-2-mini for speed)
- Fallback: Keyword-based classification if LLM fails
- Optional: Voyage AI embeddings (if configured and no rate limits)

LLM Strategy:
- Uses Grok grok-2-mini model (~200ms latency)
- Returns intent code directly from taxonomy
- No embedding storage or rate limit issues
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from vestry.config import get_settings
from vestry.logging import get_logger
from vestry.orchestrator.taxonomy import (
    INTENT_REGISTRY,
    Intent,
    IntentDomain,
    get_all_example_queries,
    get_intent_by_code,
)

# LLM Classification Prompt
INTENT_CLASSIFICATION_PROMPT = """You are an intent classifier for a personal finance AI assistant.

Given a user query, classify it into ONE of the following intent codes:

INTENT CODES:
- affordability_check: User asks if they can afford something (purchase, trip, expense)
- investment_decision: User asks about investing money in stocks, funds, etc.
- net_worth_analysis: User asks about their net worth or financial health
- check_expenses: User asks about their spending or expenses
- check_income: User asks about their income or earnings
- analyze_burn_rate: User asks about their monthly burn rate or spending rate
- check_runway: User asks how long their money will last
- rsu_vesting_strategy: User asks about RSU (restricted stock units) decisions
- iso_exercise_decision: User asks about stock option exercise decisions
- tax_loss_harvesting: User asks about tax loss harvesting opportunities
- portfolio_rebalance: User asks about rebalancing their portfolio
- buy_vs_rent: User asks about buying vs renting a home
- fire_planning: User asks about retirement or financial independence
- savings_projection: User asks about future savings projections
- concentration_risk: User asks about portfolio concentration risk
- capital_gains_planning: User asks about capital gains tax planning
- mega_backdoor_roth: User asks about mega backdoor Roth IRA
- explain_qsbs: User asks about QSBS (qualified small business stock)
- explain_wash_sale: User asks about wash sale rules
- explain_amt: User asks about AMT (alternative minimum tax)
- financial_profile_analysis: User asks about their financial profile type
- general_advice: Default for general financial questions

USER QUERY: {query}

Respond with ONLY the intent code (e.g., "affordability_check"). No explanation."""

logger = get_logger(__name__)


@dataclass
class ClassificationResult:
    """Result of intent classification."""

    intent: Intent
    confidence: float
    matched_example: str | None = None


@dataclass
class IntentClassifier:
    """
    Intent Classifier using LLM (primary) or Embeddings (optional).

    Classification Strategy:
    1. LLM-based: Uses Grok grok-2-mini for fast intent classification
    2. Fallback: Keyword-based classification if LLM fails

    Attributes:
        _llm_client: Async LLM client for Grok
        _initialized: Whether the classifier has been initialized
        _use_llm: Whether to use LLM-based classification
    """

    _llm_client: object | None = field(default=None, init=False)
    _initialized: bool = field(default=False, init=False)
    _use_llm: bool = field(default=True, init=False)
    _examples: list[tuple[str, str]] = field(default_factory=list, init=False)

    async def initialize(self) -> None:
        """
        Initialize the classifier.

        Sets up LLM client for intent classification.
        """
        if self._initialized:
            return

        settings = get_settings()
        self._examples = get_all_example_queries()

        # Check if Grok API is configured
        if settings.grok_api_key:
            try:
                from vestry.infrastructure.clients.llm import AsyncLLMClient
                self._llm_client = AsyncLLMClient()
                self._use_llm = True
                logger.info(
                    "intent_classifier_initialized",
                    mode="llm",
                    model="grok-3-mini",
                )
            except Exception as e:
                logger.warning(
                    "intent_classifier_llm_init_failed",
                    error=str(e),
                )
                self._use_llm = False
        else:
            logger.warning(
                "grok_not_configured",
                message="Grok API not configured, intent classifier will use keyword fallback",
            )
            self._use_llm = False

        self._initialized = True

    async def classify(
        self,
        query: str,
        min_confidence: float = 0.5,
    ) -> ClassificationResult:
        """
        Classify a user query to the most appropriate intent.

        Uses LLM-based classification (Grok) as primary strategy.
        Falls back to keyword matching if LLM fails.

        Args:
            query: User's natural language query
            min_confidence: Minimum confidence threshold (unused in LLM mode)

        Returns:
            ClassificationResult with matched intent and confidence score
        """
        if not self._initialized:
            await self.initialize()

        # Try LLM-based classification first
        if self._use_llm and self._llm_client is not None:
            try:
                return await self._classify_with_llm(query)
            except Exception as e:
                logger.warning(
                    "llm_classify_failed",
                    error=str(e),
                    query=query[:100],
                )
                # Fall through to keyword fallback

        # Fallback to keyword matching
        return await self._fallback_classify(query)

    async def _classify_with_llm(self, query: str) -> ClassificationResult:
        """
        Classify intent using LLM (Grok grok-3-mini).
        
        Fast, cheap, and accurate for classification tasks.
        """
        prompt = INTENT_CLASSIFICATION_PROMPT.format(query=query)
        
        response = await self._llm_client.chat(
            messages=[{"role": "user", "content": prompt}],
            max_tokens=50,
            temperature=0.0,  # Deterministic
            model="grok-3-mini",  # Fast model for classification
        )
        
        # Parse response - should be just the intent code
        intent_code = response.strip().lower().replace('"', '').replace("'", "")
        
        # Validate intent code
        intent = get_intent_by_code(intent_code)
        
        if intent is None:
            # LLM returned invalid code, try to find closest match
            logger.warning(
                "llm_classify_invalid_code",
                returned_code=intent_code,
                query=query[:100],
            )
            # Fall back to general advice
            intent = get_intent_by_code("general_advice")
            if intent is None:
                intent = INTENT_REGISTRY[-1]
            return ClassificationResult(
                intent=intent,
                confidence=0.5,
                matched_example=None,
            )
        
        logger.info(
            "llm_classify_success",
            query=query[:100],
            intent=intent.code,
        )
        
        return ClassificationResult(
            intent=intent,
            confidence=0.9,  # High confidence for LLM classification
            matched_example=None,
        )

    async def classify_batch(
        self,
        queries: list[str],
        min_confidence: float = 0.5,
    ) -> list[ClassificationResult]:
        """
        Classify multiple queries in batch.

        Args:
            queries: List of user queries
            min_confidence: Minimum confidence threshold

        Returns:
            List of ClassificationResults
        """
        if not self._initialized:
            await self.initialize()

        # Classify each query individually (LLM doesn't benefit from batching)
        results = []
        for query in queries:
            result = await self.classify(query, min_confidence)
            results.append(result)
        return results

    async def _fallback_classify(self, query: str) -> ClassificationResult:
        """
        Fallback classification using keyword matching.

        Used when Voyage AI is not configured or fails.
        This is a comprehensive keyword map covering all intents in taxonomy.py.
        """
        query_lower = query.lower()

        # Keyword-based fallback classification (ordered by priority)
        keyword_map: list[tuple[list[str], str]] = [
            # =================================================================
            # High Priority - Specific intents (check first)
            # =================================================================
            
            # Affordability / Purchase decisions (priority 20)
            (["afford", "can i buy", "should i buy", "is it ok to buy", 
              "买得起", "负担", "能买", "可以买"], "affordability_check"),
            
            # Investment decisions (priority 25)
            (["should i invest", "invest in", "is it safe to invest",
              "投资", "该不该投"], "investment_decision"),
            
            # Equity compensation (priority 30)
            (["rsu", "restricted stock", "vesting", "归属", "限制性股票"], "rsu_vesting_strategy"),
            (["iso", "stock option", "exercise option", "行权", "期权"], "iso_exercise_decision"),
            (["concentration risk", "too much stock", "集中风险", "过于集中"], "concentration_risk"),
            
            # Tax optimization (priority 25)
            (["tax loss", "harvest", "亏损收割", "tlh"], "tax_loss_harvesting"),
            (["capital gain", "资本利得", "资本增值"], "capital_gains_planning"),
            
            # =================================================================
            # Medium Priority - Common queries
            # =================================================================
            
            # Net worth / Financial health (priority 20)
            (["net worth", "financial health", "financial status", "how am i doing",
              "净资产", "净值", "财务状况", "财务健康"], "net_worth_analysis"),
            (["financial profile", "what type of investor", "财务配置"], "financial_profile_analysis"),
            
            # Liquidity (priority 10-15)
            (["burn rate", "burning", "monthly spend", "烧钱", "月支出"], "analyze_burn_rate"),
            (["runway", "how long can i", "survive", "存活", "跑道", "能撑多久"], "check_runway"),
            (["income", "earn", "salary", "how much did i make", 
              "收入", "赚", "工资", "挣了多少"], "check_income"),
            (["expense", "spending", "spent", "where does my money go",
              "支出", "花费", "消费", "钱花在哪"], "check_expenses"),
            
            # Investment (priority 20-25)
            (["rebalance", "再平衡", "重新配置", "调仓"], "portfolio_rebalance"),
            (["buy or rent", "rent or buy", "买房租房", "租还是买", "should i buy a house"], "buy_vs_rent"),
            (["fire", "retire", "when can i retire", "financial independence",
              "退休", "财务自由", "什么时候能退休"], "fire_planning"),
            (["savings", "how much will i save", "projection", 
              "存款", "能存多少", "预测"], "savings_projection"),
            
            # Tax concepts (priority 15-20)
            (["backdoor roth", "mega backdoor", "后门roth"], "mega_backdoor_roth"),
            (["qsbs", "qualified small business"], "explain_qsbs"),
            (["wash sale", "洗售规则"], "explain_wash_sale"),
            (["amt", "alternative minimum tax", "替代最低税"], "explain_amt"),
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


# =============================================================================
# Singleton Factory (Thread-safe via @lru_cache)
# =============================================================================


@lru_cache(maxsize=1)
def get_intent_classifier() -> IntentClassifier:
    """
    Get the singleton IntentClassifier instance.

    Uses @lru_cache for thread-safe singleton pattern.
    Call .cache_clear() in tests to reset the singleton.

    Returns:
        IntentClassifier: The singleton instance.
    """
    return IntentClassifier()


async def initialize_classifier() -> None:
    """Initialize the intent classifier (call at app startup)."""
    classifier = get_intent_classifier()
    await classifier.initialize()
