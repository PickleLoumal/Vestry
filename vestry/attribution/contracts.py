"""Core, transport-safe contracts for claim-to-evidence attribution."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Annotated, Any, Literal
from urllib.parse import quote

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationInfo,
    field_serializer,
    field_validator,
    model_validator,
)

from vestry.canonical_json import canonical_json_hash

ATTRIBUTION_MODEL_CONFIG = ConfigDict(
    strict=True,
    frozen=True,
    validate_assignment=True,
    extra="forbid",
)

DETERMINISTIC_FORMULA_TOOL_NAME = "deterministic_formula_resolver"
AUTHORING_RECORD_METADATA_KEY = "authoring_record"


class AttributionModel(BaseModel):
    model_config = ATTRIBUTION_MODEL_CONFIG


# Immutable evidence is exact data, including strings nested inside JSON.
# Producers own identifier/label normalization; the value contract never trims.
StructuredValue = dict[str, JsonValue] | list[JsonValue]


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
EvidenceSource = Literal["quant", "calc", "market", "ledger", "web", "user", "document"]
EvidenceKind = Literal["fact", "quote", "observation", "calculation"]
EvidenceAuthorityClass = Literal[
    "current_run_live",
    "current_run_derivation",
    "user_current_turn",
    "historical_profile",
    "parametric_unattributed",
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
CanonicalLiteralDatatype = Literal[
    "string",
    "date",
    "datetime",
    "boolean",
    "identifier",
    "null",
]

_PRESENTATION_ROUNDING_MODES = {
    "ROUND_HALF_EVEN": ROUND_HALF_EVEN,
    "ROUND_HALF_UP": ROUND_HALF_UP,
    "ROUND_DOWN": ROUND_DOWN,
}


class QuantitySemanticKey(AttributionModel):
    """Producer-owned semantic identity, independent from source provenance."""

    metric_id: str = Field(min_length=1)
    entity_id: str | None = Field(default=None, min_length=1)
    period_id: str | None = Field(default=None, min_length=1)
    aggregation: str | None = Field(default=None, min_length=1)
    scenario_id: str | None = Field(default=None, min_length=1)
    canonical_unit: str = Field(min_length=1)


class LiteralSemanticKey(AttributionModel):
    """Producer-owned identity for one exact non-quantity source field."""

    field_id: str = Field(min_length=1)
    entity_id: str = Field(min_length=1)
    period_id: str | None = Field(default=None, min_length=1)
    scenario_id: str | None = Field(default=None, min_length=1)


class CanonicalLiteral(AttributionModel):
    """Exact typed source value whose lexical form is server-realized."""

    lexical_value: str
    datatype: CanonicalLiteralDatatype
    semantic_key: LiteralSemanticKey

    @field_validator("datatype")
    @classmethod
    def validate_lexical_value(
        cls, datatype: CanonicalLiteralDatatype, info: ValidationInfo
    ) -> CanonicalLiteralDatatype:
        if "lexical_value" not in info.data:
            return datatype
        value = info.data["lexical_value"]
        if datatype == "date":
            try:
                parsed = date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError(
                    "date literal must use ISO 8601 calendar form"
                ) from exc
            if parsed.isoformat() != value:
                raise ValueError("date literal must use canonical ISO 8601 form")
        elif datatype == "datetime":
            try:
                parsed_datetime = datetime.fromisoformat(value)
            except ValueError as exc:
                raise ValueError("datetime literal must use ISO 8601 form") from exc
            if parsed_datetime.isoformat() != value:
                raise ValueError("datetime literal must use canonical ISO 8601 form")
        elif datatype == "boolean" and value not in {"true", "false"}:
            raise ValueError("boolean literal must be 'true' or 'false'")
        elif datatype == "null" and value != "null":
            raise ValueError("null literal must use the JSON lexical value 'null'")
        return datatype


class QuantityPresentationTransform(AttributionModel):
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


class CanonicalQuantity(AttributionModel):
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


class EvidenceDerivationInput(AttributionModel):
    locator: str | None = Field(default=None, min_length=1)
    evidence_id: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_reference(self) -> EvidenceDerivationInput:
        if (self.locator is None) == (self.evidence_id is None):
            raise ValueError("derivation input requires one locator or evidence_id")
        return self


class DecimalExpressionDerivationDraft(AttributionModel):
    """A Decimal recipe whose inputs use local locators or canonical identities."""

    kind: Literal["decimal_expression"] = "decimal_expression"
    expression: str = Field(min_length=1)
    evaluator_version: Literal["decimal-expression-v1"] = "decimal-expression-v1"
    inputs: tuple[EvidenceDerivationInput, ...]
    precision: int = Field(default=28, ge=1)
    rounding_mode: str = Field(default="ROUND_HALF_EVEN", min_length=1)


class TextSimilarityRecipe(AttributionModel):
    kind: Literal["text_similarity"] = "text_similarity"
    query: str = Field(min_length=1)
    evaluator_version: Literal["text-similarity-v1"] = "text-similarity-v1"


class TextSimilarityDerivationDraft(TextSimilarityRecipe):
    inputs: tuple[EvidenceDerivationInput]


class DateBucketDerivationDraft(AttributionModel):
    """Calendar truncation of a date or timestamp in its declared timezone."""

    kind: Literal["date_bucket"] = "date_bucket"
    unit: Literal["year", "quarter", "month", "week", "day"]
    timezone: str = "UTC"
    evaluator_version: Literal["arrow-calendar-v1"] = "arrow-calendar-v1"
    inputs: tuple[EvidenceDerivationInput]


class PeriodEquivalentDerivationDraft(AttributionModel):
    """Explicit recurring-rate conversion; ordinary arithmetic never changes cadence."""

    kind: Literal["period_equivalent"] = "period_equivalent"
    per_unit: Literal["year", "quarter", "month", "week", "day"]
    inputs: tuple[EvidenceDerivationInput]


class LiteralExtremumDerivationDraft(AttributionModel):
    """An ordered literal aggregate over the complete non-null input set."""

    kind: Literal["literal_extremum"] = "literal_extremum"
    operation: Literal["min", "max"]
    evaluator_version: Literal["arrow-extremum-v1"] = "arrow-extremum-v1"
    inputs: tuple[EvidenceDerivationInput, ...] = Field(min_length=1)


class DistinctValueDerivationDraft(AttributionModel):
    """All distinct evidence witnesses of one SQL-equivalent value."""

    kind: Literal["distinct_value"] = "distinct_value"
    inputs: tuple[EvidenceDerivationInput, ...] = Field(min_length=2)


class DomainFunctionDerivationDraft(AttributionModel):
    """One output of a versioned domain calculation over captured inputs."""

    kind: Literal["domain_function"] = "domain_function"
    inputs: tuple[EvidenceDerivationInput]
    output_path: str = Field(min_length=1)


EvidenceDerivationDraft = Annotated[
    DecimalExpressionDerivationDraft
    | DateBucketDerivationDraft
    | TextSimilarityDerivationDraft
    | PeriodEquivalentDerivationDraft
    | LiteralExtremumDerivationDraft
    | DomainFunctionDerivationDraft
    | DistinctValueDerivationDraft,
    Field(discriminator="kind"),
]


class _FormulaRecordBase(AttributionModel):
    formula_id: str = Field(min_length=1)
    output_evidence_id: str = Field(min_length=1)
    input_evidence_ids: tuple[str, ...]


class DecimalExpressionFormulaRecord(_FormulaRecordBase):
    kind: Literal["decimal_expression"] = "decimal_expression"
    expression: str = Field(min_length=1)
    evaluator_version: Literal["decimal-expression-v1"] = "decimal-expression-v1"
    precision: int = Field(default=28, ge=1)
    rounding_mode: str = Field(default="ROUND_HALF_EVEN", min_length=1)


class TextSimilarityFormulaRecord(_FormulaRecordBase, TextSimilarityRecipe):
    input_evidence_ids: tuple[str]


class DateBucketFormulaRecord(_FormulaRecordBase):
    kind: Literal["date_bucket"] = "date_bucket"
    input_evidence_ids: tuple[str]
    unit: Literal["year", "quarter", "month", "week", "day"]
    timezone: str = "UTC"
    evaluator_version: Literal["arrow-calendar-v1"] = "arrow-calendar-v1"


class PeriodEquivalentFormulaRecord(_FormulaRecordBase):
    kind: Literal["period_equivalent"] = "period_equivalent"
    input_evidence_ids: tuple[str]
    per_unit: Literal["year", "quarter", "month", "week", "day"]


class LiteralExtremumFormulaRecord(_FormulaRecordBase):
    kind: Literal["literal_extremum"] = "literal_extremum"
    input_evidence_ids: tuple[str, ...] = Field(min_length=1)
    operation: Literal["min", "max"]
    evaluator_version: Literal["arrow-extremum-v1"] = "arrow-extremum-v1"


class DistinctValueFormulaRecord(_FormulaRecordBase):
    kind: Literal["distinct_value"] = "distinct_value"
    input_evidence_ids: tuple[str, ...] = Field(min_length=2)


class DomainFunctionFormulaRecord(_FormulaRecordBase):
    kind: Literal["domain_function"] = "domain_function"
    input_evidence_ids: tuple[str]
    output_path: str = Field(min_length=1)


FormulaRecord = Annotated[
    DecimalExpressionFormulaRecord
    | DateBucketFormulaRecord
    | TextSimilarityFormulaRecord
    | PeriodEquivalentFormulaRecord
    | LiteralExtremumFormulaRecord
    | DomainFunctionFormulaRecord
    | DistinctValueFormulaRecord,
    Field(discriminator="kind"),
]


class EvidenceReference(AttributionModel):
    """A result-local coordinate that refers to evidence already owned by a run."""

    evidence_id: str = Field(min_length=1)
    locator: str = Field(min_length=1)


class EvidenceDraft(AttributionModel):
    """Typed evidence candidate emitted by a tool extractor."""

    source: EvidenceSource
    kind: EvidenceKind
    label: str = Field(min_length=1)
    display_value: str
    quantity: CanonicalQuantity | None = None
    literal: CanonicalLiteral | None = None
    structured: StructuredValue | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    source_revision: str = Field(min_length=1)
    locator: str = Field(min_length=1)
    captured_at: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    source_authority: EvidenceAuthorityClass | None = None
    presentations: tuple[QuantityPresentationTransform, ...] = ()
    metadata: dict[str, Any] = Field(default_factory=dict)
    derivation: EvidenceDerivationDraft | None = None

    @model_validator(mode="after")
    def validate_derivation(self) -> EvidenceDraft:
        _validate_canonical_value(
            display_value=self.display_value,
            quantity=self.quantity,
            literal=self.literal,
            structured=self.structured,
        )
        if self.kind == "calculation":
            if self.derivation is None:
                raise ValueError("calculation evidence requires a derivation")
            if (
                self.derivation.kind == "decimal_expression"
                and self.quantity is None
                and (self.literal is None or self.literal.datatype != "null")
            ):
                raise ValueError(
                    "calculation evidence requires a canonical quantity or null"
                )
            if self.derivation.kind == "date_bucket" and (
                self.literal is None or self.literal.datatype not in {"date", "null"}
            ):
                raise ValueError(
                    "date bucket evidence requires a canonical date or null"
                )
            if self.derivation.kind == "literal_extremum" and self.literal is None:
                raise ValueError("literal extrema require a canonical literal")
        elif self.derivation is not None:
            raise ValueError("derivation is only valid for calculation evidence")
        _validate_quantity_presentations(
            quantity=self.quantity,
            presentations=self.presentations,
        )
        return self


class EvidencePresentation(AttributionModel):
    """Server-derived display; immutable source text and identity stay separate."""

    value: str
    amounts: dict[str, str] = Field(default_factory=dict)


class EvidenceItem(AttributionModel):
    """Immutable evidence record carried by the runtime and persisted graph."""

    evidence_id: str = Field(min_length=1)
    origin_run_id: str = Field(min_length=1)
    origin_call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    source: EvidenceSource
    kind: EvidenceKind
    label: str = Field(min_length=1)
    display_value: str
    quantity: CanonicalQuantity | None = None
    literal: CanonicalLiteral | None = None
    structured: StructuredValue | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    source_revision: str = Field(min_length=1)
    locator: str = Field(min_length=1)
    captured_at: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    source_authority: EvidenceAuthorityClass | None = None
    presentations: tuple[QuantityPresentationTransform, ...] = ()
    source_span_ids: tuple[str, ...] = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    presentation: EvidencePresentation | None = None

    @model_validator(mode="after")
    def validate_presentations(self) -> EvidenceItem:
        _validate_canonical_value(
            display_value=self.display_value,
            quantity=self.quantity,
            literal=self.literal,
            structured=self.structured,
        )
        _validate_quantity_presentations(
            quantity=self.quantity,
            presentations=self.presentations,
        )
        from vestry.attribution.financial_evidence import evidence_presentation

        # Presentation is a derived view, not part of the immutable source.
        # Recompute it on read so a formatter change cannot invalidate evidence
        # and a supplied display cache can never replace the canonical value.
        presentation = evidence_presentation(self)
        object.__setattr__(self, "presentation", presentation)
        return self


def _validate_canonical_value(
    *,
    display_value: str,
    quantity: CanonicalQuantity | None,
    literal: CanonicalLiteral | None,
    structured: StructuredValue | None,
) -> None:
    if sum(value is not None for value in (quantity, literal, structured)) > 1:
        raise ValueError("evidence owns one canonical value type")
    if literal is not None and display_value != literal.lexical_value:
        raise ValueError(
            "literal evidence display_value must equal its canonical lexical_value"
        )


def _validate_quantity_presentations(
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


MAX_EVIDENCE_ORDINAL = (1 << 80) - 1


class EvidenceHandle(AttributionModel):
    """Run-local synthesis alias for a canonical evidence item."""

    alias: str = Field(pattern=r"^e_[a-f0-9]{20}$")
    evidence_id: str = Field(min_length=1)
    display_value: str

    @property
    def model_reference(self) -> str:
        """Display the ordinal already assigned by the run owner."""
        return f"v{int(self.alias.removeprefix('e_'), 16)}"

    @classmethod
    def alias_for_ordinal(cls, ordinal: int) -> str:
        return f"e_{ordinal:020x}"

    @classmethod
    def create(
        cls, *, ordinal: int, evidence_id: str, display_value: str
    ) -> EvidenceHandle:
        return cls(
            alias=cls.alias_for_ordinal(ordinal),
            evidence_id=evidence_id,
            display_value=display_value,
        )


class SourceRecord(AttributionModel):
    source_id: str = Field(min_length=1)
    source_kind: EvidenceSource
    title: str = Field(min_length=1)
    source_revision: str = Field(min_length=1)
    captured_at: str | None = None
    uri: str | None = None
    content_hash: str = Field(min_length=64, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TextEvidenceSpan(AttributionModel):
    kind: Literal["text"] = "text"
    span_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    source_revision: str = Field(min_length=1)
    start_byte: int = Field(ge=0)
    end_byte: int = Field(ge=0)
    quote: str = Field(min_length=1)
    # Read compatibility only; new spans use the enclosing source/graph seals.
    quote_hash: str | None = Field(
        default=None, min_length=64, max_length=64, exclude_if=lambda v: v is None
    )

    @model_validator(mode="after")
    def validate_text_span(self) -> TextEvidenceSpan:
        if self.end_byte < self.start_byte:
            raise ValueError("Text evidence span end_byte precedes start_byte")
        return self


class StructuredEvidenceSpan(AttributionModel):
    kind: Literal["structured"] = "structured"
    span_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    source_revision: str = Field(min_length=1)
    locator: str = Field(min_length=1)
    record_key: str | None = None


EvidenceSpan = Annotated[
    TextEvidenceSpan | StructuredEvidenceSpan,
    Field(discriminator="kind"),
]


class AttributionRunSnapshot(AttributionModel):
    schema_version: Literal[4] = 4
    run_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    sources: tuple[SourceRecord, ...] = ()
    evidence: tuple[EvidenceItem, ...] = ()
    evidence_spans: tuple[EvidenceSpan, ...] = ()
    handles: tuple[EvidenceHandle, ...] = ()
    formulas: tuple[FormulaRecord, ...] = ()

    @classmethod
    def from_records(
        cls,
        *,
        run_id: str,
        session_id: str,
        sources: tuple[SourceRecord, ...],
        evidence: tuple[EvidenceItem, ...],
        evidence_spans: tuple[EvidenceSpan, ...],
        handles: tuple[EvidenceHandle, ...],
        formulas: tuple[FormulaRecord, ...],
    ) -> AttributionRunSnapshot:
        """Link records created by the run or decoded by the persistence owner.

        Check reference closure without rehashing records. Source snapshots
        prove field values; the frontier and published graph carry whole-result
        digests. JSON/DB input validates record shape and reference closure.
        """
        return cls.model_construct(
            run_id=run_id,
            session_id=session_id,
            sources=sources,
            evidence=evidence,
            evidence_spans=evidence_spans,
            handles=handles,
            formulas=formulas,
        ).validate_closed_snapshot()

    @model_validator(mode="after")
    def validate_closed_snapshot(self) -> AttributionRunSnapshot:
        source_ids = _unique_ids(self.sources, "source_id", "source")
        evidence_ids = _unique_ids(self.evidence, "evidence_id", "evidence")
        span_ids = _unique_ids(self.evidence_spans, "span_id", "evidence span")
        _unique_ids(self.formulas, "formula_id", "formula")
        aliases = [handle.alias for handle in self.handles]
        if len(aliases) != len(set(aliases)):
            raise ValueError("attribution run snapshot contains duplicate aliases")
        handle_ids = [handle.evidence_id for handle in self.handles]
        if len(handle_ids) != len(set(handle_ids)):
            raise ValueError("attribution run snapshot repeats an evidence handle")
        if set(handle_ids) != evidence_ids:
            raise ValueError(
                "every evidence item requires exactly one synthesis handle"
            )
        for span in self.evidence_spans:
            if span.source_id not in source_ids:
                raise ValueError(f"Evidence span {span.span_id} has an unknown source")
        for item in self.evidence:
            if set(item.source_span_ids) - span_ids:
                raise ValueError(
                    f"Evidence {item.evidence_id} has unknown source spans"
                )
        formula_outputs: dict[str, str] = {}
        for formula in self.formulas:
            if formula.output_evidence_id not in evidence_ids:
                raise ValueError(f"Formula {formula.formula_id} has an unknown output")
            if set(formula.input_evidence_ids) - evidence_ids:
                raise ValueError(f"Formula {formula.formula_id} has unknown inputs")
            if formula.output_evidence_id in formula.input_evidence_ids:
                raise ValueError(f"Formula {formula.formula_id} is self-referential")
            if formula.output_evidence_id in formula_outputs:
                raise ValueError("calculation evidence cannot have multiple formulas")
            formula_outputs[formula.output_evidence_id] = formula.formula_id
        calculation_ids = {
            item.evidence_id for item in self.evidence if item.kind == "calculation"
        }
        if set(formula_outputs) != calculation_ids:
            raise ValueError(
                "calculation evidence and formula outputs must have one-to-one closure"
            )
        formula_by_output = {
            formula.output_evidence_id: formula for formula in self.formulas
        }
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(output_id: str) -> None:
            if output_id in visiting:
                raise ValueError("formula dependency graph contains a cycle")
            if output_id in visited:
                return
            visiting.add(output_id)
            for input_id in formula_by_output[output_id].input_evidence_ids:
                if input_id in formula_by_output:
                    visit(input_id)
            visiting.remove(output_id)
            visited.add(output_id)

        for output_id in formula_by_output:
            visit(output_id)
        return self


TextMark = Literal["strong", "emphasis", "code", "strikethrough"]


class TextInline(AttributionModel):
    type: Literal["text"] = "text"
    node_id: str = Field(min_length=1)
    text: str
    marks: tuple[TextMark, ...] = ()


class LinkInline(AttributionModel):
    type: Literal["link"] = "link"
    node_id: str = Field(min_length=1)
    href: str = Field(min_length=1)
    text: str
    title: str | None = None
    marks: tuple[TextMark, ...] = ()


class InlineMath(AttributionModel):
    type: Literal["inline_math"] = "inline_math"
    node_id: str = Field(min_length=1)
    value: str


class SoftBreakInline(AttributionModel):
    type: Literal["soft_break"] = "soft_break"
    node_id: str = Field(min_length=1)


class HardBreakInline(AttributionModel):
    type: Literal["hard_break"] = "hard_break"
    node_id: str = Field(min_length=1)


class EvidenceValueInline(AttributionModel):
    """Display one quantity; its edge owns all sources supporting the mention."""

    type: Literal["evidence_value"] = "evidence_value"
    node_id: str = Field(min_length=1)
    mention_id: str = Field(min_length=1)
    evidence_id: str = Field(min_length=1)
    claim_id: str = Field(min_length=1)
    edge_id: str = Field(min_length=1)
    display_value: str | None = None
    marks: tuple[TextMark, ...] = ()


class TerminalCitationInline(AttributionModel):
    type: Literal["terminal_citation"] = "terminal_citation"
    node_id: str = Field(min_length=1)
    citation_group_id: str = Field(min_length=1)


InlineNode = Annotated[
    TextInline
    | LinkInline
    | InlineMath
    | SoftBreakInline
    | HardBreakInline
    | EvidenceValueInline
    | TerminalCitationInline,
    Field(discriminator="type"),
]


class ParagraphBlock(AttributionModel):
    type: Literal["paragraph"] = "paragraph"
    block_id: str = Field(min_length=1)
    inlines: tuple[InlineNode, ...] = ()


class HeadingBlock(AttributionModel):
    type: Literal["heading"] = "heading"
    block_id: str = Field(min_length=1)
    level: int = Field(ge=1, le=6)
    inlines: tuple[InlineNode, ...] = ()


class CodeBlock(AttributionModel):
    type: Literal["code_block"] = "code_block"
    block_id: str = Field(min_length=1)
    value: str
    language: str | None = None


class MathBlock(AttributionModel):
    type: Literal["math_block"] = "math_block"
    block_id: str = Field(min_length=1)
    value: str


class ThematicBreakBlock(AttributionModel):
    type: Literal["thematic_break"] = "thematic_break"
    block_id: str = Field(min_length=1)


class NoticeBlock(AttributionModel):
    type: Literal["notice"] = "notice"
    block_id: str = Field(min_length=1)
    tone: Literal["info", "warning", "error"] = "info"
    inlines: tuple[InlineNode, ...] = ()


class ArtifactRefBlock(AttributionModel):
    type: Literal["artifact_ref"] = "artifact_ref"
    block_id: str = Field(min_length=1)
    artifact_id: str = Field(min_length=1)


class ProposalRefBlock(AttributionModel):
    type: Literal["proposal_ref"] = "proposal_ref"
    block_id: str = Field(min_length=1)
    group_id: str = Field(min_length=1)


class TableCell(AttributionModel):
    alignment: Literal["left", "center", "right"] | None = None
    cell_id: str = Field(min_length=1)
    inlines: tuple[InlineNode, ...] = ()


class TableBlock(AttributionModel):
    type: Literal["table"] = "table"
    block_id: str = Field(min_length=1)
    header: tuple[TableCell, ...] = ()
    rows: tuple[tuple[TableCell, ...], ...] = ()
    result_evidence_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    result_columns: tuple[str, ...] = Field(default=(), exclude_if=lambda v: not v)


class ListItem(AttributionModel):
    checked: bool | None = None
    item_id: str = Field(min_length=1)
    blocks: tuple[AnswerBlock, ...] = ()


class ListBlock(AttributionModel):
    type: Literal["list"] = "list"
    block_id: str = Field(min_length=1)
    ordered: bool = False
    start: int | None = Field(default=None, ge=1)
    items: tuple[ListItem, ...] = ()


class BlockquoteBlock(AttributionModel):
    type: Literal["blockquote"] = "blockquote"
    block_id: str = Field(min_length=1)
    blocks: tuple[AnswerBlock, ...] = ()


AnswerBlock = Annotated[
    ParagraphBlock
    | HeadingBlock
    | CodeBlock
    | MathBlock
    | ThematicBreakBlock
    | NoticeBlock
    | ArtifactRefBlock
    | ProposalRefBlock
    | TableBlock
    | ListBlock
    | BlockquoteBlock,
    Field(discriminator="type"),
]


def _hash_payload(payload: object) -> str:
    return canonical_json_hash(payload)


def _stable_attribution_graph_hash_payload(
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Project the one canonical v3 graph-hash payload.

    Default-only evidence fields carry no semantic state and are omitted by the
    v3 hash contract. Once populated, they remain authenticated. The live wire
    still serializes every default for a complete transport shape.
    """

    stable = dict(payload)
    raw_evidence = stable.get("evidence")
    if not isinstance(raw_evidence, list):
        return stable

    evidence: list[Any] = []
    for raw_item in raw_evidence:
        if not isinstance(raw_item, dict):
            evidence.append(raw_item)
            continue
        item = dict(raw_item)
        # Derived display is checked by EvidenceItem, never part of source proof.
        # This keeps persisted graphs and verification receipts stable on replay.
        item.pop("presentation", None)
        if item.get("source_authority") is None:
            item.pop("source_authority", None)
        if item.get("presentations") == []:
            item.pop("presentations", None)
        if item.get("literal") is None:
            item.pop("literal", None)

        raw_quantity = item.get("quantity")
        if isinstance(raw_quantity, dict):
            quantity = dict(raw_quantity)
            if quantity.get("semantic_key") is None:
                quantity.pop("semantic_key", None)
            if quantity.get("semantic_role") == "observation":
                quantity.pop("semantic_role", None)
            item["quantity"] = quantity
        evidence.append(item)

    stable["evidence"] = evidence
    return stable


