"""
Query Analyzer - LLM-Powered Query Analysis for Scout Directives.

Uses x.ai Grok to intelligently analyze user queries and determine
what external information is needed BEFORE executing the full pipeline.

Architecture:
- Called after IntentClassifier but before agent execution
- Returns ScoutDirectives based on semantic understanding, not hardcoded rules
- Replaces the deterministic _build_scout_directives logic

Key Benefits:
- Handles open-ended queries like "recommend travel destinations"
- Understands context and nuance that keyword matching cannot
- Generates optimal search_topic for web search
- Determines when external data vs internal ledger data is sufficient
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from vestry.config import settings
from vestry.logging import get_logger
from vestry.orchestrator.models import ScoutDirectives
from vestry.orchestrator.taxonomy import Intent

logger = get_logger(__name__)


# =============================================================================
# Output Schema for LLM
# =============================================================================


class QueryAnalysisResult(BaseModel):
    """
    Structured output from query analysis.
    
    This schema is provided to the LLM to ensure consistent structured output.
    """
    
    needs_web_search: bool = Field(
        description=(
            "True if the query requires external information that cannot be answered "
            "from the user's financial data alone. Examples: travel costs, product prices, "
            "market recommendations, current events, location-specific information."
        )
    )
    
    search_topic: str = Field(
        default="",
        description=(
            "The optimal search query to find the needed information. "
            "Should be specific and actionable. Empty if needs_web_search is False."
        )
    )
    
    search_reasoning: str = Field(
        default="",
        description="Brief explanation of why web search is or isn't needed."
    )
    
    target_tickers: list[str] = Field(
        default_factory=list,
        description=(
            "ONLY real financial instrument codes from major exchanges (e.g., AAPL, BTC-USD, USDJPY=X). "
            "Include FX pairs if currency conversion is relevant to the query. "
            "DO NOT include: product names, brand names, shopping-related words, or made-up symbols. "
            "Leave EMPTY for shopping/product queries - use web search instead."
        )
    )
    
    needs_macro_data: bool = Field(
        default=False,
        description="True if macroeconomic data (inflation, interest rates) is relevant."
    )
    
    use_x_search: bool = Field(
        default=False,
        description=(
            "True if real-time social/Twitter data would add value. "
            "Useful for market sentiment, trending topics, breaking news."
        )
    )
    
    x_search_focus: str = Field(
        default="",
        description="Twitter/X specific search focus if use_x_search is True."
    )


# =============================================================================
# System Prompt
# =============================================================================

QUERY_ANALYZER_PROMPT = """You are a Query Analyzer for a personal finance AI assistant called Vestry.

Your job is to analyze a user's financial query and determine what EXTERNAL INFORMATION is needed to answer it well.

## Context
- The user has their financial data (transactions, balances, income/expenses) stored in a ledger
- The AI can query this internal data without any external calls
- External calls (web search, market data) cost time and money, so only request them when genuinely needed

## Decision Framework

### NEEDS WEB SEARCH = True when the query:
1. Asks for recommendations that require current external knowledge
   - "recommend a travel destination" → need to search for travel info, costs, destinations
   - "what's a good investment right now" → need market analysis
   - "best credit card for travel" → need current offers comparison
   
2. References specific products, services, or locations with variable pricing
   - "can I afford a trip to Japan" → need current Japan travel costs
   - "should I buy a Tesla Model 3" → need current Tesla pricing
   
3. Asks about current events, trends, or market conditions
   - "how is the stock market doing" → need current market data
   - "is now a good time to buy property" → need real estate market info

4. Requires comparison shopping or price research
   - "what laptop should I buy for work" → need product comparisons

### NEEDS WEB SEARCH = False when the query:
1. Only asks about the user's own financial data
   - "what's my monthly spending" → just query ledger
   - "how much did I spend on food" → just query ledger
   - "what's my runway" → calculate from ledger data
   
2. Asks conceptual/educational questions
   - "what is an RSU" → can answer from knowledge
   - "explain tax loss harvesting" → can answer from knowledge
   
3. Is about internal analysis or projections from existing data
   - "am I overspending on subscriptions" → analyze ledger
   - "project my savings for next year" → calculate from ledger

## Output Requirements
- Generate a SPECIFIC, ACTIONABLE search_topic when needs_web_search is True
- Only set use_x_search=True for truly time-sensitive market/sentiment queries

