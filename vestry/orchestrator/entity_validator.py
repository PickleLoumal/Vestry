"""
Entity Validator - Zero-Trust Validation Layer (v1.0).

Provides deterministic validation for entities extracted by EntityExtractor.
Implements "Trust but Verify" pattern - LLM extracts, this layer validates.

Architecture:
- TickerWhitelist: Known valid tickers (S&P 500, Nasdaq 100, Crypto, FX)
- StopwordFilter: Common words that are NEVER tickers
- PatternValidator: Regex patterns for ticker format
- PrefetchValidator: Optional pre-flight API check for unknown tickers

Key Design Principles:
- Local-first: No API calls for whitelisted tickers
- Zero-trust: LLM output is not trusted until validated
- Cost-conscious: Only valid tickers trigger downstream API calls
"""

from __future__ import annotations

import re
from enum import Enum

from pydantic import BaseModel, Field

from vestry.logging import get_logger
from vestry.orchestrator.entity_extractor import (
    ExtractedEntities,
    MonetaryAmount,
    ProductMention,
    TickerCandidate,
)

logger = get_logger(__name__)


# =============================================================================
# Ticker Whitelists
# =============================================================================

# S&P 500 Top 100 by market cap (as of 2024)
# These are validated tickers - no need for API pre-check
SP500_TOP_100: set[str] = {
    "AAPL", "MSFT", "GOOGL", "GOOG", "AMZN", "NVDA", "META", "TSLA", "BRK.A", "BRK.B",
    "UNH", "XOM", "JNJ", "JPM", "V", "PG", "MA", "HD", "CVX", "MRK",
    "ABBV", "LLY", "PEP", "KO", "AVGO", "COST", "PFE", "TMO", "MCD", "CSCO",
    "WMT", "CRM", "ACN", "ABT", "DHR", "BAC", "ADBE", "CMCSA", "NKE", "VZ",
    "DIS", "INTC", "WFC", "TXN", "PM", "NEE", "RTX", "HON", "QCOM", "UNP",
    "ORCL", "IBM", "LOW", "SPGI", "BMY", "CAT", "GS", "AMAT", "ELV", "AMD",
    "AMGN", "T", "GE", "SYK", "INTU", "BKNG", "AXP", "ISRG", "MDLZ", "GILD",
    "CVS", "PLD", "BLK", "ADI", "VRTX", "LRCX", "REGN", "CI", "NOW", "SCHW",
    "ZTS", "PANW", "ETN", "MMC", "CB", "ITW", "MO", "BDX", "KLAC", "SO",
    "HUM", "CME", "FI", "SNPS", "CDNS", "DUK", "EOG", "SLB", "ICE", "CL",
}

# Nasdaq 100 additions (not in S&P 500 top 100)
NASDAQ_100_ADDITIONS: set[str] = {
    "PYPL", "NFLX", "ASML", "ADP", "SBUX", "CHTR", "ABNB", "MELI", "ATVI", "DXCM",
    "BIIB", "ILMN", "MRNA", "WDAY", "IDXX", "MRVL", "AZN", "TEAM", "ALGN", "SGEN",
    "DDOG", "CRWD", "ZS", "OKTA", "SNOW", "COIN", "RIVN", "LCID", "PLTR", "ROKU",
    "DOCU", "ZM", "TTD", "FTNT", "SPLK", "ANSS", "MTCH", "CPRT", "ODFL", "FAST",
}

# Major crypto (Yahoo Finance format)
MAJOR_CRYPTO: set[str] = {
    "BTC-USD", "ETH-USD", "BNB-USD", "XRP-USD", "SOL-USD", "ADA-USD",
    "DOGE-USD", "DOT-USD", "MATIC-USD", "SHIB-USD", "TRX-USD", "AVAX-USD",
    "LINK-USD", "ATOM-USD", "UNI-USD", "LTC-USD", "BCH-USD", "XLM-USD",
}

# Major FX pairs (Yahoo Finance format)
MAJOR_FX: set[str] = {
    "USDJPY=X", "EURUSD=X", "GBPUSD=X", "USDCHF=X", "AUDUSD=X", "USDCAD=X",
    "NZDUSD=X", "USDHKD=X", "USDCNY=X", "USDSGD=X", "USDINR=X", "USDKRW=X",
    "USDTWD=X", "USDZAR=X", "USDMXN=X", "USDTHB=X", "USDBRL=X", "USDPLN=X",
    # Cross rates
    "EURJPY=X", "GBPJPY=X", "EURGBP=X", "CHFJPY=X", "CADJPY=X", "AUDJPY=X",
    # HKD specific (common for Vestry users)
    "HKDJPY=X", "HKDCNY=X", "HKDUSD=X", "HKDEUR=X", "HKDGBP=X", "HKDAUD=X",
}

