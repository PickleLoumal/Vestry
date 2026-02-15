"""
Habit inference service for transaction booking defaults.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import re

from vestry.ledger.repositories.transaction import LedgerTransactionRepository


@dataclass(slots=True)
class HabitDefaults:
    """Suggested defaults inferred from historical transactions."""

    ledger_id: str | None = None
    ledger_name: str | None = None
    account_name: str | None = None
    category_name: str | None = None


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
    ) -> HabitDefaults:
        scope = ledger_id or "all"
        repo = LedgerTransactionRepository(ledger_id=scope)
        recent = await repo.get_all(limit=200, max_pages=1)

        keywords = self._extract_keywords(description)
        if not keywords:
            return HabitDefaults(ledger_id=ledger_id)

        matches = [
            tx
            for tx in recent
            if any(keyword in (tx.description or "").lower() for keyword in keywords)
        ]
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
            all_ledgers = await LedgerTransactionRepository(ledger_id="all").get_all_ledgers()
            ledger = next((item for item in all_ledgers if item.get("id") == top_ledger_id), None)
            if ledger:
                ledger_name = ledger.get("name")

        return HabitDefaults(
            ledger_id=top_ledger_id,
            ledger_name=ledger_name,
            account_name=accounts.most_common(1)[0][0] if accounts else None,
            category_name=categories.most_common(1)[0][0] if categories else None,
        )
