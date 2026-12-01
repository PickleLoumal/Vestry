"""Bind database-computed literal extrema to the canonical proof vocabulary."""

from vestry.attribution.contracts import (
    CanonicalLiteral,
    EvidenceDerivationInput,
    LiteralExtremumDerivationDraft,
    LiteralSemanticKey,
)
from vestry.attribution.semantic_context import aggregate_context
from vestry.attribution.tool_evidence import EvidenceObservation


def literal_extremum_observation(*, operation, inputs, value, label, locator, metadata):
    lexical = (
        value.isoformat()
        if hasattr(value, "isoformat")
        else str(value).lower()
        if isinstance(value, bool)
        else str(value)
    )
    return EvidenceObservation(
        source="calc",
        kind="derived",
        label=label,
        source_authority="current_run_derivation",
        locator=locator,
        display_value=lexical,
        literal=CanonicalLiteral(
            lexical_value=lexical,
            datatype=inputs[0].literal.datatype,
            semantic_key=LiteralSemanticKey(field_id=label, entity_id=locator),
        ),
        derivation=LiteralExtremumDerivationDraft(
            operation=operation,
            inputs=tuple(EvidenceDerivationInput(locator=o.locator) for o in inputs),
        ),
        metadata={
            **metadata,
            **aggregate_context(inputs),
            "operation": operation,
            "contributing_count": len(inputs),
        },
    )
