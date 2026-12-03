"""Tool-output adapter for canonical attribution evidence.

Tool-specific extractors identify semantic values and their structured locators.
This module owns the one-way conversion into the strict attribution contract;
numeric identity is always represented by ``Decimal``.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import (
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from vestry.attribution.contracts import (
    AttributionModel,
    CanonicalLiteral,
    CanonicalQuantity,
    DateBucketDerivationDraft,
    DecimalExpressionDerivationDraft,
    DistinctValueDerivationDraft,
    DomainFunctionDerivationDraft,
    EvidenceAuthorityClass,
    EvidenceDerivationInput,
    EvidenceDraft,
    EvidenceHandle,
    EvidenceItem,
    EvidenceSource,
    LiteralExtremumDerivationDraft,
    PeriodEquivalentDerivationDraft,
    QuantityPresentationTransform,
    QuantitySemanticKey,
    QuantitySemanticRole,
    StructuredValue,
    TextSimilarityDerivationDraft,
)
from vestry.attribution.quantity_parser import (
    normalize_visible_unit,
    parse_visible_quantities,
)
from vestry.attribution.scope import FrozenScope, ScopePool

_CURRENCY_UNITS = frozenset({"currency", "money"})
_DURATION_UNITS = {
    "month": "month",
    "months": "month",
    "year": "year",
    "years": "year",
    "day": "day",
    "days": "day",
    "week": "week",
    "weeks": "week",
    "quarter": "quarter",
    "quarters": "quarter",
}
_PERCENT_UNITS = frozenset({"%", "pct", "percent", "percentage"})
_COUNT_UNITS = frozenset({"count", "items", "transactions"})
_SHARE_UNITS = frozenset({"share", "shares"})
_NON_SOURCE_RESULT_KEYS = frozenset(
    {
        "_artifacts",
        "_answer_submitted",
        "claim_constraints",
        "evidence",
        "summary",
        "summary_text",
        "tool_name",
    }
)


def _decimal_from_raw(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise InvalidOperation
    if isinstance(value, Mapping):
        for key in ("amount", "value", "decimal_value"):
            if key in value:
                return _decimal_from_raw(value[key])
        raise InvalidOperation
    try:
        candidate = Decimal(str(value))
    except InvalidOperation:
        if not isinstance(value, str):
            raise
        quantities = parse_visible_quantities(value)
        if len(quantities) != 1:
            raise
        candidate = quantities[0].decimal_value
    if not candidate.is_finite():
        raise InvalidOperation
    return candidate


def source_value_matches(raw_value: Any, item: EvidenceDraft | EvidenceItem) -> bool:
    if item.structured is not None:
        return canonical_tool_value(raw_value) == item.structured
    if item.literal is not None:
        if item.literal.datatype == "null":
            return raw_value is None
        if item.literal.datatype == "datetime":
            try:
                candidate = datetime.fromisoformat(str(raw_value)).isoformat()
            except ValueError:
                return False
            return candidate == item.literal.lexical_value
        if isinstance(raw_value, bool):
            candidate = "true" if raw_value else "false"
        else:
            candidate = str(raw_value)
        return candidate == item.literal.lexical_value
    if item.quantity is None:
        if isinstance(raw_value, bool):
            expected = "yes" if raw_value else "no"
        else:
            expected = str(raw_value).strip().casefold()
        return expected == item.display_value.strip().casefold()
    try:
        raw_decimal = _decimal_from_raw(raw_value)
        return raw_decimal == item.quantity.decimal_value
    except (InvalidOperation, TypeError, ValueError):
        return False


class MaterializedToolEvidence(AttributionModel):
    """One model-visible handle paired with its canonical evidence record."""

    model_ref: str = Field(pattern=r"^v[1-9][0-9]*$")
    locator: str | None = Field(default=None, min_length=1)
    handle: EvidenceHandle
    item: EvidenceItem


class VerifiableDerivationObservation(AttributionModel):
    """Machine-readable derivation emitted only when every input is localizable.

    A prose calculation description is deliberately not a derivation contract.
    The runtime may promote an observation to ``EvidenceDraft.kind='calculation'``
    only when this record is complete and can later be bound to concrete input
    evidence IDs.
    """

    expression: str = Field(min_length=1)
    evaluator_version: Literal["decimal-expression-v1"] = "decimal-expression-v1"
    inputs: tuple[EvidenceDerivationInput, ...]
    precision: int = Field(default=28, ge=1)
    rounding_mode: str = Field(default="ROUND_HALF_EVEN", min_length=1)


class UnresolvedDerivationObservation(AttributionModel):
    """Exact expression whose inputs are not yet attributable evidence."""

    expression: str = Field(min_length=1)
    evaluator_version: str = Field(min_length=1)
    input_names: tuple[str, ...] = ()
    unresolved_reason: Literal["input_evidence_not_materialized"] = (
        "input_evidence_not_materialized"
    )


class EvidenceObservation(AttributionModel):
    """Strict tool-engine observation before run-scoped evidence materialization."""

    source: EvidenceSource
    source_revision: str | None = Field(default=None, min_length=1)
    kind: Literal[
        "metric",
        "price",
        "context",
        "ratio",
        "derived",
        "simulation",
        "observation",
    ]
    label: str = Field(min_length=1)
    display_value: str
    locator: str = Field(min_length=1)
    numeric_value: Decimal | None = None
    literal: CanonicalLiteral | None = None
    structured: StructuredValue | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    unit: str | None = None
    currency: str | None = None
    scope: str | None = None
    api_endpoint: str | None = None
    raw_fields: Any | None = None
    url: str | None = None
    calculation_method: str | None = None
    group: str | None = None
    captured_at: str | None = None
    query_timestamp: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, Any] | None = None
    temporal_scope: str | None = None
    entity_scope: str | None = None
    aggregation: str | None = None
    scenario_id: str | None = None
    per_unit: str | None = None
    measure: str | None = None
    metric_id: str | None = None
    entity_id: str | None = None
    period_id: str | None = None
    source_authority: EvidenceAuthorityClass | None = None
    semantic_role: QuantitySemanticRole = "observation"
    allowed_display_quantums: tuple[Decimal, ...] = ()
    derivation: (
        VerifiableDerivationObservation
        | DateBucketDerivationDraft
        | TextSimilarityDerivationDraft
        | PeriodEquivalentDerivationDraft
        | LiteralExtremumDerivationDraft
        | DomainFunctionDerivationDraft
        | DistinctValueDerivationDraft
        | None
    ) = None
    unresolved_derivation: UnresolvedDerivationObservation | None = None

    @field_serializer("numeric_value", when_used="json")
    def serialize_numeric_value(self, value: Decimal | None) -> str | None:
        return format(value, "f") if value is not None else None

    @field_serializer("allowed_display_quantums", when_used="json")
    def serialize_allowed_display_quantums(
        self,
        values: tuple[Decimal, ...],
    ) -> tuple[str, ...]:
        return tuple(format(value, "f") for value in values)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        normalized = value.strip().upper() if value is not None else ""
        return normalized or None

    @model_validator(mode="after")
    def validate_observation(self) -> EvidenceObservation:
        if self.numeric_value is not None and not self.numeric_value.is_finite():
            raise ValueError("numeric_value must be finite")
        if (
            sum(
                value is not None
                for value in (self.numeric_value, self.literal, self.structured)
            )
            > 1
        ):
            raise ValueError("evidence observation owns one canonical value type")
        if (
            self.literal is not None
            and self.display_value != self.literal.lexical_value
        ):
            raise ValueError(
                "literal observation display_value must equal canonical lexical_value"
            )
        normalized_currency = self.currency.upper() if self.currency else None
        if self.unit == "currency" and (
            normalized_currency is None or len(normalized_currency) != 3
        ):
            raise ValueError("currency observations require an ISO currency code")
        if self.derivation is not None and self.kind not in {
            "derived",
            "simulation",
            "observation",
        }:
            raise ValueError("derivation is only valid for computed observations")
        if self.derivation is not None and self.unresolved_derivation is not None:
            raise ValueError("derivation cannot be both resolved and unresolved")
        if any(
            not quantum.is_finite() or quantum <= 0
            for quantum in self.allowed_display_quantums
        ):
            raise ValueError(
                "allowed_display_quantums must contain finite positive Decimals"
            )
        return self


def materialize_observations(
    values: Iterable[Mapping[str, Any]],
) -> list[EvidenceObservation]:
    """Validate extractor output before it crosses the engine boundary."""

    return [EvidenceObservation.model_validate(value) for value in values]


def source_revision_for_tool_result(
    *, tool_name: str, payload: Mapping[str, Any]
) -> str:
    """Return a deterministic revision when the upstream source omits one."""

    explicit = payload.get("source_revision") or payload.get("revision")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    return f"sha256:{tool_result_payload_hash(tool_name=tool_name, payload=payload)}"


def canonical_tool_result_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return the stable, model-independent source payload used for proofs.

    Presentation-only fields and materialized evidence handles are excluded
    from the result envelope. Nested fields retain their domain meaning; for
    example, ``query_scope.tool_name`` is part of the proof identity and must
    survive snapshot capture. This makes the digest identical before and after
    runtime enrichment without erasing canonical source fields.
    """

    return canonical_tool_value(
        {
            key: value
            for key, value in payload.items()
            if key not in _NON_SOURCE_RESULT_KEYS
        },
        scope_pool=ScopePool(),
    )


