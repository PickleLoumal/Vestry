"""Unicode text features and deterministic lexical similarity for VQL matching."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

from rapidfuzz import fuzz


def normalize_literal(raw: str) -> str:
    """Fold Unicode width and case while preserving digits and punctuation."""
    return unicodedata.normalize("NFKC", raw).strip().casefold()


# Keep punctuation inside a number, reference or date as part of its token.
_SEPARATORS = re.compile(r"[^\w.,:/-]+|(?<!\d)[.,:/-]|[.,:/-](?!\d)")
_SPACE = re.compile(r"\s+")
_ALPHANUMERIC = re.compile(r"[a-z\d]+(?:[.,:/-]\d+)*")
_NUMBER = re.compile(r"\d+(?:[.,:/-]\d+)*")
_CHINESE_RUNS = re.compile(r"[\u4e00-\u9fff]+")


def _match_text(raw: str) -> str:
    return _SPACE.sub(" ", _SEPARATORS.sub(" ", normalize_literal(raw))).strip()


@dataclass(frozen=True, slots=True)
class TextFeatures:
    text: str
    terms: frozenset[str]
    tokens: str
    numbers: tuple[str, ...] = ()
    words: TextFeatures | None = None

    @classmethod
    def from_text(cls, raw: str) -> TextFeatures:
        return cls._from_normalized(_match_text(raw))

    @classmethod
    def _from_normalized(cls, text: str) -> TextFeatures:
        terms = set()
        numbers = []
        spans = []
        for token in _ALPHANUMERIC.finditer(text):
            term = token[0]
            if _NUMBER.fullmatch(term):
                numbers.append(term)
                spans.append(token.span())
            if len(term) > 1 or term.isdecimal():
                terms.add(term)
        for run in _CHINESE_RUNS.findall(text):
            if len(run) == 4:
                terms.add(run)
            for size in (2, 3):
                terms.update(
                    run[start : start + size] for start in range(len(run) - size + 1)
                )
        words = None
        if numbers:
            parts = []
            start = 0
            for left, right in spans:
                parts.append(text[start:left])
                start = right
            parts.append(text[start:])
            word_text = _SPACE.sub(" ", " ".join(parts)).strip()
            word_terms = terms.difference(numbers)
            words = cls(word_text, frozenset(word_terms), " ".join(sorted(word_terms)))
        return cls(
            text, frozenset(terms), " ".join(sorted(terms)), tuple(numbers), words
        )


def prepare_texts(values: Iterable[str]) -> dict[str, TextFeatures]:
    """Build features once per normalized text, retaining the input spellings."""
    by_text: dict[str, TextFeatures] = {}
    result: dict[str, TextFeatures] = {}
    for value in dict.fromkeys(values):
        text = _match_text(value)
        if text not in by_text:
            by_text[text] = TextFeatures._from_normalized(text)
        result[value] = by_text[text]
    return result


@dataclass(frozen=True, slots=True)
class TextMatch:
    score: float
    matched_terms: tuple[str, ...]

    @property
    def is_match(self) -> bool:
        return self.score >= 0.78 or (bool(self.matched_terms) and self.score >= 0.40)


def _lexical_match(query: TextFeatures, candidate: TextFeatures) -> TextMatch:
    terms = tuple(sorted(query.terms & candidate.terms)[:8])
    if query.text == candidate.text:
        return TextMatch(1.0, terms)
    partial = fuzz.partial_ratio(query.text, candidate.text) / 100
    token_set = (
        fuzz.token_set_ratio(query.tokens, candidate.tokens) / 100
        if query.tokens and candidate.tokens
        else 0.0
    )
    overlap = min(1.0, len(terms) / max(1, min(len(query.terms), 4)))
    return TextMatch(
        max(partial * 0.82, token_set * 0.9, overlap * 0.62 + partial * 0.25), terms
    )


def text_similarity(query: TextFeatures, candidate: TextFeatures) -> TextMatch:
    """Score lexical agreement. Numerals can qualify a name or be the entire name."""
    if not query.text or not candidate.text:
        return TextMatch(0.0, ())
    if query.text == candidate.text:
        return TextMatch(1.0, tuple(sorted(query.terms)[:8]))
    if not query.numbers and not candidate.numbers:
        return _lexical_match(query, candidate)
    query_words = query.words or query
    candidate_words = candidate.words or candidate
    if not query_words.text or not candidate_words.text:
        # Numeric names match complete tokens. A different numeric-only string
        # must never become a strong candidate merely by sharing a substring.
        if bool(query_words.text) != bool(candidate_words.text):
            numeric, mixed = (
                (candidate, query) if query_words.text else (query, candidate)
            )
            if len(numeric.numbers) == 1 and numeric.numbers[0] in mixed.numbers:
                return TextMatch(0.9, numeric.numbers)
        return TextMatch(0.0, ())
    # Two descriptions must agree lexically even when they share a price or
    # date. Keep the original numbers in the full match to distinguish models.
    words = _lexical_match(query_words, candidate_words)
    if not words.is_match:
        return words
    full = _lexical_match(query, candidate)
    return TextMatch(min(words.score, full.score), full.matched_terms)
