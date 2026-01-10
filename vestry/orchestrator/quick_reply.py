"""
Quick Reply Handler (v1.0).

Handles greetings, small talk, and non-analytical queries with instant responses.
Skips the full agent pipeline for better UX on casual interactions.

Architecture Note:
- This module is called BEFORE the Orchestrator plans the full execution.
- Returns None if the query requires real analysis.
- Returns QuickReplyResult if the query can be answered instantly.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class QueryType(Enum):
    """Classification of user query type."""
    
    GREETING = "greeting"
    THANKS = "thanks"
    GOODBYE = "goodbye"
    AFFIRMATION = "affirmation"
    SMALL_TALK = "small_talk"
    IDENTITY = "identity"
    CAPABILITY = "capability"
    REQUIRES_ANALYSIS = "requires_analysis"


@dataclass
class QuickReplyResult:
    """Result of quick reply detection."""
    
    query_type: QueryType
    response: str
    confidence: float
    skip_pipeline: bool = True


# =============================================================================
# Pattern Definitions
# =============================================================================

# Greetings - multiple languages
GREETING_PATTERNS = [
    r"^(hi|hey|hello|yo|hiya|sup|heya|howdy)[\s!.,]*$",
    r"^(你好|嗨|哈喽|喂|早|早上好|晚上好|下午好)[\s!.,]*$",
    r"^(おはよう|こんにちは|こんばんは|やあ)[\s!.,]*$",
    r"^good\s*(morning|afternoon|evening|day)[\s!.,]*$",
    r"^(what'?s\s*up|whats\s*up|wassup)[\s!?.,]*$",
    r"^(morning|evening|afternoon)[\s!.,]*$",
]

# Thanks expressions
THANKS_PATTERNS = [
    r"^(thanks|thank\s*you|thx|ty|cheers|appreciated|感谢|谢谢|多谢|ありがとう)[\s!.,]*$",
    r"^(thanks?\s*(a\s*lot|so\s*much|very\s*much)?)[\s!.,]*$",
    r"^(much\s*appreciated|appreciate\s*it)[\s!.,]*$",
]

# Goodbye expressions
GOODBYE_PATTERNS = [
    r"^(bye|goodbye|see\s*ya|later|cya|gtg|再见|拜拜|回见|さようなら|じゃね)[\s!.,]*$",
    r"^(good\s*night|晚安|おやすみ)[\s!.,]*$",
    r"^(have\s*a\s*good\s*(one|day|night))[\s!.,]*$",
    r"^(take\s*care|catch\s*you\s*later)[\s!.,]*$",
]

# Affirmations (ok, got it, etc.)
AFFIRMATION_PATTERNS = [
    r"^(ok|okay|k|alright|sure|yep|yeah|yes|got\s*it|understood|收到|好的|明白|了解)[\s!.,]*$",
    r"^(cool|nice|great|awesome|perfect|sounds\s*good)[\s!.,]*$",
    r"^(i\s*see|makes\s*sense)[\s!.,]*$",
]

# Small talk (how are you, etc.)
SMALL_TALK_PATTERNS = [
    r"^(how\s*are\s*you|how'?s\s*it\s*going|how\s*do\s*you\s*do)[\s!?.,]*$",
    r"^(how'?re\s*you\s*doing|what'?s\s*new|how\s*have\s*you\s*been)[\s!?.,]*$",
    r"^(你怎么样|你好吗|最近怎么样|近来如何)[\s!?.,]*$",
    r"^(元気|お元気ですか)[\s!?.,]*$",
]

# Identity questions (who are you, what are you)
IDENTITY_PATTERNS = [
    r"^(who\s*are\s*you|what\s*are\s*you|你是谁|介绍一下)[\s!?.,]*$",
    r"^(tell\s*me\s*about\s*(yourself|you))[\s!?.,]*$",
    r"^(what'?s\s*your\s*name|name\s*\?)[\s!?.,]*$",
    r"^(are\s*you\s*(a\s*)?ai|are\s*you\s*real)[\s!?.,]*$",
]

# Capability questions (what can you do)
CAPABILITY_PATTERNS = [
    r"^(what\s*can\s*you\s*do|help|你能做什么|帮我|能帮我吗)[\s!?.,]*$",
    r"^(what\s*do\s*you\s*do|what'?s\s*your\s*(purpose|function))[\s!?.,]*$",
    r"^(how\s*can\s*you\s*help(\s*me)?)[\s!?.,]*$",
    r"^(what\s*are\s*your\s*capabilities)[\s!?.,]*$",
]

# Meaningless/test input
NOISE_PATTERNS = [
    r"^[.!?,\s]+$",
    r"^(test|testing|123|abc|asdf|qwerty)[\s!.,]*$",
    r"^(lol|lmao|haha|hehe|哈哈|嘿嘿|呵呵)[\s!.,]*$",
    r"^[\W\s]*$",  # Only punctuation/whitespace
]


# =============================================================================
# Response Templates (Conversational, NOT robotic)
# =============================================================================

GREETING_RESPONSES = [
    "Hey! What financial question can I help you with?",
    "Hi there. Ready to crunch some numbers for you.",
    "Hello! Fire away with your finance question.",
    "Hey. What's on your mind today?",
]

THANKS_RESPONSES = [
    "No problem.",
    "Anytime.",
    "You got it.",
    "Happy to help.",
]

GOODBYE_RESPONSES = [
    "Take care. Come back when you need to crunch numbers.",
    "Later. Your finances will be here when you return.",
    "See you. Stay financially sovereign.",
    "Bye for now.",
]

AFFIRMATION_RESPONSES = [
    "Cool. What else can I help with?",
    "Got it. Anything else?",
    "Alright. Let me know if you need more analysis.",
    "Great. Ready for your next question.",
]

SMALL_TALK_RESPONSES = [
    "I'm good—running on pure numbers and market data. What can I analyze for you?",
    "Doing well, constantly processing financial data. What's your question?",
    "All systems operational. What financial insight do you need?",
    "Functioning optimally. Ready to dive into your finances.",
]

IDENTITY_RESPONSES = [
    "I'm Vestry—your personal CFO AI. I analyze your finances, run scenarios, and give you straight answers. What do you need?",
    "Vestry here. I'm an AI financial analyst that helps you understand your money, run projections, and make data-driven decisions.",
    "I'm your AI finance advisor. I look at your ledger data, market conditions, and give you the numbers you need. What's your question?",
]

CAPABILITY_RESPONSES = [
    "I can analyze your spending, run 'what-if' scenarios, check market data, and give you a CFO-level view of your finances. Try asking something like 'Can I afford a ¥200,000 trip to Japan?'",
    "I crunch your financial data: spending analysis, runway calculations, market intelligence, and scenario simulations. What would you like to explore?",
    "I'm here to analyze your finances—track spending, simulate expenses, monitor your runway, and provide data-backed recommendations. What's on your mind?",
]

NOISE_RESPONSES = [
    "I'm here when you have a real question.",
    "Ready when you are.",
    "Just type your financial question.",
]


# =============================================================================
# Main Detection Logic
# =============================================================================

def _compile_patterns(patterns: list[str]) -> list[re.Pattern]:
    """Compile regex patterns with case-insensitive flag."""
    return [re.compile(p, re.IGNORECASE | re.UNICODE) for p in patterns]


# Pre-compile patterns for performance
_COMPILED_PATTERNS = {
    QueryType.GREETING: _compile_patterns(GREETING_PATTERNS),
    QueryType.THANKS: _compile_patterns(THANKS_PATTERNS),
    QueryType.GOODBYE: _compile_patterns(GOODBYE_PATTERNS),
    QueryType.AFFIRMATION: _compile_patterns(AFFIRMATION_PATTERNS),
    QueryType.SMALL_TALK: _compile_patterns(SMALL_TALK_PATTERNS),
    QueryType.IDENTITY: _compile_patterns(IDENTITY_PATTERNS),
    QueryType.CAPABILITY: _compile_patterns(CAPABILITY_PATTERNS),
}

_NOISE_PATTERNS = _compile_patterns(NOISE_PATTERNS)

_RESPONSE_MAP = {
    QueryType.GREETING: GREETING_RESPONSES,
    QueryType.THANKS: THANKS_RESPONSES,
    QueryType.GOODBYE: GOODBYE_RESPONSES,
    QueryType.AFFIRMATION: AFFIRMATION_RESPONSES,
    QueryType.SMALL_TALK: SMALL_TALK_RESPONSES,
    QueryType.IDENTITY: IDENTITY_RESPONSES,
    QueryType.CAPABILITY: CAPABILITY_RESPONSES,
}


def detect_quick_reply(query: str) -> QuickReplyResult | None:
    """
    Detect if a query can be answered with a quick reply.
    
    Args:
        query: Raw user input
        
    Returns:
        QuickReplyResult if quick reply is appropriate, None otherwise.
        
    Performance: This function uses pre-compiled regex and runs in O(n*m)
    where n is query length and m is total number of patterns (~30).
    Typically completes in <1ms.
    """
    if not query:
        return None
    
    # Normalize: strip whitespace, collapse multiple spaces
    normalized = " ".join(query.strip().split())
    
    # Skip if query is too long (likely a real question)
    if len(normalized) > 100:
        return None
    
    # Check for noise first
    for pattern in _NOISE_PATTERNS:
        if pattern.match(normalized):
            return QuickReplyResult(
                query_type=QueryType.SMALL_TALK,
                response=random.choice(NOISE_RESPONSES),
                confidence=0.9,
            )
    
    # Check each query type
    for query_type, patterns in _COMPILED_PATTERNS.items():
        for pattern in patterns:
            if pattern.match(normalized):
                responses = _RESPONSE_MAP.get(query_type, GREETING_RESPONSES)
                return QuickReplyResult(
                    query_type=query_type,
                    response=random.choice(responses),
                    confidence=0.95,
                )
    
    # Additional heuristics for casual queries
    lower = normalized.lower()
    
    # Very short queries without financial keywords
    financial_keywords = [
        "spend", "cost", "price", "money", "dollar", "hkd", "usd", "jpy", "eur",
        "buy", "afford", "budget", "save", "invest", "stock", "crypto", "bitcoin",
        "income", "expense", "runway", "net worth", "portfolio", "balance",
        "trip", "travel", "rent", "mortgage", "loan", "credit", "debt",
        "花", "钱", "买", "消费", "投资", "预算", "存款", "收入", "支出",
    ]
    
    has_financial_content = any(kw in lower for kw in financial_keywords)
    
    if len(normalized) < 20 and not has_financial_content:
        # Short query without financial content - likely casual
        # But don't trigger quick reply for questions
        if "?" not in normalized and not any(
            normalized.lower().startswith(q) for q in 
            ["what", "how", "why", "when", "where", "who", "can", "should", "will", "is"]
        ):
            return None  # Let it through but don't block
    
    # No quick reply detected - needs real analysis
    return None


def get_time_aware_greeting() -> str:
    """Get a time-appropriate greeting prefix."""
    hour = datetime.now().hour
    if 5 <= hour < 12:
        return "Good morning"
    elif 12 <= hour < 17:
        return "Good afternoon"
    elif 17 <= hour < 22:
        return "Good evening"
    else:
        return "Hey"














