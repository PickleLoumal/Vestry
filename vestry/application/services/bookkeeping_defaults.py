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
from functools import cached_property
from typing import Any

from vestry.attribution.scope import scope_fingerprint
from vestry.domain.entities.transaction import Transaction
from vestry.ledger.currencies import normalize_currency_code
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.tag_query import extract_business_tag_from_stored
from vestry.ledger.transaction_query import transaction_source_revision
from vestry.market.tools import MarketDataProvider
from vestry.query_session import read_source
from vestry.vql.text_match import (
    TextFeatures,
    TextMatch,
    prepare_texts,
    text_similarity,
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
        normalized for tag in tags or [] if (normalized := str(tag).strip().lower())
    )


def _tag_overlap(tx_tags: list[str], wanted: frozenset[str]) -> bool:
    return not wanted or bool(_normalize_tag_set(tx_tags) & wanted)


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
    if not query_clean or not recent_matches:
        return None, "none"
    match = recent_matches[0]
    candidate = str(match.get("description") or "").strip()
    if not candidate or len(candidate) > 80:
        return None, "none"
    candidate_core = TextFeatures.from_text(candidate).text
    query_noisier = (
        _digit_count(query_clean) > _digit_count(candidate)
        or len(query_clean) > len(candidate) + 4
    )
    if not candidate_core or (
        candidate_core == TextFeatures.from_text(query_clean).text and not query_noisier
    ):
        return None, "none"
    score = match.get("score")
    if query_noisier or (isinstance(score, int | float) and score >= 0.7):
        return candidate, "medium"
    if isinstance(score, int | float) and score >= 0.45:
        return candidate, "low"
    return None, "none"


_EXACT_AMOUNT_WEIGHT = 0.08


def _amount_boost(tx_amount: Decimal | None, wanted: Decimal | None) -> float:
    if tx_amount is None or wanted is None:
        return 0.0
    if tx_amount == wanted:
        return _EXACT_AMOUNT_WEIGHT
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
    weight: float
    matched_terms: tuple[str, ...]


@dataclass(slots=True)
class _ProfileSuggestion:
    first: Transaction
    record_ids: list[str]
    match: TextMatch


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


@dataclass
class BookkeepingHistory:
    rows: list[Transaction]
    revision: str

    @cached_property
    def descriptions(self) -> dict[str, TextFeatures]:
        return prepare_texts(row.description for row in self.rows)

    @cached_property
    def category_profiles(self):
        term_weights: dict[str, Counter[str]] = {}
        members: dict[str, list[Transaction]] = {}
        for index, row in enumerate(self.rows):
            terms = self.descriptions[row.description].terms
            if row.category_id and terms:
                weights = term_weights.setdefault(row.category_id, Counter())
                members.setdefault(row.category_id, []).append(row)
                weight = _recency_weight(index)
                for term in terms:
                    weights[term] += weight
        profiles = []
        for category, weights in term_weights.items():
            # Break frequency ties by term so replay is independent of hash seed.
            terms = sorted(weights, key=lambda term: (-weights[term], term))[:60]
            tokens = " ".join(sorted(terms))
            profiles.append((members[category], TextFeatures.from_text(tokens)))
        return profiles

    def match_category_profile(self, query: TextFeatures) -> _ProfileSuggestion | None:
        if not query.terms:
            return None
        winner = None
        for rows, features in self.category_profiles:
            match = text_similarity(query, features)
            if (
                match.matched_terms
                and match.is_match
                and (winner is None or match.score > winner.match.score)
            ):
                winner = _ProfileSuggestion(rows[0], [row.id for row in rows], match)
        return winner


_CONFIDENCE_ORDER = {
    "none": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
}


def _build_reasoning_summary(
    *,
    match_count: int,
    top_account: dict[str, Any] | None,
    top_category: dict[str, Any] | None,
    confidence: str,
    top_category_confidence: str,
) -> str:
    if not top_account and not top_category:
        return "No matching account or category in the observed history."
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
    return "Ledger habit: " + "; ".join(parts) + f". Confidence: {confidence}."


