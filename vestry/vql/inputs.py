"""Typed source and scenario quantities enter the same VQL relation graph."""

from uuid import uuid4

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.quantities.display import format_quantity
from vestry.quantities.formula_semantics import declared_quantity_signature
from vestry.quantities.semantic_context import quantity_context
from vestry.vql import VqlQueryError
from vestry.vql.contracts import AssumptionInput
from vestry.vql.results import scalar_value, seal_result
from vestry.vql.runtime_contract import literal_column


def bind_inputs(inputs, evidence):
    """Bind source identity, never infer an input's type from the desired output."""
    identity = uuid4().hex
    data, observations, items, bindings = {}, {}, {}, {}
    for node in inputs:
        path = f"sources.0.data.{node.name}.value"
        if isinstance(node, AssumptionInput):
            try:
                _, unit, currency, per_unit, measure = declared_quantity_signature(
                    unit=node.unit
                )
            except ValueError as exc:
                raise VqlQueryError(
                    f"Invalid unit for assumption {node.name!r}: {exc}"
                ) from exc
            scope = {"scenario_id": node.scenario_id}
            observation = EvidenceObservation(
                source="calc",
                source_revision=identity,
                source_authority="parametric_unattributed",
                kind="simulation",
                locator=path,
                label=node.label,
                numeric_value=node.value,
                unit=unit,
                currency=currency,
                per_unit=per_unit,
                measure=measure,
                scenario_id=node.scenario_id,
                semantic_role="formula_constant",
                display_value=format_quantity(
                    node.value,
                    unit,
                    currency=currency,
                    per_unit=per_unit,
                    measure=measure,
                ),
                metadata={
                    "source_identity": f"vql-input:{identity}:{node.name}",
                    "scope_payload": scope,
                },
            )
            key = f"{identity}:{node.name}"
        else:
            item = evidence[node.name]
            if item.metadata.get("vql_result"):
                raise VqlQueryError("A fact input requires a field, not a result table")
            quantity = item.quantity
            fields = (
                {
                    "numeric_value": quantity.decimal_value,
                    "unit": quantity.canonical_unit,
                    "currency": quantity.currency,
                    "per_unit": quantity.per_unit,
                    "measure": quantity.measure,
                    "temporal_scope": quantity.temporal_scope,
                    "entity_scope": quantity.entity_scope,
                    "scenario_id": quantity.scenario_id,
                    "semantic_role": quantity.semantic_role,
                    "aggregation": quantity.aggregation,
                }
                if quantity
                else {
                    **item.metadata.get("quantity_type", {}),
                    "literal": item.literal,
                    "structured": item.structured,
                }
            )
            scope = item.metadata.get("scope_payload") or {}
            context = quantity_context(item.metadata)
            if labels := item.metadata.get("labels"):
                context["labels"] = labels
            kind = context.pop(
                "value_kind", "derived" if item.kind == "calculation" else "observation"
            )
            observation = EvidenceObservation(
                source=item.source,
                source_revision=item.source_revision,
                source_authority=item.source_authority,
                kind=kind,
                locator=path,
                label=item.label,
                display_value=item.display_value,
                **fields,
                metadata={
                    **context,
                    "scope_payload": scope,
                    "source_identity": item.metadata.get("source_identity")
                    or item.evidence_id,
                },
            )
            bindings[path] = item.evidence_id
            key = item.evidence_id
        raw = observation.model_dump(mode="json", exclude_none=True)
        data[node.name] = {"value": scalar_value(raw)}
        observations[path] = observation
        if observation.numeric_value is not None or observation.unit is not None:
            shape = {"type": "quantity"}
        elif observation.structured is not None:
            shape = {
                "type": "object"
                if isinstance(observation.structured, dict)
                else "array"
            }
        else:
            datatype = observation.literal.datatype if observation.literal else "string"
            shape = literal_column(datatype)
        items[node.name] = {
            "rows": [{"key": key, "cells": {"value": path}}],
            "columns": {
                "value": {
                    **shape,
                    "label": observation.label,
                    **(
                        {"labels": labels}
                        if (labels := observation.metadata.get("labels"))
                        else {}
                    ),
                    **{
                        field: getattr(observation, field)
                        for field in ("unit", "currency", "per_unit", "measure")
                        if getattr(observation, field) is not None
                    },
                }
            },
            "default_columns": ["value"],
            "source_paths": ["sources.0"],
            "grain": [],
            "scope": scope,
            "meaning": observation.label,
            "coverage": "complete",
            "availability": "available",
        }
    return seal_result(
        {
            "protocol": "vql/1",
            "sources": [
                {
                    "capture_id": identity,
                    "revision": identity,
                    "producer": "vql.inputs",
                    "parameters": {},
                    "data": data,
                }
            ],
            "items": items,
            "outputs": list(items),
            "evidence_bindings": bindings,
        },
        observations,
    )