## CRITICAL: target_tickers Rules
target_tickers is ONLY for real financial instruments traded on exchanges:
- Stock symbols: AAPL, GOOGL, TSLA, NVDA
- Crypto: BTC-USD, ETH-USD
- FX pairs: USDJPY=X, EURUSD=X
- Indices: ^GSPC, ^IXIC

DO NOT put these in target_tickers:
- Product names (bags, laptops, cars, watches)
- Brand names (Hermès, Louis Vuitton, Apple products)
- Shopping-related words (buy, bag, purchase)
- Made-up or guessed symbols

For shopping/product queries: use web search, leave target_tickers EMPTY.
For travel queries: only add FX pair if foreign currency is explicitly mentioned.

Respond ONLY with valid JSON matching the QueryAnalysisResult schema."""


# =============================================================================
# Query Analyzer Class
# =============================================================================


class QueryAnalyzer:
    """
    LLM-powered query analyzer for generating intelligent Scout directives.
    
    Uses x.ai Grok API (via OpenAI-compatible endpoint) for fast, intelligent
    query analysis. Falls back to deterministic rules if LLM is unavailable.
    """
    
    def __init__(self):
        """Initialize the Query Analyzer."""
        self._client = None
    
    @property
    def client(self):
        """Lazy-load the OpenAI client for Grok API."""
        if self._client is None:
            if not settings.grok_api_key:
                logger.warning(
                    "query_analyzer_no_key",
                    msg="GROK_API_KEY not configured. Query analyzer will use fallback logic.",
                )
                return None
            
            try:
                from openai import AsyncOpenAI
                
                self._client = AsyncOpenAI(
                    api_key=settings.grok_api_key,
                    base_url=settings.grok_base_url,
                )
                logger.info(
                    "query_analyzer_initialized",
                    model=settings.grok_model,
                    base_url=settings.grok_base_url,
                )
            except ImportError:
                logger.error(
                    "openai_import_error",
                    msg="openai package not installed. Run: pip install openai",
                )
                return None
        
        return self._client
    
    async def analyze(
        self,
        user_query: str,
        intent: Intent | None = None,
        timeout: float = 150.0,  # Increased from 5s - Grok API needs more time
    ) -> ScoutDirectives:
        """
        Analyze a user query and generate optimal Scout directives.
        
        Args:
            user_query: The user's natural language query.
            intent: Optional classified intent for context.
            timeout: Maximum time for LLM call (seconds).
        
        Returns:
            ScoutDirectives with intelligently determined search parameters.
        """
        # Try LLM analysis first
        if self.client is not None:
            try:
                result = await self._analyze_with_llm(user_query, intent, timeout)
                return self._result_to_directives(result)
            except asyncio.TimeoutError:
                logger.warning(
                    "query_analyzer_llm_timeout",
                    timeout_seconds=timeout,
                    query=user_query[:100],
                )
            except Exception as e:
                logger.warning(
                    "query_analyzer_llm_failed",
                    error=str(e) or type(e).__name__,
                    query=user_query[:100],
                )
        
        # Fallback to deterministic analysis
        logger.info(
            "query_analyzer_using_fallback",
            query=user_query[:100],
        )
        return self._fallback_analyze(user_query, intent)
    
    async def _analyze_with_llm(
        self,
        user_query: str,
        intent: Intent | None,
        timeout: float,
    ) -> QueryAnalysisResult:
        """Execute LLM-based query analysis."""
        import asyncio
        
        # Build user message with context
        user_content = f"User Query: {user_query}"
        if intent:
            user_content += f"\nClassified Intent: {intent.code} (domain: {intent.domain.value})"
        
        logger.info(
            "query_analyzer_llm_start",
            query=user_query[:100],
            intent=intent.code if intent else "unknown",
        )
        
        # Call Grok API with structured output
        response = await asyncio.wait_for(
            self.client.chat.completions.create(
                model=settings.grok_model,
                messages=[
                    {"role": "system", "content": QUERY_ANALYZER_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                response_format={"type": "json_object"},
                max_tokens=512,
                temperature=0.1,
            ),
            timeout=timeout,
        )
        
        # Parse response
        content = response.choices[0].message.content
        if not content:
            raise ValueError("Empty LLM response")
        
        try:
            data = json.loads(content)
            result = QueryAnalysisResult.model_validate(data)
        except (json.JSONDecodeError, Exception) as e:
            logger.warning(
                "query_analyzer_parse_failed",
                error=str(e),
                content=content[:200],
            )
            raise
        
        logger.info(
            "query_analyzer_llm_complete",
            needs_search=result.needs_web_search,
            search_topic=result.search_topic[:50] if result.search_topic else "",
            tickers=result.target_tickers,
            tokens=response.usage.total_tokens if response.usage else 0,
        )
        
        return result
    
    def _result_to_directives(self, result: QueryAnalysisResult) -> ScoutDirectives:
        """Convert QueryAnalysisResult to ScoutDirectives."""
        # Validate and filter tickers to prevent garbage symbols
        valid_tickers = self._validate_tickers(result.target_tickers)
        
        return ScoutDirectives(
            should_search=result.needs_web_search,
            search_topic=result.search_topic,
            target_tickers=valid_tickers,
            fetch_macro=result.needs_macro_data,
            use_x_search=result.use_x_search,
            x_search_focus=result.x_search_focus,
        )
    
    def _validate_tickers(self, tickers: list[str]) -> list[str]:
        """
        Validate and filter ticker symbols.
        
        Removes obvious non-ticker symbols that LLM might hallucinate.
        """
        if not tickers:
            return []
        
        # Known valid ticker patterns
        import re
        
        # Invalid words that are definitely not tickers
        invalid_words = {
            # Shopping/product words (common LLM hallucinations)
            "BAG", "BAGS", "BUY", "SELL", "PRICE", "COST", "SHOP", "STORE",
            "WATCH", "PHONE", "CAR", "CARS", "HOUSE", "HOTEL", "FLIGHT", "TRIP",
            "BOOK", "SHOES", "SHOE", "DRESS", "SHIRT", "CLOTHES", "FOOD",
            "LAPTOP", "TABLET", "CAMERA", "GIFT", "GIFTS", "ITEM", "ITEMS",
            # Brand names that aren't tickers (or are commonly confused)
            "HERME", "HERMES", "LV", "GUCCI", "PRADA", "CHANEL", "DIOR",
            "ROLEX", "OMEGA", "CARTIER", "TIFFANY", "FENDI", "CELINE",
            "BURBERRY", "BALENCIAGA", "VERSACE", "ARMANI", "ZARA", "HM",
            "UNIQLO", "MUJI", "IKEA", "DYSON", "SONY", "SAMSUNG",
            # Common words
            "THE", "AND", "FOR", "CAN", "BEST", "GOOD", "NEW", "OLD",
            "HOW", "WHAT", "WHERE", "WHEN", "WHY", "WHICH", "THIS", "THAT",
            "WITH", "FROM", "ABOUT", "INTO", "OVER", "AFTER", "BEFORE",
            # Currency codes (not tickers - these go in FX pairs like USDJPY=X)
            "USD", "HKD", "CNY", "EUR", "GBP", "JPY", "AUD", "CAD", "SGD", "CHF",
        }
        
        # Valid ticker patterns:
        # - 1-5 uppercase letters (stocks): AAPL, GOOGL
        # - With -USD suffix (crypto): BTC-USD, ETH-USD
        # - With =X suffix (forex): USDJPY=X, EURUSD=X (up to 8 chars before =X)
        # - With ^ prefix (indices): ^GSPC, ^IXIC
        # - With .XX suffix (international): 0700.HK, 9988.HK
        valid_pattern = re.compile(
            r'^(\^)?[A-Z0-9]{1,8}(-USD|=X|\.[A-Z]{1,2})?$'
        )
        
        validated = []
        for ticker in tickers:
            ticker_upper = ticker.upper().strip()
            
            # Skip if in invalid words
            if ticker_upper in invalid_words:
                logger.debug(
                    "ticker_filtered_invalid_word",
                    ticker=ticker,
                )
                continue
            
            # Skip if starts with $ (LLM sometimes adds this incorrectly)
            if ticker_upper.startswith("$"):
                ticker_upper = ticker_upper[1:]
            
            # Check pattern
            if valid_pattern.match(ticker_upper):
                validated.append(ticker_upper)
            else:
                logger.debug(
                    "ticker_filtered_invalid_pattern",
                    ticker=ticker,
                )
        
        if len(validated) != len(tickers):
            logger.info(
                "tickers_filtered",
                original=tickers,
                validated=validated,
            )
        
        return validated[:5]  # Limit to 5
    
    def _fallback_analyze(
        self,
        user_query: str,
        intent: Intent | None,
    ) -> ScoutDirectives:
        """
        Fallback analysis using keyword-based heuristics.
        
        This is used when LLM is unavailable or fails.
        """
        query_lower = user_query.lower()
        
        should_search = False
        search_topic = ""
        target_tickers: list[str] = []
        fetch_macro = False
        use_x_search = False
        x_search_focus = ""
        
        # Keywords that suggest external info is needed
        external_info_keywords = [
            # Travel/location
            "trip", "travel", "vacation", "holiday", "destination", "flight", "hotel",
            "旅行", "旅游", "度假", "机票", "酒店",
            # Shopping/products
            "buy", "purchase", "price", "cost of", "how much is", "worth",
            "买", "购买", "价格", "多少钱",
            # Recommendations
            "recommend", "suggest", "best", "should i get", "which one",
            "推荐", "建议", "最好",
            # Market/current
            "market", "stock price", "crypto", "bitcoin", "current",
            "市场", "股价", "比特币", "现在",
            # External services
            "credit card", "loan rate", "mortgage rate", "insurance",
            "信用卡", "贷款", "保险",
        ]
        
        # Check if query contains external info keywords
        if any(kw in query_lower for kw in external_info_keywords):
            should_search = True
            search_topic = self._generate_search_topic(user_query)
        
        # Extract tickers
        target_tickers = self._extract_tickers_fallback(user_query)
        
        # Check intent domain for additional context
        if intent:
            from vestry.orchestrator.taxonomy import IntentDomain
            
            if intent.domain == IntentDomain.INVESTMENT:
                should_search = True
                if not search_topic:
                    search_topic = f"{user_query[:50]} market analysis"
            
            elif intent.domain == IntentDomain.EQUITY_COMP:
                should_search = True
                if not target_tickers:
                    target_tickers = self._extract_tickers_fallback(user_query)
        
        return ScoutDirectives(
            should_search=should_search,
            search_topic=search_topic,
            target_tickers=target_tickers,
            fetch_macro=fetch_macro,
            use_x_search=use_x_search,
            x_search_focus=x_search_focus,
        )
    
    def _generate_search_topic(self, query: str) -> str:
        """Generate a search topic from the query."""
        # Remove common question prefixes
        prefixes = [
            "can i afford", "should i", "what is the", "how much is",
            "recommend", "suggest", "what's a good",
            "我能", "我应该", "推荐", "建议",
        ]
        
        topic = query.lower()
        for prefix in prefixes:
            topic = topic.replace(prefix, "")
        
        topic = topic.strip()
        
        # Add context for travel queries
        if any(kw in query.lower() for kw in ["trip", "travel", "vacation", "旅行"]):
            return f"{topic} travel costs budget recommendations"
        
        return topic
    
    def _extract_tickers_fallback(self, query: str) -> list[str]:
        """Extract tickers using simple pattern matching."""
        import re
        
        tickers = []
        
        # Pattern: $AAPL, AAPL, BTC-USD
        ticker_pattern = r"\$?([A-Z]{1,5})(?:-USD)?"
        matches = re.findall(ticker_pattern, query.upper())
        
        # Filter common words
        common_words = {"THE", "AND", "FOR", "CAN", "USD", "HKD", "CNY", "EUR", "GBP", "JPY"}
        tickers = [m for m in matches if m not in common_words and len(m) >= 2]
        
        # Keyword-based tickers
        keyword_tickers = {
            "bitcoin": "BTC-USD",
            "ethereum": "ETH-USD",
            "gold": "GC=F",
            "tesla": "TSLA",
            "apple": "AAPL",
            "google": "GOOGL",
            "nvidia": "NVDA",
        }
        
        query_lower = query.lower()
        for keyword, ticker in keyword_tickers.items():
            if keyword in query_lower and ticker not in tickers:
                tickers.append(ticker)
        
        return tickers[:5]
    
    async def close(self) -> None:
        """Clean up resources."""
        if self._client is not None:
            await self._client.close()
            self._client = None


# =============================================================================
# Singleton Access
# =============================================================================

_analyzer_instance: QueryAnalyzer | None = None


def get_query_analyzer() -> QueryAnalyzer:
    """Get or create the singleton QueryAnalyzer instance."""
    global _analyzer_instance
    if _analyzer_instance is None:
        _analyzer_instance = QueryAnalyzer()
    return _analyzer_instance