async def read_bookkeeping_history(repository, as_of, transaction_type, *, producer):
    ledger_id = await repository.resolved_ledger_id()
    limit = 0 if transaction_type == "transfer" else 1000

    async def load():
        rows = (
            await repository.get_all(
                limit=limit,
                max_pages=1,
                as_of=as_of,
                transaction_type=transaction_type,
                include_fx=False,
            )
            if limit
            else []
        )
        return BookkeepingHistory(rows, transaction_source_revision(rows))

    history, _ = await read_source(
        ("bookkeeping_history", ledger_id, as_of, transaction_type), load
    )
    scope = {"ledger_id": ledger_id, "as_of": as_of.isoformat()}
    return history, {
        **scope,
        "scope_fingerprint": scope_fingerprint(
            {
                **scope,
                "producer": producer,
                "entity_scope": f"ledger:{ledger_id}",
                "history_limit": limit,
                "transaction_type": transaction_type or "any",
            }
        ),
        "source_revision": history.revision,
    }


class BookkeepingDefaultsService:
    """Ranked account/category suggestions from recent transaction history."""

    def __init__(self, *, market_data_provider: MarketDataProvider) -> None:
        self._market_data_provider = market_data_provider

    async def suggest(
        self,
        *,
        query: str = "",
        amount: Decimal | str | float | int | None = None,
        currency: str | None = None,
        tags: list[str] | None = None,
        transaction_type: str | None = None,
        ledger_id: str | None = None,
        as_of: date,
    ) -> dict[str, Any]:
        description = _strip_bookkeeping_prefix(query)
        repo = LedgerTransactionRepository(
            ledger_id=ledger_id,
            market_data_provider=self._market_data_provider,
        )
        history, scope_fields = await read_bookkeeping_history(
            repo, as_of, transaction_type, producer="transaction.defaults"
        )
        amount_currency = normalize_currency_code(currency) if currency else None
        amount_dec = _coerce_amount(amount) if amount_currency else None
        tags_set = _normalize_tag_set(tags)
        query_features = TextFeatures.from_text(description)
        # The same merchant wording can occur on many distinct postings. Reuse its
        # lexical match and apply amount and recency to each posting individually.
        scores: dict[str, TextMatch] = {}

        def candidates_in(start: int, stop: int | None):
            found = []
            for index, tx in enumerate(history.rows[start:stop], start=start):
                comparable_amount = (
                    amount_dec if tx.currency.upper() == amount_currency else None
                )
                if query_features.text:
                    features = history.descriptions[tx.description]
                    match = scores.get(features.text)
                    if match is None:
                        match = text_similarity(query_features, features)
                        scores[features.text] = match
                    if not match.is_match:
                        continue
                    score = match.score
                    if amount_dec is not None:
                        score = (1.0 - _EXACT_AMOUNT_WEIGHT) * score + _amount_boost(
                            tx.amount, comparable_amount
                        )
                    terms = match.matched_terms
                elif comparable_amount is not None and tx.amount == comparable_amount:
                    score, terms = _EXACT_AMOUNT_WEIGHT, ()
                else:
                    continue
                found.append(
                    _ScoredTransaction(tx, score, score * _recency_weight(index), terms)
                )
            return found

        candidates = candidates_in(0, 200)
        candidate_source = "recent_rows" if candidates else "none"
        if len(candidates) < 3 or not query_features.text:
            older = candidates_in(200, None)
            if older:
                candidates.extend(older)
                candidate_source = "expanded_history"
        match_basis = "none"
        if candidates:
            match_basis = "text_similarity" if query_features.text else "amount_only"
        if tags_set and query_features.text:
            tag_hits = [
                item for item in candidates if _tag_overlap(item.tx.tags, tags_set)
            ]
            if tag_hits:
                candidates = tag_hits

        candidates.sort(
            key=lambda item: (item.weight, item.tx.date),
            reverse=True,
        )

        match_count = len(candidates)
        total_weight = sum(item.weight for item in candidates)

        acc_counter: Counter[str] = Counter()
        acc_scores: dict[str, float] = {}
        acc_hits: Counter[str] = Counter()
        acc_names: dict[str, str] = {}
        cat_counter: Counter[str] = Counter()
        cat_scores: dict[str, float] = {}
        cat_hits: Counter[str] = Counter()
        cat_meta: dict[str, dict[str, str]] = {}
        tag_counter: Counter[str] = Counter()
        for item in candidates:
            tx = item.tx
            aid = (tx.source_account_id or "").strip()
            if aid:
                acc_counter[aid] += item.weight
                acc_hits[aid] += 1
                acc_scores[aid] = max(acc_scores.get(aid, 0.0), item.score)
                acc_names.setdefault(aid, (tx.source_account or aid).strip() or aid)
            cid = (tx.category_id or "").strip()
            if cid:
                cat_counter[cid] += item.weight
                cat_hits[cid] += 1
                cat_scores[cid] = max(cat_scores.get(cid, 0.0), item.score)
                cat_meta.setdefault(
                    cid,
                    {
                        "name": (tx.category_name or "").strip(),
                        "path": (tx.category_path or tx.category or "").strip(),
                    },
                )
            if transaction_type != "income":
                stored_tag = extract_business_tag_from_stored(tx.tags)
                if stored_tag is not None:
                    tag_counter[stored_tag] += item.weight

        # A category vocabulary can relate terms across several historical postings.
        # Use it only when no individual posting matches, so no row votes twice.
        profile = (
            history.match_category_profile(query_features) if not candidates else None
        )
        record_ids = [item.tx.id for item in candidates]
        if profile is not None:
            tx = profile.first
            cid = tx.category_id
            record_ids = profile.record_ids
            match_count = len(record_ids)
            cat_counter[cid] = profile.match.score
            cat_scores[cid] = profile.match.score
            cat_hits[cid] = match_count
            cat_meta[cid] = {
                "name": tx.category_name or "",
                "path": tx.category_path or tx.category or "",
            }
            candidate_source = match_basis = "category_profile"

        acc_ranked = acc_counter.most_common()
        cat_ranked = cat_counter.most_common()
        category_total = max(sum(cat_counter.values()), total_weight)

        top_accounts = [
            {
                "id": aid,
                "name": acc_names.get(aid, aid),
                "count": acc_hits.get(aid, 0),
                "score": _round_score(weight / total_weight),
            }
            for aid, weight in acc_ranked[:3]
        ]
        top_categories = [
            {
                "id": cid,
                "name": cat_meta.get(cid, {}).get("name", ""),
                "path": cat_meta.get(cid, {}).get("path", ""),
                "count": cat_hits.get(cid, 0),
                "score": _round_score(weight if profile else weight / category_total),
            }
            for cid, weight in cat_ranked[:3]
        ]

        top_account = top_accounts[0] if top_accounts else None
        top_category = top_categories[0] if top_categories else None
        top_account_score = (
            acc_scores.get(str(top_account.get("id"))) if top_account else None
        )
        top_category_score = (
            cat_scores.get(str(top_category.get("id"))) if top_category else None
        )

        acc_conf = _confidence_from_weighted_votes(
            acc_ranked,
            total_weight=max(total_weight, 0.0001),
            field_score=top_account_score,
        )
        cat_conf = _confidence_from_weighted_votes(
            cat_ranked,
            total_weight=category_total,
            field_score=top_category_score,
        )
        if profile is not None and cat_conf == "high":
            cat_conf = "medium"
        confidence = _overall_confidence(acc_conf, cat_conf)

        tag_ranked = tag_counter.most_common()
        suggested_tags = [tag for tag, _weight in tag_ranked]
        tag_confidence = _confidence_from_weighted_votes(
            tag_ranked,
            total_weight=total_weight,
            field_score=tag_ranked[0][1] / total_weight if tag_ranked else None,
        )

        recent_matches = [
            {
                "transaction_id": item.tx.id,
                "budget_tag": extract_business_tag_from_stored(item.tx.tags),
                "description": (item.tx.description or "")[:120],
                "amount": str(item.tx.amount),
                "currency": item.tx.currency.upper(),
                "date": item.tx.date.isoformat(),
                "source_account_id": item.tx.source_account_id,
                "source_account": item.tx.source_account,
                "category_id": item.tx.category_id,
                "category_path": item.tx.category_path or item.tx.category,
                "score": _round_score(item.score),
                "matched_terms": list(item.matched_terms),
            }
            for item in candidates[:3]
        ]
        matched_terms = sorted(
            {term for item in candidates[:8] for term in item.matched_terms}
            | (set(profile.match.matched_terms) if profile else set())
        )[:8]

        summary = _build_reasoning_summary(
            match_count=match_count,
            top_account=top_account,
            top_category=top_category,
            confidence=confidence,
            top_category_confidence=cat_conf,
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
            "match_basis": match_basis,
            "top_accounts": top_accounts,
            "top_categories": top_categories,
            "suggested_tags": suggested_tags,
            "suggested_title": suggested_title,
            "title_confidence": title_confidence,
            "recent_matches": recent_matches,
            "matched_transaction_ids": record_ids,
            "description_signal": description[:500],
            "overall_score": _round_score(
                max(
                    (item.score for item in candidates),
                    default=profile.match.score if profile else None,
                )
            ),
            "matched_terms": matched_terms,
            "candidate_source": candidate_source,
            "tag_confidence": tag_confidence,
            **scope_fields,
        }
