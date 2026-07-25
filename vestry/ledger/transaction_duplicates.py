"""Pure, explainable transaction duplicate matching shared by all adapters."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from rapidfuzz import fuzz

DuplicateMatchKind = Literal[
    "exact_external_id",
    "exact_fingerprint",
    "fuzzy",
]
DuplicateConfidenceTier = Literal["high", "review_only"]
DuplicateReviewDisposition = Literal[
    "manual_review",
    "suppressed_recurring_pattern",
]


@dataclass(frozen=True, slots=True)
class MatchEvidence:
    code: str
    detail: str
    score: float | None = None


@dataclass(frozen=True, slots=True)
class TransactionCandidate:
    account_id: str
    booked_on: date
    amount: Decimal
    currency: str
    description: str
    external_id: str | None = None
    fingerprint: str | None = None


@dataclass(frozen=True, slots=True)
class ExistingTransaction:
    transaction_id: str
    account_id: str
    booked_on: date
    amount: Decimal
    currency: str
    description: str
    external_id: str | None = None
    fingerprint: str | None = None
    category_id: str | None = None
    transaction_type: str | None = None


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    transaction_id: str
    match_kind: DuplicateMatchKind
    confidence: float
    evidence: tuple[MatchEvidence, ...]


@dataclass(frozen=True, slots=True)
class DuplicateDetection:
    exact_matches: tuple[DuplicateMatch, ...]
    fuzzy_matches: tuple[DuplicateMatch, ...]


@dataclass(frozen=True, slots=True)
class DuplicateTransactionPair:
    candidate_transaction_id: str
    matched_transaction_id: str
    match_kind: DuplicateMatchKind
    confidence: float
    evidence: tuple[MatchEvidence, ...]


@dataclass(frozen=True, slots=True)
class DuplicateReviewGroup:
    """One non-overlapping review unit built from pairwise match evidence."""

    group_id: str
    canonical_transaction_id: str
    member_transaction_ids: tuple[str, ...]
    strongest_match_kind: DuplicateMatchKind
    confidence_tier: DuplicateConfidenceTier
    confidence: float
    disposition: DuplicateReviewDisposition
    evidence: tuple[MatchEvidence, ...]


def _normalize_text(value: str | None) -> str:
    text = unicodedata.normalize("NFKC", value or "").casefold()
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _normalize_currency(value: str | None) -> str | None:
    normalized = unicodedata.normalize("NFKC", value or "").strip().upper()
    return normalized or None


def _normalize_identifier(value: str | None) -> str | None:
    normalized = unicodedata.normalize("NFKC", value or "").strip()
    return normalized or None


def _decimal_text(value: Decimal) -> str:
    normalized = format(value.normalize(), "f")
    return "0" if normalized in {"-0", ""} else normalized


def _same_transaction_scope(
    candidate: TransactionCandidate,
    existing: ExistingTransaction,
) -> bool:
    return _normalize_identifier(candidate.account_id) == _normalize_identifier(
        existing.account_id
    ) and _normalize_currency(candidate.currency) == _normalize_currency(
        existing.currency
    )


def transaction_fingerprint(
    transaction: TransactionCandidate | ExistingTransaction,
) -> str:
    payload = "\x1f".join(
        (
            unicodedata.normalize("NFKC", transaction.account_id).strip(),
            transaction.booked_on.isoformat(),
            _decimal_text(transaction.amount),
            _normalize_currency(transaction.currency) or "",
            _normalize_text(transaction.description),
        )
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def detect_transaction_duplicates(
    candidate: TransactionCandidate,
    existing_transactions: Sequence[ExistingTransaction],
    *,
    date_window_days: int = 3,
    description_threshold: float = 80.0,
) -> DuplicateDetection:
    """Detect exact and fuzzy duplicates without persistence access."""
    external_id = _normalize_identifier(candidate.external_id)
    exact_external = [
        transaction
        for transaction in existing_transactions
        if external_id is not None
        and _normalize_identifier(transaction.external_id) == external_id
        and _same_transaction_scope(candidate, transaction)
    ]
    if exact_external:
        return DuplicateDetection(
            exact_matches=tuple(
                DuplicateMatch(
                    transaction_id=item.transaction_id,
                    match_kind="exact_external_id",
                    confidence=1.0,
                    evidence=(
                        MatchEvidence(
                            "external_id_equal", "Source external IDs are equal."
                        ),
                        MatchEvidence(
                            "account_equal", "Both transactions use the same account."
                        ),
                        MatchEvidence(
                            "currency_equal", "Both transactions use the same currency."
                        ),
                    ),
                )
                for item in sorted(exact_external, key=lambda row: row.transaction_id)
            ),
            fuzzy_matches=(),
        )

    fingerprint = _normalize_identifier(candidate.fingerprint)
    exact_fingerprint = [
        transaction
        for transaction in existing_transactions
        if fingerprint is not None
        and _normalize_identifier(transaction.fingerprint) is not None
        and _normalize_identifier(transaction.fingerprint).casefold()
        == fingerprint.casefold()
        and _same_transaction_scope(candidate, transaction)
    ]
    if exact_fingerprint:
        return DuplicateDetection(
            exact_matches=tuple(
                DuplicateMatch(
                    transaction_id=item.transaction_id,
                    match_kind="exact_fingerprint",
                    confidence=1.0,
                    evidence=(
                        MatchEvidence(
                            "stored_fingerprint_equal", "Stored fingerprints are equal."
                        ),
                        MatchEvidence(
                            "account_equal", "Both transactions use the same account."
                        ),
                        MatchEvidence(
                            "currency_equal", "Both transactions use the same currency."
                        ),
                    ),
                )
                for item in sorted(
                    exact_fingerprint, key=lambda row: row.transaction_id
                )
            ),
            fuzzy_matches=(),
        )

    canonical_fingerprint = transaction_fingerprint(candidate)
    exact_canonical = [
        transaction
        for transaction in existing_transactions
        if _same_transaction_scope(candidate, transaction)
        and transaction_fingerprint(transaction) == canonical_fingerprint
    ]
    if exact_canonical:
        return DuplicateDetection(
            exact_matches=tuple(
                DuplicateMatch(
                    transaction_id=item.transaction_id,
                    match_kind="exact_fingerprint",
                    confidence=1.0,
                    evidence=(
                        MatchEvidence(
                            "canonical_fingerprint_equal",
                            "Normalized account, date, amount, currency, and description are equal.",
                        ),
                    ),
                )
                for item in sorted(exact_canonical, key=lambda row: row.transaction_id)
            ),
            fuzzy_matches=(),
        )

    candidate_description = _normalize_text(candidate.description)
    fuzzy_matches: list[tuple[float, int, DuplicateMatch]] = []
    for transaction in existing_transactions:
        date_distance = abs((candidate.booked_on - transaction.booked_on).days)
        if (
            not _same_transaction_scope(candidate, transaction)
            or candidate.amount != transaction.amount
            or date_distance > date_window_days
        ):
            continue
        existing_description = _normalize_text(transaction.description)
        if not candidate_description or not existing_description:
            continue
        description_score = max(
            fuzz.WRatio(candidate_description, existing_description),
            fuzz.token_set_ratio(candidate_description, existing_description),
        )
        if description_score < description_threshold:
            continue
        normalized_score = round(description_score / 100, 4)
        date_score = max(0.0, 1 - (date_distance / (date_window_days + 1)))
        confidence = round(min(0.99, normalized_score * 0.9 + date_score * 0.1), 4)
        fuzzy_matches.append(
            (
                confidence,
                date_distance,
                DuplicateMatch(
                    transaction_id=transaction.transaction_id,
                    match_kind="fuzzy",
                    confidence=confidence,
                    evidence=(
                        MatchEvidence(
                            "account_equal", "Both transactions use the same account."
                        ),
                        MatchEvidence(
                            "currency_equal", "Both transactions use the same currency."
                        ),
                        MatchEvidence(
                            "amount_equal", "Both transactions use the same amount."
                        ),
                        MatchEvidence(
                            "date_window",
                            f"Transaction dates are {date_distance} days apart.",
                            round(date_score, 4),
                        ),
                        MatchEvidence(
                            "description_similarity",
                            "Normalized descriptions are similar.",
                            normalized_score,
                        ),
                    ),
                ),
            )
        )
    fuzzy_matches.sort(key=lambda item: (-item[0], item[1], item[2].transaction_id))
    return DuplicateDetection(
        exact_matches=(),
        fuzzy_matches=tuple(item[2] for item in fuzzy_matches),
    )


def detect_existing_transaction_duplicates(
    transactions: Sequence[ExistingTransaction],
) -> tuple[DuplicateTransactionPair, ...]:
    """Detect each duplicate pair once across an existing ledger transaction set."""
    buckets: dict[tuple[str, str, Decimal], list[ExistingTransaction]] = defaultdict(
        list
    )
    external: dict[tuple[str, str, str], list[ExistingTransaction]] = defaultdict(list)
    pairs: list[DuplicateTransactionPair] = []
    ordered = sorted(
        transactions, key=lambda item: (item.booked_on, item.transaction_id)
    )
    for transaction in ordered:
        bucket_key = (
            transaction.account_id.strip(),
            transaction.currency.strip().upper(),
            transaction.amount,
        )
        scope = list(buckets[bucket_key])
        external_id = _normalize_identifier(transaction.external_id)
        if external_id is not None:
            external_key = (bucket_key[0], bucket_key[1], external_id.casefold())
            known_ids = {item.transaction_id for item in scope}
            scope.extend(
                item
                for item in external[external_key]
                if item.transaction_id not in known_ids
            )
        candidate = TransactionCandidate(
            account_id=transaction.account_id,
            booked_on=transaction.booked_on,
            amount=transaction.amount,
            currency=transaction.currency,
            description=transaction.description,
            external_id=transaction.external_id,
            fingerprint=transaction.fingerprint,
        )
        detection = detect_transaction_duplicates(candidate, scope)
        for match in (*detection.exact_matches, *detection.fuzzy_matches):
            pairs.append(
                DuplicateTransactionPair(
                    candidate_transaction_id=transaction.transaction_id,
                    matched_transaction_id=match.transaction_id,
                    match_kind=match.match_kind,
                    confidence=match.confidence,
                    evidence=match.evidence,
                )
            )
        buckets[bucket_key].append(transaction)
        if external_id is not None:
            external[external_key].append(transaction)
    return tuple(pairs)


def detect_duplicate_review_groups(
    transactions: Sequence[ExistingTransaction],
) -> tuple[DuplicateReviewGroup, ...]:
    """Collapse noisy pair edges into deterministic, non-overlapping groups.

    Exact identifiers/fingerprints are high-confidence manual-review candidates.
    Fuzzy-only connected components remain visible for diagnostics, but are
    explicitly suppressed as recurring patterns rather than presented as facts.
    """

    by_id = {item.transaction_id: item for item in transactions}
    parent = {transaction_id: transaction_id for transaction_id in by_id}

    def find(transaction_id: str) -> str:
        root = transaction_id
        while parent[root] != root:
            root = parent[root]
        while parent[transaction_id] != transaction_id:
            next_id = parent[transaction_id]
            parent[transaction_id] = root
            transaction_id = next_id
        return root

    def union(left: str, right: str) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root == right_root:
            return
        parent[max(left_root, right_root)] = min(left_root, right_root)

    pairs = detect_existing_transaction_duplicates(transactions)
    exact_pairs = [pair for pair in pairs if pair.match_kind != "fuzzy"]
    exact_member_ids = {
        transaction_id
        for pair in exact_pairs
        for transaction_id in (
            pair.candidate_transaction_id,
            pair.matched_transaction_id,
        )
    }
    for pair in exact_pairs:
        union(pair.candidate_transaction_id, pair.matched_transaction_id)
    for pair in pairs:
        if pair.match_kind != "fuzzy":
            continue
        if (
            pair.candidate_transaction_id in exact_member_ids
            or pair.matched_transaction_id in exact_member_ids
        ):
            continue
        union(pair.candidate_transaction_id, pair.matched_transaction_id)

    members_by_root: dict[str, list[str]] = defaultdict(list)
    for transaction_id in by_id:
        members_by_root[find(transaction_id)].append(transaction_id)

    pairs_by_root: dict[str, list[DuplicateTransactionPair]] = defaultdict(list)
    for pair in pairs:
        candidate_root = find(pair.candidate_transaction_id)
        if candidate_root == find(pair.matched_transaction_id):
            pairs_by_root[candidate_root].append(pair)

    match_rank: dict[DuplicateMatchKind, int] = {
        "exact_external_id": 3,
        "exact_fingerprint": 2,
        "fuzzy": 1,
    }
    groups: list[DuplicateReviewGroup] = []
    for root, member_ids in members_by_root.items():
        if len(member_ids) < 2:
            continue
        component_pairs = pairs_by_root[root]
        strongest = max(
            (pair.match_kind for pair in component_pairs),
            key=match_rank.__getitem__,
        )
        ordered_members = tuple(
            sorted(
                member_ids,
                key=lambda transaction_id: (
                    by_id[transaction_id].booked_on,
                    transaction_id,
                ),
            )
        )
        exact = strongest != "fuzzy"
        evidence_by_code: dict[str, MatchEvidence] = {}
        for pair in sorted(
            component_pairs,
            key=lambda item: (-item.confidence, item.match_kind),
        ):
            for item in pair.evidence:
                evidence_by_code.setdefault(item.code, item)
        if not exact:
            evidence_by_code.setdefault(
                "recurring_pattern_suppressed",
                MatchEvidence(
                    "recurring_pattern_suppressed",
                    "Fuzzy same-amount repeats require contextual review and are not asserted as duplicates.",
                ),
            )
        fingerprint = "\x1f".join(ordered_members)
        group_id = "dupgrp_" + hashlib.sha256(
            fingerprint.encode("utf-8")
        ).hexdigest()[:20]
        groups.append(
            DuplicateReviewGroup(
                group_id=group_id,
                canonical_transaction_id=ordered_members[0],
                member_transaction_ids=ordered_members,
                strongest_match_kind=strongest,
                confidence_tier="high" if exact else "review_only",
                confidence=max(pair.confidence for pair in component_pairs),
                disposition=(
                    "manual_review" if exact else "suppressed_recurring_pattern"
                ),
                evidence=tuple(evidence_by_code.values()),
            )
        )
    return tuple(sorted(groups, key=lambda item: item.group_id))
