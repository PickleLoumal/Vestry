"""Column-wide quantity transformations over captured source observations.

PostgreSQL owns monetary arithmetic; recipes retain the exact source operands.
Every transformed cell retains its source operands for independent replay.
"""

from vestry.attribution.contracts import (
    EvidenceDerivationInput,
    PeriodEquivalentDerivationDraft,
)
from vestry.attribution.financial_evidence import format_currency
from vestry.attribution.formula_semantics import (
    period_conversion_expression,
)
from vestry.attribution.scope import inherited_source_scope
from vestry.attribution.semantic_context import derivation_origin, quantity_context
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    VerifiableDerivationObservation,
)
from vestry.domain.fx import resolve_rate_path
from vestry.vql.contracts import CurrencyConversion
from vestry.vql.quantity_types import conversion_shape


def quantity_recipes(operation, source, items, observations):
    rates = None
    rate_by_pair = {}
    conversions = {}
    if isinstance(operation, CurrencyConversion):
        rates = items[operation.rates]
        for row in rates["rows"]:
            rate = observations.get(row["cells"].get("rate"))
            if rate and rate.numeric_value is not None and rate.measure == "fx_rate":
                pair = (rate.per_unit, rate.currency)
                if pair in rate_by_pair:
                    raise ValueError(
                        "FX relation requires one observation per currency pair"
                    )
                rate_by_pair[pair] = rate

    for row in source["rows"]:
        original = observations.get(row["cells"].get(operation.field))
        if original is None:
            yield None
            continue
        if original.literal and original.literal.datatype == "null":
            yield (original, "x0", [original], original.currency, original.per_unit, "")
            continue
        if original.numeric_value is None:
            raise ValueError(
                "Quantity conversion requires a numeric source observation"
            )
        inputs = [original]
        currency, per_unit = original.currency, original.per_unit
        if isinstance(operation, CurrencyConversion):
            if not currency:
                raise ValueError("Currency conversion requires a monetary source field")
            currency = operation.currency
            expression = "x0"
            if original.currency != currency:
                if original.currency not in conversions:
                    path = resolve_rate_path(
                        from_currency=original.currency,
                        to_currency=currency,
                        reporting_currency=rates["scope"]["reporting_currency"],
                        rate_snapshot=rate_by_pair,
                    )
                    legs = []

                    def rate_input(pair, legs=legs):
                        legs.append(rate_by_pair[pair])
                        return f"x{len(legs)}"

                    conversions[original.currency] = path.expression(rate_input), legs
                rate_expression, legs = conversions[original.currency]
                inputs.extend(legs)
                expression = f"x0*{rate_expression}"
            definition = (
                "Amount converted using the bound stored FX observation; "
                "not a fresh market quote."
            )
        else:
            per_unit = operation.per_unit
            expression = period_conversion_expression(original.per_unit, per_unit)
            definition = (
                f"Recurring rate equivalent per {per_unit}; "
                "not actual payments or a dated cash-flow forecast."
            )
        yield (original, expression, inputs, currency, per_unit, definition)


def bind_quantity(operation, source, items, observations, output, view_name, computed):
    """Bind SQL quantities and their exact operands without reevaluating values."""
    recipes = quantity_recipes(operation, source, items, observations)
    columns = dict(source["columns"])
    rows = []
    for row, value, recipe in zip(source["rows"], computed, recipes, strict=True):
        cells = dict(row["cells"])
        rows.append({**row, "cells": cells})
        if recipe is None:
            continue
        original, expression, inputs, currency, per_unit, definition = recipe
        if expression == "x0":
            cells[operation.name] = original.locator
            continue
        values = output.setdefault("derived", {}).setdefault(view_name, [])
        locator = f"derived.{view_name}.{len(values)}.{operation.name}"
        cells[operation.name] = locator
        rounding_mode = (
            "ROUND_HALF_UP"
            if isinstance(operation, CurrencyConversion)
            else "ROUND_HALF_EVEN"
        )
        values.append({operation.name: str(value)})
        observations[locator] = EvidenceObservation(
            source="calc",
            source_authority="current_run_derivation",
            **derivation_origin(inputs),
            semantic_role=original.semantic_role,
            label=operation.name,
            locator=locator,
            numeric_value=value,
            unit=currency or original.unit,
            currency=currency,
            per_unit=per_unit,
            measure=original.measure,
            temporal_scope=original.temporal_scope,
            entity_scope=original.entity_scope,
            display_value=format_currency(
                value, currency, per_unit=per_unit, measure=original.measure
            )
            if currency
            else str(value),
            calculation_method=definition,
            allowed_display_quantums=original.allowed_display_quantums,
            derivation=VerifiableDerivationObservation(
                expression=expression,
                rounding_mode=rounding_mode,
                inputs=tuple(
                    EvidenceDerivationInput(locator=i.locator) for i in inputs
                ),
            )
            if isinstance(operation, CurrencyConversion)
            else PeriodEquivalentDerivationDraft(
                per_unit=per_unit,
                inputs=(EvidenceDerivationInput(locator=original.locator),),
            ),
            metadata={
                **quantity_context(original.metadata or {}),
                **(
                    {
                        "currency_conversion": {
                            "basis": "selected_rate_snapshot",
                            "from_currency": original.currency,
                            "to_currency": currency,
                            "rate_dates": list(
                                dict.fromkeys(
                                    rate.temporal_scope for rate in inputs[1:]
                                )
                            ),
                            "rate_selection": {
                                key: items[operation.rates]["scope"][key]
                                for key in ("as_of", "rate_policy")
                                if key in items[operation.rates]["scope"]
                            },
                        }
                    }
                    if isinstance(operation, CurrencyConversion)
                    else {}
                ),
                # A conversion changes units, not the selected source population.
                # Retain its owned scope; FX dependencies are already formula
                # edges. Do not reconstruct or hash a duplicate source graph.
                **inherited_source_scope(original.metadata),
                "selection_kind": "relation_row",
                "member_key": row["key"],
            },
        )
    definition = (
        "Currency converted using bound stored FX observations."
        if isinstance(operation, CurrencyConversion)
        else "Recurring rate equivalent; not actual payments or dated cash flows."
    )
    columns[operation.name] = {
        **conversion_shape(source["columns"][operation.field], operation),
        "description": definition,
    }
    return {
        **source,
        "rows": rows,
        "columns": columns,
        "source_paths": list(
            dict.fromkeys(
                [
                    *source["source_paths"],
                    *(
                        items[operation.rates]["source_paths"]
                        if isinstance(operation, CurrencyConversion)
                        else []
                    ),
                ]
            )
        ),
        "default_columns": [
            *(source.get("default_columns") or source["columns"]),
            operation.name,
        ],
    }
