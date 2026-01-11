"""
Entity Extractor with Chain-of-Thought Reasoning (v1.0).

Replaces scattered keyword-based extraction with LLM-powered semantic analysis.
Uses Chain-of-Thought (CoT) prompting for disambiguation of ambiguous terms.

Architecture:
- Called after IntentClassifier
- Uses Grok API for entity extraction with structured output
- Returns ExtractedEntities for validation by EntityValidator

Key Design:
- Explicit reasoning steps before extraction (CoT)
- Few-shot examples for common edge cases
- Structured output schema for type safety
"""

from __future__ import annotations

import asyncio
import json
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field

from vestry.config import settings
from vestry.logging import get_logger
from vestry.orchestrator.taxonomy import Intent

logger = get_logger(__name__)


# =============================================================================
# Extracted Entity Models
# =============================================================================


class TickerCandidate(BaseModel):
    """A potential ticker symbol with extraction reasoning."""

    symbol: str = Field(description="The extracted symbol (uppercase)")
    reasoning: str = Field(description="Why this is believed to be a financial instrument")
    confidence: Literal["high", "medium", "low"] = Field(
        description="Confidence level based on context"
    )
    context_type: Literal["stock", "crypto", "forex", "index", "commodity", "unknown"] = Field(
        description="Type of financial instrument"
    )


class MonetaryAmount(BaseModel):
    """An extracted monetary amount."""

    value: float = Field(description="The numeric value")
    currency: str = Field(description="Currency code (e.g., HKD, USD, JPY)")
    is_approximate: bool = Field(default=False, description="Whether the amount is approximate")
    original_text: str = Field(default="", description="Original text that was parsed")


class ProductMention(BaseModel):
    """A product or brand mentioned in the query."""

    name: str = Field(description="Product or brand name")
    category: str = Field(description="Category: luxury, electronics, vehicle, real_estate, other")
    is_purchase_intent: bool = Field(description="Whether user intends to buy this")


class ExtractedEntities(BaseModel):
    """
    Structured output from entity extraction.

    This is the single source of truth for extracted entities.
    All downstream components use this structure.
    """

    # Ticker candidates (will be validated by EntityValidator)
    ticker_candidates: list[TickerCandidate] = Field(
        default_factory=list,
        description="Potential financial instrument symbols extracted from query",
    )

    # Monetary amounts
    amounts: list[MonetaryAmount] = Field(
        default_factory=list,
        description="Monetary amounts mentioned in the query",
    )

    # Products (for affordability/purchase queries)
    products: list[ProductMention] = Field(
        default_factory=list,
        description="Products or brands mentioned",
    )

    # Search requirements
    needs_web_search: bool = Field(
        default=False,
        description="Whether external web search is needed",
    )
    search_topic: str = Field(
        default="",
        description="Optimal search query if web search is needed",
    )
    search_reasoning: str = Field(
        default="",
        description="Why web search is or isn't needed",
    )

    # Macro/market data requirements
    needs_macro_data: bool = Field(
        default=False,
        description="Whether macroeconomic data (inflation, rates) is needed",
    )

    # X/Twitter search
    needs_x_search: bool = Field(
        default=False,
        description="Whether real-time social data would add value",
    )
    x_search_focus: str = Field(
        default="",
        description="Twitter/X search focus if needed",
    )

    # Time window extraction
    time_window_months: int = Field(
        default=12,
        description="Time window extracted from query (in months)",
    )

    # Raw analysis
    chain_of_thought: str = Field(
        default="",
        description="LLM's reasoning process (for debugging)",
    )


# =============================================================================
# Chain-of-Thought Prompt
# =============================================================================

