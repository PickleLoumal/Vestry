"""Canonical Unicode-aware transaction-description matching primitives."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz


def normalize_transaction_literal(raw: str) -> str:
    """Normalize literal lookup/sort text without erasing numeric identity."""

    return unicodedata.normalize("NFKC", raw or "").strip().casefold()


def normalize_transaction_text(raw: str) -> str:
    text = unicodedata.normalize("NFKC", raw or "").casefold()
    text = re.sub(r"\b\d+(?:\.\d+)?\b", " ", text)
    text = re.sub(r"[^\w\u4e00-\u9fff]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _chinese_grams(run: str) -> set[str]:
    grams: set[str] = set()
    if len(run) >= 2:
        if len(run) <= 4:
            grams.add(run)
        for size in (2, 3):
            for index in range(0, max(0, len(run) - size + 1)):
                grams.add(run[index : index + size])
    return grams


def extract_transaction_terms(raw: str) -> set[str]:
    text = normalize_transaction_text(raw)
    if not text:
        return set()
    terms = set(re.findall(r"[a-z][a-z0-9]{1,}", text))
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        terms.update(_chinese_grams(run))
    return {term for term in terms if len(term) >= 2}


def _token_text(terms: set[str]) -> str:
    return " ".join(sorted(terms))


@dataclass(frozen=True, slots=True)
class TransactionTextScore:
    score: float
    matched_terms: tuple[str, ...]

    @property
    def is_match(self) -> bool:
        return self.score >= 0.78 or (bool(self.matched_terms) and self.score >= 0.40)


def score_transaction_text(*, query: str, candidate: str) -> TransactionTextScore:
    query_text = normalize_transaction_text(query)
    candidate_text = normalize_transaction_text(candidate)
    query_terms = extract_transaction_terms(query)
    candidate_terms = extract_transaction_terms(candidate)
    matched_terms = tuple(sorted(query_terms & candidate_terms)[:8])
    if not query_text or not candidate_text:
        return TransactionTextScore(score=0.0, matched_terms=matched_terms)
    partial = fuzz.partial_ratio(query_text, candidate_text) / 100
    token_set = (
        fuzz.token_set_ratio(
            _token_text(query_terms),
            _token_text(candidate_terms),
        )
        / 100
        if query_terms and candidate_terms
        else 0.0
    )
    overlap = (
        min(1.0, len(matched_terms) / max(1, min(len(query_terms), 4)))
        if query_terms
        else 0.0
    )
    return TransactionTextScore(
        score=max(
            partial * 0.82,
            token_set * 0.9,
            (overlap * 0.62) + (partial * 0.25),
        ),
        matched_terms=matched_terms,
    )


__all__ = [
    "TransactionTextScore",
    "extract_transaction_terms",
    "normalize_transaction_literal",
    "normalize_transaction_text",
    "score_transaction_text",
]
