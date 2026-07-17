"""Deterministic entity matching for conversational CSV imports.

This module is deliberately isolated from persistence and model providers.  It
accepts typed values and returns explainable match decisions for a caller to
review before any ledger write occurs.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from rapidfuzz import fuzz

AccountMatchKind = Literal["exact", "strong", "fuzzy", "new_account"]
CategoryMatchKind = Literal["exact", "alias", "fuzzy", "proposed"]
DuplicateMatchKind = Literal[
    "exact_external_id",
    "exact_fingerprint",
    "fuzzy",
]


@dataclass(frozen=True, slots=True)
class MatchEvidence:
    """A stable, machine-readable reason supporting a match decision."""

    code: str
    detail: str
    score: float | None = None


@dataclass(frozen=True, slots=True)
class AccountCandidate:
    """Account identity inferred from one CSV source."""

    name: str
    currency: str | None = None
    institution: str | None = None
    account_type: str | None = None
    card_last4: str | None = None


@dataclass(frozen=True, slots=True)
class ExistingAccount:
    """Read-only account identity already present in the user's ledger."""

    account_id: str
    name: str
    currency: str
    institution: str | None = None
    account_type: str | None = None
    card_last4: str | None = None


@dataclass(frozen=True, slots=True)
class AccountAlias:
    """A user-confirmed source label to ledger account mapping."""

    source_name: str
    account_id: str


@dataclass(frozen=True, slots=True)
class AccountResolution:
    """Explainable result of resolving one source account."""

    match_kind: AccountMatchKind
    account_id: str | None
    confidence: float
    evidence: tuple[MatchEvidence, ...]
    proposed_account: AccountCandidate | None = None


@dataclass(frozen=True, slots=True)
class SourceCategoryPath:
    """Hierarchical category path supplied by the CSV source."""

    path: tuple[str, ...]
    category_type: str | None = None


@dataclass(frozen=True, slots=True)
class ExistingCategory:
    """Read-only category node already present in the ledger."""

    category_id: str
    name: str
    category_type: str
    parent_id: str | None = None


@dataclass(frozen=True, slots=True)
class CategoryAlias:
    """A user-confirmed source path to ledger leaf mapping."""

    source_path: tuple[str, ...]
    category_id: str
    category_type: str | None = None


@dataclass(frozen=True, slots=True)
class ProposedCategoryTree:
    """Path to create later if the user approves it."""

    path: tuple[str, ...]
    category_type: str | None


@dataclass(frozen=True, slots=True)
class CategoryResolution:
    """Leaf category match or a non-mutating category-tree proposal."""

    match_kind: CategoryMatchKind
    category_id: str | None
    confidence: float
    evidence: tuple[MatchEvidence, ...]
    proposed_tree: ProposedCategoryTree | None = None


@dataclass(frozen=True, slots=True)
class TransactionCandidate:
    """Canonical transaction fields produced from one CSV row."""

    account_id: str
    booked_on: date
    amount: Decimal
    currency: str
    description: str
    external_id: str | None = None
    fingerprint: str | None = None


@dataclass(frozen=True, slots=True)
class ExistingTransaction:
    """Read-only transaction identity used for duplicate detection."""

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
    """One existing transaction matching an import candidate."""

    transaction_id: str
    match_kind: DuplicateMatchKind
    confidence: float
    evidence: tuple[MatchEvidence, ...]


@dataclass(frozen=True, slots=True)
class DuplicateDetection:
    """Exact duplicates and reviewable fuzzy candidates, kept separate."""

    exact_matches: tuple[DuplicateMatch, ...]
    fuzzy_matches: tuple[DuplicateMatch, ...]


def _normalize_text(value: str | None) -> str:
    text = unicodedata.normalize("NFKC", value or "").casefold()
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _normalize_currency(value: str | None) -> str | None:
    normalized = unicodedata.normalize("NFKC", value or "").strip().upper()
    return normalized or None


def _normalize_last4(value: str | None) -> str | None:
    normalized = unicodedata.normalize("NFKC", value or "")
    digits = "".join(character for character in normalized if character.isdigit())
    return digits[-4:] if len(digits) >= 4 else None


