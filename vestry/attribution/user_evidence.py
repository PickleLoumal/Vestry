"""Canonical evidence extraction for quantities supplied in the user query."""

from __future__ import annotations

import hashlib

from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.quantity_parser import (
    normalize_visible_unit,
    parse_visible_quantities,
)

_CURRENCY_UNITS = frozenset(
    {"HKD", "USD", "CNY", "EUR", "GBP", "JPY", "INR", "SGD", "TWD", "AUD", "CAD"}
)
_DURATION_UNITS = frozenset({"day", "week", "month", "year"})


def text_quantity_evidence(
    text: str,
    *,
    input_kind: str,
    source_title: str,
    locator_prefix: str,
) -> tuple[EvidenceDraft, ...]:
    """Extract immutable user-owned quantities from one authoritative text source."""

    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    revision = f"sha256:{content_hash}"
    drafts: list[EvidenceDraft] = []
    seen: set[tuple[object, str | None]] = set()
    for quantity in parse_visible_quantities(text):
        unit = normalize_visible_unit(quantity.unit)
        identity = (quantity.decimal_value, unit)
        if identity in seen:
            continue
        seen.add(identity)
        start_byte = len(text[: quantity.start].encode("utf-8"))
        end_byte = len(text[: quantity.end].encode("utf-8"))
        drafts.append(
            EvidenceDraft(
                source="user",
                kind="fact",
                label=(
                    _user_quantity_label(unit)
                    if input_kind == "user_query"
                    else _document_quantity_label(unit, source_title=source_title)
                ),
                display_value=quantity.surface,
                quantity=_canonical_user_quantity(
                    value=quantity.decimal_value,
                    unit=unit,
                ),
                source_revision=revision,
                locator=f"{locator_prefix}/{start_byte}:{end_byte}",
                confidence=1.0,
                metadata={
                    "input_kind": input_kind,
                    "source_title": source_title,
                    "source_content_hash": content_hash,
                    "source_quote": quantity.surface,
                    "source_start_byte": start_byte,
                    "source_end_byte": end_byte,
                },
            )
        )
    return tuple(drafts)


def user_quantity_evidence(query: str) -> tuple[EvidenceDraft, ...]:
    """Extract one immutable evidence item per quantity in the current query."""

    return text_quantity_evidence(
        query,
        input_kind="user_query",
        source_title="User query",
        locator_prefix="/user-query/bytes",
    )


def _canonical_user_quantity(*, value, unit: str | None) -> CanonicalQuantity:
    if unit in _CURRENCY_UNITS:
        return CanonicalQuantity(
            decimal_value=value,
            dimension="currency",
            canonical_unit=unit,
            currency=unit,
        )
    if unit == "percent":
        return CanonicalQuantity(
            decimal_value=value,
            dimension="percentage",
            canonical_unit="percent",
        )
    if unit in _DURATION_UNITS:
        return CanonicalQuantity(
            decimal_value=value,
            dimension="duration",
            canonical_unit=unit,
        )
    return CanonicalQuantity(
        decimal_value=value,
        dimension="scalar",
        canonical_unit=unit or "scalar",
    )


def _user_quantity_label(unit: str | None) -> str:
    if unit in _CURRENCY_UNITS:
        return "User-provided amount"
    if unit == "percent":
        return "User-provided percentage"
    if unit in _DURATION_UNITS:
        return "User-provided duration"
    return "User-provided quantity"


def _document_quantity_label(unit: str | None, *, source_title: str) -> str:
    if unit in _CURRENCY_UNITS:
        kind = "amount"
    elif unit == "percent":
        kind = "percentage"
    elif unit in _DURATION_UNITS:
        kind = "duration"
    else:
        kind = "quantity"
    return f"{source_title} {kind}"


__all__ = ["text_quantity_evidence", "user_quantity_evidence"]
