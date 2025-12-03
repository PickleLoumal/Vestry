"""
Hydrate Firefly data into Beancount entries in-memory and run a sample BQL query.

Usage:
  python -m vestry.hydrate_and_query
"""
from __future__ import annotations

import asyncio
import sys

from beancount.query import query

from vestry.infrastructure.repositories.beancount import BeancountRepository
from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository


def run_sample_query(entries, options_map) -> None:
    q = "SELECT account, sum(position) WHERE account ~ '^Expenses' GROUP BY account"
    rtypes, rrows = query.run_query(entries, options_map, q)
    if not rrows:
        print("[vestry] Query returned no rows (check if ledger has expenses).")
        return
    print("[vestry] Expense summary:")
    for row in rrows:
        account, balance = row
        print(f"  {account:40} {balance}")


async def main() -> None:
    # Fetch transactions using new repository
    firefly_repo = FireflyTransactionRepository()
    transactions = await firefly_repo.get_all(limit=100, max_pages=200)
    
    if not transactions:
        print("[vestry] No transactions fetched from Firefly.")
        sys.exit(0)

    # Convert to Beancount entries using new repository
    beancount_repo = BeancountRepository()
    entries, options_map = await beancount_repo.get_entries(transactions)

    print(f"[vestry] Loaded {len(entries)} entries from Firefly.")
    run_sample_query(entries, options_map)


if __name__ == "__main__":
    asyncio.run(main())