def canonical_attribution_graph_hash(payload: dict[str, Any]) -> str:
    """Hash a graph payload using the current stable schema contract."""

    return _hash_payload(_stable_attribution_graph_hash_payload(payload))


class SuggestedAction(AttributionModel):
    """Model-authored next intent; never an authorization to execute it."""

    kind: Literal["task", "question"]
    label: str = Field(min_length=1, max_length=240)
    prompt: str = Field(min_length=1, max_length=4000)


def canonical_answer_document_hash(payload: dict[str, Any]) -> str:
    """Optional presentation defaults must not change persisted v2 identity."""

    def stable(value: Any) -> Any:
        if isinstance(value, list):
            return [stable(item) for item in value]
        if isinstance(value, dict):
            return {
                key: stable(item)
                for key, item in value.items()
                if not (
                    item is None
                    and (
                        (key == "alignment" and "cell_id" in value)
                        or (key == "checked" and "item_id" in value)
                    )
                )
            }
        return value

    payload = dict(payload)
    if not payload.get("suggested_actions"):
        payload.pop("suggested_actions", None)
    return _hash_payload(stable(payload))


class _AnswerDocumentContent(AttributionModel):
    schema_version: Literal[2] = 2
    document_id: str = Field(min_length=1)
    revision: int = Field(default=1, ge=1)
    visibility: Literal["user", "transient"] = "user"
    blocks: tuple[AnswerBlock, ...] = ()
    plain_text: str
    suggested_actions: tuple[SuggestedAction, ...] = ()


