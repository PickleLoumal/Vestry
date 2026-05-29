"""
Import-light number extraction for deterministic citation verification.

This is the single source of truth for turning bilingual (EN/ZH) financial
text into normalized numbers. It is intentionally dependency-free (stdlib only)
so it can be imported by both the Guardian verification path
(`vestry.agents.guardian.normalizer`) and lightweight test harnesses without
pulling in the full agent stack (Quant/Scout/chromadb via
`vestry.agents.__init__`).

Handles:
- Chinese multipliers: 245万 -> 2,450,000 / 3.48亿 -> 348,000,000
- Currency prefixes: HKD 45,000 / US$1,200 / 港元 2,450,000
- Comma-separated: 2,450,000 -> 2450000
- Abbreviations: 3.48M -> 3,480,000 / 1.2K -> 1200 / 2.1B -> 2,100,000,000
- Percentages: 34% -> 34 / -12% -> -12
- Time periods: 2.5 个月 -> 2.5 / 14 months -> 14
- Negative values: -12% / 减少 34%

Returns `ExtractedNumber` with exact substring, normalized float, unit, and
char offsets.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Public type
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExtractedNumber:
    """A number extracted from normalized answer text."""

    text: str
    value: float
    unit: str | None = None
    start: int = 0
    end: int = 0


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Chinese multipliers: character -> multiplier
_ZH_MULTIPLIERS: dict[str, float] = {
    "万": 1e4,
    "萬": 1e4,
    "亿": 1e8,
    "億": 1e8,
    "千": 1e3,
    "百": 1e2,
    "十": 1e1,
}

# English abbreviation multipliers (case-insensitive via flag)
_EN_MULTIPLIERS: dict[str, float] = {
    "k": 1e3,
    "m": 1e6,
    "b": 1e9,
    "t": 1e12,
}

# Currency symbols/codes -> canonical unit name
_CURRENCY_MAP: dict[str, str] = {
    # Symbols
    "$": "USD",
    "¥": "CNY",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    # Codes
    "hkd": "HKD",
    "usd": "USD",
    "cny": "CNY",
    "rmb": "CNY",
    "eur": "EUR",
    "gbp": "GBP",
    "jpy": "JPY",
    "inr": "INR",
    "sgd": "SGD",
    "twd": "TWD",
    # Prefixed symbols
    "us$": "USD",
    "hk$": "HKD",
    "a$": "AUD",
    "c$": "CAD",
    "s$": "SGD",
    # Chinese
    "港元": "HKD",
    "港幣": "HKD",
    "港币": "HKD",
    "人民币": "CNY",
    "人民幣": "CNY",
    "美元": "USD",
    "美金": "USD",
    "日元": "JPY",
    "日圓": "JPY",
    "元": "CNY",  # Ambiguous, default CNY
}

# Time-period suffixes -> unit
_TIME_SUFFIXES: dict[str, str] = {
    "months": "months",
    "month": "months",
    "个月": "months",
    "個月": "months",
    "年": "years",
    "years": "years",
    "year": "years",
    "天": "days",
    "days": "days",
    "day": "days",
    "weeks": "weeks",
    "week": "weeks",
    "周": "weeks",
    "週": "weeks",
}

# ---------------------------------------------------------------------------
# Master regex
# ---------------------------------------------------------------------------
# Strategy: one big alternation that captures the full numeric expression
# including optional currency prefix, number body, and suffix.

_CURRENCY_PATTERN = (
    r"(?:HKD|USD|CNY|RMB|EUR|GBP|JPY|INR|SGD|TWD"
    r"|US\$|HK\$|A\$|C\$|S\$"
    r"|[$¥€£₹]"
    r"|港元|港幣|港币|人民币|人民幣|美元|美金|日元|日圓|元)"
)

_ZH_MULT_PATTERN = r"[万萬亿億千百十]"
_EN_MULT_PATTERN = r"[KkMmBbTt]"
_TIME_PATTERN = r"(?:months?|years?|days?|weeks?|个月|個月|年|天|周|週)"
_PERCENT_PATTERN = r"%"

# Core number: integer or decimal with optional comma grouping
_CORE_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"

# Negative prefix patterns. The char class includes both ASCII HYPHEN-MINUS and
# the Unicode MINUS SIGN (U+2212) on purpose, so figures copied from rendered
# financial text are still matched as negatives.
_NEG_PREFIX = r"(?:[-−]|减少|下降|降低|減少)"  # noqa: RUF001

# Full expression
_NUMBER_EXPR = re.compile(
    r"(?P<neg>" + _NEG_PREFIX + r")?\s*"
    r"(?P<currency>" + _CURRENCY_PATTERN + r")?\s*"
    r"(?P<number>" + _CORE_NUMBER + r")\s*"
    r"(?P<suffix>"
    + _ZH_MULT_PATTERN
    + r"|"
    + _EN_MULT_PATTERN
    + r"(?![a-zA-Z])"  # Don't match M in "May"
    + r"|"
    + _PERCENT_PATTERN
    + r"|"
    + _TIME_PATTERN
    + r")?",
    re.UNICODE,
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_numbers(text: str) -> list[ExtractedNumber]:
    """
    Extract all number-like substrings from plain text.

    Args:
        text: Plain text (markdown formatting already stripped).

    Returns:
        List of ExtractedNumber sorted by start offset.
    """
    results: list[ExtractedNumber] = []
    seen_spans: set[tuple[int, int]] = set()

    for m in _NUMBER_EXPR.finditer(text):
        span = (m.start(), m.end())
        if span in seen_spans:
            continue
        seen_spans.add(span)

        raw_text = m.group(0).strip()
        if not raw_text:
            continue

        neg = m.group("neg")
        currency_str = m.group("currency")
        number_str = m.group("number")
        suffix_str = m.group("suffix")

        # Parse core number (strip commas)
        try:
            value = float(number_str.replace(",", ""))
        except ValueError:
            continue

        # Apply multiplier suffix
        unit: str | None = None

        if suffix_str:
            s_lower = suffix_str.lower()

            if suffix_str in _ZH_MULTIPLIERS:
                value *= _ZH_MULTIPLIERS[suffix_str]
            elif s_lower in _EN_MULTIPLIERS:
                value *= _EN_MULTIPLIERS[s_lower]
            elif s_lower == "%":
                unit = "%"
            else:
                # Time suffix
                for pattern, time_unit in _TIME_SUFFIXES.items():
                    if s_lower == pattern or suffix_str == pattern:
                        unit = time_unit
                        break

        # Apply currency unit
        if currency_str and unit is None:
            c_lower = currency_str.lower()
            unit = _CURRENCY_MAP.get(
                c_lower, _CURRENCY_MAP.get(currency_str, currency_str.upper())
            )

        # Apply negation
        if neg:
            value = -abs(value)

        results.append(
            ExtractedNumber(
                text=raw_text,
                value=value,
                unit=unit,
                start=m.start(),
                end=m.end(),
            )
        )

    return results


def strip_markdown(markdown: str) -> str:
    """
    Strip markdown formatting, preserving numbers and natural text.

    Removes: **bold**, *italic*, #headings, []() links, `` code ``,
    table pipes, bullet markers. Keeps the text content intact so
    char offsets of numbers in the output roughly match rendered text.
    """
    text = markdown

    # Remove code blocks (fenced)
    text = re.sub(r"```[\s\S]*?```", " ", text)
    # Remove inline code
    text = re.sub(r"`([^`]+)`", r"\1", text)
    # Remove images
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    # Remove links, keep text
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    # Remove bold/italic markers
    text = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", text)
    text = re.sub(r"_{1,3}([^_]+)_{1,3}", r"\1", text)
    # Remove heading markers
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    # Remove blockquote markers
    text = re.sub(r"^>\s+", "", text, flags=re.MULTILINE)
    # Remove horizontal rules
    text = re.sub(r"^[-*_]{3,}\s*$", "", text, flags=re.MULTILINE)
    # Remove table pipes (keep cell content)
    text = re.sub(r"\|", " ", text)
    # Remove bullet/list markers
    text = re.sub(r"^[\s]*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^[\s]*\d+\.\s+", "", text, flags=re.MULTILINE)
    # Collapse whitespace
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


__all__ = ["ExtractedNumber", "extract_numbers", "strip_markdown"]