# Major indices
MAJOR_INDICES: set[str] = {
    "^GSPC", "^IXIC", "^DJI", "^RUT", "^VIX",  # US
    "^HSI", "^HSCE",  # HK
    "^N225", "^TOPX",  # Japan
    "000001.SS", "399001.SZ",  # China
    "^FTSE", "^GDAXI", "^FCHI",  # Europe
}

# Commodities
MAJOR_COMMODITIES: set[str] = {
    "GC=F",  # Gold
    "SI=F",  # Silver
    "CL=F",  # Crude Oil
    "NG=F",  # Natural Gas
    "HG=F",  # Copper
}

# Hong Kong stocks (common ones)
HK_STOCKS: set[str] = {
    "0700.HK",  # Tencent
    "9988.HK",  # Alibaba
    "9618.HK",  # JD.com
    "3690.HK",  # Meituan
    "0005.HK",  # HSBC
    "0941.HK",  # China Mobile
    "1810.HK",  # Xiaomi
    "2318.HK",  # Ping An
    "0388.HK",  # HKEX
    "1299.HK",  # AIA
}

# Combined whitelist
TICKER_WHITELIST: set[str] = (
    SP500_TOP_100
    | NASDAQ_100_ADDITIONS
    | MAJOR_CRYPTO
    | MAJOR_FX
    | MAJOR_INDICES
    | MAJOR_COMMODITIES
    | HK_STOCKS
)


# =============================================================================
# Stopword List - Words that are NEVER tickers
# =============================================================================

# Common English words that look like tickers but aren't
ENGLISH_STOPWORDS: set[str] = {
    # Verbs (often extracted incorrectly)
    "AM", "BE", "DO", "GO", "IS", "IT", "SO", "UP", "US", "WE",
    "ARE", "CAN", "DID", "GET", "GOT", "HAS", "HAD", "LET", "MAY", "PUT",
    "RAN", "RUN", "SAW", "SAY", "SEE", "SET", "TRY", "USE", "WAS", "WIN",
    "BUY", "PAY", "OWN", "ASK", "ADD", "CUT",
    
    # Action words that get confused
    "WATCH", "SPEND", "SAVE", "SELL", "HOLD", "KEEP", "TAKE", "GIVE",
    "WANT", "NEED", "LIKE", "LOVE", "HATE", "KNOW", "FIND", "LOOK",
    "MAKE", "SHOW", "TELL", "COME", "CALL", "FEEL", "SEEM", "WORK",
    
    # Common nouns
    "THE", "AND", "FOR", "NOT", "BUT", "YOU", "ALL", "HER", "HIS",
    "ONE", "TWO", "NEW", "OLD", "BIG", "BAD", "TOP", "END", "WAY",
    "DAY", "MAN", "BOY", "CAR", "JOB", "KEY", "MAP", "PEN", "SUN",
    
    # Question words
    "HOW", "WHO", "WHY", "WHAT", "WHEN", "WHERE", "WHICH",
    
    # Prepositions and articles
    "THE", "AND", "FOR", "WITH", "FROM", "INTO", "OVER", "ABOUT",
    
    # Currency codes (these go in FX pairs, not as standalone tickers)
    "USD", "HKD", "CNY", "EUR", "GBP", "JPY", "AUD", "CAD", "SGD", "CHF",
    "KRW", "TWD", "THB", "INR", "MYR", "PHP", "IDR", "VND", "NZD",
    
    # Shopping/product words
    "BAG", "BAGS", "PRICE", "COST", "SHOP", "STORE", "ITEM", "ITEMS",
    "PHONE", "HOUSE", "HOTEL", "FLIGHT", "TRIP", "BOOK", "BOOKS",
    "SHOES", "SHOE", "DRESS", "SHIRT", "CLOTHES", "FOOD", "FOODS",
    "LAPTOP", "TABLET", "CAMERA", "GIFT", "GIFTS", "TOYS", "GAME",
    
    # Brand names that are NOT their stock tickers
    "HERMES", "HERME", "LV", "GUCCI", "PRADA", "CHANEL", "DIOR",
    "ROLEX", "OMEGA", "CARTIER", "FENDI", "CELINE", "ZARA", "HM",
    "BURBERRY", "BALENCIAGA", "VERSACE", "ARMANI", "MUJI", "IKEA",
    "DYSON", "SONY", "SAMSUNG", "HUAWEI", "OPPO", "VIVO", "LENOVO",
    
    # Common abbreviations
    "CEO", "CFO", "CTO", "COO", "MBA", "PHD", "USA", "NYC", "SFO",
    "HQ", "HR", "IT", "AI", "ML", "API", "SDK", "SaaS", "B2B", "B2C",
    
    # Time-related
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP",
    "OCT", "NOV", "DEC", "MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN",
    
    # Placeholder/test words
    "TEST", "DEMO", "TEMP", "TODO", "FIXME", "ASDF", "QWERTY",
}

