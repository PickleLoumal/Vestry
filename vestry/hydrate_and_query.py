"""
Hydrate Firefly data into Beancount entries in-memory and run a sample BQL query.

Usage:
  python -m vestry.hydrate_and_query
"""
from __future__ import annotations

import sys

from beancount.loader import load_string
from beancount.query import query

from vestry.beancount_adapter import firefly_to_beancount_text
from vestry.firefly_client import fetch_transactions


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


def main() -> None:
    transactions = fetch_transactions(limit=100, max_pages=200)
    if not transactions:
        print("[vestry] No transactions fetched from Firefly.")
        sys.exit(0)

    beancount_text = firefly_to_beancount_text(transactions)
    entries, errors, options_map = load_string(beancount_text)

    if errors:
        print("[vestry] Beancount parse errors:")
        for err in errors:
            print(f"  {err}")
        sys.exit(1)

    print(f"[vestry] Loaded {len(entries)} entries from Firefly.")
    run_sample_query(entries, options_map)


if __name__ == "__main__":
    main()
