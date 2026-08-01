"""Evidence extraction for immutable Dream consolidation snapshots."""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Any

from vestry.attribution.tool_evidence import EvidenceObservation

_MAX_CONTEXT_OBSERVATIONS = 120
_CENT = Decimal("0.01")
_CONTEXT_TEXT_FIELDS = frozenset(
    {
        "availability",
        "cash_flow_availability",
        "effective_month",
        "kind",
        "month",
        "name",
        "next_due_date",
        "primary_metric",
        "priority",
        "source_type",
        "status",
        "target_date",
        "title",
    }
)
_TECHNICAL_FIELDS = frozenset(
    {
        "content_hash",
        "document_hash",
        "id",
        "snapshot_id",
        "title_hash",
    }
)


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).replace(",", ""))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _entity_name(container: Any) -> str | None:
    if not isinstance(container, dict):
        return None
    for key in ("name", "title", "month"):
        value = str(container.get(key) or "").strip()
        if value:
            return value
    return None


def _currency_for(section_value: dict[str, Any], container: Any) -> str | None:
    candidates = []
    if isinstance(container, dict):
        candidates.extend(
            (container.get("currency"), container.get("reporting_currency"))
        )
    candidates.extend(
        (section_value.get("currency"), section_value.get("reporting_currency"))
    )
    for candidate in candidates:
        currency = str(candidate or "").strip().upper()
        if len(currency) == 3 and currency.isalpha():
            return currency
    return None


def _label(section_key: str, field: str, container: Any) -> str:
    section = section_key.replace("_", " ").title()
    metric = field.replace("_", " ").title()
    entity = _entity_name(container)
    return f"{entity} — {metric}" if entity else f"{section} — {metric}"


def _quantize(value: Decimal, quantum: Decimal) -> Decimal | None:
    try:
        return value.quantize(quantum, rounding=ROUND_HALF_EVEN)
    except InvalidOperation:
        # A finite Decimal may still exceed the active context's quantize
        # precision. Preserve its exact identity and let attribution abstain
        # from recording a rounded presentation instead of dropping the rest
        # of the snapshot.
        return None


def _display_currency_amount(amount: Decimal, currency: str) -> str:
    """Prefix ISO currency with thousand separators and cent precision."""

    quantized = _quantize(amount, _CENT)
    rendered = f"{quantized:,.2f}" if quantized is not None else str(amount)
    return f"{currency} {rendered}"


def _display_percent(value: Decimal) -> str:
    quantized = _quantize(value, _CENT)
    rendered = f"{quantized:.2f}" if quantized is not None else str(value)
    return f"{rendered}%"


def _display_compact_decimal(value: Decimal, *, places: int = 2) -> str:
    """Render ratios/months without float residue; drop trailing zeros."""

    quantum = Decimal("1").scaleb(-places)
    quantized = _quantize(value, quantum)
    if quantized is None:
        return str(value)
    if quantized == quantized.to_integral_value():
        return format(quantized.to_integral_value(), "f")
    text = f"{quantized:.{places}f}"
    return text.rstrip("0").rstrip(".")


def _display_count(value: Decimal) -> str:
    if value == value.to_integral_value():
        return format(value.to_integral_value(), "f")
    return _display_compact_decimal(value, places=2)


def _numeric_observation(
    *,
    section_key: str,
    section_value: dict[str, Any],
    field: str,
    value: Any,
    locator: str,
    container: Any,
    as_of: str,
    captured_at: str,
) -> EvidenceObservation | None:
    number = _decimal(value)
    if number is None:
        return None
    field_lower = field.casefold()
    currency = _currency_for(section_value, container)
    is_currency = currency is not None and (
        "amount" in field_lower
        or field_lower
        in {
            "average_expense",
            "average_income",
            "average_net",
            "installment_commitments",
            "liquid_assets",
            "net_worth",
            "total_assets",
            "total_liabilities",
        }
    )
    if is_currency:
        unit = "currency"
        display_value = _display_currency_amount(number, currency)
    elif "percent" in field_lower or field_lower.endswith("_pct"):
        unit = "%"
        display_value = _display_percent(number)
    elif (
        field_lower == "months"
        or field_lower.endswith("_months")
        or "ratio" in field_lower
        or field_lower == "liquidity_coverage"
    ):
        unit = (
            "ratio"
            if "ratio" in field_lower or field_lower == "liquidity_coverage"
            else "month"
        )
        display_value = _display_compact_decimal(number, places=2)
    elif (
        field_lower.endswith("_count")
        or field_lower
        in {"installments_paid", "installments_total", "remaining_payments"}
    ):
        unit = "count"
        display_value = _display_count(number)
    else:
        unit = "scalar"
        display_value = _display_compact_decimal(number, places=2)
    source_record_key = (
        str(container.get("id") or "").strip()
        if isinstance(container, dict)
        else ""
    )
    return EvidenceObservation(
        source="ledger",
        kind="ratio" if unit in {"%", "ratio"} else "metric",
        label=_label(section_key, field, container),
        display_value=display_value,
        locator=locator,
        numeric_value=number,
        unit=unit,
        currency=currency if is_currency else None,
        scope="dream_authoritative_context",
        captured_at=captured_at,
        temporal_scope=as_of,
        entity_scope=_entity_name(container),
        confidence=1.0,
        raw_fields=container if isinstance(container, dict) else None,
        metadata={
            "dream_section": section_key,
            "source_record_key": source_record_key or None,
            "raw_fields_binding": (
                "source_record" if isinstance(container, dict) else None
            ),
        },
    )


