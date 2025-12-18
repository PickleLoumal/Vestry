"""
Orchestrator - The Brain of Vestry.

Translates user intent into structured agent directives using:
1. IntentClassifier: Voyage AI embeddings for intent classification
2. DirectiveBuilder: Deterministic rules for generating ExecutionPlan

Architecture (v3.0):
- NO LLM calls for planning (deterministic, fast, predictable)
- Semantic similarity for intent classification
- Rule-based directive generation based on intent code

This replaces the old LLM-based Orchestrator that was in router.py.
"""

from __future__ import annotations

from datetime import datetime

from vestry.logging import get_logger
from vestry.orchestrator.intent_classifier import (
    ClassificationResult,
    IntentClassifier,
    get_intent_classifier,
)
from vestry.orchestrator.models import (
    ExecutionPlan,
    QuantDirectives,
    ScoutDirectives,
)
from vestry.orchestrator.taxonomy import Intent, IntentDomain

logger = get_logger(__name__)


class Orchestrator:
    """
    Vestry's Brain: Translates user intent into structured agent directives.

    Flow:
    1. IntentClassifier.classify(query) -> ClassificationResult
    2. DirectiveBuilder.build(intent, query) -> ExecutionPlan
    3. Return ExecutionPlan for Pipeline execution

    Key Design Principles:
    - NO LLM calls (deterministic, fast, cost-free)
    - Semantic similarity for intent matching
    - Rule-based directive generation
    """

    def __init__(self) -> None:
        """Initialize the Orchestrator."""
        self._classifier = get_intent_classifier()

    async def plan(
        self,
        user_query: str,
        account_schema: list[str] | None = None,
    ) -> ExecutionPlan:
        """
        Generate an execution plan from user query.

        This is the main entry point for the Orchestrator.
        Replaces the old LLM-based planning with deterministic logic.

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

            # Phase 2: Build directives (pure rules, ~0ms)
            plan = self._build_execution_plan(
                user_query=user_query,
                classification=classification,
                account_schema=account_schema,
            )

            logger.info(
                "orchestrator_plan_generated",
                intent=classification.intent.code,
                scout_search=plan.scout_config.should_search,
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
        account_schema: list[str] | None = None,
    ) -> ExecutionPlan:
        """
        Build ExecutionPlan from classification result.

        Deterministic logic based on intent code - no LLM call needed.
        """
        intent = classification.intent
        query_lower = user_query.lower()

        # Build Scout directives
        scout_config = self._build_scout_directives(user_query, intent)

        # Build Quant directives
        quant_config = self._build_quant_directives(user_query, intent)

        return ExecutionPlan(
            intent_summary=f"{intent.description} (intent: {intent.code})",
            current_date_context=datetime.now().strftime("%Y-%m-%d"),
            quant_config=quant_config,
            scout_config=scout_config,
            reasoning=f"Intent classified as '{intent.code}' with {classification.confidence:.2f} confidence. "
            f"Domain: {intent.domain.value}. Using deterministic directive generation.",
        )

    def _build_scout_directives(self, user_query: str, intent: Intent) -> ScoutDirectives:
        """Build ScoutDirectives from intent and query."""
        query_lower = user_query.lower()

        # Default: no external search for internal data queries
        should_search = False
        search_topic = ""
        target_tickers: list[str] = []
        fetch_macro = False

        domain = intent.domain

        # Investment domain often needs market data
        if domain == IntentDomain.INVESTMENT:
            should_search = True
            target_tickers = self._extract_tickers(user_query)
            search_topic = f"{user_query[:50]} market analysis"

        # Liquidity domain with affordability needs external price research
        elif domain == IntentDomain.LIQUIDITY and intent.code == "affordability_check":
            should_search = True
            search_topic = self._extract_search_topic(user_query)

        # Equity comp needs stock prices
        elif domain == IntentDomain.EQUITY_COMP:
            should_search = True
            target_tickers = self._extract_tickers(user_query)

        return ScoutDirectives(
            should_search=should_search,
            search_topic=search_topic,
            target_tickers=target_tickers,
            fetch_macro=fetch_macro,
        )

    def _build_quant_directives(self, user_query: str, intent: Intent) -> QuantDirectives:
        """Build QuantDirectives from intent and query."""
        query_lower = user_query.lower()
        code = intent.code

        # Default mode
        analysis_mode = "deep_scan"
        target_categories: list[str] = []
        time_window_months = 12
        simulation_params = None

        # Burn rate / expense analysis
        if code == "analyze_burn_rate":
            analysis_mode = "deep_scan"
            time_window_months = 6

        # Runway check
        elif code == "check_runway":
            analysis_mode = "balance_check"

        # Affordability / simulation
        elif code == "affordability_check":
            analysis_mode = "simulation"
            simulation_params = self._extract_simulation_params(user_query)

        # Income query
        elif code == "check_income":
            analysis_mode = "specific_query"
            target_categories = ["Income"]
            time_window_months = self._extract_time_window(user_query)

        # Expense query
        elif code == "check_expenses":
            analysis_mode = "specific_query"
            target_categories = ["Expenses"]
            time_window_months = self._extract_time_window(user_query)

        # Fallback: keyword-based for general queries
        elif "income" in query_lower or "收入" in query_lower or "earn" in query_lower:
            analysis_mode = "specific_query"
            target_categories = ["Income"]
            time_window_months = self._extract_time_window(user_query)

        elif "expense" in query_lower or "spend" in query_lower or "支出" in query_lower:
            analysis_mode = "specific_query"
            target_categories = ["Expenses"]
            time_window_months = self._extract_time_window(user_query)

        return QuantDirectives(
            analysis_mode=analysis_mode,
            target_categories_intent=target_categories,
            time_window_months=time_window_months,
            simulation_params=simulation_params,
        )

    def _extract_tickers(self, query: str) -> list[str]:
        """Extract stock/crypto tickers from query."""
        import re

        tickers = []

        # Common patterns: $AAPL, AAPL, BTC-USD
        ticker_pattern = r"\$?([A-Z]{1,5})(?:-USD)?"
        matches = re.findall(ticker_pattern, query.upper())

        # Filter out common words
        common_words = {"THE", "AND", "FOR", "CAN", "USD", "HKD", "CNY", "EUR", "GBP"}
        tickers = [m for m in matches if m not in common_words and len(m) >= 2]

        # Keyword-based extraction
        keyword_tickers = {
            "bitcoin": "BTC-USD",
            "ethereum": "ETH-USD",
            "gold": "GC=F",
            "sp500": "^GSPC",
            "nasdaq": "^IXIC",
            "tesla": "TSLA",
            "apple": "AAPL",
            "google": "GOOGL",
            "nvidia": "NVDA",
        }

        query_lower = query.lower()
        for keyword, ticker in keyword_tickers.items():
            if keyword in query_lower and ticker not in tickers:
                tickers.append(ticker)

        return tickers[:5]  # Limit to 5 tickers

    def _extract_search_topic(self, query: str) -> str:
        """Extract search topic from affordability query."""
        prefixes = ["can i afford", "should i buy", "is it safe to", "我能负担", "我可以买"]
        topic = query.lower()
        for prefix in prefixes:
            topic = topic.replace(prefix, "")
        return f"average cost of {topic.strip()}"

    def _extract_time_window(self, query: str) -> int:
        """Extract time window from query."""
        query_lower = query.lower()

        if "last month" in query_lower or "上个月" in query_lower:
            return 1
        elif "last 3 months" in query_lower or "past 3 months" in query_lower:
            return 3
        elif "last 6 months" in query_lower or "past 6 months" in query_lower:
            return 6
        elif "this year" in query_lower or "今年" in query_lower:
            return 12
        elif "last year" in query_lower or "去年" in query_lower:
            return 12
        else:
            return 12  # Default to 12 months

    def _extract_simulation_params(self, query: str) -> dict | None:
        """Extract simulation parameters from query."""
        import re

        patterns = [
            r"(?:HK\$|USD\$|¥|€|£)\s*([\d,]+(?:\.\d+)?)",  # $50,000
            r"([\d,]+(?:\.\d+)?)\s*(?:k|K)",  # 50k
            r"([\d,]+(?:\.\d+)?)\s*(?:万|萬)",  # 5万
        ]

        for pattern in patterns:
            match = re.search(pattern, query)
            if match:
                amount_str = match.group(1).replace(",", "")
                try:
                    amount = float(amount_str)
                    # Handle k/万 multipliers
                    if "k" in query.lower() or "K" in query:
                        amount *= 1000
                    if "万" in query or "萬" in query:
                        amount *= 10000
                    return {
                        "amount": amount,
                        "currency": "HKD",
                        "frequency": "one-off",
                    }
                except ValueError:
                    pass

        return None

    async def close(self) -> None:
        """Clean up resources (required by IOrchestrator interface)."""
        # IntentClassifier is stateless, nothing to clean up
        pass

