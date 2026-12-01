"""Lower row arithmetic to Ibis and bind its existing Decimal proof edges."""

import ast
import operator
from decimal import Decimal

import ibis
from ibis.expr import datatypes as dt

from vestry.attribution.contracts import (
    CanonicalLiteral,
    EvidenceDerivationInput,
    LiteralSemanticKey,
)
from vestry.attribution.financial_evidence import format_currency
from vestry.attribution.formula_semantics import (
    QUANTITY_SCALE_CONVERSIONS,
    declared_quantity_signature,
    map_expression_variables,
    quantity_literal,
    round_places,
)
from vestry.attribution.scope import inherited_source_scope
from vestry.attribution.semantic_context import aggregate_context, derivation_origin
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    VerifiableDerivationObservation,
)
from vestry.financial_formulas import PERIODIC_FORMULAS, nper_has_finite_solution
from vestry.postgres_decimal import (
    decimal_quotient,
    decimal_round,
    numeric_exp,
    numeric_ln,
    numeric_power,
    numeric_round,
)
from vestry.vql import VQL_DECIMAL_PRECISION
from vestry.vql.quantity_types import field_quantity_shape


def sql_expression(
    expression,
    inputs,
    *,
    rounding_mode="ROUND_HALF_EVEN",
    precision=VQL_DECIMAL_PRECISION,
):
    """Ibis composes SQL columns; there is no Python row arithmetic executor."""
    inputs = tuple(value.cast(dt.decimal) for value in inputs)

    def visit(node):
        if isinstance(node, ast.Name):
            return inputs[int(node.id[1:])]
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return ibis.literal(Decimal(ast.get_source_segment(expression, node)))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp):
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow):
                # PostgreSQL power derives its working scale from the base.
                # Keep working digits before rounding the result to its owned
                # precision, including negative and fractional powers.
                base = decimal_quotient(
                    left,
                    ibis.literal(1),
                    rounding_mode=rounding_mode,
                    precision=precision * 2,
                )
                return decimal_quotient(
                    numeric_power(base, right),
                    ibis.literal(1),
                    rounding_mode=rounding_mode,
                    precision=precision,
                )
            if isinstance(node.op, ast.Div):
                return decimal_quotient(
                    left,
                    right,
                    null_on_zero=False,
                    rounding_mode=rounding_mode,
                    precision=precision,
                )
            arithmetic = {
                ast.Add: operator.add,
                ast.Sub: operator.sub,
                ast.Mult: operator.mul,
            }
            if type(node.op) in arithmetic:
                return decimal_quotient(
                    arithmetic[type(node.op)](left, right),
                    ibis.literal(1),
                    rounding_mode=rounding_mode,
                    precision=precision,
                )
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "quantity":
                return ibis.literal(quantity_literal(node, expression)[0])
            if node.func.id == "round":
                places = round_places(node, precision=precision)
                function = (
                    numeric_round if rounding_mode == "ROUND_HALF_UP" else decimal_round
                )
                return function(visit(node.args[0]), ibis.literal(places, type="int32"))
            args = [visit(arg) for arg in node.args]
            if node.func.id in PERIODIC_FORMULAS:
                formula = PERIODIC_FORMULAS[node.func.id]
                args.extend(ibis.literal(0) for _ in range(5 - len(args)))
                if node.func.id == "nper":
                    finite = nper_has_finite_solution(*args)
                    # Null operands make both branches defined even when
                    # PostgreSQL folds a constant expression before CASE.
                    args[:2] = [finite.ifelse(arg, None) for arg in args[:2]]
                # The nonzero-rate branch is undefined at zero; SQL NULL keeps
                # that unused branch unevaluated while the linear limit owns zero.
                ordinary = [args[0].nullif(0), *args[1:]]
                return (args[0] == 0).ifelse(
                    sql_expression(
                        formula.zero_rate_expression,
                        args,
                        rounding_mode=rounding_mode,
                        precision=precision,
                    ),
                    sql_expression(
                        formula.expression,
                        ordinary,
                        rounding_mode=rounding_mode,
                        precision=precision,
                    ),
                )
            if node.func.id in QUANTITY_SCALE_CONVERSIONS and len(args) == 1:
                return decimal_quotient(
                    args[0] * ibis.literal(QUANTITY_SCALE_CONVERSIONS[node.func.id][3]),
                    ibis.literal(1),
                    rounding_mode=rounding_mode,
                    precision=precision,
                )
            if node.func.id in {"ln", "exp"} and len(args) == 1:
                argument = decimal_quotient(
                    args[0],
                    ibis.literal(1),
                    rounding_mode=rounding_mode,
                    precision=precision * 2,
                )
                return decimal_quotient(
                    (numeric_ln if node.func.id == "ln" else numeric_exp)(argument),
                    ibis.literal(1),
                    rounding_mode=rounding_mode,
                    precision=precision,
                )
            if node.func.id == "abs" and len(args) == 1:
                return args[0].abs()
            if node.func.id in {"min", "max"} and args:
                return (ibis.least if node.func.id == "min" else ibis.greatest)(*args)
        raise ValueError("Unsupported numeric column expression")

    value = visit(ast.parse(expression, mode="eval").body)
    return ibis.and_(*(item.notnull() for item in inputs)).ifelse(value, None)


