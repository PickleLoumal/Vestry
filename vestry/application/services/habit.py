"""
Habit inference service for transaction booking defaults.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from vestry.domain.entities.transaction import Transaction
from vestry.ledger.repositories.transaction import LedgerTransactionRepository


@dataclass(slots=True)
class HabitDefaults:
    """Suggested defaults inferred from historical transactions."""

    ledger_id: str | None = None
    ledger_name: str | None = None
    account_name: str | None = None
    category_name: str | None = None
    tags: list[str] = field(default_factory=list)


def _coerce_amount(value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    try:
        s = str(value).strip()
        if not s:
            return None
        return Decimal(s)
    except Exception:
        return None


def _normalize_tag_set(tags: list[str] | None) -> frozenset[str]:
    if not tags:
        return frozenset()
    out: set[str] = set()
    for t in tags:
        if t is None:
            continue
        n = str(t).strip().lower()
        if n:
            out.add(n)
    return frozenset(out)


def _extract_numeric_tokens(text: str) -> frozenset[Decimal]:
    """Decimal tokens as written in description (e.g. 35 / 120.5)."""
    if not text:
        return frozenset()
    tokens: set[Decimal] = set()
    for raw in re.findall(r"\d+(?:\.\d+)?", text):
        try:
            tokens.add(Decimal(raw))
        except Exception:
            continue
    return frozenset(tokens)


def _tag_overlap(tx_tags: list[str], wanted: frozenset[str]) -> bool:
    if not wanted:
        return True
    tx_set = _normalize_tag_set(list(tx_tags))
    return bool(tx_set & wanted)


def _top_tags_from_matches(matches: list[Transaction], *, limit: int = 8) -> list[str]:
    """Most frequent tag literals on matched rows (preserve first-seen spelling)."""
    counter: Counter[str] = Counter()
    spelling: dict[str, str] = {}
    for tx in matches:
        for raw in tx.tags or []:
            s = str(raw).strip()
            if not s:
                continue
            key = s.lower()
            counter[key] += 1
            spelling.setdefault(key, s)
    if not counter:
        return []
    return [spelling[k] for k, _ in counter.most_common(limit)]


def _transaction_matches_description_signal(
    tx: Transaction,
    *,
    keywords: list[str],
    num_tokens: frozenset[Decimal],
) -> bool:
    """Description match: keywords and/or shared numeric tokens (AND if both exist)."""
    desc_lower = (tx.description or "").lower()
    has_kw = bool(keywords)
    has_num = bool(num_tokens)
    if not has_kw and not has_num:
        return True
    kw_ok = any(kw in desc_lower for kw in keywords) if has_kw else True
    tx_nums = _extract_numeric_tokens(tx.description or "")
    amount_ok = tx.amount in num_tokens if has_num and tx.amount is not None else False
    num_ok = bool(tx_nums & num_tokens) or amount_ok if has_num else True
    if has_kw and has_num:
        return kw_ok and num_ok
    if has_kw:
        return kw_ok
    return num_ok


class HabitService:
    """Derive likely ledger/account/category defaults from history."""

    def _extract_keywords(self, description: str) -> list[str]:
        if not description:
            return []
        return re.findall(r"[a-zA-Z\u4e00-\u9fff]{2,}", description.lower())

    async def get_defaults(
        self,
        description: str,
        ledger_id: str | None = None,
        *,
        amount: Decimal | str | float | int | None = None,
        tags: list[str] | None = None,
    ) -> HabitDefaults:
        scope = ledger_id or "all"
        repo = LedgerTransactionRepository(ledger_id=scope)
        recent = await repo.get_all(limit=200, max_pages=1)

        amount_dec = _coerce_amount(amount)
        tags_set = _normalize_tag_set(tags)
        keywords = self._extract_keywords(description)
        num_tokens = _extract_numeric_tokens(description)
        has_desc_signal = bool(keywords) or bool(num_tokens)

        matches: list[Transaction]
        if has_desc_signal:
            matches = [
                tx
                for tx in recent
                if _transaction_matches_description_signal(
                    tx,
                    keywords=keywords,
                    num_tokens=num_tokens,
                )
            ]
            if not matches and amount_dec is not None:
                matches = [tx for tx in recent if tx.amount == amount_dec]
            if not matches:
                return HabitDefaults(ledger_id=ledger_id)
        else:
            if amount_dec is None and not tags_set:
                return HabitDefaults(ledger_id=ledger_id)
            matches = list(recent)
            if amount_dec is not None:
                matches = [tx for tx in matches if tx.amount == amount_dec]
            if tags_set:
                tag_hits = [tx for tx in matches if _tag_overlap(tx.tags, tags_set)]
                if tag_hits:
                    matches = tag_hits
            if not matches:
                return HabitDefaults(ledger_id=ledger_id)

        if has_desc_signal and amount_dec is not None:
            exact_amt = [tx for tx in matches if tx.amount == amount_dec]
            if exact_amt:
                matches = exact_amt

        if tags_set:
            tag_hits = [tx for tx in matches if _tag_overlap(tx.tags, tags_set)]
            if tag_hits:
                matches = tag_hits

        if not matches:
            return HabitDefaults(ledger_id=ledger_id)

        accounts = Counter(tx.source_account for tx in matches if tx.source_account)
        categories = Counter(tx.category for tx in matches if tx.category)

        top_ledger_id = ledger_id
        if not top_ledger_id:
            ledgers = Counter(tx.ledger_id for tx in matches if tx.ledger_id)
            if ledgers:
                top_ledger_id = ledgers.most_common(1)[0][0]

        ledger_name = None
        if top_ledger_id:
            repo_all = LedgerTransactionRepository(ledger_id="all")
            all_ledgers = await repo_all.get_all_ledgers()
            ledger = next(
                (item for item in all_ledgers if item.get("id") == top_ledger_id),
                None,
            )
            if ledger:
                ledger_name = ledger.get("name")

        habit_tags = _top_tags_from_matches(matches)

        return HabitDefaults(
            ledger_id=top_ledger_id,
            ledger_name=ledger_name,
            account_name=accounts.most_common(1)[0][0] if accounts else None,
            category_name=categories.most_common(1)[0][0] if categories else None,
            tags=habit_tags,
        )
