"""Transport-safe exact quantities, independent of source and assertion identity."""

from __future__ import annotations

from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_serializer,
    field_validator,
    model_validator,
)


class _QuantityModel(BaseModel):
    model_config = ConfigDict(
        strict=True, frozen=True, validate_assignment=True, extra="forbid"
    )


QuantityDimension = Literal[
    "currency",
    "duration",
    "percentage",
    "ratio",
    "rate",
    "count",
    "scalar",
    "shares",
]
QuantityPresentationOperation = Literal["identity", "quantize"]
QuantityPresentationRounding = Literal[
    "ROUND_HALF_EVEN",
    "ROUND_HALF_UP",
    "ROUND_DOWN",
]
QuantitySemanticRole = Literal[
    "observation",
    "goal_threshold",
    "policy_threshold",
    "formula_constant",
    "conversion_factor",
]
QUANTITY_SEMANTIC_ROLES: frozenset[QuantitySemanticRole] = frozenset(
    {
        "observation",
        "goal_threshold",
        "policy_threshold",
        "formula_constant",
        "conversion_factor",
    }
)
_PRESENTATION_ROUNDING_MODES = {
    "ROUND_HALF_EVEN": ROUND_HALF_EVEN,
    "ROUND_HALF_UP": ROUND_HALF_UP,
    "ROUND_DOWN": ROUND_DOWN,
}


class QuantitySemanticKey(_QuantityModel):
    """Producer-owned semantic identity, independent from source provenance."""

    metric_id: str = Field(min_length=1)
    entity_id: str | None = Field(default=None, min_length=1)
    period_id: str | None = Field(default=None, min_length=1)
    aggregation: str | None = Field(default=None, min_length=1)
    scenario_id: str | None = Field(default=None, min_length=1)
    canonical_unit: str = Field(min_length=1)


class QuantityPresentationTransform(_QuantityModel):
    """One deterministic visible representation of an exact canonical value."""

    transform_id: str = Field(min_length=1)
    operation: QuantityPresentationOperation
    display_decimal: Decimal
    canonical_unit: str = Field(min_length=1)
    quantum: Decimal
    rounding_mode: QuantityPresentationRounding = "ROUND_HALF_EVEN"
    notation_scale: Decimal = Decimal("1")

    @field_serializer(
        "display_decimal",
        "quantum",
        "notation_scale",
        when_used="json",
    )
    def serialize_decimal(self, value: Decimal) -> str:
        return format(value, "f")

    @model_validator(mode="after")
    def validate_transform(self) -> QuantityPresentationTransform:
        if not self.display_decimal.is_finite():
            raise ValueError("presentation display_decimal must be finite")
        if not self.quantum.is_finite() or self.quantum <= 0:
            raise ValueError("presentation quantum must be finite and positive")
        if not self.notation_scale.is_finite() or self.notation_scale <= 0:
            raise ValueError("presentation notation_scale must be finite and positive")
        return self


class CanonicalQuantity(_QuantityModel):
    """Exact quantity identity used for validation and derivation.

    ``decimal_value`` is deliberately a strict ``Decimal`` and serializes as a
    decimal string. Binary floats are never accepted as canonical identity.
    """

    decimal_value: Decimal
    dimension: QuantityDimension
    canonical_unit: str = Field(min_length=1)
    currency: str | None = Field(
        default=None, min_length=3, max_length=3, validate_default=True
    )
    per_unit: str | None = Field(default=None, min_length=1)
    measure: str | None = Field(default=None, min_length=1)
    entity_scope: str | None = Field(default=None, min_length=1)
    temporal_scope: str | None = Field(default=None, min_length=1)
    aggregation: str | None = Field(default=None, min_length=1)
    scenario_id: str | None = Field(default=None, min_length=1)
    semantic_key: QuantitySemanticKey | None = None
    semantic_role: QuantitySemanticRole = "observation"

    @field_serializer("decimal_value", when_used="json")
    def serialize_decimal_value(self, value: Decimal) -> str:
        return format(value, "f")

    @field_validator("decimal_value")
    @classmethod
    def validate_finite_decimal(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("decimal_value must be finite")
        return value

    @field_validator("currency")
    @classmethod
    def validate_quantity_identity(
        cls, value: str | None, info: ValidationInfo
    ) -> str | None:
        # These fields precede currency. Validate their relationship when the
        # quantity is created/decoded, not each time a parent reuses the record.
        dimension = info.data.get("dimension")
        normalized_currency = value.upper() if value else None
        if dimension == "currency" and normalized_currency is None:
            raise ValueError("currency quantities require an ISO currency code")
        if value is not None and value != normalized_currency:
            raise ValueError("currency must use uppercase ISO notation")
        if dimension != "currency" and value is not None:
            raise ValueError("currency is only valid for currency quantities")
        if (
            dimension == "currency"
            and info.data.get("canonical_unit") != normalized_currency
        ):
            raise ValueError("currency canonical_unit must equal the ISO currency code")
        return value

    @field_validator("semantic_key")
    @classmethod
    def validate_semantic_key_unit(
        cls, value: QuantitySemanticKey | None, info: ValidationInfo
    ) -> QuantitySemanticKey | None:
        if value is not None and value.canonical_unit != info.data.get(
            "canonical_unit"
        ):
            raise ValueError(
                "semantic_key canonical_unit must equal quantity canonical_unit"
            )
        return value


def validate_quantity_presentations(
    *,
    quantity: CanonicalQuantity | None,
    presentations: tuple[QuantityPresentationTransform, ...],
) -> None:
    if presentations and quantity is None:
        raise ValueError("quantity presentations require a canonical quantity")
    if quantity is None:
        return
    transform_ids: set[str] = set()
    display_identities: set[tuple[Decimal, str]] = set()
    for presentation in presentations:
        if presentation.transform_id in transform_ids:
            raise ValueError("quantity presentations contain duplicate transform IDs")
        transform_ids.add(presentation.transform_id)
        if presentation.canonical_unit != quantity.canonical_unit:
            raise ValueError(
                "presentation canonical_unit must equal quantity canonical_unit"
            )
        if presentation.operation == "identity":
            expected = quantity.decimal_value
        else:
            expected = quantity.decimal_value.quantize(
                presentation.quantum,
                rounding=_PRESENTATION_ROUNDING_MODES[presentation.rounding_mode],
            )
        if expected != presentation.display_decimal:
            raise ValueError(
                "presentation transform does not reproduce its display_decimal"
            )
        display_identity = (
            presentation.display_decimal,
            presentation.canonical_unit,
        )
        if display_identity in display_identities:
            raise ValueError(
                "quantity presentations contain duplicate display identities"
            )
        display_identities.add(display_identity)
