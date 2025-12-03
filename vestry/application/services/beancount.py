"""
Beancount Service.

Handles beancount ledger hydration and query operations.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vestry.domain.interfaces import IBeancountRepository, ITransactionRepository


class BeancountService:
    """
    Service for Beancount operations.

    Handles transaction hydration, caching, and BQL queries.
    """

    def __init__(
        self,
        transaction_repo: ITransactionRepository,
        beancount_repo: IBeancountRepository,
        cache_ttl_seconds: int = 120,
    ) -> None:
        """
        Initialize BeancountService.

        Args:
            transaction_repo: Repository for fetching transactions.
            beancount_repo: Repository for beancount operations.
            cache_ttl_seconds: TTL for cached beancount text.
        """
        self._transaction_repo = transaction_repo
        self._beancount_repo = beancount_repo
        self._cache_ttl = cache_ttl_seconds
        self._cache: dict[tuple[int, int], dict[str, Any]] = {}

    async def hydrate(
        self,
        limit: int = 500,
        max_pages: int = 20,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """
        Fetch transactions and convert to Beancount format.

        Args:
            limit: Maximum records per page.
            max_pages: Maximum pages to fetch.
            use_cache: Whether to use cached result if available.

        Returns:
            Dictionary with beancount text and metadata.
        """
        cache_key = (limit, max_pages)
        now = time.time()

        # Check cache
        if use_cache and cache_key in self._cache:
            entry = self._cache[cache_key]
            if now - entry["ts"] < self._cache_ttl:
                return entry["value"]

        # Fetch transactions
        transactions = await self._transaction_repo.get_all(
            limit=limit, max_pages=max_pages
        )

        # Convert to beancount
        bc_text = await self._beancount_repo.get_entries_text(transactions)

        payload = {
            "text": bc_text,
            "transactions": len(transactions),
            "generated_at": datetime.now(timezone.utc),
            "source": {"limit": limit, "max_pages": max_pages},
        }

        # Update cache
        self._cache[cache_key] = {"ts": now, "value": payload}

        return payload

    async def query(
        self,
        bql: str,
        limit: int = 500,
        max_pages: int = 20,
        use_cache: bool = True,
    ) -> tuple[list[str], list[list[str]]]:
        """
        Execute a BQL query against hydrated transactions.

        Args:
            bql: The BQL query string.
            limit: Maximum records per page for hydration.
            max_pages: Maximum pages for hydration.
            use_cache: Whether to use cached beancount text.

        Returns:
            Tuple of (headers, rows).

        Raises:
            ValueError: If beancount parsing fails.
        """
        bc_data = await self.hydrate(
            limit=limit, max_pages=max_pages, use_cache=use_cache
        )

        headers, rows = await self._beancount_repo.query(
            bql=bql, ledger_text=bc_data["text"]
        )

        return headers, rows

    def clear_cache(self) -> None:
        """Clear the internal cache."""
        self._cache.clear()