def _walk_context(
    *,
    section_key: str,
    section_value: dict[str, Any],
    value: Any,
    locator: str,
    container: Any,
    as_of: str,
    captured_at: str,
    sink: list[EvidenceObservation],
) -> None:
    if len(sink) >= _MAX_CONTEXT_OBSERVATIONS:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _walk_context(
                section_key=section_key,
                section_value=section_value,
                value=item,
                locator=f"{locator}.{key}",
                container=value,
                as_of=as_of,
                captured_at=captured_at,
                sink=sink,
            )
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _walk_context(
                section_key=section_key,
                section_value=section_value,
                value=item,
                locator=f"{locator}.{index}",
                container=item,
                as_of=as_of,
                captured_at=captured_at,
                sink=sink,
            )
        return

    field = locator.rsplit(".", 1)[-1]
    if field in _TECHNICAL_FIELDS:
        return
    numeric = _numeric_observation(
        section_key=section_key,
        section_value=section_value,
        field=field,
        value=value,
        locator=locator,
        container=container,
        as_of=as_of,
        captured_at=captured_at,
    )
    if numeric is not None:
        sink.append(numeric)
        return
    if isinstance(value, bool) or (
        isinstance(value, str) and field in _CONTEXT_TEXT_FIELDS and value.strip()
    ):
        display_value = (
            "Yes" if value is True else "No" if value is False else str(value).strip()
        )
        sink.append(
            EvidenceObservation(
                source="ledger",
                kind="context",
                label=_label(section_key, field, container),
                display_value=display_value,
                locator=locator,
                scope="dream_authoritative_context",
                captured_at=captured_at,
                temporal_scope=as_of,
                entity_scope=_entity_name(container),
                confidence=1.0,
                metadata={"dream_section": section_key},
            )
        )


def extract_dream_snapshot_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Expose snapshot facts to Vestry's normal citation/source-snapshot chain."""

    observations = [
        EvidenceObservation(
            source="user",
            kind="context",
            label="Current Dream profile snapshot",
            display_value="Dream profile snapshot",
            locator="snapshot_id",
            scope="dream_profile",
            confidence=1.0,
            metadata={
                "snapshot_id": payload.get("snapshot_id"),
                "context_fingerprint": payload.get("context_fingerprint"),
            },
        )
    ]
    context = payload.get("context")
    sections = context.get("sections") if isinstance(context, dict) else None
    if not isinstance(sections, dict):
        return observations
    for section_key, raw_section in sections.items():
        if not isinstance(raw_section, dict):
            continue
        as_of = str(raw_section.get("as_of") or context.get("as_of") or "").strip()
        captured_at = str(
            raw_section.get("observed_at") or context.get("observed_at") or ""
        ).strip()
        if raw_section.get("availability") != "available":
            observations.append(
                EvidenceObservation(
                    source="ledger",
                    kind="context",
                    label=f"{section_key.replace('_', ' ').title()} availability",
                    display_value="Unavailable",
                    locator=f"context.sections.{section_key}.availability",
                    scope="dream_authoritative_context",
                    captured_at=captured_at or None,
                    temporal_scope=as_of or None,
                    confidence=1.0,
                )
            )
            continue
        section_value = raw_section.get("value")
        if not isinstance(section_value, dict):
            continue
        _walk_context(
            section_key=section_key,
            section_value=section_value,
            value=section_value,
            locator=f"context.sections.{section_key}.value",
            container=section_value,
            as_of=as_of,
            captured_at=captured_at,
            sink=observations,
        )
    return observations


__all__ = ["extract_dream_snapshot_evidence"]