def bind_column(
    operation, source, observations, output, view_name, values, quantity_type, schema
):
    """Attach SQL-produced quantities to every original operand, without hashes."""
    rows = []
    for row, value in zip(source["rows"], values, strict=True):
        cells = dict(row["cells"])
        rows.append({**row, "cells": cells})
        if operation.expression == "x0":
            # A column alias is the original fact, including NULL or absence.
            # Row and scalar projection share the same source identity.
            if operation.fields[0] in cells:
                cells[operation.name] = cells[operation.fields[0]]
            continue
        if value is None:
            # SQL NULL retains an existing NULL witness or the missing source
            # of an unmatched join. Neither supplies a numeric operand to type.
            null = next(
                (
                    item
                    for field in operation.fields
                    if field in row["cells"]
                    if (item := observations[row["cells"][field]]).literal
                    and item.literal.datatype == "null"
                ),
                None,
            )
            if null is not None:
                cells[operation.name] = null.locator
                continue
            if any(field not in row["cells"] for field in operation.fields):
                continue
        inputs = [observations[row["cells"][field]] for field in operation.fields]
        shape = quantity_type.instantiate(
            [
                field_quantity_shape(source, row, field, observations)
                for field in operation.fields
            ]
        )
        _dimension, unit, currency, per_unit, _ = declared_quantity_signature(
            unit=shape.get("unit") or "1",
            currency=shape.get("currency"),
            per_unit=shape.get("per_unit"),
        )
        measure = shape.get("measure")
        records = output.setdefault("derived", {}).setdefault(view_name, [])
        locator = f"derived.{view_name}.{len(records)}.{operation.name}"
        records.append({operation.name: str(value) if value is not None else None})
        cells[operation.name] = locator
        periods = {item.temporal_scope for item in inputs}
        entities = {item.entity_scope for item in inputs}
        definition = map_expression_variables(
            operation.expression,
            lambda name: operation.fields[int(name[1:])],
        )
        observations[locator] = EvidenceObservation(
            source="calc",
            source_authority="current_run_derivation",
            **derivation_origin(inputs),
            **({"semantic_role": "formula_constant"} if not inputs else {}),
            label=operation.name,
            locator=locator,
            numeric_value=Decimal(value) if value is not None else None,
            literal=CanonicalLiteral(
                datatype="null",
                lexical_value="null",
                semantic_key=LiteralSemanticKey(
                    field_id=operation.name, entity_id=str(row["key"])
                ),
            )
            if value is None
            else None,
            unit=unit,
            currency=currency,
            per_unit=per_unit,
            measure=measure,
            temporal_scope=next(iter(periods)) if len(periods) == 1 else None,
            entity_scope=next(iter(entities)) if len(entities) == 1 else None,
            display_value="null"
            if value is None
            else format_currency(Decimal(value), currency, per_unit=per_unit)
            if currency
            else str(value),
            calculation_method=definition,
            derivation=VerifiableDerivationObservation(
                expression=operation.expression,
                precision=VQL_DECIMAL_PRECISION,
                inputs=tuple(
                    EvidenceDerivationInput(locator=item.locator) for item in inputs
                ),
            ),
            metadata={
                **aggregate_context(inputs),
                # A constant has no numeric source operand. Its expression
                # proves the value; member_key still owns the row occurrence.
                **(inherited_source_scope(inputs[0].metadata) if inputs else {}),
                "selection_kind": "relation_row",
                "member_key": row["key"],
                **({"value_state": "undefined"} if value is None else {}),
            },
        )
    return {
        **source,
        "rows": rows,
        "columns": {
            **source["columns"],
            operation.name: {
                **schema,
                "description": operation.expression,
                **({"nullable": True} if any(v is None for v in values) else {}),
            },
        },
        "default_columns": list(
            dict.fromkeys([*source["default_columns"], operation.name])
        ),
    }
