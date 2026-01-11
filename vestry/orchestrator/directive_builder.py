"""
Directive Builder - Single Source of Truth for Agent Directives (v1.0).

Consolidates all directive building logic into pure functions.
Eliminates code duplication across orchestrator.py, query_analyzer.py, and chat.py.

Architecture:
- Takes validated entities from EntityValidator
- Takes intent from IntentClassifier
- Returns ScoutDirectives and QuantDirectives

Key Design Principles:
- Pure functions (no state, no side effects)
- Single source of truth (one place to modify logic)
- Type-safe (validated inputs only)
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from vestry.orchestrator.entity_extractor import ExtractedEntities, MonetaryAmount
from vestry.orchestrator.entity_validator import ValidatedEntities
from vestry.orchestrator.models import QuantDirectives, ScoutDirectives
from vestry.orchestrator.taxonomy import Intent, IntentDomain
from vestry.logging import get_logger

logger = get_logger(__name__)


# =============================================================================
# Builder Functions
# =============================================================================


def build_scout_directives(
    validated: ValidatedEntities,
    intent: Intent | None = None,
    user_query: str = "",
) -> ScoutDirectives:
    """
    Build ScoutDirectives from validated entities and intent.
    
    This is the SINGLE SOURCE OF TRUTH for Scout directive construction.
    All other code should call this function instead of duplicating logic.
    
    Args:
        validated: Validated entities from EntityValidator
        intent: Classified intent from IntentClassifier
        user_query: Original user query (for context)
        
    Returns:
        ScoutDirectives for Scout agent execution
    """
    # Get validated ticker symbols
    target_tickers = [t.symbol for t in validated.tickers]
    
    # Determine if search is needed
    should_search = validated.needs_web_search
    search_topic = validated.search_topic
    
    # Additional domain-based logic
    if intent:
        domain = intent.domain
        code = intent.code
        
        # Investment domain: always needs market data
        if domain == IntentDomain.INVESTMENT:
            should_search = True
            if not search_topic and user_query:
                search_topic = f"{user_query[:50]} market analysis"
        
        # Equity comp: needs stock prices
        elif domain == IntentDomain.EQUITY_COMP:
            should_search = True
            # Tickers should already be extracted by EntityExtractor
            
        # Affordability with products or recommendation queries: needs research
        elif domain == IntentDomain.LIQUIDITY and intent.code == "affordability_check":
            # Check if user is asking for recommendations (trip, travel, vacation, etc.)
            query_lower = user_query.lower()
            is_recommendation_query = any(kw in query_lower for kw in [
                "recommend", "suggest", "where", "which", "what should",
                "推荐", "建议", "去哪", "哪里"
            ])
            
            if validated.products:
                should_search = True
                if not search_topic:
                    product_names = ", ".join(p.name for p in validated.products[:3])
                    current_year = datetime.now().year
                    search_topic = f"{product_names} current retail price buy {current_year}"
            elif is_recommendation_query:
                # User asking for recommendations - need to search for options
                should_search = True
                if not search_topic:
                    # Extract context from query (trip, travel, vacation, etc.)
                    travel_keywords = ["trip", "travel", "vacation", "holiday", "旅行", "旅游"]
                    if any(kw in query_lower for kw in travel_keywords):
                        search_topic = "affordable travel destinations recommendations budget"
                    else:
                        search_topic = f"{user_query[:50]} recommendations options"
    
    # X/Twitter search
    use_x_search = validated.needs_x_search
    x_search_focus = validated.x_search_focus
    
    # For investment queries, derive X focus from tickers if not set
    if use_x_search and not x_search_focus and target_tickers:
        x_search_focus = " ".join(f"${t}" for t in target_tickers[:3])
    
    # Agentic mode: Enable for product price discovery and complex research
    # Check global setting first
    from vestry.config import settings
    use_agentic_mode = False
    if settings.xai_agentic_mode and should_search:
        # Enable agentic mode for:
        # 1. Product price discovery (ALL affordability checks, not just with products)
        # 2. Investment research
        # 3. Recommendation queries
        if intent:
            if intent.code == "affordability_check" or \
               intent.domain == IntentDomain.INVESTMENT:
                use_agentic_mode = True
    
    logger.debug(
        "scout_directives_built",
        should_search=should_search,
        search_topic=search_topic[:50] if search_topic else "",
        ticker_count=len(target_tickers),
        use_x_search=use_x_search,
        use_agentic_mode=use_agentic_mode,
    )
    
    return ScoutDirectives(
        should_search=should_search,
        search_topic=search_topic,
        target_tickers=target_tickers,
        fetch_macro=validated.needs_macro_data,
        use_x_search=use_x_search,
        x_search_focus=x_search_focus,
        use_agentic_mode=use_agentic_mode,
        max_turns=settings.xai_max_turns if use_agentic_mode else 5,
    )


def build_quant_directives(
    validated: ValidatedEntities,
    intent: Intent | None = None,
    user_query: str = "",
) -> QuantDirectives:
    """
    Build QuantDirectives from validated entities and intent.
    
    This is the SINGLE SOURCE OF TRUTH for Quant directive construction.
    
    Args:
        validated: Validated entities from EntityValidator
        intent: Classified intent from IntentClassifier
        user_query: Original user query (for context)
        
    Returns:
        QuantDirectives for Quant agent execution
    """
    query_lower = user_query.lower()
    
    # Default mode
    analysis_mode = "deep_scan"
    target_categories: list[str] = []
    # Ensure time_window_months is at least 1 (QuantDirectives requires ge=1)
    time_window_months = max(validated.time_window_months, 1) if validated.time_window_months else 12
    simulation_params = None
    
    if intent:
        code = intent.code
        
        # Burn rate / expense analysis
        if code == "analyze_burn_rate":
            analysis_mode = "deep_scan"
            time_window_months = min(time_window_months, 6)  # Cap at 6 months
        
        # Runway check
        elif code == "check_runway":
            analysis_mode = "balance_check"
        
        # Affordability / simulation
        elif code == "affordability_check":
            simulation_params = _build_simulation_params(validated, user_query)
            # Use simulation mode if we have a specific amount
            # If amount=0 but product_name exists, keep simulation_params for Pipeline
            # to discover price via Scout search
            if simulation_params and simulation_params.get("amount", 0) > 0:
                analysis_mode = "simulation"
            else:
                # Keep simulation_params if it has product_name for price discovery
                analysis_mode = "deep_scan"
                # DON'T set simulation_params = None here - Pipeline needs product_name!
        
        # Investment decision - use simulation if amount provided
        elif code == "investment_decision":
            simulation_params = _build_simulation_params(validated, user_query)
            if simulation_params and simulation_params.get("amount", 0) > 0:
                analysis_mode = "simulation"
            else:
                # No specific amount, use deep_scan for full financial picture
                # Keep simulation_params if it has product_name for price discovery
                analysis_mode = "deep_scan"
                # DON'T set simulation_params = None here - Pipeline needs product_name!
        
        # Income query
        elif code == "check_income":
            analysis_mode = "specific_query"
            target_categories = ["Income"]
        
        # Expense query
        elif code == "check_expenses":
            analysis_mode = "specific_query"
            target_categories = ["Expenses"]
        
        # Fallback: keyword-based detection for general queries
        else:
            if any(kw in query_lower for kw in ["income", "收入", "earn", "salary", "工资"]):
                analysis_mode = "specific_query"
                target_categories = ["Income"]
            elif any(kw in query_lower for kw in ["expense", "spend", "支出", "花"]):
                analysis_mode = "specific_query"
                target_categories = ["Expenses"]
    
    logger.debug(
        "quant_directives_built",
        analysis_mode=analysis_mode,
        target_categories=target_categories,
        time_window_months=time_window_months,
        has_simulation=simulation_params is not None,
    )

    return QuantDirectives(
        analysis_mode=analysis_mode,
        target_categories_intent=target_categories,
        time_window_months=time_window_months,
        simulation_params=simulation_params,
    )


def _build_simulation_params(
    validated: ValidatedEntities,
    user_query: str,
) -> dict[str, Any] | None:
    """
    Build simulation parameters from validated entities.

    Extracts amount, currency, product_name, and frequency for spending simulations.
    """
    # Extract product name from validated entities (if available)
    # ProductMention is a Pydantic model with a .name attribute
    product_name = validated.products[0].name if validated.products else None
    
    # If no product from entities, try to extract from query
    if not product_name:
        product_name = _extract_product_from_query(user_query)
    
    # Try to get amount from validated entities (now properly typed as MonetaryAmount)
    if validated.amounts:
        amount_entity = validated.amounts[0]
        result = {
            "amount": amount_entity.value,
            "currency": amount_entity.currency,
            "frequency": "one-off",
        }
        if product_name:
            result["product_name"] = product_name
        return result

    # Fallback: extract amount from query using patterns
    result = _extract_amount_from_query(user_query)
    
    # If no amount found but we have a product, return with amount=0
    # Pipeline will search for price via Scout
    if not result and product_name:
        return {
            "amount": 0,
            "currency": "HKD",
            "frequency": "one-off",
            "product_name": product_name,
        }
    
    # Add product_name to result if we have both
    if result and product_name:
        result["product_name"] = product_name
    
    return result


def _extract_product_from_query(query: str) -> str | None:
    """
    Extract product name from user query.
    
    Looks for common product patterns and brand names.
    """
    query_lower = query.lower()
    
    # Known product patterns (brand + product)
    product_patterns = [
        # Apple products
        (r'apple vision pro', 'Apple Vision Pro'),
        (r'vision pro', 'Apple Vision Pro'),
        (r'iphone\s*\d+\s*(?:pro\s*max|pro|plus)?', None),  # Dynamic extraction
        (r'macbook\s*(?:pro|air)?\s*\d*', None),
        (r'ipad\s*(?:pro|air|mini)?', None),
        (r'airpods\s*(?:pro|max)?', None),
        (r'apple\s*watch\s*(?:ultra|se)?', None),
        # Other brands
        (r'tesla\s*model\s*\d', None),
        (r'rolex\s*\w+', None),
        (r'ps5|playstation\s*5', 'PlayStation 5'),
        (r'xbox\s*series\s*[xs]', None),
        (r'nintendo\s*switch', 'Nintendo Switch'),
    ]
    
    import re
    for pattern, fixed_name in product_patterns:
        match = re.search(pattern, query_lower)
        if match:
            if fixed_name:
                return fixed_name
            # Capitalize the matched product name
            return match.group(0).title()
    
    return None


def _extract_amount_from_query(query: str) -> dict[str, Any] | None:
    """
    Fallback amount extraction from query string.
    
    Used when EntityExtractor didn't extract amounts.
    """
    patterns = [
        # Currency prefix: $50,000, HK$50000, ¥50000
        (r'(?:HK\$|USD\$|US\$|\$|¥|€|£)\s*([\d,]+(?:\.\d+)?)', None),
        # K suffix: 50k, 50K
        (r'([\d,]+(?:\.\d+)?)\s*[kK](?:\s|$|[^a-zA-Z])', 1000),
        # 万/萬 suffix: 5万, 50萬
        (r'([\d,]+(?:\.\d+)?)\s*[万萬]', 10000),
    ]
    
    for pattern, multiplier in patterns:
        match = re.search(pattern, query)
        if match:
            amount_str = match.group(1).replace(',', '')
            try:
                amount = float(amount_str)
                if multiplier:
                    amount *= multiplier
                
                # Determine currency
                currency = "HKD"  # Default
                if "USD" in query.upper() or "US$" in query or "美元" in query:
                    currency = "USD"
                elif "¥" in query or "日元" in query or "JPY" in query.upper():
                    currency = "JPY"
                elif "€" in query or "EUR" in query.upper():
                    currency = "EUR"
                elif "£" in query or "GBP" in query.upper():
                    currency = "GBP"
                
                return {
                    "amount": amount,
                    "currency": currency,
                    "frequency": "one-off",
                }
            except ValueError:
                pass
    
    return None


def extract_time_window(user_query: str) -> int:
    """
    Extract time window from user query.
    
    Returns time window in months.
    This is a utility function for cases where EntityExtractor is not used.
    """
    query_lower = user_query.lower()
    
    # Specific time mentions
    time_mappings = [
        (["last month", "past month", "上个月", "上月"], 1),
        (["last 2 months", "past 2 months", "两个月", "两月"], 2),
        (["last 3 months", "past 3 months", "三个月", "3个月"], 3),
        (["last 6 months", "past 6 months", "半年", "六个月"], 6),
        (["this year", "今年", "本年"], 12),
        (["last year", "去年", "上年"], 12),
        (["past year", "过去一年", "最近一年"], 12),
    ]
    
    for keywords, months in time_mappings:
        if any(kw in query_lower for kw in keywords):
            return months
    
    # Default
    return 12


# =============================================================================
# FX Pair Mapping (for travel/currency queries)
# =============================================================================

CURRENCY_TO_FX: dict[str, str] = {
    "JPY": "USDJPY=X",
    "USD": "USDHKD=X",
    "CNY": "USDCNY=X",
    "EUR": "EURUSD=X",
    "GBP": "GBPUSD=X",
    "AUD": "AUDUSD=X",
    "CAD": "USDCAD=X",
    "SGD": "USDSGD=X",
    "CHF": "USDCHF=X",
    "KRW": "USDKRW=X",
    "TWD": "USDTWD=X",
    "THB": "USDTHB=X",
}


def get_fx_pair_for_currency(currency: str) -> str | None:
    """
    Get the FX pair ticker for a currency code.
    
    Returns None if currency is not mapped.
    """
    return CURRENCY_TO_FX.get(currency.upper())


def add_fx_tickers_from_amounts(validated: ValidatedEntities) -> list[str]:
    """
    Add FX tickers based on currencies mentioned in amounts.

    Returns list of FX tickers to add.
    """
    fx_tickers: list[str] = []

    for amount in validated.amounts:
        if amount.currency:
            fx = get_fx_pair_for_currency(amount.currency)
            if fx and fx not in fx_tickers:
                fx_tickers.append(fx)

    return fx_tickers

