"""
Data loading for QuantAgent: fetch Firefly transactions and hydrate into Beancount entries.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from vestry.infrastructure.repositories.beancount import BeancountRepository
from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository

if TYPE_CHECKING:
    from beancount.core.data import Directive

# Type aliases for Beancount types
BeancountEntries = list["Directive"]
BeancountOptions = dict[str, str | list[str]]


async def hydrate_ledger(
    limit: int, max_pages: int
) -> tuple[BeancountEntries, BeancountOptions, int]:
    """
    Fetch transactions from Firefly, convert to Beancount entries.

    Returns:
        entries: Beancount entries
        options_map: Beancount options
        tx_count: number of transactions fetched
    """
    # Fetch transactions using new repository
    firefly_repo = FireflyTransactionRepository()
    transactions = await firefly_repo.get_all(limit=limit, max_pages=max_pages)

    # Convert to Beancount entries using new repository
    beancount_repo = BeancountRepository()
    entries, options_map = await beancount_repo.get_entries(transactions)

    return entries, options_map, len(transactions)
