"""Native scalar composition of named relations, with input scopes intact.

The query planner owns dependencies and single-row selection. PostgreSQL owns
execution; the quantity algebra binds meaning and independent proof edges.
"""

from uuid import uuid4

from vestry.attribution.contracts import (
    CanonicalLiteral,
    EvidenceDerivationInput,
    LiteralSemanticKey,
)
from vestry.attribution.scope import scope_fingerprint
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    VerifiableDerivationObservation,
)
from vestry.quantities.display import format_quantity
from vestry.quantities.formula_semantics import (
    declared_quantity_signature,
)
from vestry.quantities.semantic_context import aggregate_context, derivation_origin
from vestry.vql import VQL_DECIMAL_PRECISION
from vestry.vql.quantity_types import field_quantity_shape, resolved_shape
from vestry.vql.results import combined_result_status


def bind_metric(metric, items, observations, output, value, quantity_type, coordinates):
    status = combined_result_status(
        *(items[selector.source] for selector in metric.bound.operands.values()),
        has_data=value is not None,
    )
    operands = []
    scopes = {}
    # An explicit quantity literal is a new premise. Scalar coefficients keep
    # the source units and do not introduce a new financial observation.
    grounded = bool(metric.bound.operands) and not metric.bound.has_quantity_literal
    source_paths = []
    for name, selector in metric.bound.operands.items():
        source = items[selector.source]
        row = next(iter(source["rows"]), None)
        original = observations.get(row["cells"].get(selector.field)) if row else None
        if (
            value is None
            and row is not None
            and (
                original is None
                or (
                    original.literal is not None and original.literal.datatype == "null"
                )
            )
        ):
            # A selected row retains its NULL witness or missing field. Empty
            # selections have no row to project and keep their scope below.
            return {
                **_field_projection(
                    source, selector.field, original.locator if original else None
                ),
                **status,
                "columns": {
                    "value": {
                        **resolved_shape(quantity_type.shape, coordinates),
                        "nullable": True,
                    }
                },
            }
        if value is not None and (original is None or original.numeric_value is None):
            raise ValueError(f"Metric input {name!r} is not an available quantity")
        if original is not None:
            operands.append(original)
        metadata = original.metadata if original is not None else {}
        scope = metadata.get("scope_payload") or source["scope"]
        if scope.get("scope_kind") == "named_metric":
            grounded = grounded and scope.get("grounded") is True
            scopes.update(scope["inputs"])
        else:
            grounded = grounded and (
                original is not None
                and original.source_authority != "parametric_unattributed"
                and original.semantic_role != "formula_constant"
            )
            # The derivation edges own expression topology. A scope owns the
            # original selections, not recursively copied parent calculations.
            # Reuse the producer's identity; do not hash each operand again.
            identity = (
                metadata.get("source_identity")
                or metadata.get("scope_fingerprint")
                or (original.locator if original is not None else source["result_id"])
            )
            scopes.setdefault(
                f"{identity}:{selector.field}",
                {
                    "field": selector.field,
                    "meaning": source["meaning"],
                    "scope": scope,
                },
            )
        source_paths.extend(source["source_paths"])
    expression = metric.bound.expression
    # NULL is a SQL result with its selected input scopes, not a fabricated
    # numeric operand. Its type comes from the compiled expression.
    shape = (
        resolved_shape(quantity_type.shape, coordinates)
        if value is None
        else quantity_type.instantiate(
            [
                field_quantity_shape(
                    items[operand.source],
                    items[operand.source]["rows"][0],
                    operand.field,
                    observations,
                )
                for operand in metric.bound.operands.values()
            ]
        )
    )
    unit, currency, per_unit = (
        shape.get(key) for key in ("unit", "currency", "per_unit")
    )
    if value is not None:
        _, unit, currency, per_unit, _ = declared_quantity_signature(
            unit=shape.get("unit") or "1",
            currency=shape.get("currency"),
            per_unit=shape.get("per_unit"),
        )
    measure = shape.get("measure")
    label = (output.get("plan") or {}).get("publish", {}).get(metric.name)
    selected_relation = None
    labels = {}
    if expression == "x0" and operands and label:
        selector = next(iter(metric.bound.operands.values()))
        source = items[selector.source]
        column = source["columns"][selector.field]
        if locales := column.get("labels"):
            # A field selection keeps the source derivation and semantic identity.
            # Only the display language is authored by the caller.
            labels = {"en": column["label"], **locales}
            language = (
                label
                if label in labels
                else (
                    "zh"
                    if any("\u4e00" <= char <= "\u9fff" for char in label)
                    else "en"
                )
            )
            label = labels.get(language, column["label"])
            selected_relation = source.get("relation")
    if expression == "x0" and operands and not (metric.scenario_id or label):
        selector = next(iter(metric.bound.operands.values()))
        return _field_projection(
            items[selector.source], selector.field, operands[0].locator
        )
    ledger_ids = {
        s["scope"].get("ledger_id")
        for s in scopes.values()
        if s["scope"].get("ledger_id")
    }
    if len(ledger_ids) > 1:
        raise ValueError("Metric inputs belong to different ledgers")
    scope = {
        "scope_kind": "named_metric",
        "grounded": grounded,
        "ledger_id": next(iter(ledger_ids), None),
        "expression": metric.expression,
        "inputs": scopes,
        **({"scenario_id": metric.scenario_id} if metric.scenario_id else {}),
    }
    identity = scope_fingerprint(scope)
    scope_locator = f"derived_scopes.{metric.name}.0"
    output.setdefault("derived_scopes", {})[metric.name] = [
        {"scope_payload": scope, "scope_fingerprint": identity}
    ]
    output.setdefault("derived", {})[metric.name] = [
        {"value": str(value) if value is not None else None}
    ]
    locator = f"derived.{metric.name}.0.value"
    observations[locator] = EvidenceObservation(
        source="calc",
        source_authority="current_run_derivation",
        **derivation_origin(operands, scenario_id=metric.scenario_id),
        **({"semantic_role": "formula_constant"} if not metric.bound.operands else {}),
        label=label or metric.name,
        locator=locator,
        numeric_value=value,
        literal=CanonicalLiteral(
            datatype="null",
            lexical_value="null",
            semantic_key=LiteralSemanticKey(
                field_id=metric.name,
                entity_id=identity,
                scenario_id=metric.scenario_id,
            ),
        )
        if value is None
        else None,
        unit=unit,
        currency=currency,
        per_unit=per_unit,
        measure=measure,
        display_value="null"
        if value is None
        else format_quantity(
            value, unit, currency=currency, per_unit=per_unit, measure=measure
        ),
        calculation_method=metric.expression,
        derivation=VerifiableDerivationObservation(
            expression=expression,
            precision=VQL_DECIMAL_PRECISION,
            inputs=tuple(EvidenceDerivationInput(locator=o.locator) for o in operands),
        )
        if len(operands) == len(metric.bound.operands)
        and all(o.numeric_value is not None for o in operands)
        else None,
        metadata={
            **aggregate_context(operands, scenario_id=metric.scenario_id),
            "scope_payload": scope,
            "scope_fingerprint": identity,
            "source_scope_locator": scope_locator,
            "selection_kind": "named_metric",
            **({"labels": labels} if labels else {}),
            "operand_count": len(metric.bound.operands),
            **({"value_state": "undefined"} if value is None else {}),
        },
    )
    return {
        **({"relation": selected_relation} if selected_relation else {}),
        "rows": [{"key": identity, "cells": {"value": locator}}],
        "source_paths": list(dict.fromkeys(source_paths)),
        "columns": {
            "value": {
                "type": "quantity",
                "label": label or metric.name,
                **({"labels": labels} if labels else {}),
                "description": metric.expression,
                "unit": unit,
                "currency": currency,
                "per_unit": per_unit,
                "measure": measure,
                **({"nullable": True} if value is None else {}),
            }
        },
        "default_columns": ["value"],
        "grain": [],
        "meaning": (
            "Scalar expression over named selections; "
            "each input retains its own selection and time scope."
        ),
        **status,
        "scope": scope,
    }


def _field_projection(source, field, locator):
    """A renamed existing field is the same fact, not another calculation."""
    return {
        **source,
        "result_id": uuid4().hex,
        "rows": [
            {
                "key": source["rows"][0]["key"],
                "cells": {"value": locator} if locator is not None else {},
            }
        ],
        "columns": {"value": dict(source["columns"][field])},
        "default_columns": ["value"],
    }
