"""Shared ISO 4217 currency code helpers.

The frontend imports the JSON catalog directly; backend validation reads the
same checked-in file so account and reporting-currency choices stay aligned.
"""

from __future__ import annotations

import json
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path


_CATALOG_PATH = Path(__file__).resolve().parents[2] / "frontend/src/shared/currency-codes.json"

# ISO 4217 minor-unit exceptions. Codes not listed use the standard two units.
_ZERO_MINOR_UNIT_CODES = frozenset(
    {
        "BIF",
        "CLP",
        "DJF",
        "GNF",
        "ISK",
        "JPY",
        "KMF",
        "KRW",
        "PYG",
        "RWF",
        "UGX",
        "UYI",
        "VND",
        "VUV",
        "XAF",
        "XOF",
        "XPF",
    }
)
_THREE_MINOR_UNIT_CODES = frozenset(
    {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}
)
_FOUR_MINOR_UNIT_CODES = frozenset({"CLF", "UYW"})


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


def currency_minor_units(value: str) -> int:
    code = normalize_currency_code(value)
    if code in _ZERO_MINOR_UNIT_CODES:
        return 0
    if code in _THREE_MINOR_UNIT_CODES:
        return 3
    if code in _FOUR_MINOR_UNIT_CODES:
        return 4
    return 2


def currency_quantum(value: str) -> Decimal:
    return Decimal(1).scaleb(-currency_minor_units(value))


def validate_currency_amount_precision(amount: Decimal, currency: str) -> Decimal:
    value = Decimal(amount)
    if not value.is_finite():
        raise ValueError("Money amount must be finite")
    quantum = currency_quantum(currency)
    try:
        rounded = value.quantize(quantum)
    except InvalidOperation as exc:
        raise ValueError("Money amount is outside the supported range") from exc
    if rounded != value:
        raise ValueError(
            f"{normalize_currency_code(currency)} supports "
            f"{currency_minor_units(currency)} minor units"
        )
    return value


def quantize_currency_amount(amount: Decimal, currency: str) -> Decimal:
    value = Decimal(amount)
    if not value.is_finite():
        raise ValueError("Money amount must be finite")
    return value.quantize(currency_quantum(currency), rounding=ROUND_HALF_UP)
