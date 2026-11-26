"""Typed comparison operands shared by VQL and transaction event conditions."""

import operator
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import cache
from typing import Annotated, Any, Literal, get_args

from pydantic import BeforeValidator, TypeAdapter, ValidationError

PredicateOperator = Literal[
    "eq", "ne", "lt", "lte", "gt", "gte", "in", "contains", "is_null"
]
COMPARISONS = {
    "eq": operator.eq,
    "ne": operator.ne,
    "lt": operator.lt,
    "lte": operator.le,
    "gt": operator.gt,
    "gte": operator.ge,
}


def finite_decimal(value):
    try:
        parsed = Decimal(str(value))
    except (ValueError, InvalidOperation) as exc:
        raise ValueError("expected a finite decimal") from exc
    if not parsed.is_finite():
        raise ValueError("expected a finite decimal")
    return parsed


def _iso_parser(temporal):
    def parse(value):
        if type(value) is temporal:
            return value
        try:
            return temporal.fromisoformat(value)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"expected an ISO {temporal.__name__}") from exc

    return parse


_NUMBER = Annotated[Decimal, BeforeValidator(finite_decimal)]
_LITERAL_TYPES = {
    "number": _NUMBER,
    "integer": _NUMBER,
    "quantity": _NUMBER,
    "date": Annotated[date, BeforeValidator(_iso_parser(date))],
    "date-time": Annotated[datetime, BeforeValidator(_iso_parser(datetime))],
    "boolean": bool,
    "string": str,
    "tags": list[str],
    "array": list[Any],
    "object": dict[str, Any],
}


def operand_type(op, kind=None):
    """An unbound field has only syntax. A bound field also has a literal type."""
    scalar = _LITERAL_TYPES.get(kind, Any)
    if op == "is_null":
        operand = type(None)
    elif op == "contains":
        if kind not in {None, "string", "tags"}:
            raise ValueError("contains requires text operands")
        operand = str
    elif op == "in":
        operand = list[scalar | None]
    elif op in {"eq", "ne"}:
        operand = scalar | None
    elif op in COMPARISONS:
        operand = (str | int | float | bool) if scalar is Any else scalar
    else:
        raise ValueError("unsupported comparison operator")
    return operand


@cache
def _adapter(operand):
    return TypeAdapter(operand)


def comparison_operand(op, value, kind=None):
    try:
        return _adapter(operand_type(op, kind)).validate_python(value, strict=True)
    except ValidationError as exc:
        reason = (
            "is_null is unary; omit value"
            if op == "is_null"
            else exc.errors(include_url=False)[0]["msg"]
        )
        raise ValueError(reason) from exc


def operand_rules(operators, kind=None, *, selector):
    """Generate the operand constraints from the same strict literal adapters."""
    groups = {}
    for op in operators:
        signature = (op not in {"eq", "ne", "is_null"}, operand_type(op, kind))
        groups.setdefault(signature, []).append(op)
    return [
        {
            "if": {"properties": {selector: {"enum": ops}}, "required": [selector]},
            "then": {
                "properties": {"value": _adapter(operand).json_schema()},
                **({"required": ["value"]} if required else {}),
            },
        }
        for (required, operand), ops in groups.items()
    ]


def predicate_schema(schema):
    schema["allOf"] = operand_rules(get_args(PredicateOperator), selector="op")
