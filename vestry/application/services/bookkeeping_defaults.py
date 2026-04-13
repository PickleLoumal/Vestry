"""
Deterministic bookkeeping defaults from recent similar ledger rows.

Used by chat agent via ``bookkeeping_suggest_defaults`` before ``propose_transaction``.
Mirrors ``HabitService`` matching heuristics but returns ranked evidence for the model.
"""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal
from typing import Any

from vestry.application.services.habit import (
    _coerce_amount,
    _extract_numeric_tokens,
    _normalize_tag_set,
    _tag_overlap,
    _top_tags_from_matches,
    _transaction_matches_description_signal,
)
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.repositories.transaction import LedgerTransactionRepository

_BOOKKEEPING_LEAD = re.compile(
    r"^\s*(?:记账|记一笔|bookkeeping)\s*[:\uFF1A]?\s*",
    re.IGNORECASE,
)


def _strip_bookkeeping_prefix(raw: str) -> str:
    s = (raw or "").strip()
    s = _BOOKKEEPING_LEAD.sub("", s)
    return s.strip()


def _extract_keywords(description: str) -> list[str]:
    if not description:
        return []
    return re.findall(r"[a-zA-Z\u4e00-\u9fff]{2,}", description.lower())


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
            "Description keywords found no similar rows, so the match fell back to same-amount "
            f"history. Account {account_name} is a soft default ({top_account_confidence});"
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
            f"category {label} ({top_category['count']} hits, {top_category_confidence})"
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
    ) -> dict[str, Any]:
        description = _strip_bookkeeping_prefix(query)
        scope = ledger_id or "all"
        repo = LedgerTransactionRepository(ledger_id=scope)
        recent = await repo.get_all(limit=200, max_pages=1)

        if transaction_type in ("expense", "income", "transfer"):
            tt_filter = {
                "expense": TransactionType.EXPENSE,
                "income": TransactionType.INCOME,
                "transfer": TransactionType.TRANSFER,
            }[transaction_type]
            recent = [tx for tx in recent if tx.transaction_type == tt_filter]

        amount_dec = _coerce_amount(amount)
        tags_set = _normalize_tag_set(tags)
        keywords = _extract_keywords(description)
        num_tokens = _extract_numeric_tokens(description)
        has_desc_signal = bool(keywords) or bool(num_tokens)
        match_basis = "none"

        matches: list[Transaction]
        if has_desc_signal:
            description_matches = [
                tx
                for tx in recent
                if _transaction_matches_description_signal(
                    tx,
                    keywords=keywords,
                    num_tokens=num_tokens,
                )
            ]
            matches = description_matches
            if matches:
                match_basis = "description"
            if not matches and amount_dec is not None:
                matches = [tx for tx in recent if tx.amount == amount_dec]
                if matches:
                    match_basis = "amount_only_fallback"
            if not matches:
                return self._empty_result()
        else:
            if amount_dec is None and not tags_set:
                return self._empty_result()
            matches = list(recent)
            if amount_dec is not None:
                matches = [tx for tx in matches if tx.amount == amount_dec]
                if matches:
                    match_basis = "amount_only"
            if tags_set:
                tag_hits = [tx for tx in matches if _tag_overlap(tx.tags, tags_set)]
                if tag_hits:
                    matches = tag_hits
                    if match_basis == "none":
                        match_basis = "tags_only"
            if not matches:
                return self._empty_result()

        if (
            has_desc_signal
            and amount_dec is not None
            and match_basis != "amount_only_fallback"
        ):
            exact_amt = [tx for tx in matches if tx.amount == amount_dec]
            if exact_amt:
                matches = exact_amt
                if match_basis == "description":
                    match_basis = "description_and_amount"

        if tags_set:
            tag_hits = [tx for tx in matches if _tag_overlap(tx.tags, tags_set)]
            if tag_hits:
                matches = tag_hits

        if not matches:
            return self._empty_result()

        match_count = len(matches)

        acc_counter: Counter[str] = Counter()
        acc_names: dict[str, str] = {}
        for tx in matches:
            aid = (tx.source_account_id or "").strip()
            if not aid:
                continue
            acc_counter[aid] += 1
            acc_names.setdefault(aid, (tx.source_account or aid).strip() or aid)

        cat_counter: Counter[str] = Counter()
        cat_meta: dict[str, dict[str, str]] = {}
        for tx in matches:
            cid = (tx.category_id or "").strip()
            if cid:
                cat_counter[cid] += 1
                if cid not in cat_meta:
                    cat_meta[cid] = {
                        "name": (tx.category_name or "").strip(),
                        "path": (tx.category_path or tx.category or "").strip(),
                    }

        acc_ranked = acc_counter.most_common()
        cat_ranked = cat_counter.most_common()

        top_accounts = [
            {
                "id": aid,
                "name": acc_names.get(aid, aid),
                "count": n,
            }
            for aid, n in acc_ranked[:3]
        ]
        top_categories = [
            {
                "id": cid,
                "name": cat_meta.get(cid, {}).get("name", ""),
                "path": cat_meta.get(cid, {}).get("path", ""),
                "count": n,
            }
            for cid, n in cat_ranked[:3]
        ]

        top_account = top_accounts[0] if top_accounts else None
        top_category = top_categories[0] if top_categories else None

        if not top_account and not top_category:
            recent = [
                {
                    "description": (tx.description or "")[:120],
                    "amount": str(tx.amount),
                    "currency": tx.currency,
                    "date": tx.date.isoformat(),
                }
                for tx in sorted(
                    matches,
                    key=lambda t: (t.date, t.created_at or t.date),
                    reverse=True,
                )[:3]
            ]
            return {
                "summary": (
                    f"Found {match_count} loosely matched rows but no account/category "
                    "metadata; ask the user to confirm the account/category."
                ),
                "confidence": "none",
                "top_account_confidence": "none",
                "top_category_confidence": "none",
                "match_count": match_count,
                "match_basis": match_basis,
                "top_account": None,
                "top_category": None,
                "top_accounts": [],
                "top_categories": [],
                "suggested_tags": _top_tags_from_matches(matches, limit=8),
                "recent_matches": recent,
                "description_signal": description[:500],
            }

        acc_conf = _confidence_from_counts(acc_ranked, match_count)
        cat_conf = (
            _confidence_from_counts(cat_ranked, match_count) if cat_ranked else "none"
        )
        if match_basis == "amount_only_fallback":
            acc_conf = _cap_confidence(acc_conf, "medium")
            cat_conf = _cap_confidence(cat_conf, "low")
            confidence = "low" if top_account or top_category else "none"
        elif acc_conf == "none" and cat_conf != "none":
            confidence = cat_conf
        elif cat_conf == "none" and acc_conf != "none":
            confidence = acc_conf
        elif acc_conf == "low" or cat_conf == "low":
            confidence = "low"
        elif acc_conf == "high" and (
            not cat_ranked or cat_conf in ("high", "medium", "none")
        ):
            confidence = (
                "high" if cat_conf in ("high", "none", "medium") else "medium"
            )
        else:
            confidence = "medium"

        suggested_tags = _top_tags_from_matches(matches, limit=8)

        sorted_recent = sorted(
            matches,
            key=lambda t: (t.date, t.created_at or t.date),
            reverse=True,
        )[:3]
        recent_matches = [
            {
                "description": (tx.description or "")[:120],
                "amount": str(tx.amount),
                "currency": tx.currency,
                "date": tx.date.isoformat(),
                "source_account_id": tx.source_account_id,
                "source_account": tx.source_account,
                "category_id": tx.category_id,
                "category_path": tx.category_path or tx.category,
            }
            for tx in sorted_recent
        ]

        summary = _build_reasoning_summary(
            match_count=match_count,
            top_account=top_account,
            top_category=top_category,
            confidence=confidence,
            top_account_confidence=acc_conf,
            top_category_confidence=cat_conf,
            match_basis=match_basis,
        )

        return {
            "summary": summary,
            "confidence": confidence,
            "top_account_confidence": acc_conf,
            "top_category_confidence": cat_conf,
            "match_count": match_count,
            "match_basis": match_basis,
            "top_account": top_account,
            "top_category": top_category,
            "top_accounts": top_accounts,
            "top_categories": top_categories,
            "suggested_tags": suggested_tags,
            "recent_matches": recent_matches,
            "description_signal": description[:500],
        }

    @staticmethod
    def _empty_result() -> dict[str, Any]:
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
            "recent_matches": [],
            "description_signal": "",
        }
