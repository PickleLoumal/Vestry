"""
Data loading for QuantAgent: fetch Firefly transactions and hydrate into Beancount entries.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from beancount.loader import load_string

from vestry.beancount_adapter import firefly_to_beancount_text
from vestry.firefly_client import fetch_transactions


def hydrate_ledger(limit: int, max_pages: int) -> Tuple[List[Any], Dict[str, Any], int]:
    """
    Fetch transactions from Firefly, convert to Beancount entries.

    Returns:
        entries: Beancount entries
        options_map: Beancount options
        tx_count: number of transactions fetched
    """
    txs = fetch_transactions(limit=limit, max_pages=max_pages)
    bc_text = firefly_to_beancount_text(txs)
    entries, errors, options_map = load_string(bc_text)
    if errors:
        raise RuntimeError(f"Beancount parse errors: {[str(e) for e in errors]}")
    return entries, options_map, len(txs)