class AnswerDocument(_AnswerDocumentContent):
    digest: str = Field(min_length=64, max_length=64)

    @classmethod
    def create(
        cls,
        *,
        document_id: str,
        revision: int,
        visibility: Literal["user", "transient"],
        blocks: tuple[AnswerBlock, ...],
        plain_text: str,
        suggested_actions: tuple[SuggestedAction, ...] = (),
    ) -> AnswerDocument:
        content = _AnswerDocumentContent(
            document_id=document_id,
            revision=revision,
            visibility=visibility,
            blocks=blocks,
            plain_text=plain_text,
            suggested_actions=suggested_actions,
        )
        return cls.model_construct(
            **{name: getattr(content, name) for name in type(content).model_fields},
            digest=canonical_answer_document_hash(content.model_dump(mode="json")),
        )


class DocPoint(AttributionModel):
    block_id: str = Field(min_length=1)
    container_id: str = Field(min_length=1)
    leaf_id: str = Field(min_length=1)
    utf8_offset: int = Field(ge=0)
    affinity: Literal["before", "after"]


class AnswerSpan(AttributionModel):
    span_id: str = Field(min_length=1)
    claim_id: str = Field(min_length=1)
    start: DocPoint
    end: DocPoint
    quote: str = Field(min_length=1)
    quote_hash: str | None = Field(
        default=None, min_length=64, max_length=64, exclude_if=lambda v: v is None
    )

    @model_validator(mode="after")
    def validate_span_location(self) -> AnswerSpan:
        if self.start.block_id != self.end.block_id:
            raise ValueError("AnswerSpan must stay within one block")
        if self.start.container_id != self.end.container_id:
            raise ValueError("AnswerSpan must stay within one inline container")
        return self