# Chinese stopwords (pinyin abbreviations that might be extracted)
CHINESE_STOPWORDS: set[str] = {
    "WO", "NI", "TA", "DE", "LE", "MA", "BA", "YE", "A", "O", "E",
    "ZHE", "NA", "HE", "HAO", "SHI", "BU", "ZAI", "YI", "ER", "SAN",
}

# Combined stopwords
ALL_STOPWORDS: set[str] = ENGLISH_STOPWORDS | CHINESE_STOPWORDS


# =============================================================================
# Validation Result
# =============================================================================


class ValidationStatus(str, Enum):
    """Status of ticker validation."""
    
    WHITELISTED = "whitelisted"  # In known whitelist, safe to use
    PATTERN_VALID = "pattern_valid"  # Passes pattern check, not in whitelist
    STOPWORD = "stopword"  # Common word, definitely not a ticker
    PATTERN_INVALID = "pattern_invalid"  # Doesn't match ticker patterns
    LOW_CONFIDENCE = "low_confidence"  # LLM marked as low confidence


class ValidatedTicker(BaseModel):
    """A validated ticker with its status."""

    symbol: str = Field(description="The ticker symbol")
    status: ValidationStatus = Field(description="Validation result status")
    original_reasoning: str = Field(default="", description="LLM's reasoning for extraction")
    validation_note: str = Field(default="", description="Validation layer notes")


class ValidatedEntities(BaseModel):
    """
    Entities after validation filtering.

    Only contains entities that passed validation.
    This model is OpenAPI-compatible for frontend type generation.
    """

    # Validated tickers (only those that passed validation)
    tickers: list[ValidatedTicker] = Field(
        default_factory=list,
        description="Tickers that passed validation",
    )

    # Rejected ticker candidates (for debugging)
    rejected_tickers: list[ValidatedTicker] = Field(
        default_factory=list,
        description="Tickers that failed validation (for debugging)",
    )

    # Pass-through from ExtractedEntities (with proper types)
    amounts: list[MonetaryAmount] = Field(
        default_factory=list,
        description="Monetary amounts from the query",
    )
    products: list[ProductMention] = Field(
        default_factory=list,
        description="Products mentioned in the query",
    )
    needs_web_search: bool = Field(default=False, description="Whether web search is needed")
    search_topic: str = Field(default="", description="Search topic if web search is needed")
    needs_macro_data: bool = Field(default=False, description="Whether macro data is needed")
    needs_x_search: bool = Field(default=False, description="Whether X/Twitter search is needed")
    x_search_focus: str = Field(default="", description="X/Twitter search focus")
    time_window_months: int = Field(default=12, description="Time window in months")


# =============================================================================
# Validator Class
# =============================================================================