ENTITY_EXTRACTOR_PROMPT = """You are an Entity Extractor for Vestry, a personal finance AI for high-income professionals.

Your job is to extract ENTITIES from user queries using careful reasoning.

## CRITICAL: Think Step-by-Step

Before extracting ANY entity, you MUST reason through these questions:

### For potential TICKER symbols:
1. **Word Function**: Is this word used as a verb, noun, or proper noun in the sentence?
   - "I want to WATCH my spending" → WATCH is a VERB → NOT a ticker
   - "How is WATCH doing?" → WATCH is queried as an entity → COULD be a ticker
   
2. **Context Check**: Is this in a financial instrument context?
   - "Should I buy AAPL stock?" → AAPL is explicitly a stock → IS a ticker
   - "Should I buy an Apple laptop?" → Apple is a product → NOT a ticker
   
3. **Known Instrument**: Is this a well-known traded instrument?
   - AAPL, GOOGL, BTC → Well-known → High confidence
   - GAP, BEST, TARGET → Both common words AND companies → Needs context
   - WATCH, SPEND, MONEY → Only common words → NOT tickers

4. **Ambiguity Rule**: When a word is BOTH a common word AND a company name:
   - Only extract if user EXPLICITLY mentions "stock", "shares", "investing", "price"
   - Otherwise, assume it's the common word meaning

### For MONETARY amounts:
- Look for currency symbols ($, ¥, €, £, HK$)
- Look for keywords (k, K, 万, 萬, thousand, million)
- Identify the currency from context or default to HKD

### For PRODUCTS:
- Identify brand names (Rolex, Tesla, Hermès, iPhone)
- Determine if there's purchase/affordability intent
- DO NOT put product names in ticker_candidates

### For TRIP recommendations:
- Identify the destination from the query
- Identify the duration from the query
- Identify the potential budget from the query
- Identify the type of trip from the query
- Identify the preferences from the query
- Identify the constraints from the query
- Identify the preferences from the query



## OUTPUT FORMAT

Return a JSON object matching the ExtractedEntities schema.

For ticker_candidates, include your reasoning in the "reasoning" field.
Set confidence to:
- "high": Explicitly mentioned as stock/crypto, well-known symbol
- "medium": Context suggests financial, but not explicit
- "low": Ambiguous, might be wrong

## EXAMPLES

### Example 1: Verb confusion
User: "I want to WATCH my SPEND this month."
Analysis:
- "WATCH" is used as a verb (to watch = to monitor). NOT a ticker.
- "SPEND" is used as a noun (spending). NOT a ticker.
- This is a budget tracking query.

Output:
```json
{
  "ticker_candidates": [],
  "amounts": [],
  "products": [],
  "needs_web_search": false,
  "search_topic": "",
  "search_reasoning": "Query is about monitoring spending from ledger data. No external info needed.",
  "time_window_months": 1,
  "chain_of_thought": "WATCH and SPEND are both used as common English words, not financial instruments."
}
```

### Example 2: Product vs Stock ambiguity
User: "Should I buy a watch?"
Analysis:
- "watch" refers to a physical timepiece, not a stock.
- Purchase intent detected.
- Needs web search for current retail price.

Output:
```json
{
  "ticker_candidates": [],
  "amounts": [],
  "products": [{"name": "watch", "category": "luxury", "is_purchase_intent": true}],
  "needs_web_search": true,
  "search_topic": "watch current retail price USD buy",
  "search_reasoning": "User wants to buy a physical watch. Need current retail price for affordability check.",
  "time_window_months": 12,
  "chain_of_thought": "The word 'watch' here refers to a timepiece (product), not a stock ticker."
}
```

### Example 3: Explicit stock context
User: "How is TSLA stock doing?"
Analysis:
- "TSLA" is explicitly mentioned with "stock".
- Tesla is a well-known traded company.
- High confidence ticker.

Output:
```json
{
  "ticker_candidates": [
    {"symbol": "TSLA", "reasoning": "Explicitly mentioned as 'stock', Tesla Inc.", "confidence": "high", "context_type": "stock"}
  ],
  "amounts": [],
  "products": [],
  "needs_web_search": true,
  "search_topic": "TSLA Tesla stock analysis",
  "search_reasoning": "User wants current market data on Tesla stock.",
  "time_window_months": 12,
  "chain_of_thought": "TSLA explicitly referenced as stock. High confidence ticker extraction."
}
```

### Example 4: Ambiguous company name
User: "How is Target doing?"
Analysis:
- "Target" could be the retail company (TGT) or a common noun.
- User asks "how is it doing" which suggests performance query.
- Medium confidence - likely the company.

Output:
```json
{
  "ticker_candidates": [
    {"symbol": "TGT", "reasoning": "'Target' likely refers to Target Corporation. 'How is it doing' suggests performance query.", "confidence": "medium", "context_type": "stock"}
  ],
  "amounts": [],
  "products": [],
  "needs_web_search": true,
  "search_topic": "TGT Target Corporation stock performance",
  "search_reasoning": "Likely asking about Target Corp stock performance.",
  "time_window_months": 12,
  "chain_of_thought": "Target is ambiguous but 'how is it doing' suggests company performance query."
}
```

### Example 5: Currency and amount
User: "Can I afford to spend 50万 on a car?"
Analysis:
- Amount: 50万 = 500,000 (万 = 10,000)
- Currency: Not specified, default to HKD.
- Product: car, purchase intent.
- Amount already provided, no need to search for price.

Output:
```json
{
  "ticker_candidates": [],
  "amounts": [{"value": 500000, "currency": "HKD", "is_approximate": false, "original_text": "50万"}],
  "products": [{"name": "car", "category": "vehicle", "is_purchase_intent": true}],
  "needs_web_search": false,
  "search_topic": "",
  "search_reasoning": "User provided specific amount (500k HKD). No need to search for price.",
  "time_window_months": 12,
  "chain_of_thought": "Extracted 50万 = 500,000 HKD. Amount is known, simulation can proceed directly."
}
```

### Example 5b: Tech product without amount
User: "I want to buy an Apple Vision Pro, is that ok?"
Analysis:
- Product: Apple Vision Pro (electronics).
- Purchase intent detected.
- No amount specified - need to search for current retail price.

Output:
```json
{
  "ticker_candidates": [],
  "amounts": [],
  "products": [{"name": "Apple Vision Pro", "category": "electronics", "is_purchase_intent": true}],
  "needs_web_search": true,
  "search_topic": "Apple Vision Pro official retail price USD",
  "search_reasoning": "No amount specified. Need to search for current retail price to run affordability simulation.",
  "time_window_months": 12,
  "chain_of_thought": "Apple Vision Pro is a consumer electronics product. No price given, must search for current retail price."
}
```

### Example 6: Forex context
User: "I'm traveling to Japan, need to check JPY rates."
Analysis:
- Explicit forex context (JPY rates for travel).
- Add USDJPY=X forex pair.
- Needs web search for travel info.

Output:
```json
{
  "ticker_candidates": [
    {"symbol": "USDJPY=X", "reasoning": "User explicitly mentions JPY rates for travel.", "confidence": "high", "context_type": "forex"}
  ],
  "amounts": [],
  "products": [],
  "needs_web_search": true,
  "search_topic": "Japan travel costs budget current year",
  "search_reasoning": "User planning Japan trip. Need travel costs and forex rates.",
  "time_window_months": 12,
  "chain_of_thought": "JPY rates explicitly mentioned. Add USDJPY=X forex pair."
}
```

### Example 7: Investment decision with amount and index
User: "I would like to invest 3000 in S&P500, is that ok?"
Analysis:
- Amount: 3000 (currency not specified, default HKD).
- S&P500 is a major stock index, not a product.
- Investment context = needs market data.
- Needs web search for current market conditions.

Output:
```json
{
  "ticker_candidates": [
    {"symbol": "SPY", "reasoning": "S&P500 index. SPY is the most liquid ETF tracking it.", "confidence": "high", "context_type": "index"}
  ],
  "amounts": [{"value": 3000, "currency": "HKD", "is_approximate": false, "original_text": "3000"}],
  "products": [],
  "needs_web_search": true,
  "search_topic": "S&P500 SPY market analysis investment outlook",
  "search_reasoning": "User asking about investing in S&P500. Need current market conditions and analysis.",
  "time_window_months": 12,
  "chain_of_thought": "S&P500 is a stock index. SPY ETF tracks it. 3000 is the investment amount. Needs market data for decision."
}
```

### Example 8: Trip recommendation (no specific amount)
User: "Where should I travel based on my budget?"
Analysis:
- No specific amount mentioned.
- Travel/trip recommendation query.
- Needs web search for destinations.

Output:
```json
{
  "ticker_candidates": [],
  "amounts": [],
  "products": [],
  "needs_web_search": true,
  "search_topic": "affordable travel destinations recommendations budget-friendly",
  "search_reasoning": "User asking for travel recommendations. Need destination options and prices.",
  "time_window_months": 12,
  "chain_of_thought": "Trip recommendation query. No specific amount. Needs web search for options."
}
```

## RESPONSE FORMAT

Respond ONLY with valid JSON matching the ExtractedEntities schema.
Include your reasoning in chain_of_thought field."""