class SentenceSpan(AttributionModel):
    span_id: str = Field(min_length=1)
    citation_group_id: str = Field(min_length=1)
    start: DocPoint
    end: DocPoint
    quote: str = Field(min_length=1)
    quote_hash: str | None = Field(
        default=None, min_length=64, max_length=64, exclude_if=lambda v: v is None
    )

    @model_validator(mode="after")
    def validate_span_location(self) -> SentenceSpan:
        if self.start.block_id != self.end.block_id:
            raise ValueError("SentenceSpan must stay within one block")
        if self.start.container_id != self.end.container_id:
            raise ValueError("SentenceSpan must stay within one inline container")
        return self


class SentenceCitationGroup(AttributionModel):
    citation_group_id: str = Field(min_length=1)
    ordinal: int = Field(ge=0)
    sentence_span_id: str = Field(min_length=1)
    claim_ids: tuple[str, ...] = Field(min_length=1)
    edge_ids: tuple[str, ...] = Field(min_length=1)


ClaimType = Literal[
    "numeric", "qualitative", "comparative", "derived", "recommendation"
]
ClaimVerifiability = Literal["verifiable", "interpretive", "normative"]


class AtomicClaim(AttributionModel):
    claim_id: str = Field(min_length=1)
    ordinal: int = Field(ge=0)
    claim_text: str = Field(min_length=1)
    answer_span_id: str = Field(min_length=1)
    claim_type: ClaimType
    verifiability: ClaimVerifiability
    entity_scope: str | None = None
    temporal_scope: str | None = None
    polarity: Literal["positive", "negative"] = "positive"


