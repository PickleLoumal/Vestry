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


def normalize_merchant_key(
    value: object,
    *,
    ignore_reference_tokens: bool = False,
) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    if ignore_reference_tokens:
        text = re.sub(r"\b(?:[a-f0-9]{8,}|\d{4,})\b", " ", text)
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def is_generic_merchant_key(value: str) -> bool:
    return value in GENERIC_MERCHANT_KEYS


__all__ = [
    "GENERIC_MERCHANT_KEYS",
    "is_generic_merchant_key",
    "normalize_merchant_key",
]
