"""
Deterministic bookkeeping defaults from recent similar ledger rows.

Used by Chat, CLI, and TUI through one ranked, evidence-bearing matcher.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from vestry.attribution.scope import scope_fingerprint
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.tag_query import extract_business_tag_from_stored
from vestry.ledger.transaction_query import transaction_source_revision
from vestry.ledger.transaction_text_search import (
    extract_transaction_terms as _extract_match_terms,
)
from vestry.ledger.transaction_text_search import (
    normalize_transaction_text as _normalize_match_text,
)
from vestry.ledger.transaction_text_search import (
    score_transaction_text,
)


def _coerce_amount(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    try:
        normalized = str(value).strip()
        return Decimal(normalized) if normalized else None
    except Exception:
        return None


def _normalize_tag_set(tags: list[str] | None) -> frozenset[str]:
    return frozenset(
        normalized
        for tag in tags or []
        if (normalized := str(tag).strip().lower())
    )


def _tag_overlap(tx_tags: list[str], wanted: frozenset[str]) -> bool:
    return not wanted or bool(_normalize_tag_set(tx_tags) & wanted)


def _top_tags_from_matches(
    matches: list[Transaction],
    *,
    limit: int = 8,
) -> list[str]:
    counter: Counter[str] = Counter()
    for transaction in matches:
        stored = extract_business_tag_from_stored(transaction.tags)
        if stored is not None:
            counter[stored] += 1
    return [tag for tag, _count in counter.most_common(limit)]


_BOOKKEEPING_LEAD = re.compile(
    r"^\s*(?:记账|记一笔|bookkeeping)\s*[:\uFF1A]?\s*",
    re.IGNORECASE,
)


def _strip_bookkeeping_prefix(raw: str) -> str:
    s = (raw or "").strip()
    s = _BOOKKEEPING_LEAD.sub("", s)
    return s.strip()


def _digit_count(raw: str) -> int:
    return len(re.findall(r"\d", raw or ""))


def _suggest_line_item_title(
    query: str,
    recent_matches: list[dict[str, Any]],
) -> tuple[str | None, str]:
    """Propose a short ledger row title from the best historical match.

    Returns ``(title, confidence)``. Skips when the candidate equals the query
    (after noise-stripping) unless the query is clearly noisier (amounts/dates).
    """
    query_clean = (query or "").strip()
    if not query_clean:
        return None, "none"

    query_norm = _normalize_match_text(query_clean)
    for match in recent_matches[:1]:
        candidate = str(match.get("description") or "").strip()
        if not candidate or len(candidate) > 80:
            continue
        candidate_norm = _normalize_match_text(candidate)
        if not candidate_norm:
            continue
        same_core = candidate_norm == query_norm
        query_noisier = _digit_count(query_clean) > _digit_count(candidate) or (
            len(query_clean) > len(candidate) + 4
        )
        if same_core and not query_noisier:
            continue
        if candidate.casefold() == query_clean.casefold() and not query_noisier:
            continue
        score = match.get("score")
        if query_noisier or (isinstance(score, int | float) and score >= 0.7):
            confidence = "medium"
        elif isinstance(score, int | float) and score >= 0.45:
            confidence = "low"
        else:
            confidence = "none"
        if confidence == "none":
            continue
        return candidate[:80], confidence
    return None, "none"


def _extract_keywords(description: str) -> list[str]:
    if not description:
        return []
    return re.findall(r"[a-zA-Z\u4e00-\u9fff]{2,}", description.lower())


def _amount_boost(tx_amount: Decimal | None, wanted: Decimal | None) -> float:
    if tx_amount is None or wanted is None:
        return 0.0
    if tx_amount == wanted:
        return 0.08
    if wanted == 0:
        return 0.0
    delta = abs(tx_amount - wanted)
    ratio = delta / abs(wanted)
    if delta <= Decimal("5") or ratio <= Decimal("0.15"):
        return 0.04
    return 0.0


def _recency_weight(index: int) -> float:
    if index < 200:
        return 1.0
    return max(0.55, 1.0 - ((index - 199) / 1600))


def _round_score(value: float | None) -> float | None:
    if value is None:
        return None
    return round(max(0.0, min(1.0, value)), 2)


@dataclass(slots=True)
class _ScoredTransaction:
    tx: Transaction
    score: float
    text_score: float
    amount_score: float
    recency_weight: float
    matched_terms: list[str]
    candidate_source: str


@dataclass(slots=True)
class _ProfileSuggestion:
    category_id: str
    category_name: str
    category_path: str
    score: float
    matched_terms: list[str]


def _confidence_from_counts(counts: list[tuple[Any, int]], total: int) -> str:
    if total <= 0 or not counts:
        return "none"
    top = counts[0][1]
    second = counts[1][1] if len(counts) > 1 else 0
    share = top / total
    if share >= 0.6 and second < top * 0.75:
        return "high"
    if top > 0 and top == second:
        return "low"
    return "medium"


def _confidence_from_weighted_votes(
    votes: list[tuple[str, float]],
    *,
    total_weight: float,
    field_score: float | None,
) -> str:
    if total_weight <= 0 or not votes or field_score is None:
        return "none"
    top = votes[0][1]
    second = votes[1][1] if len(votes) > 1 else 0.0
    share = top / total_weight
    lead = (top - second) / total_weight
    if field_score >= 0.82 and share >= 0.70 and lead >= 0.20:
        return "high"
    if field_score >= 0.68 and share >= 0.55 and lead >= 0.15:
        return "medium"
    return "low"


def _overall_confidence(account_confidence: str, category_confidence: str) -> str:
    account_rank = _CONFIDENCE_ORDER.get(account_confidence, 0)
    category_rank = _CONFIDENCE_ORDER.get(category_confidence, 0)
    if (
        account_rank >= _CONFIDENCE_ORDER["high"]
        and category_rank >= _CONFIDENCE_ORDER["high"]
    ):
        return "high"
    if (
        account_rank >= _CONFIDENCE_ORDER["medium"]
        and category_rank >= _CONFIDENCE_ORDER["medium"]
    ):
        return "medium"
    if account_rank > 0 or category_rank > 0:
        return "low"
    return "none"


def _score_transaction(
    tx: Transaction,
    *,
    query_text: str,
    amount: Decimal | None,
    index: int,
    candidate_source: str,
) -> _ScoredTransaction:
    text_result = score_transaction_text(
        query=query_text,
        candidate=tx.description or "",
    )
    matched_terms = list(text_result.matched_terms)
    text_score = text_result.score

    amount_score = _amount_boost(tx.amount, amount)
    score = min(1.0, text_score + amount_score)
    return _ScoredTransaction(
        tx=tx,
        score=score,
        text_score=text_score,
        amount_score=amount_score,
        recency_weight=_recency_weight(index),
        matched_terms=matched_terms,
        candidate_source=candidate_source,
    )


def _text_candidates(scored: list[_ScoredTransaction]) -> list[_ScoredTransaction]:
    return [
        item
        for item in scored
        if item.text_score >= 0.78 or (item.matched_terms and item.text_score >= 0.40)
    ]


def _amount_only_candidates(
    scored: list[_ScoredTransaction],
) -> list[_ScoredTransaction]:
    return [item for item in scored if item.amount_score >= 0.08]


def rank_matching_transactions(
    rows: list[Transaction],
    *,
    query: str,
    amount: Decimal | str | float | int | None = None,
    tags: list[str] | None = None,
    limit: int | None = None,
) -> list[_ScoredTransaction]:
    """Rank ledger rows using the same text matcher as bookkeeping defaults."""
    description = _strip_bookkeeping_prefix(query)
    query_text = _normalize_match_text(description)
    query_terms = _extract_match_terms(description)
    has_desc_signal = bool(query_text or query_terms)
    if not has_desc_signal:
        return []

    amount_dec = _coerce_amount(amount)
    tags_set = _normalize_tag_set(tags)
    scored = [
        _score_transaction(
            tx,
            query_text=query_text,
            amount=amount_dec,
            index=index,
            candidate_source="provided_rows",
        )
        for index, tx in enumerate(rows)
    ]
    candidates = _text_candidates(scored)

    if tags_set:
        tag_hits = [item for item in candidates if _tag_overlap(item.tx.tags, tags_set)]
        if tag_hits:
            candidates = tag_hits

    if not candidates and amount_dec is not None:
        candidates = _amount_only_candidates(scored)

    candidates.sort(key=lambda item: item.score * item.recency_weight, reverse=True)
    if limit is None:
        return candidates
    return candidates[: max(0, int(limit))]


def _category_profile_suggestion(
    rows: list[Transaction],
    *,
    query_terms: set[str],
) -> _ProfileSuggestion | None:
    if not query_terms:
        return None

    profile_terms: dict[str, Counter[str]] = {}
    category_meta: dict[str, dict[str, str]] = {}
    category_weights: Counter[str] = Counter()
    for index, tx in enumerate(rows):
        cid = (tx.category_id or "").strip()
        if not cid:
            continue
        terms = _extract_match_terms(tx.description or "")
        if not terms:
            continue
        weight = _recency_weight(index)
        category_weights[cid] += weight
        counter = profile_terms.setdefault(cid, Counter())
        for term in terms:
            counter[term] += weight
        category_meta.setdefault(
            cid,
            {
                "name": (tx.category_name or "").strip(),
                "path": (tx.category_path or tx.category or "").strip(),
            },
        )

    suggestions: list[_ProfileSuggestion] = []
    for cid, counter in profile_terms.items():
        top_terms = {term for term, _count in counter.most_common(60)}
        matched = sorted(query_terms & top_terms)
        if not matched:
            continue
        term_strength = sum(counter[term] for term in matched)
        category_weight = max(float(category_weights[cid]), 1.0)
        score = min(
            0.76,
            0.56 + (0.08 * len(matched)) + min(0.12, term_strength / category_weight),
        )
        meta = category_meta.get(cid, {})
        suggestions.append(
            _ProfileSuggestion(
                category_id=cid,
                category_name=meta.get("name", ""),
                category_path=meta.get("path", ""),
                score=score,
                matched_terms=matched[:8],
            )
        )

    if not suggestions:
        return None
    suggestions.sort(key=lambda item: item.score, reverse=True)
    return suggestions[0]


_CONFIDENCE_ORDER = {
    "none": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
}


def _cap_confidence(confidence: str, maximum: str) -> str:
    current_rank = _CONFIDENCE_ORDER.get(confidence, 0)
    max_rank = _CONFIDENCE_ORDER.get(maximum, 0)
    if current_rank > max_rank:
        return maximum
    return confidence if confidence in _CONFIDENCE_ORDER else "none"


def _build_reasoning_summary(
    *,
    match_count: int,
    top_account: dict[str, Any] | None,
    top_category: dict[str, Any] | None,
    confidence: str,
    top_account_confidence: str,
    top_category_confidence: str,
    match_basis: str,
) -> str:
    if match_count <= 0:
        return (
            "No similar recent transactions in the last 200 rows; "
            "ask the user which account paid before proposing."
        )
    if match_basis == "amount_only_fallback":
        account_name = top_account["name"] if top_account else "the account"
        category_label = ""
        if top_category:
            category_label = top_category.get("path") or top_category.get("name") or ""
        category_clause = (
            f" category {category_label} is only a weak guess."
            if category_label
            else " category is still ambiguous."
        )
        return (
            "Description keywords found no similar rows, so the match fell back "
            "to same-amount history. Account "
            f"{account_name} is a soft default ({top_account_confidence});"
            f"{category_clause} Ask the user to confirm before proposing."
        )
    if confidence == "none" and not top_account and not top_category:
        return (
            f"Found {match_count} loosely matched rows but no account/category "
            "metadata; ask the user to confirm the account/category."
        )
    if confidence == "none":
        return (
            "No strong ledger habit signal; ask the user to confirm the "
            "account/category instead of guessing."
        )
    parts: list[str] = []
    if top_account:
        acct = top_account["name"]
        cnt = top_account["count"]
        parts.append(f"{cnt}/{match_count} similar rows used account {acct}")
    if top_category:
        label = top_category.get("path") or top_category.get("name") or ""
        parts.append(
            f"category {label} "
            f"({top_category['count']} hits, {top_category_confidence})"
        )
    if not parts:
        return (
            f"Found {match_count} loosely related rows; verify account and "
            "category in the proposal."
        )
    tail = (
        "Strong default."
        if confidence == "high"
        else "Use as a soft default; user may override."
    )
    return "Ledger habit: " + "; ".join(parts) + f". {tail}"


class BookkeepingDefaultsService:
    """Ranked account/category suggestions from recent transaction history."""

    async def suggest(
        self,
        *,
        query: str,
        amount: Decimal | str | float | int | None = None,
        tags: list[str] | None = None,
        transaction_type: str | None = None,
        ledger_id: str | None = None,
        as_of: date,
    ) -> dict[str, Any]:
        description = _strip_bookkeeping_prefix(query)
        repo = LedgerTransactionRepository(ledger_id=ledger_id)
        resolved_ledger_id = await repo.resolved_ledger_id()
        all_rows = await repo.get_all(limit=1000, max_pages=1, as_of=as_of)
        source_revision = transaction_source_revision(all_rows)
        scope = {
            "tool_name": "bookkeeping_suggest_defaults",
            "ledger_id": resolved_ledger_id,
            "entity_scope": f"ledger:{resolved_ledger_id}",
            "as_of": as_of.isoformat(),
            "history_limit": 1000,
            "transaction_type": transaction_type or "any",
        }
        scope_fields = {
            "ledger_id": resolved_ledger_id,
            "as_of": as_of.isoformat(),
            "scope_fingerprint": scope_fingerprint(scope),
            "source_revision": source_revision,
        }
        recent = all_rows[:200]
        expanded = list(all_rows)

        if transaction_type in ("expense", "income", "transfer"):
            tt_filter = {
                "expense": TransactionType.EXPENSE,
                "income": TransactionType.INCOME,
                "transfer": TransactionType.TRANSFER,
            }[transaction_type]
            recent = [tx for tx in recent if tx.transaction_type == tt_filter]
            expanded = [tx for tx in expanded if tx.transaction_type == tt_filter]

        if transaction_type == "transfer":
            return {
                **self._empty_result(description_signal=description),
                **scope_fields,
            }

        amount_dec = _coerce_amount(amount)
        tags_set = _normalize_tag_set(tags)
        query_text = _normalize_match_text(description)
        query_terms = _extract_match_terms(description)
        has_desc_signal = bool(query_text or query_terms)

        scored_recent = [
            _score_transaction(
                tx,
                query_text=query_text,
                amount=amount_dec,
                index=index,
                candidate_source="recent_rows",
            )
            for index, tx in enumerate(recent)
        ]
        candidates = _text_candidates(scored_recent) if has_desc_signal else []
        candidate_source = "recent_rows"
        match_strategy = "text_similarity" if candidates else "none"

        if len(candidates) < 3:
            scored_expanded = [
                _score_transaction(
                    tx,
                    query_text=query_text,
                    amount=amount_dec,
                    index=index,
                    candidate_source=(
                        "expanded_history" if index >= 200 else "recent_rows"
                    ),
                )
                for index, tx in enumerate(expanded)
            ]
            expanded_candidates = (
                _text_candidates(scored_expanded) if has_desc_signal else []
            )
            if len(expanded_candidates) > len(candidates):
                candidates = expanded_candidates
                candidate_source = "expanded_history"
                match_strategy = "text_similarity"
            scored_all = scored_expanded
        else:
            scored_all = scored_recent

        if tags_set:
            tag_hits = [
                item for item in candidates if _tag_overlap(item.tx.tags, tags_set)
            ]
            if tag_hits:
                candidates = tag_hits
                match_strategy = (
                    "tag_similarity" if match_strategy == "none" else match_strategy
                )

        if not candidates and amount_dec is not None:
            candidates = _amount_only_candidates(scored_all)
            if candidates:
                candidate_source = (
                    "expanded_history"
                    if any(
                        item.candidate_source == "expanded_history"
                        for item in candidates
                    )
                    else "recent_rows"
                )
                match_strategy = (
                    "amount_only_fallback" if has_desc_signal else "amount_only"
                )

        profile = _category_profile_suggestion(expanded, query_terms=query_terms)
        candidates.sort(key=lambda item: item.score * item.recency_weight, reverse=True)
        matches = [item.tx for item in candidates]

        if not candidates and profile is None:
            return {
                **self._empty_result(description_signal=description),
                **scope_fields,
            }

        match_count = len(candidates)
        total_weight = sum(item.score * item.recency_weight for item in candidates)

        acc_counter: Counter[str] = Counter()
        acc_scores: dict[str, float] = {}
        acc_hits: Counter[str] = Counter()
        acc_names: dict[str, str] = {}
        for item in candidates:
            tx = item.tx
            aid = (tx.source_account_id or "").strip()
            if not aid:
                continue
            weight = item.score * item.recency_weight
            acc_counter[aid] += weight
            acc_hits[aid] += 1
            acc_scores[aid] = max(acc_scores.get(aid, 0.0), item.score)
            acc_names.setdefault(aid, (tx.source_account or aid).strip() or aid)

        cat_counter: Counter[str] = Counter()
        cat_scores: dict[str, float] = {}
        cat_hits: Counter[str] = Counter()
        cat_meta: dict[str, dict[str, str]] = {}
        for item in candidates:
            tx = item.tx
            cid = (tx.category_id or "").strip()
            if cid:
                weight = item.score * item.recency_weight
                cat_counter[cid] += weight
                cat_hits[cid] += 1
                cat_scores[cid] = max(cat_scores.get(cid, 0.0), item.score)
                if cid not in cat_meta:
                    cat_meta[cid] = {
                        "name": (tx.category_name or "").strip(),
                        "path": (tx.category_path or tx.category or "").strip(),
                    }

        profile_only = False
        if profile is not None:
            existing = cat_counter.get(profile.category_id, 0.0)
            profile_weight = profile.score * 1.25
            cat_counter[profile.category_id] = max(existing, profile_weight)
            cat_scores[profile.category_id] = max(
                cat_scores.get(profile.category_id, 0.0), profile.score
            )
            cat_meta.setdefault(
                profile.category_id,
                {"name": profile.category_name, "path": profile.category_path},
            )
            if not candidates:
                profile_only = True
                total_weight = max(total_weight, profile_weight)
                candidate_source = "category_profile"
                match_strategy = "category_profile"
                cat_hits[profile.category_id] = 0

        acc_ranked = acc_counter.most_common()
        cat_ranked = cat_counter.most_common()

        top_accounts = [
            {
                "id": aid,
                "name": acc_names.get(aid, aid),
                "count": acc_hits.get(aid, 0),
                "score": _round_score(acc_scores.get(aid)),
            }
            for aid, _weight in acc_ranked[:3]
        ]
        top_categories = [
            {
                "id": cid,
                "name": cat_meta.get(cid, {}).get("name", ""),
                "path": cat_meta.get(cid, {}).get("path", ""),
                "count": cat_hits.get(cid, 0),
                "score": _round_score(cat_scores.get(cid)),
            }
            for cid, _weight in cat_ranked[:3]
        ]

        top_account = top_accounts[0] if top_accounts else None
        top_category = top_categories[0] if top_categories else None
        top_account_score = (
            acc_scores.get(str(top_account.get("id"))) if top_account else None
        )
        top_category_score = (
            cat_scores.get(str(top_category.get("id"))) if top_category else None
        )

        if not top_account and not top_category:
            recent = [
                {
                    "transaction_id": item.tx.id,
                    "description": (item.tx.description or "")[:120],
                    "amount": str(item.tx.amount),
                    "currency": item.tx.currency.upper(),
                    "date": item.tx.date.isoformat(),
                    "score": _round_score(item.score),
                }
                for item in sorted(
                    candidates,
                    key=lambda item: (item.score * item.recency_weight, item.tx.date),
                    reverse=True,
                )[:3]
            ]
            suggested_title, title_confidence = _suggest_line_item_title(
                description, recent
            )
            return {
                "summary": (
                    f"Found {match_count} loosely matched rows but no account/category "
                    "metadata; ask the user to confirm the account/category."
                ),
                "confidence": "none",
                "top_account_confidence": "none",
                "top_category_confidence": "none",
                "match_count": match_count,
                "match_basis": match_strategy,
                "top_account": None,
                "top_category": None,
                "top_accounts": [],
                "top_categories": [],
                "suggested_tags": _top_tags_from_matches(matches, limit=8),
                "suggested_title": suggested_title,
                "title_confidence": title_confidence,
                "recent_matches": recent,
                "matched_transaction_ids": [item.tx.id for item in candidates],
                "description_signal": description[:500],
                "match_strategy": match_strategy,
                "overall_score": _round_score(
                    max((item.score for item in candidates), default=0.0)
                ),
                "top_account_score": None,
                "top_category_score": None,
                "matched_terms": sorted(
                    {term for item in candidates for term in item.matched_terms}
                )[:8],
                "candidate_source": candidate_source,
                "tag_confidence": "none",
                **scope_fields,
            }

        acc_conf = _confidence_from_weighted_votes(
            acc_ranked,
            total_weight=max(total_weight, 0.0001),
            field_score=top_account_score,
        )
        cat_conf = _confidence_from_weighted_votes(
            cat_ranked,
            total_weight=max(total_weight, 0.0001),
            field_score=top_category_score,
        )
        if match_strategy == "amount_only_fallback":
            acc_conf = _cap_confidence(acc_conf, "low")
            cat_conf = _cap_confidence(cat_conf, "low")
        if profile_only and acc_conf == "none":
            cat_conf = _cap_confidence(cat_conf, "medium")
        confidence = _overall_confidence(acc_conf, cat_conf)

        suggested_tags = _top_tags_from_matches(matches, limit=8)
        tag_confidence = "none"
        if suggested_tags and candidates:
            tag_counter: Counter[str] = Counter()
            for item in candidates:
                stored_tag = extract_business_tag_from_stored(item.tx.tags)
                if stored_tag is not None:
                    tag_counter[stored_tag] += (
                        item.score * item.recency_weight
                    )
            tag_ranked = tag_counter.most_common()
            tag_confidence = _confidence_from_weighted_votes(
                tag_ranked,
                total_weight=max(total_weight, 0.0001),
                field_score=(
                    tag_ranked[0][1] / max(total_weight, 0.0001) if tag_ranked else None
                ),
            )

        sorted_recent = sorted(
            candidates,
            key=lambda item: (item.score * item.recency_weight, item.tx.date),
            reverse=True,
        )[:3]
        recent_matches = [
            {
                "transaction_id": item.tx.id,
                "description": (item.tx.description or "")[:120],
                "amount": str(item.tx.amount),
                "currency": item.tx.currency.upper(),
                "date": item.tx.date.isoformat(),
                "source_account_id": item.tx.source_account_id,
                "source_account": item.tx.source_account,
                "category_id": item.tx.category_id,
                "category_path": item.tx.category_path or item.tx.category,
                "score": _round_score(item.score),
                "matched_terms": item.matched_terms,
            }
            for item in sorted_recent
        ]
        matched_terms = sorted(
            {term for item in candidates[:8] for term in item.matched_terms}
            | (set(profile.matched_terms) if profile else set())
        )[:8]

        summary = _build_reasoning_summary(
            match_count=match_count,
            top_account=top_account,
            top_category=top_category,
            confidence=confidence,
            top_account_confidence=acc_conf,
            top_category_confidence=cat_conf,
            match_basis=match_strategy,
        )
        suggested_title, title_confidence = _suggest_line_item_title(
            description, recent_matches
        )

        return {
            "summary": summary,
            "confidence": confidence,
            "top_account_confidence": acc_conf,
            "top_category_confidence": cat_conf,
            "match_count": match_count,
            "match_basis": match_strategy,
            "top_account": top_account,
            "top_category": top_category,
            "top_accounts": top_accounts,
            "top_categories": top_categories,
            "suggested_tags": suggested_tags,
            "suggested_title": suggested_title,
            "title_confidence": title_confidence,
            "recent_matches": recent_matches,
            "matched_transaction_ids": [item.tx.id for item in candidates],
            "description_signal": description[:500],
            "match_strategy": match_strategy,
            "overall_score": _round_score(
                max(
                    (item.score for item in candidates),
                    default=profile.score if profile else 0.0,
                )
            ),
            "top_account_score": _round_score(top_account_score),
            "top_category_score": _round_score(top_category_score),
            "matched_terms": matched_terms,
            "candidate_source": candidate_source,
            "tag_confidence": tag_confidence,
            **scope_fields,
        }

    @staticmethod
    def _empty_result(*, description_signal: str = "") -> dict[str, Any]:
        summary = (
            "No similar recent transactions in the last 200 rows; "
            "ask the user which account paid before proposing."
        )
        return {
            "summary": summary,
            "confidence": "none",
            "top_account_confidence": "none",
            "top_category_confidence": "none",
            "match_count": 0,
            "match_basis": "none",
            "top_account": None,
            "top_category": None,
            "top_accounts": [],
            "top_categories": [],
            "suggested_tags": [],
            "suggested_title": None,
            "title_confidence": "none",
            "recent_matches": [],
            "matched_transaction_ids": [],
            "description_signal": description_signal[:500],
            "match_strategy": "none",
            "overall_score": None,
            "top_account_score": None,
            "top_category_score": None,
            "matched_terms": [],
            "candidate_source": "none",
            "tag_confidence": "none",
        }