class EvidenceBinding(AttributionModel):
    evidence_id: str = Field(min_length=1)
    value_mention_ids: tuple[str, ...] = ()
    evidence_span_ids: tuple[str, ...] = Field(min_length=1)
    role: Literal["premise", "context", "counterevidence"] = "premise"
    necessity: Literal["necessary", "redundant", "unknown"] = "unknown"


class ClaimEvidenceEdge(AttributionModel):
    edge_id: str = Field(min_length=1)
    claim_id: str = Field(min_length=1)
    relation: Literal["supports", "contradicts", "insufficient"]
    support_mode: Literal["direct", "derived", "joint"]
    bindings: tuple[EvidenceBinding, ...] = ()
    formula_id: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    evaluator: str = Field(min_length=1)
    explanation: str | None = None

    @model_validator(mode="after")
    def validate_support_shape(self) -> ClaimEvidenceEdge:
        if self.relation != "insufficient" and not self.bindings:
            raise ValueError("supporting and contradicting edges require evidence")
        if self.support_mode == "joint" and len(self.bindings) < 2:
            raise ValueError("joint support requires at least two evidence bindings")
        if self.support_mode == "derived" and self.formula_id is None:
            raise ValueError("derived support requires formula_id")
        if self.support_mode != "derived" and self.formula_id is not None:
            raise ValueError("formula_id is only valid for derived support")
        return self


ClaimStatus = Literal[
    "verified_direct",
    "verified_derived",
    "supported_external",
    "user_supplied",
    "unsupported",
    "contradicted",
    "unverifiable",
    "interpretive",
]


class ClaimAssessment(AttributionModel):
    assessment_id: str = Field(min_length=1)
    claim_id: str = Field(min_length=1)
    status: ClaimStatus
    edge_ids: tuple[str, ...] = ()
    confidence: float = Field(ge=0.0, le=1.0)
    reason_codes: tuple[str, ...] = ()
    authoritative: bool = True


class AttributionIssue(AttributionModel):
    code: str = Field(min_length=1)
    severity: Literal["info", "warning", "error"]
    message: str = Field(min_length=1)
    claim_id: str | None = None
    evidence_id: str | None = None
    mention_id: str | None = None
    span_id: str | None = None


class AttributionMetric(AttributionModel):
    name: str = Field(min_length=1)
    numerator: int = Field(ge=0)
    denominator: int = Field(ge=0)
    value: Decimal

    @field_serializer("value", when_used="json")
    def serialize_value(self, value: Decimal) -> str:
        return format(value, "f")