def _account_guards_pass(
    candidate: AccountCandidate,
    account: ExistingAccount,
) -> bool:
    candidate_currency = _normalize_currency(candidate.currency)
    account_currency = _normalize_currency(account.currency)
    if candidate_currency is not None and candidate_currency != account_currency:
        return False

    candidate_last4 = _normalize_last4(candidate.card_last4)
    account_last4 = _normalize_last4(account.card_last4)
    return not (
        candidate_last4 is not None
        and account_last4 is not None
        and candidate_last4 != account_last4
    )


def _category_path(
    category: ExistingCategory,
    categories_by_id: dict[str, ExistingCategory],
) -> tuple[str, ...]:
    names = [category.name]
    visited = {category.category_id}
    parent_id = category.parent_id
    while parent_id is not None and parent_id not in visited:
        parent = categories_by_id.get(parent_id)
        if parent is None:
            break
        names.append(parent.name)
        visited.add(parent.category_id)
        parent_id = parent.parent_id
    return tuple(reversed(names))


def _clean_source_path(path: tuple[str, ...]) -> tuple[str, ...]:
    cleaned = (
        " ".join(unicodedata.normalize("NFKC", item).strip().split()) for item in path
    )
    return tuple(item for item in cleaned if item)


def _decimal_text(value: Decimal) -> str:
    normalized = format(value.normalize(), "f")
    return "0" if normalized in {"-0", ""} else normalized


