"""Shared ISO 4217 currency code helpers.

The frontend imports the JSON catalog directly; backend validation reads the
same checked-in file so account and reporting-currency choices stay aligned.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path


_CATALOG_PATH = Path(__file__).resolve().parents[2] / "frontend/src/shared/currency-codes.json"


@lru_cache(maxsize=1)
def supported_currency_codes() -> frozenset[str]:
    with _CATALOG_PATH.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)
    return frozenset(str(code).upper() for code in raw)


def is_supported_currency(value: str | None) -> bool:
    if not isinstance(value, str):
        return False
    return value.strip().upper() in supported_currency_codes()


def normalize_currency_code(value: str) -> str:
    normalized = value.strip().upper()
    if len(normalized) != 3 or not normalized.isalpha():
        raise ValueError("Currency code must be a 3-letter ISO 4217 code")
    if normalized not in supported_currency_codes():
        raise ValueError(f"Unsupported currency code: {normalized}")
    return normalized