class _AttributionGraphContent(AttributionModel):
    schema_version: Literal[4] = 4
    graph_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    sources: tuple[SourceRecord, ...] = ()
    evidence: tuple[EvidenceItem, ...] = ()
    evidence_spans: tuple[EvidenceSpan, ...] = ()
    claims: tuple[AtomicClaim, ...] = ()
    answer_spans: tuple[AnswerSpan, ...] = ()
    sentence_spans: tuple[SentenceSpan, ...] = ()
    citation_groups: tuple[SentenceCitationGroup, ...] = ()
    edges: tuple[ClaimEvidenceEdge, ...] = ()
    assessments: tuple[ClaimAssessment, ...] = ()
    formulas: tuple[FormulaRecord, ...] = ()
    issues: tuple[AttributionIssue, ...] = ()
    metrics: tuple[AttributionMetric, ...] = ()

    @model_validator(mode="after")
    def validate_graph_content(self) -> _AttributionGraphContent:
        source_ids = _unique_ids(self.sources, "source_id", "source")
        evidence_ids = _unique_ids(self.evidence, "evidence_id", "evidence")
        evidence_span_ids = _unique_ids(self.evidence_spans, "span_id", "evidence span")
        claim_ids = _unique_ids(self.claims, "claim_id", "claim")
        span_ids = _unique_ids(self.answer_spans, "span_id", "answer span")
        sentence_span_ids = _unique_ids(self.sentence_spans, "span_id", "sentence span")
        citation_group_ids = _unique_ids(
            self.citation_groups, "citation_group_id", "citation group"
        )
        edge_ids = _unique_ids(self.edges, "edge_id", "edge")
        assessment_ids = _unique_ids(self.assessments, "assessment_id", "assessment")
        del assessment_ids
        formula_ids = _unique_ids(self.formulas, "formula_id", "formula")

        sources_by_id = {item.source_id: item for item in self.sources}
        evidence_by_id = {item.evidence_id: item for item in self.evidence}
        edges_by_id = {edge.edge_id: edge for edge in self.edges}

        for span in self.evidence_spans:
            if span.source_id not in source_ids:
                raise ValueError(
                    f"Evidence span {span.span_id} references an unknown source"
                )
            source = sources_by_id[span.source_id]
            if span.source_revision != source.source_revision:
                raise ValueError(
                    f"Evidence span {span.span_id} source revision mismatch"
                )
        for item in self.evidence:
            if set(item.source_span_ids) - evidence_span_ids:
                raise ValueError(
                    f"Evidence {item.evidence_id} references unknown source spans"
                )

        for claim in self.claims:
            if claim.answer_span_id not in span_ids:
                raise ValueError(
                    f"Claim {claim.claim_id} references an unknown answer span"
                )
        for span in self.answer_spans:
            if span.claim_id not in claim_ids:
                raise ValueError(
                    f"Answer span {span.span_id} references an unknown claim"
                )
        for sentence_span in self.sentence_spans:
            if sentence_span.citation_group_id not in citation_group_ids:
                raise ValueError(
                    f"Sentence span {sentence_span.span_id} references an unknown "
                    "citation group"
                )
        for group in self.citation_groups:
            if group.sentence_span_id not in sentence_span_ids:
                raise ValueError(
                    f"Citation group {group.citation_group_id} references an unknown "
                    "sentence span"
                )
            if set(group.claim_ids) - claim_ids:
                raise ValueError(
                    "Citation group "
                    f"{group.citation_group_id} references unknown claims"
                )
            if set(group.edge_ids) - edge_ids:
                raise ValueError(
                    f"Citation group {group.citation_group_id} references unknown edges"
                )
            group_edges = [edges_by_id[edge_id] for edge_id in group.edge_ids]
            if {edge.claim_id for edge in group_edges} - set(group.claim_ids):
                raise ValueError(
                    "Citation group "
                    f"{group.citation_group_id} claim/edge closure mismatch"
                )
        for edge in self.edges:
            if edge.claim_id not in claim_ids:
                raise ValueError(f"Edge {edge.edge_id} references an unknown claim")
            if edge.formula_id is not None and edge.formula_id not in formula_ids:
                raise ValueError(f"Edge {edge.edge_id} references an unknown formula")
            for binding in edge.bindings:
                if binding.evidence_id not in evidence_ids:
                    raise ValueError(
                        f"Edge {edge.edge_id} references unknown evidence "
                        f"{binding.evidence_id}"
                    )
                evidence_item = evidence_by_id[binding.evidence_id]
                unknown_localizations = set(binding.evidence_span_ids) - set(
                    evidence_item.source_span_ids
                )
                if unknown_localizations:
                    raise ValueError(
                        f"Edge {edge.edge_id} localizes outside evidence "
                        f"{binding.evidence_id}"
                    )
        for assessment in self.assessments:
            if assessment.claim_id not in claim_ids:
                raise ValueError(
                    f"Assessment {assessment.assessment_id} references an unknown claim"
                )
            unknown_edges = set(assessment.edge_ids) - edge_ids
            if unknown_edges:
                raise ValueError(
                    f"Assessment {assessment.assessment_id} references unknown edges"
                )
        for formula in self.formulas:
            if formula.output_evidence_id not in evidence_ids:
                raise ValueError(f"Formula {formula.formula_id} has an unknown output")
            if set(formula.input_evidence_ids) - evidence_ids:
                raise ValueError(f"Formula {formula.formula_id} has unknown inputs")

        assessed_claims = {
            assessment.claim_id
            for assessment in self.assessments
            if assessment.authoritative
        }
        missing_assessments = {
            claim.claim_id
            for claim in self.claims
            if claim.verifiability == "verifiable"
            and claim.claim_id not in assessed_claims
        }
        if missing_assessments:
            raise ValueError(
                "Every verifiable claim requires an authoritative assessment"
            )
        return self


class AttributionGraphSnapshot(_AttributionGraphContent):
    graph_hash: str = Field(min_length=64, max_length=64)

    @classmethod
    def from_records(cls, **values: Any) -> AttributionGraphSnapshot:
        """Link compiler-owned typed records, preserving full graph validation.

        Record constructors and persistence decoders own leaf validation and
        presentation. This boundary checks closure, then seals the complete graph.
        Raw dictionaries must use ``create`` or the ordinary model decoder.
        """
        content = _AttributionGraphContent.model_construct(
            **values
        ).validate_graph_content()
        return cls.model_construct(
            **{name: getattr(content, name) for name in type(content).model_fields},
            graph_hash=canonical_attribution_graph_hash(
                content.model_dump(mode="json")
            ),
        )

    @classmethod
    def create(cls, **values: Any) -> AttributionGraphSnapshot:
        """Validate content once, then seal it once; reads verify the seal."""
        content = _AttributionGraphContent.model_validate(values)
        return cls.model_construct(
            **{name: getattr(content, name) for name in type(content).model_fields},
            graph_hash=canonical_attribution_graph_hash(
                content.model_dump(mode="json")
            ),
        )

    def with_issues(
        self, issues: tuple[AttributionIssue, ...]
    ) -> AttributionGraphSnapshot:
        if self.issues == issues:
            return self
        return type(self).create(
            **{
                name: issues if name == "issues" else getattr(self, name)
                for name in _AttributionGraphContent.model_fields
            }
        )