# =============================================================================
# Entity Extractor Class
# =============================================================================


class EntityExtractor:
    """
    LLM-powered entity extractor with Chain-of-Thought reasoning.

    Uses explicit reasoning steps to disambiguate entities before extraction.
    """

    def __init__(self):
        """Initialize the Entity Extractor."""
        self._client = None

    @property
    def client(self):
        """Lazy-load the OpenAI client for Grok API."""
        if self._client is None:
            if not settings.grok_api_key:
                logger.warning(
                    "entity_extractor_no_key",
                    msg="GROK_API_KEY not configured. Entity extractor will use fallback.",
                )
                return None

            try:
                from openai import AsyncOpenAI

                self._client = AsyncOpenAI(
                    api_key=settings.grok_api_key,
                    base_url=settings.grok_base_url,
                )
                logger.info(
                    "entity_extractor_initialized",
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

    async def extract(
        self,
        user_query: str,
        intent: Intent | None = None,
        timeout: float = 30.0,
    ) -> ExtractedEntities:
        """
        Extract entities from user query using CoT reasoning.

        Args:
            user_query: The user's natural language query.
            intent: Optional classified intent for context.
            timeout: Maximum time for LLM call.

        Returns:
            ExtractedEntities with disambiguated entities.
        """
        if self.client is not None:
            try:
                result = await self._extract_with_llm(user_query, intent, timeout)
                return result
            except asyncio.TimeoutError:
                logger.warning(
                    "entity_extractor_llm_timeout",
                    timeout_seconds=timeout,
                    query=user_query[:100],
                )
            except Exception as e:
                logger.warning(
                    "entity_extractor_llm_failed",
                    error=str(e) or type(e).__name__,
                    query=user_query[:100],
                )

        # Fallback to minimal extraction
        logger.info(
            "entity_extractor_using_fallback",
            query=user_query[:100],
        )
        return self._fallback_extract(user_query, intent)

    async def _extract_with_llm(
        self,
        user_query: str,
        intent: Intent | None,
        timeout: float,
    ) -> ExtractedEntities:
        """Execute LLM-based entity extraction with CoT."""
        from datetime import datetime
        
        current_date = datetime.now().strftime("%Y-%m-%d")
        current_year = datetime.now().year
        
        user_content = f"Current Date: {current_date}\n"
        user_content += f"User Query: {user_query}"
        if intent:
            user_content += f"\nClassified Intent: {intent.code} (domain: {intent.domain.value})"
        user_content += f"\n\nIMPORTANT: When generating search_topic, use the current year ({current_year}) not 2024."

        logger.info(
            "entity_extractor_llm_start",
            query=user_query[:100],
            intent=intent.code if intent else "unknown",
        )

        response = await asyncio.wait_for(
            self.client.chat.completions.create(
                model=settings.grok_model,
                messages=[
                    {"role": "system", "content": ENTITY_EXTRACTOR_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                response_format={"type": "json_object"},
                max_tokens=1024,
                temperature=0.1,
            ),
            timeout=timeout,
        )

        content = response.choices[0].message.content
        if not content:
            raise ValueError("Empty LLM response")

        try:
            data = json.loads(content)
            result = ExtractedEntities.model_validate(data)
        except (json.JSONDecodeError, Exception) as e:
            logger.warning(
                "entity_extractor_parse_failed",
                error=str(e),
                content=content[:200],
            )
            raise

        logger.info(
            "entity_extractor_llm_complete",
            ticker_candidates=len(result.ticker_candidates),
            amounts=len(result.amounts),
            products=len(result.products),
            needs_search=result.needs_web_search,
            tokens=response.usage.total_tokens if response.usage else 0,
        )

        return result

    def _fallback_extract(
        self,
        user_query: str,
        intent: Intent | None,
    ) -> ExtractedEntities:
        """
        Fallback extraction using minimal heuristics.

        Returns empty entities to avoid false positives.
        Better to miss something than to make expensive wrong API calls.
        """
        return ExtractedEntities(
            ticker_candidates=[],
            amounts=[],
            products=[],
            needs_web_search=False,
            search_topic="",
            search_reasoning="Fallback mode: no extraction performed.",
            time_window_months=12,
            chain_of_thought="Fallback: LLM unavailable, returning empty entities.",
        )

    async def close(self) -> None:
        """Clean up resources."""
        if self._client is not None:
            await self._client.close()
            self._client = None


# =============================================================================
# Singleton Factory (Thread-safe via @lru_cache)
# =============================================================================


@lru_cache(maxsize=1)
def get_entity_extractor() -> EntityExtractor:
    """
    Get the singleton EntityExtractor instance.

    Uses @lru_cache for thread-safe singleton pattern.
    Call .cache_clear() in tests to reset the singleton.

    Returns:
        EntityExtractor: The singleton instance.
    """
    return EntityExtractor()