def _normalize_identifier(value: str | None) -> str | None:
    normalized = unicodedata.normalize("NFKC", value or "").strip()
    return normalized or None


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
    """Return a canonical SHA-256 fingerprint for transaction identity fields."""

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
    """Detect exact and fuzzy duplicates without reading or writing persistence."""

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
                    transaction_id=transaction.transaction_id,
                    match_kind="exact_external_id",
                    confidence=1.0,
                    evidence=(
                        MatchEvidence(
                            code="external_id_equal",
                            detail="Source external transaction IDs are equal.",
                        ),
                        MatchEvidence(
                            code="account_equal",
                            detail="Both transactions belong to the same account.",
                        ),
                        MatchEvidence(
                            code="currency_equal",
                            detail="Both transactions use the same currency.",
                        ),
                    ),
                )
                for transaction in sorted(
                    exact_external,
                    key=lambda item: item.transaction_id,
                )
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
                    transaction_id=transaction.transaction_id,
                    match_kind="exact_fingerprint",
                    confidence=1.0,
                    evidence=(
                        MatchEvidence(
                            code="stored_fingerprint_equal",
                            detail="Stored source transaction fingerprints are equal.",
                        ),
                        MatchEvidence(
                            code="account_equal",
                            detail="Both transactions belong to the same account.",
                        ),
                        MatchEvidence(
                            code="currency_equal",
                            detail="Both transactions use the same currency.",
                        ),
                    ),
                )
                for transaction in sorted(
                    exact_fingerprint,
                    key=lambda item: item.transaction_id,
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
                    transaction_id=transaction.transaction_id,
                    match_kind="exact_fingerprint",
                    confidence=1.0,
                    evidence=(
                        MatchEvidence(
                            code="canonical_fingerprint_equal",
                            detail=(
                                "Normalized account, date, amount, currency, and "
                                "description fields have the same fingerprint."
                            ),
                        ),
                    ),
                )
                for transaction in sorted(
                    exact_canonical,
                    key=lambda item: item.transaction_id,
                )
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

        normalized_description_score = round(description_score / 100, 4)
        date_score = max(0.0, 1 - (date_distance / (date_window_days + 1)))
        confidence = round(
            min(0.99, (normalized_description_score * 0.9) + (date_score * 0.1)),
            4,
        )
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
                            code="account_equal",
                            detail="Both transactions belong to the same account.",
                        ),
                        MatchEvidence(
                            code="currency_equal",
                            detail="Both transactions use the same currency.",
                        ),
                        MatchEvidence(
                            code="amount_equal",
                            detail="Both transactions have the same signed amount.",
                        ),
                        MatchEvidence(
                            code="date_window",
                            detail=f"Transaction dates are {date_distance} days apart.",
                            score=round(date_score, 4),
                        ),
                        MatchEvidence(
                            code="description_similarity",
                            detail="Normalized transaction descriptions are similar.",
                            score=normalized_description_score,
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


def resolve_account(
    candidate: AccountCandidate,
    accounts: Sequence[ExistingAccount],
    aliases: Sequence[AccountAlias] = (),
    *,
    fuzzy_threshold: float = 80.0,
    fuzzy_margin: float = 5.0,
) -> AccountResolution:
    """Resolve a source account against current ledger accounts."""

    candidate_currency = _normalize_currency(candidate.currency)
    matching_aliases = {
        alias.account_id
        for alias in aliases
        if _normalize_text(alias.source_name) == _normalize_text(candidate.name)
    }
    alias_targets = [
        account
        for account in accounts
        if account.account_id in matching_aliases
        and _account_guards_pass(candidate, account)
    ]
    if len(alias_targets) == 1:
        evidence = [
            MatchEvidence(
                code="user_alias",
                detail="A user-confirmed source alias maps to this account.",
            )
        ]
        if candidate_currency is not None:
            evidence.append(
                MatchEvidence(
                    code="currency_equal",
                    detail=f"Both accounts use {candidate_currency}.",
                )
            )
        return AccountResolution(
            match_kind="exact",
            account_id=alias_targets[0].account_id,
            confidence=1.0,
            evidence=tuple(evidence),
        )

    exact = [
        account
        for account in accounts
        if _normalize_text(account.name) == _normalize_text(candidate.name)
        and _account_guards_pass(candidate, account)
    ]
    if len(exact) == 1:
        evidence = [
            MatchEvidence(
                code="normalized_name",
                detail="Source and ledger account names are equal after normalization.",
            )
        ]
        if candidate_currency is not None:
            evidence.append(
                MatchEvidence(
                    code="currency_equal",
                    detail=f"Both accounts use {candidate_currency}.",
                )
            )
        return AccountResolution(
            match_kind="exact",
            account_id=exact[0].account_id,
            confidence=1.0,
            evidence=tuple(evidence),
        )

    candidate_last4 = _normalize_last4(candidate.card_last4)
    strong = [
        account
        for account in accounts
        if candidate_last4 is not None
        and _normalize_last4(account.card_last4) == candidate_last4
        and _account_guards_pass(candidate, account)
    ]
    if len(strong) == 1:
        evidence = [
            MatchEvidence(
                code="card_last4_equal",
                detail=f"Both account identities end in {candidate_last4}.",
            )
        ]
        if candidate_currency is not None:
            evidence.append(
                MatchEvidence(
                    code="currency_equal",
                    detail=f"Both accounts use {candidate_currency}.",
                )
            )
        return AccountResolution(
            match_kind="strong",
            account_id=strong[0].account_id,
            confidence=0.95,
            evidence=tuple(evidence),
        )

    candidate_name = _normalize_text(candidate.name)
    fuzzy_scores = sorted(
        (
            (
                fuzz.WRatio(candidate_name, _normalize_text(account.name)),
                account,
            )
            for account in accounts
            if candidate_name and _account_guards_pass(candidate, account)
        ),
        key=lambda item: (-item[0], item[1].account_id),
    )
    no_match_code = "no_unique_match"
    no_match_detail = "No unique existing account satisfies the known identity fields."
    if fuzzy_scores:
        top_score, top_account = fuzzy_scores[0]
        runner_up_score = fuzzy_scores[1][0] if len(fuzzy_scores) > 1 else 0.0
        if top_score >= fuzzy_threshold and top_score - runner_up_score >= fuzzy_margin:
            normalized_score = round(top_score / 100, 4)
            evidence = [
                MatchEvidence(
                    code="name_similarity",
                    detail="Source and ledger account names are similar.",
                    score=normalized_score,
                )
            ]
            if candidate_currency is not None:
                evidence.append(
                    MatchEvidence(
                        code="currency_equal",
                        detail=f"Both accounts use {candidate_currency}.",
                    )
                )
            return AccountResolution(
                match_kind="fuzzy",
                account_id=top_account.account_id,
                confidence=min(0.89, normalized_score),
                evidence=tuple(evidence),
            )
        if top_score >= fuzzy_threshold and runner_up_score >= fuzzy_threshold:
            no_match_code = "ambiguous_match"
            no_match_detail = (
                "Multiple existing accounts have similarly strong identity evidence."
            )

    return AccountResolution(
        match_kind="new_account",
        account_id=None,
        confidence=0.0,
        evidence=(
            MatchEvidence(
                code=no_match_code,
                detail=no_match_detail,
            ),
        ),
        proposed_account=candidate,
    )


def resolve_category(
    source: SourceCategoryPath,
    categories: Sequence[ExistingCategory],
    aliases: Sequence[CategoryAlias] = (),
    *,
    fuzzy_threshold: float = 85.0,
    fuzzy_margin: float = 5.0,
) -> CategoryResolution:
    """Resolve a source path to a leaf ID or propose its category tree."""

    source_path = _clean_source_path(source.path)
    normalized_source_path = tuple(_normalize_text(item) for item in source_path)
    source_type = _normalize_text(source.category_type)
    categories_by_id = {category.category_id: category for category in categories}
    parent_ids = {
        category.parent_id for category in categories if category.parent_id is not None
    }
    alias_ids = {
        alias.category_id
        for alias in aliases
        if tuple(
            _normalize_text(item) for item in _clean_source_path(alias.source_path)
        )
        == normalized_source_path
        and (
            not source_type
            or not _normalize_text(alias.category_type)
            or _normalize_text(alias.category_type) == source_type
        )
    }
    alias_targets = [
        category
        for category in categories
        if category.category_id in alias_ids
        and category.category_id not in parent_ids
        and (not source_type or _normalize_text(category.category_type) == source_type)
    ]
    alias_points_to_non_leaf = bool(alias_ids & parent_ids)
    if len(alias_targets) == 1:
        return CategoryResolution(
            match_kind="alias",
            category_id=alias_targets[0].category_id,
            confidence=1.0,
            evidence=(
                MatchEvidence(
                    code="user_alias",
                    detail="A user-confirmed source path maps to this leaf category.",
                ),
            ),
        )

    exact = [
        category
        for category in categories
        if category.category_id not in parent_ids
        and (not source_type or _normalize_text(category.category_type) == source_type)
        and tuple(
            _normalize_text(item) for item in _category_path(category, categories_by_id)
        )
        == normalized_source_path
    ]
    if len(exact) == 1:
        return CategoryResolution(
            match_kind="exact",
            category_id=exact[0].category_id,
            confidence=1.0,
            evidence=(
                MatchEvidence(
                    code="full_path",
                    detail="The normalized source path equals an existing leaf path.",
                ),
            ),
        )

    source_path_text = " / ".join(normalized_source_path)
    fuzzy_scores = sorted(
        (
            (
                fuzz.WRatio(
                    source_path_text,
                    " / ".join(
                        _normalize_text(item)
                        for item in _category_path(category, categories_by_id)
                    ),
                ),
                category,
            )
            for category in categories
            if source_path_text
            and category.category_id not in parent_ids
            and (
                not source_type
                or _normalize_text(category.category_type) == source_type
            )
        ),
        key=lambda item: (-item[0], item[1].category_id),
    )
    if fuzzy_scores:
        top_score, top_category = fuzzy_scores[0]
        runner_up_score = fuzzy_scores[1][0] if len(fuzzy_scores) > 1 else 0.0
        if top_score >= fuzzy_threshold and top_score - runner_up_score >= fuzzy_margin:
            normalized_score = round(top_score / 100, 4)
            return CategoryResolution(
                match_kind="fuzzy",
                category_id=top_category.category_id,
                confidence=min(0.94, normalized_score),
                evidence=(
                    MatchEvidence(
                        code="path_similarity",
                        detail="The source path is similar to one existing leaf path.",
                        score=normalized_score,
                    ),
                ),
            )

    return CategoryResolution(
        match_kind="proposed",
        category_id=None,
        confidence=0.0,
        evidence=(
            MatchEvidence(
                code=(
                    "alias_target_not_leaf"
                    if alias_points_to_non_leaf
                    else "no_leaf_match"
                ),
                detail=(
                    "The user alias points to a parent category, not a writable leaf."
                    if alias_points_to_non_leaf
                    else "No unique existing leaf category has this path."
                ),
            ),
        ),
        proposed_tree=ProposedCategoryTree(
            path=source_path,
            category_type=source.category_type,
        ),
    )