class AttributedAnswer(AttributionModel):
    document: AnswerDocument
    attribution: AttributionGraphSnapshot

    @classmethod
    def from_validated_parts(
        cls,
        *,
        document: AnswerDocument,
        attribution: AttributionGraphSnapshot,
    ) -> AttributedAnswer:
        """Link parts just validated by their owning constructors/field schemas.

        Each part already owns its field validation. Only cross-document
        invariants remain to be checked at this boundary.
        """
        return cls.model_construct(
            document=document, attribution=attribution
        ).validate_document_link()

    @model_validator(mode="after")
    def validate_document_link(self) -> AttributedAnswer:
        if self.document.document_id != self.attribution.document_id:
            raise ValueError("Document and attribution document_id differ")
        if self.document.revision != self.attribution.revision:
            raise ValueError("Document and attribution revision differ")

        block_ids: set[str] = set()
        leaf_to_location: dict[str, tuple[str, str]] = {}
        container_leaves: dict[str, list[tuple[str, str]]] = {}
        mentions: dict[str, tuple[set[str], str, str]] = {}
        text_nodes = set()
        literal_bindings = {
            node_id: (binding.evidence_id, edge.claim_id, edge.edge_id)
            for edge in self.attribution.edges
            for binding in edge.bindings
            for node_id in binding.value_mention_ids
        }
        terminal_citations: dict[str, str] = {}
        evidence_index = {item.evidence_id: item for item in self.attribution.evidence}
        for block in _walk_blocks(self.document.blocks):
            if block.block_id in block_ids:
                raise ValueError(f"Duplicate answer block id {block.block_id}")
            block_ids.add(block.block_id)
            for container_id, inlines in _block_inline_containers(block):
                for inline in inlines:
                    if inline.node_id in leaf_to_location:
                        raise ValueError(f"Duplicate answer leaf id {inline.node_id}")
                    leaf_to_location[inline.node_id] = (block.block_id, container_id)
                    container_leaves.setdefault(container_id, []).append(
                        (inline.node_id, _inline_text(inline, evidence_index))
                    )
                    if isinstance(inline, EvidenceValueInline):
                        if inline.mention_id in mentions:
                            raise ValueError(
                                f"Duplicate mention id {inline.mention_id}"
                            )
                        mentions[inline.mention_id] = (
                            {inline.evidence_id},
                            inline.claim_id,
                            inline.edge_id,
                        )
                    elif isinstance(inline, TextInline):
                        text_nodes.add(inline.node_id)
                    elif isinstance(inline, TerminalCitationInline):
                        if inline.citation_group_id in terminal_citations:
                            raise ValueError(
                                "Duplicate terminal citation for "
                                f"{inline.citation_group_id}"
                            )
                        terminal_citations[inline.citation_group_id] = inline.node_id

        for node_id, (evidence_id, claim_id, edge_id) in literal_bindings.items():
            if node_id in mentions or node_id not in text_nodes:
                continue
            mentions[node_id] = ({evidence_id}, claim_id, edge_id)

        evidence_ids = {item.evidence_id for item in self.attribution.evidence}
        claim_ids = {claim.claim_id for claim in self.attribution.claims}
        edge_index = {edge.edge_id: edge for edge in self.attribution.edges}
        for mention_id, (referenced_evidence, claim_id, edge_id) in mentions.items():
            if referenced_evidence - evidence_ids:
                raise ValueError(f"Mention {mention_id} references unknown evidence")
            if claim_id not in claim_ids:
                raise ValueError(f"Mention {mention_id} references an unknown claim")
            edge = edge_index.get(edge_id)
            if edge is None or edge.claim_id != claim_id:
                raise ValueError(f"Mention {mention_id} references an invalid edge")
            bound_sources = {
                binding.evidence_id
                for binding in edge.bindings
                if mention_id in binding.value_mention_ids
            }
            if referenced_evidence - bound_sources:
                raise ValueError(
                    f"Mention {mention_id} display source is absent from its edge"
                )

        for edge in self.attribution.edges:
            for binding in edge.bindings:
                for mention_id in binding.value_mention_ids:
                    mention = mentions.get(mention_id)
                    if mention is None:
                        raise ValueError(
                            f"Edge {edge.edge_id} references missing mention "
                            f"{mention_id}"
                        )
                    _, claim_id, edge_id = mention
                    if claim_id != edge.claim_id or edge_id != edge.edge_id:
                        raise ValueError(
                            f"Edge {edge.edge_id} and mention {mention_id} disagree"
                        )

        citation_groups = {
            group.citation_group_id: group for group in self.attribution.citation_groups
        }
        if set(terminal_citations) != set(citation_groups):
            raise ValueError("Terminal citation nodes and citation groups differ")

        claim_index = {claim.claim_id: claim for claim in self.attribution.claims}
        table_contexts = table_claim_contexts(self.document.blocks, evidence_index)
        for span in self.attribution.answer_spans:
            if leaf_to_location.get(span.start.leaf_id) != (
                span.start.block_id,
                span.start.container_id,
            ) or leaf_to_location.get(span.end.leaf_id) != (
                span.end.block_id,
                span.end.container_id,
            ):
                raise ValueError(f"Answer span {span.span_id} points outside its block")
            rendered_quote = _slice_doc_span(
                container_leaves.get(span.start.container_id, []),
                span.start,
                span.end,
            )
            if rendered_quote != span.quote:
                raise ValueError(
                    f"Answer span {span.span_id} quote does not match document"
                )
            claim = claim_index[span.claim_id]
            if claim.claim_text not in {
                span.quote,
                contextual_claim_text(
                    span.quote, table_contexts.get(span.start.container_id, ())
                ),
            }:
                raise ValueError(
                    f"Claim {claim.claim_id} text differs from its answer span"
                )
        sentence_span_index = {
            span.span_id: span for span in self.attribution.sentence_spans
        }
        for group in self.attribution.citation_groups:
            span = sentence_span_index[group.sentence_span_id]
            if leaf_to_location.get(span.start.leaf_id) != (
                span.start.block_id,
                span.start.container_id,
            ) or leaf_to_location.get(span.end.leaf_id) != (
                span.end.block_id,
                span.end.container_id,
            ):
                raise ValueError(
                    f"Sentence span {span.span_id} points outside its block"
                )
            rendered_quote = _slice_doc_span(
                container_leaves.get(span.start.container_id, []), span.start, span.end
            )
            if rendered_quote != span.quote:
                raise ValueError(
                    f"Sentence span {span.span_id} quote does not match document"
                )
        return self