def tool_result_payload_hash(*, tool_name: str, payload: Mapping[str, Any]) -> str:
    """Hash one canonical tool result with its tool contract identity."""

    return canonical_tool_result_hash(
        tool_name=tool_name, payload=canonical_tool_result_payload(payload)
    )


def canonical_tool_result_hash(*, tool_name: str, payload: dict[str, Any]) -> str:
    """Seal an already normalized source payload without normalizing it again."""

    if payload.get("protocol") == "vql/1":
        from vestry.vql.observation_storage import observation_records

        # The proof identity covers logical facts, not their physical encoding.
        # This retains the original JSON digest across the columnar migration
        # without rewriting historical evidence IDs or answer graph references.
        payload = {**payload, "observations": observation_records(payload)}
    canonical = json.dumps(
        {
            "tool_name": tool_name,
            "payload": payload,
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


@dataclass(frozen=True, slots=True)
class ToolResultContent:
    """Run-owned source, captured once before evidence/presentation enrichment.

    The canonical payload is owned by this record. Consumers read it; wire and
    durable decoders independently verify their input rather than accepting a
    producer-supplied digest as a trusted content record.
    """

    tool_name: str
    payload: dict[str, Any]
    payload_hash: str

    @property
    def source_revision(self) -> str:
        explicit = self.payload.get("source_revision") or self.payload.get("revision")
        return (
            explicit.strip()
            if isinstance(explicit, str) and explicit.strip()
            else f"sha256:{self.payload_hash}"
        )

    @classmethod
    def capture(cls, tool_name: str, payload: Mapping[str, Any]) -> ToolResultContent:
        canonical = canonical_tool_result_payload(payload)
        return cls(
            tool_name=tool_name,
            payload=canonical,
            payload_hash=canonical_tool_result_hash(
                tool_name=tool_name, payload=canonical
            ),
        )


def observation_to_evidence(
    value: EvidenceObservation,
    *,
    source_revision: str,
    source_override: str | None = None,
    scope_pool: ScopePool | None = None,
) -> EvidenceDraft:
    """Convert one extractor value into a strict, provenance-bearing draft."""

    locator = value.locator

    source = source_override or value.source
    # A computed value becomes calculation evidence only when the extractor
    # supplies a complete machine-readable recipe. AttributionRun still owns
    # the decisive locator -> immutable evidence ID resolution.
    kind = (
        "calculation"
        if value.derivation is not None
        else (
            "observation"
            if source == "calc"
            or value.kind in {"ratio", "derived", "simulation", "observation"}
            else "fact"
        )
    )

    label = value.label
    display_value = value.display_value

    quantity = _canonical_quantity(value)
    presentations = _presentation_transforms(
        quantity,
        display_value,
        allowed_quantums=value.allowed_display_quantums,
    )
    metadata: dict[str, Any] = {}
    nested_metadata = value.metadata
    if isinstance(nested_metadata, Mapping):
        metadata.update(
            canonical_tool_value(nested_metadata, scope_pool=scope_pool or ScopePool())
        )
    if value.kind == "simulation":
        # Evidence kind describes the proof (observation or calculation), not
        # whether the financial value was observed. Preserve the producer's
        # scenario basis across that projection.
        metadata["value_kind"] = "simulation"
    if quantity is None and value.unit is not None:
        # Validity and numeric type are independent. A NULL has no finite
        # CanonicalQuantity but keeps the producer's type for source reuse.
        metadata["quantity_type"] = {
            name: getattr(value, name)
            for name in ("unit", "currency", "per_unit", "measure")
            if getattr(value, name) is not None
        }
    metadata.update(
        {
            key: canonical_tool_value(item)
            for key, item in {
                "scope": value.scope,
                "api_endpoint": value.api_endpoint,
                "raw_fields": value.raw_fields,
                "url": value.url,
                "calculation_method": value.calculation_method,
                "group": value.group,
                "unresolved_derivation": (
                    value.unresolved_derivation.model_dump(mode="json")
                    if value.unresolved_derivation is not None
                    else None
                ),
            }.items()
            if item not in (None, "", [], {})
        }
    )

    captured_at = value.captured_at or value.query_timestamp
    confidence = value.confidence
    if isinstance(
        value.derivation,
        (
            DateBucketDerivationDraft,
            TextSimilarityDerivationDraft,
            PeriodEquivalentDerivationDraft,
            LiteralExtremumDerivationDraft,
            DomainFunctionDerivationDraft,
            DistinctValueDerivationDraft,
        ),
    ):
        derivation = value.derivation
    elif value.derivation is not None:
        derivation = DecimalExpressionDerivationDraft(
            expression=value.derivation.expression,
            inputs=value.derivation.inputs,
            precision=value.derivation.precision,
            rounding_mode=value.derivation.rounding_mode,
        )
    else:
        derivation = None
    return EvidenceDraft(
        source=source,
        kind=kind,
        label=label,
        display_value=display_value,
        quantity=quantity,
        literal=value.literal,
        structured=value.structured,
        source_revision=value.source_revision or source_revision,
        locator=locator,
        captured_at=str(captured_at) if captured_at not in (None, "") else None,
        confidence=float(confidence) if confidence is not None else None,
        source_authority=value.source_authority,
        presentations=presentations,
        metadata=metadata,
        derivation=derivation,
    )


def observations_to_evidence(
    values: Iterable[EvidenceObservation],
    *,
    source_revision: str,
    source_override: str | None = None,
) -> tuple[EvidenceDraft, ...]:
    scope_pool = ScopePool()
    return tuple(
        observation_to_evidence(
            value,
            source_revision=source_revision,
            source_override=source_override,
            scope_pool=scope_pool,
        )
        for value in values
    )


def _presentation_transforms(
    quantity: CanonicalQuantity | None,
    display_value: str,
    *,
    allowed_quantums: tuple[Decimal, ...],
) -> tuple[QuantityPresentationTransform, ...]:
    """Materialize only producer-authorized deterministic display values.

    The canonical Decimal is never rewritten to the rendered precision.  A
    presentation is admissible only when the recorded operation recomputes its
    visible Decimal exactly; arbitrary epsilon or nearest-value matching is not
    represented by this contract.
    """
    if quantity is None:
        return ()
    parsed = parse_visible_quantities(display_value)
    if len(parsed) != 1:
        return ()
    visible = parsed[0]
    displayed = visible.decimal_value
    operation = "identity"
    quantum = visible.granularity
    rounding_mode: Literal["ROUND_HALF_EVEN", "ROUND_HALF_UP"] = (
        "ROUND_HALF_UP" if quantity.dimension == "currency" else "ROUND_HALF_EVEN"
    )
    rounding = ROUND_HALF_UP if rounding_mode == "ROUND_HALF_UP" else ROUND_HALF_EVEN
    if displayed != quantity.decimal_value:
        operation = "quantize"
        try:
            rendered = quantity.decimal_value.quantize(
                quantum,
                rounding=rounding,
            )
        except InvalidOperation:
            return ()
        if rendered != displayed:
            return ()

    presentations: list[QuantityPresentationTransform] = [
        _presentation_transform(
            transform_id="pt_0",
            quantity=quantity,
            display_decimal=displayed,
            operation=operation,
            quantum=quantum,
            notation_scale=visible.scale,
            rounding_mode=rounding_mode,
        )
    ]
    seen = {(displayed, quantity.canonical_unit)}
    for allowed_quantum in allowed_quantums:
        try:
            alternative = quantity.decimal_value.quantize(
                allowed_quantum,
                rounding=rounding,
            )
        except InvalidOperation:
            continue
        identity = (alternative, quantity.canonical_unit)
        if identity in seen:
            continue
        seen.add(identity)
        presentations.append(
            _presentation_transform(
                transform_id=f"pt_{len(presentations)}",
                quantity=quantity,
                display_decimal=alternative,
                operation=(
                    "identity" if alternative == quantity.decimal_value else "quantize"
                ),
                quantum=allowed_quantum,
                notation_scale=Decimal("1"),
                rounding_mode=rounding_mode,
            )
        )
    return tuple(presentations)


def _presentation_transform(
    *,
    transform_id: str,
    quantity: CanonicalQuantity,
    display_decimal: Decimal,
    operation: Literal["identity", "quantize"],
    quantum: Decimal,
    notation_scale: Decimal,
    rounding_mode: Literal["ROUND_HALF_EVEN", "ROUND_HALF_UP"],
) -> QuantityPresentationTransform:
    # The ordinal is local to one evidence item's authorized display values.
    return QuantityPresentationTransform(
        transform_id=transform_id,
        operation=operation,
        display_decimal=display_decimal,
        canonical_unit=quantity.canonical_unit,
        quantum=quantum,
        rounding_mode=rounding_mode,
        notation_scale=notation_scale,
    )


def observation_identity(value: EvidenceObservation) -> dict[str, str | None]:
    """Resolve producer-owned coordinates before consuming a quantity.

    Source scopes provide defaults only for observations, never for formulas.
    Capture and evidence publication share this owner so transformations do not
    consume an unscoped value that acquires a different identity at publication.
    """
    metadata = value.metadata
    metadata_map = metadata if isinstance(metadata, Mapping) else {}
    raw_scope_payload = metadata_map.get("scope_payload")
    scope_payload = raw_scope_payload if isinstance(raw_scope_payload, Mapping) else {}
    # A measured input owns its period. The surrounding calculation may combine
    # a closing position with interval flows; its window is not a second period
    # identity for that input.
    temporal_scope = (
        value.temporal_scope
        or value.period_id
        or metadata_map.get("temporal_scope")
        or metadata_map.get("period_id")
        or metadata_map.get("period")
        or metadata_map.get("period_end_date")
        or (
            _temporal_scope_from_query_scope(scope_payload)
            if value.derivation is None
            else None
        )
    )
    # Resolve the measured subject once. Related account/category IDs and storage
    # record keys are not declarations of that subject. A formula's source ledger
    # identifies ownership, not the subject of its result.
    entity_scope = (
        value.entity_scope
        or metadata_map.get("entity_scope")
        or value.entity_id
        or metadata_map.get("entity_id")
        or (
            (
                scope_payload.get("entity_scope")
                or (
                    f"ledger:{scope_payload['ledger_id']}"
                    if scope_payload.get("ledger_id") not in (None, "")
                    else None
                )
            )
            if value.derivation is None
            else None
        )
    )
    aggregation = value.aggregation or metadata_map.get("aggregation")
    scenario_id = value.scenario_id or metadata_map.get("scenario_id")
    return {
        name: str(item) if item not in (None, "") else None
        for name, item in {
            "temporal_scope": temporal_scope,
            "entity_scope": entity_scope,
            "aggregation": aggregation,
            "scenario_id": scenario_id,
        }.items()
    }


def _canonical_quantity(value: EvidenceObservation) -> CanonicalQuantity | None:
    raw_number = value.numeric_value
    if raw_number is None:
        return None
    decimal_value = _to_decimal(raw_number)
    unit = normalize_visible_unit(value.unit) or ""
    currency = str(value.currency or "").strip().upper() or None

    if unit in _CURRENCY_UNITS or currency is not None:
        if currency is None:
            raise ValueError("currency evidence requires an ISO currency code")
        dimension = "currency"
        canonical_unit = currency
    elif unit in _DURATION_UNITS:
        dimension = "duration"
        canonical_unit = _DURATION_UNITS[unit]
    elif unit in _PERCENT_UNITS or unit == "percentage_point":
        dimension = "percentage"
        canonical_unit = unit if unit == "percentage_point" else "percent"
    elif unit in _COUNT_UNITS:
        dimension = "count"
        canonical_unit = "count"
    elif unit in _SHARE_UNITS:
        dimension = "shares"
        canonical_unit = "share"
    elif unit in {"ratio", "multiple", "x"}:
        dimension = "ratio"
        canonical_unit = unit or "ratio"
    elif unit in {"rate", "bps", "basis_points"}:
        dimension = "rate"
        canonical_unit = unit
    else:
        dimension = "scalar"
        canonical_unit = normalize_visible_unit(unit) or "1"

    metadata_map = value.metadata or {}
    identity = observation_identity(value)
    temporal_scope = identity["temporal_scope"]
    entity_scope = identity["entity_scope"]
    aggregation = identity["aggregation"]
    scenario_id = identity["scenario_id"]
    semantic_key = _semantic_quantity_key(
        value,
        metadata=metadata_map,
        canonical_unit=canonical_unit,
        temporal_scope=temporal_scope,
        entity_scope=entity_scope,
        aggregation=aggregation,
        scenario_id=scenario_id,
    )

    return CanonicalQuantity(
        decimal_value=decimal_value,
        dimension=dimension,
        canonical_unit=canonical_unit,
        semantic_role=value.semantic_role,
        currency=currency,
        per_unit=value.per_unit,
        measure=value.measure,
        entity_scope=entity_scope,
        temporal_scope=temporal_scope,
        aggregation=aggregation,
        scenario_id=scenario_id,
        semantic_key=semantic_key,
    )


def _semantic_quantity_key(
    value: EvidenceObservation,
    *,
    metadata: Mapping[str, Any],
    canonical_unit: str,
    temporal_scope: object,
    entity_scope: object,
    aggregation: object,
    scenario_id: object,
) -> QuantitySemanticKey | None:
    metric_id = (
        value.metric_id
        or value.measure
        or metadata.get("metric_id")
        or metadata.get("metric_type")
    )
    if metric_id in (None, ""):
        return None
    return QuantitySemanticKey(
        metric_id=str(metric_id),
        entity_id=str(entity_scope) if entity_scope not in (None, "") else None,
        period_id=str(temporal_scope) if temporal_scope not in (None, "") else None,
        aggregation=(str(aggregation) if aggregation not in (None, "") else None),
        scenario_id=(str(scenario_id) if scenario_id not in (None, "") else None),
        canonical_unit=canonical_unit,
    )


def _temporal_scope_from_query_scope(scope: Mapping[str, Any]) -> str | None:
    start = scope.get("start_date") or scope.get("horizon_start")
    end = scope.get("end_date") or scope.get("horizon_end")
    if start not in (None, "") and end not in (None, ""):
        return f"{start}/{end}"
    for key in ("as_of", "period", "month", "date"):
        value = scope.get(key)
        if value not in (None, ""):
            return str(value)
    return str(end or start) if (end or start) not in (None, "") else None


def _to_decimal(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("boolean is not a canonical quantity")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("canonical quantity must be finite")
    try:
        decimal_value = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"invalid canonical quantity: {value!r}") from exc
    if not decimal_value.is_finite():
        raise ValueError("canonical quantity must be finite")
    return decimal_value


def canonical_tool_value(value: Any, *, scope_pool: ScopePool | None = None) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if scope_pool is not None and isinstance(value, FrozenScope):
        return scope_pool.normalize(value, canonical_tool_value)
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            normalized = canonical_tool_value(item, scope_pool=scope_pool)
            if (
                scope_pool is not None
                and str(key) == "scope_payload"
                and isinstance(normalized, dict)
            ):
                normalized = scope_pool.intern(normalized)
            result[str(key)] = normalized
        return result
    if isinstance(value, (list, tuple)):
        return [canonical_tool_value(item, scope_pool=scope_pool) for item in value]
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("tool result cannot contain non-finite numbers")
        return format(Decimal(str(value)), "f")
    return str(value)


__all__ = [
    "EvidenceObservation",
    "MaterializedToolEvidence",
    "UnresolvedDerivationObservation",
    "VerifiableDerivationObservation",
    "canonical_tool_result_payload",
    "canonical_tool_value",
    "materialize_observations",
    "observation_to_evidence",
    "observations_to_evidence",
    "source_revision_for_tool_result",
    "tool_result_payload_hash",
]