class EntityValidator:
    """
    Deterministic validator for extracted entities.
    
    Implements zero-trust validation:
    1. Check stopword list first (fast rejection)
    2. Check whitelist (fast acceptance)
    3. Check pattern validity (format validation)
    4. Check LLM confidence (reject low confidence)
    """
    
    # Ticker patterns for format validation
    # These patterns only check FORMAT, not validity
    TICKER_PATTERNS = [
        # US stocks: 1-5 uppercase letters (AAPL, GOOGL)
        re.compile(r'^[A-Z]{1,5}$'),
        # US stocks with class: BRK.A, BRK.B
        re.compile(r'^[A-Z]{1,4}\.[A-Z]$'),
        # Crypto: XXX-USD (BTC-USD)
        re.compile(r'^[A-Z]{2,5}-USD$'),
        # FX pairs: XXXYYY=X (USDJPY=X)
        re.compile(r'^[A-Z]{6}=X$'),
        # Indices: ^XXX (^GSPC, ^HSI)
        re.compile(r'^\^[A-Z]{2,5}$'),
        # Commodities: XX=F (GC=F)
        re.compile(r'^[A-Z]{2}=F$'),
        # HK stocks: 0000.HK
        re.compile(r'^\d{4}\.HK$'),
        # China stocks: 000000.SS, 000000.SZ
        re.compile(r'^\d{6}\.(SS|SZ)$'),
    ]
    
    def validate(self, extracted: ExtractedEntities) -> ValidatedEntities:
        """
        Validate extracted entities.
        
        Args:
            extracted: Entities from EntityExtractor
            
        Returns:
            ValidatedEntities with only valid tickers
        """
        validated_tickers: list[ValidatedTicker] = []
        rejected_tickers: list[ValidatedTicker] = []
        
        for candidate in extracted.ticker_candidates:
            symbol = candidate.symbol.upper().strip()
            
            # Remove $ prefix if present
            if symbol.startswith("$"):
                symbol = symbol[1:]
            
            validated = self._validate_ticker(candidate, symbol)
            
            if validated.status in (ValidationStatus.WHITELISTED, ValidationStatus.PATTERN_VALID):
                # Only accept high/medium confidence tickers
                if candidate.confidence != "low":
                    validated_tickers.append(validated)
                else:
                    validated.status = ValidationStatus.LOW_CONFIDENCE
                    validated.validation_note = "LLM marked as low confidence"
                    rejected_tickers.append(validated)
            else:
                rejected_tickers.append(validated)
        
        # Log validation results
        if rejected_tickers:
            logger.info(
                "tickers_rejected",
                count=len(rejected_tickers),
                symbols=[t.symbol for t in rejected_tickers],
                reasons=[t.status.value for t in rejected_tickers],
            )
        
        if validated_tickers:
            logger.info(
                "tickers_validated",
                count=len(validated_tickers),
                symbols=[t.symbol for t in validated_tickers],
            )
        
        return ValidatedEntities(
            tickers=validated_tickers,
            rejected_tickers=rejected_tickers,
            amounts=extracted.amounts,
            products=extracted.products,
            needs_web_search=extracted.needs_web_search,
            search_topic=extracted.search_topic,
            needs_macro_data=extracted.needs_macro_data,
            needs_x_search=extracted.needs_x_search,
            x_search_focus=extracted.x_search_focus,
            time_window_months=extracted.time_window_months,
        )
    
    def _validate_ticker(self, candidate: TickerCandidate, symbol: str) -> ValidatedTicker:
        """Validate a single ticker candidate."""
        
        # Step 1: Check stopword list (fast rejection)
        if symbol in ALL_STOPWORDS:
            return ValidatedTicker(
                symbol=symbol,
                status=ValidationStatus.STOPWORD,
                original_reasoning=candidate.reasoning,
                validation_note=f"'{symbol}' is a common word, not a ticker",
            )
        
        # Step 2: Check whitelist (fast acceptance)
        if symbol in TICKER_WHITELIST:
            return ValidatedTicker(
                symbol=symbol,
                status=ValidationStatus.WHITELISTED,
                original_reasoning=candidate.reasoning,
                validation_note=f"'{symbol}' is in known ticker whitelist",
            )
        
        # Step 3: Check pattern validity
        pattern_valid = any(p.match(symbol) for p in self.TICKER_PATTERNS)
        
        if pattern_valid:
            return ValidatedTicker(
                symbol=symbol,
                status=ValidationStatus.PATTERN_VALID,
                original_reasoning=candidate.reasoning,
                validation_note=f"'{symbol}' passes pattern check but not in whitelist",
            )
        
        # Step 4: Pattern invalid
        return ValidatedTicker(
            symbol=symbol,
            status=ValidationStatus.PATTERN_INVALID,
            original_reasoning=candidate.reasoning,
            validation_note=f"'{symbol}' doesn't match any ticker pattern",
        )
    
    def get_ticker_symbols(self, validated: ValidatedEntities) -> list[str]:
        """
        Get just the ticker symbols from validated entities.
        
        Convenience method for building Scout directives.
        """
        return [t.symbol for t in validated.tickers]


# =============================================================================
# Singleton Access
# =============================================================================

_validator_instance: EntityValidator | None = None


def get_entity_validator() -> EntityValidator:
    """Get or create the singleton EntityValidator instance."""
    global _validator_instance
    if _validator_instance is None:
        _validator_instance = EntityValidator()
    return _validator_instance

