"""Exact visible-quantity parsing for attribution leak detection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

_CURRENCY = (
    r"HKD|USD|CNY|RMB|EUR|GBP|JPY|INR|SGD|TWD|AUD|CAD|HK\$|US\$|"
    r"[$¥€£₹]|港元|港幣|港币|人民币|人民幣|美元|美金|日元|日圓"
)
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_SUFFIX = r"%|months?|years?|days?|weeks?|个月|個月|年|天|周|週"
_VISIBLE_QUANTITY_RE = re.compile(
    rf"(?<![\w.])(?P<currency>(?:{_CURRENCY}))?\s*"
    rf"(?P<number>{_NUMBER})\s*(?P<suffix>(?:{_SUFFIX}))?",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ParsedVisibleQuantity:
    surface: str
    decimal_value: Decimal
    unit: str | None
    start: int
    end: int


def parse_visible_quantities(text: str) -> tuple[ParsedVisibleQuantity, ...]:
    quantities: list[ParsedVisibleQuantity] = []
    for match in _VISIBLE_QUANTITY_RE.finditer(text):
        surface = match.group(0).strip()
        if not surface:
            continue
        try:
            value = Decimal(match.group("number").replace(",", ""))
        except InvalidOperation:
            continue
        currency = match.group("currency")
        suffix = match.group("suffix")
        unit = currency.upper() if currency else suffix.lower() if suffix else None
        leading = len(match.group(0)) - len(match.group(0).lstrip())
        trailing = len(match.group(0)) - len(match.group(0).rstrip())
        quantities.append(
            ParsedVisibleQuantity(
                surface=surface,
                decimal_value=value,
                unit=unit,
                start=match.start() + leading,
                end=match.end() - trailing,
            )
        )
    return tuple(quantities)


__all__ = ["ParsedVisibleQuantity", "parse_visible_quantities"]
