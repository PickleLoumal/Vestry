"""Literal quantity indexing and immutable provenance for user text."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping

from vestry.attribution.contracts import (
    CanonicalQuantity,
    EvidenceDraft,
)
from vestry.attribution.financial_evidence import format_currency as _format_currency
from vestry.attribution.quantity_parser import (
    normalize_visible_unit,
    parse_visible_quantities,
)
from vestry.attribution.scope import (
    canonical_scope_payload,
    scope_payload_with_fingerprint,
)
from vestry.ledger.currencies import is_supported_currency

_DURATION_UNITS = frozenset({"day", "week", "month", "quarter", "year"})
_PERCENT_UNITS = frozenset({"percent", "percentage_point"})


def text_quantity_evidence(
    text: str,
    *,
    input_kind: str,
    source_title: str,
    locator_prefix: str,
    reporting_currency: str | None = None,
    reporting_ledger_id: str | None = None,
) -> tuple[EvidenceDraft, ...]:
    """Index literal quantities; interpretation belongs to the author model."""

    normalized_reporting_currency = _normalize_reporting_currency(reporting_currency)
    normalized_reporting_ledger_id = _normalize_reporting_ledger_id(reporting_ledger_id)
    quantities = parse_visible_quantities(text)
    if not quantities:
        return ()
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    revision = f"sha256:{content_hash}"
    drafts: list[EvidenceDraft] = []
    for quantity in quantities:
        unit = normalize_visible_unit(quantity.unit)
        quantity_start_byte = len(text[: quantity.start].encode("utf-8"))
        quantity_end_byte = len(text[: quantity.end].encode("utf-8"))
        source_quote = quantity.surface
        source_start_byte = quantity_start_byte
        source_end_byte = quantity_end_byte
        scope_metadata = _user_financial_scope_metadata(
            input_kind=input_kind,
            unit=unit,
            reporting_currency=normalized_reporting_currency,
            reporting_ledger_id=normalized_reporting_ledger_id,
        )
        drafts.append(
            EvidenceDraft(
                source="user",
                kind="fact",
                label=(
                    _user_quantity_label(unit)
                    if input_kind == "user_query"
                    else _document_quantity_label(unit, source_title=source_title)
                ),
                display_value=(
                    _format_currency(quantity.decimal_value, unit)
                    if _is_currency_unit(unit)
                    else quantity.surface
                ),
                quantity=_canonical_user_quantity(
                    value=quantity.decimal_value,
                    unit=unit,
                ),
                source_revision=revision,
                locator=(f"{locator_prefix}/{quantity_start_byte}:{quantity_end_byte}"),
                confidence=1.0,
                metadata={
                    "input_kind": input_kind,
                    "source_title": source_title,
                    "source_content_hash": content_hash,
                    "source_text_hash": content_hash,
                    "source_text_locator": (
                        f"{locator_prefix.removesuffix('/bytes')}/text"
                    ),
                    "source_quote": source_quote,
                    "source_start_byte": source_start_byte,
                    "source_end_byte": source_end_byte,
                    **scope_metadata,
                },
            )
        )
    return tuple(drafts)


def user_quantity_evidence(
    query: str,
    *,
    reporting_currency: str | None = None,
    reporting_ledger_id: str | None = None,
) -> tuple[EvidenceDraft, ...]:
    """Extract one immutable evidence item per quantity in the current query."""

    return text_quantity_evidence(
        query,
        input_kind="user_query",
        source_title="User query",
        locator_prefix="/user-query/bytes",
        reporting_currency=reporting_currency,
        reporting_ledger_id=reporting_ledger_id,
    )


def user_query_source_payload(
    query: str, *, content_hash: str | None = None
) -> dict[str, object]:
    """Build the canonical source payload shared by capture and replay.

    Quantity locators address exact UTF-8 byte slices while the complete query
    remains available to the author model for interpreting the numeric span.
    """

    return text_quantity_source_payload(
        query,
        kind="user_query",
        container_path=("user-query",),
        content_hash=content_hash,
    )


def text_quantity_source_payload(
    text: str,
    *,
    kind: str,
    container_path: tuple[str, ...],
    container_metadata: Mapping[str, object] | None = None,
    content_hash: str | None = None,
) -> dict[str, object]:
    """Build the one canonical payload shape addressed by text quantity locators."""

    if not container_path:
        raise ValueError("text quantity source container_path cannot be empty")
    encoded = text.encode("utf-8")
    byte_slices: dict[str, str] = {}
    for quantity in parse_visible_quantities(text):
        start = len(text[: quantity.start].encode("utf-8"))
        end = len(text[: quantity.end].encode("utf-8"))
        byte_slices[f"{start}:{end}"] = encoded[start:end].decode("utf-8")
    container: dict[str, object] = {
        **dict(container_metadata or {}),
        "text": text,
        "text_sha256": content_hash or hashlib.sha256(encoded).hexdigest(),
        "bytes": byte_slices,
    }
    nested: dict[str, object] = container
    for segment in reversed(container_path):
        nested = {segment: nested}
    return {"schema_version": 1, "kind": kind, **nested}


def _normalize_reporting_currency(currency: str | None) -> str | None:
    if currency is None:
        return None
    normalized = currency.strip().upper()
    if re.fullmatch(r"[A-Z]{3}", normalized) is None:
        raise ValueError("reporting_currency must be a three-letter ISO code")
    return normalized


def _normalize_reporting_ledger_id(ledger_id: str | None) -> str | None:
    if ledger_id is None:
        return None
    return ledger_id.strip() or None


def _is_currency_unit(unit: str | None) -> bool:
    return is_supported_currency(unit)


def _user_financial_scope_metadata(
    *,
    input_kind: str,
    unit: str | None,
    reporting_currency: str | None,
    reporting_ledger_id: str | None,
) -> dict[str, object]:
    """Bind current-query money to its selected ledger without inventing a period."""

    if (
        input_kind != "user_query"
        or not _is_currency_unit(unit)
        or reporting_ledger_id is None
    ):
        return {}
    scope_payload: dict[str, object] = {
        "scope_kind": "user_input",
        "ledger_id": reporting_ledger_id,
        "entity_scope": f"ledger:{reporting_ledger_id}",
        "input_currency": unit,
    }
    if reporting_currency is not None:
        scope_payload["reporting_currency"] = reporting_currency
    scope = scope_payload_with_fingerprint(scope_payload)
    return {
        "scope_kind": "user_input",
        "scope_payload": canonical_scope_payload(scope),
        "scope_fingerprint": scope["scope_fingerprint"],
        "ledger_id": reporting_ledger_id,
    }


def _canonical_user_quantity(
    *,
    value,
    unit: str | None,
) -> CanonicalQuantity:
    if _is_currency_unit(unit):
        assert unit is not None
        return CanonicalQuantity(
            decimal_value=value,
            dimension="currency",
            canonical_unit=unit,
            currency=unit,
        )
    if unit in _PERCENT_UNITS:
        return CanonicalQuantity(
            decimal_value=value,
            dimension="percentage",
            canonical_unit=unit,
        )
    if unit in _DURATION_UNITS:
        return CanonicalQuantity(
            decimal_value=value,
            dimension="duration",
            canonical_unit=unit,
        )
    if unit in {"count", "ratio"}:
        return CanonicalQuantity(
            decimal_value=value,
            dimension=unit,
            canonical_unit=unit,
        )
    return CanonicalQuantity(
        decimal_value=value,
        dimension="scalar",
        canonical_unit=unit or "scalar",
    )


def _user_quantity_label(unit: str | None) -> str:
    if _is_currency_unit(unit):
        return "User-provided amount"
    if unit in _PERCENT_UNITS:
        return "User-provided percentage"
    if unit in _DURATION_UNITS:
        return "User-provided duration"
    return "User-provided quantity"


def _document_quantity_label(unit: str | None, *, source_title: str) -> str:
    if _is_currency_unit(unit):
        kind = "amount"
    elif unit in _PERCENT_UNITS:
        kind = "percentage"
    elif unit in _DURATION_UNITS:
        kind = "duration"
    else:
        kind = "quantity"
    return f"{source_title} {kind}"


__all__ = [
    "text_quantity_evidence",
    "text_quantity_source_payload",
    "user_quantity_evidence",
    "user_query_source_payload",
]