def _jsonable(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, tuple | list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


def _unique_ids(items: tuple[Any, ...], attribute: str, label: str) -> set[str]:
    values = [str(getattr(item, attribute)) for item in items]
    if len(values) != len(set(values)):
        raise ValueError(f"Attribution graph contains duplicate {label} ids")
    return set(values)


def _walk_blocks(blocks: tuple[AnswerBlock, ...]):
    for block in blocks:
        yield block
        if isinstance(block, ListBlock):
            for item in block.items:
                yield from _walk_blocks(item.blocks)
        elif isinstance(block, BlockquoteBlock):
            yield from _walk_blocks(block.blocks)


def _block_inlines(block: AnswerBlock):
    if isinstance(block, ParagraphBlock | HeadingBlock | NoticeBlock):
        yield from block.inlines
    elif isinstance(block, TableBlock):
        for cell in (*block.header, *(cell for row in block.rows for cell in row)):
            yield from cell.inlines


def _block_inline_containers(
    block: AnswerBlock,
) -> tuple[tuple[str, tuple[InlineNode, ...]], ...]:
    if isinstance(block, ParagraphBlock | HeadingBlock | NoticeBlock):
        return ((block.block_id, block.inlines),)
    if isinstance(block, TableBlock):
        cells = (*block.header, *(cell for row in block.rows for cell in row))
        return tuple((cell.cell_id, cell.inlines) for cell in cells)
    return ()


def _inline_text(
    inline: InlineNode,
    evidence: dict[str, EvidenceItem],
) -> str:
    if isinstance(inline, TextInline | LinkInline):
        return inline.text
    if isinstance(inline, EvidenceValueInline):
        item = evidence.get(inline.evidence_id)
        if item is None:
            raise ValueError(f"Unknown evidence value {inline.evidence_id}")
        return (
            inline.display_value
            if inline.display_value is not None
            else item.display_value
        )
    if isinstance(inline, InlineMath):
        return inline.value
    if isinstance(inline, SoftBreakInline | HardBreakInline):
        return "\n"
    return ""


def table_claim_contexts(
    blocks: tuple[AnswerBlock, ...],
    evidence: dict[str, EvidenceItem],
    *,
    heading: str = "",
    include_bound_literals: bool = True,
) -> dict[str, tuple[tuple[str, str], ...]]:
    """Resolve table predicates from the canonical document, not Markdown text.

    Context augments claim_text; its value span still points to the exact cell.
    Existing cell-only claims remain valid without changing persisted hashes.
    """

    contexts: dict[str, tuple[tuple[str, str], ...]] = {}

    def visible(inlines: tuple[InlineNode, ...]) -> str:
        return "".join(_inline_text(inline, evidence) for inline in inlines).strip()

    def visit(sequence: tuple[AnswerBlock, ...], heading: str = "") -> None:
        for block in sequence:
            if isinstance(block, HeadingBlock):
                heading = visible(block.inlines)
            elif isinstance(block, ListBlock):
                for item in block.items:
                    visit(item.blocks, heading)
            elif isinstance(block, BlockquoteBlock):
                visit(block.blocks, heading)
            elif isinstance(block, TableBlock):
                headers = [visible(cell.inlines) for cell in block.header]
                for row in block.rows:
                    axes = {
                        cell.cell_id: visible(cell.inlines)
                        for cell in row
                        if not any(
                            isinstance(inline, EvidenceValueInline)
                            and (
                                not include_bound_literals
                                or evidence[inline.evidence_id].quantity is not None
                            )
                            for inline in cell.inlines
                        )
                    }
                    for index, cell in enumerate(row):
                        column = headers[index] if index < len(headers) else ""
                        contexts[cell.cell_id] = tuple(
                            (role, text)
                            for role, text in (
                                ("section", heading),
                                ("column", column),
                                *(
                                    ("row", axis)
                                    for cell_id, axis in axes.items()
                                    if cell_id != cell.cell_id
                                ),
                            )
                            if text
                        )

    visit(blocks, heading)
    return contexts


def contextual_claim_text(quote: str, context: tuple[tuple[str, str], ...]) -> str:
    """Keep structural qualifiers in the existing semantic-check claim input."""

    if not context:
        return quote
    return "[" + "; ".join(f"{role}: {text}" for role, text in context) + "] " + quote


def _slice_doc_span(
    leaves: list[tuple[str, str]],
    start: DocPoint,
    end: DocPoint,
) -> str:
    ids = [leaf_id for leaf_id, _ in leaves]
    try:
        start_index = ids.index(start.leaf_id)
        end_index = ids.index(end.leaf_id)
    except ValueError as exc:
        raise ValueError("Answer span references a missing leaf") from exc
    if end_index < start_index:
        raise ValueError("Answer span end precedes start")

    selected: list[str] = []
    for index in range(start_index, end_index + 1):
        text_value = leaves[index][1]
        encoded = text_value.encode("utf-8")
        left = start.utf8_offset if index == start_index else 0
        right = end.utf8_offset if index == end_index else len(encoded)
        if left > right or right > len(encoded):
            raise ValueError("Answer span UTF-8 offset is outside its leaf")
        try:
            selected.append(encoded[left:right].decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise ValueError("Answer span offset splits a UTF-8 code point") from exc
    return "".join(selected)


ListItem.model_rebuild(_types_namespace={"AnswerBlock": AnswerBlock})
BlockquoteBlock.model_rebuild(_types_namespace={"AnswerBlock": AnswerBlock})


@dataclass(frozen=True, slots=True)
class EvidenceIdentity:
    """Deterministic, run-scoped identity for one evidence occurrence."""

    evidence_id: str
    origin_run_id: str

    @classmethod
    def from_parts(
        cls,
        *,
        run_id: str,
        call_id: str,
        ordinal: int,
    ) -> EvidenceIdentity:
        if not run_id.strip():
            raise ValueError("run_id must not be blank")
        if not call_id.strip():
            raise ValueError("call_id must not be blank")
        if ordinal < 0:
            raise ValueError("ordinal must be non-negative")

        # An occurrence is already identified by its run, call and ordinal.
        # Escape namespace components rather than digesting each field again.
        return cls(
            evidence_id=(
                f"ev_{quote(run_id, safe='')}:{quote(call_id, safe='')}:{ordinal}"
            ),
            origin_run_id=run_id,
        )


__all__ = [
    "ATTRIBUTION_MODEL_CONFIG",
    "DETERMINISTIC_FORMULA_TOOL_NAME",
    "AnswerBlock",
    "AnswerDocument",
    "AnswerSpan",
    "ArtifactRefBlock",
    "AtomicClaim",
    "AttributedAnswer",
    "AttributionGraphSnapshot",
    "AttributionIssue",
    "AttributionMetric",
    "AttributionModel",
    "AttributionRunSnapshot",
    "BlockquoteBlock",
    "CanonicalLiteral",
    "CanonicalLiteralDatatype",
    "CanonicalQuantity",
    "ClaimAssessment",
    "ClaimEvidenceEdge",
    "ClaimStatus",
    "CodeBlock",
    "DateBucketDerivationDraft",
    "DateBucketFormulaRecord",
    "DecimalExpressionDerivationDraft",
    "DecimalExpressionFormulaRecord",
    "DistinctValueDerivationDraft",
    "DistinctValueFormulaRecord",
    "DocPoint",
    "DomainFunctionDerivationDraft",
    "DomainFunctionFormulaRecord",
    "EvidenceBinding",
    "EvidenceDerivationDraft",
    "EvidenceDerivationInput",
    "EvidenceDraft",
    "EvidenceHandle",
    "EvidenceIdentity",
    "EvidenceItem",
    "EvidenceKind",
    "EvidenceSource",
    "EvidenceSpan",
    "EvidenceValueInline",
    "FormulaRecord",
    "HardBreakInline",
    "HeadingBlock",
    "InlineMath",
    "InlineNode",
    "LinkInline",
    "ListBlock",
    "ListItem",
    "LiteralSemanticKey",
    "MathBlock",
    "NoticeBlock",
    "ParagraphBlock",
    "ProposalRefBlock",
    "QuantityDimension",
    "SentenceCitationGroup",
    "SentenceSpan",
    "SoftBreakInline",
    "SourceRecord",
    "StructuredEvidenceSpan",
    "TableBlock",
    "TableCell",
    "TerminalCitationInline",
    "TextEvidenceSpan",
    "TextInline",
    "TextMark",
    "TextSimilarityDerivationDraft",
    "TextSimilarityFormulaRecord",
    "ThematicBreakBlock",
    "canonical_attribution_graph_hash",
]
