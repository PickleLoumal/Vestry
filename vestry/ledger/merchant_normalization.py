"""Canonical merchant identity shared by imports and ledger analytics."""

from __future__ import annotations

import re
import unicodedata

GENERIC_MERCHANT_KEYS = frozenset(
    {
        "card payment",
        "expense",
        "payment",
        "purchase",
        "transaction",
        "付款",
        "消费",
        "消費",
        "支出",
    }
)


def normalize_merchant_key(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def is_generic_merchant_key(value: str) -> bool:
    return value in GENERIC_MERCHANT_KEYS


__all__ = [
    "GENERIC_MERCHANT_KEYS",
    "is_generic_merchant_key",
    "normalize_merchant_key",
]
