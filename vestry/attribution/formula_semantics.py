"""Shared quantity semantics for deterministic formula production and validation."""

from __future__ import annotations

import ast
import re
from typing import TypeAlias

from vestry.attribution.contracts import CanonicalQuantity
from vestry.attribution.quantity_parser import normalize_visible_unit

QuantitySignature: TypeAlias = tuple[
    str,
    str,
    str | None,
    str | None,
    str | None,
]

SCALAR_QUANTITY_SIGNATURE: QuantitySignature = ("scalar", "1", None, None, None)
DIMENSIONLESS_QUANTITY_DIMENSIONS = frozenset({"scalar", "percentage", "ratio", "rate"})
_VARIABLE_RE = re.compile(r"^x(?P<ordinal>[0-9]+)$")


def quantity_signature(quantity: CanonicalQuantity | None) -> QuantitySignature | None:
    if quantity is None:
        return None
    return (
        quantity.dimension,
        normalize_visible_unit(quantity.canonical_unit),
        quantity.currency,
        quantity.per_unit,
        quantity.measure,
    )


def declared_quantity_signature(
    *,
    unit: str,
    currency: str | None = None,
    per_unit: str | None = None,
) -> QuantitySignature:
    normalized_unit = unit.strip().lower()
    normalized_currency = currency.strip().upper() if currency else None
    if normalized_unit == "currency":
        if not normalized_currency:
            raise ValueError("currency output requires an ISO currency")
        return (
            "currency",
            normalized_currency,
            normalized_currency,
            per_unit,
            None,
        )
    if normalized_unit in {"percentage", "percent", "%"}:
        return ("percentage", "percent", None, None, None)
    if normalized_unit in {"day", "days", "month", "months", "year", "years"}:
        canonical_duration = normalized_unit.removesuffix("s")
        return ("duration", canonical_duration, None, None, None)
    if normalized_unit == "count":
        return ("count", "count", None, None, None)
    if normalized_unit in {"ratio", "multiple", "x"}:
        return ("ratio", normalize_visible_unit(normalized_unit), None, None, None)
    if normalized_unit in {"rate", "bps", "basis_points"}:
        return ("rate", normalize_visible_unit(normalized_unit), None, None, None)
    return SCALAR_QUANTITY_SIGNATURE


def quantity_signatures_compatible(
    left: QuantitySignature | None,
    right: QuantitySignature | None,
) -> bool:
    if left == right:
        return True
    if left is None or right is None:
        return False
    if left[:4] == right[:4] and (left[4] is None or right[4] is None):
        return True
    return (
        left[0] in DIMENSIONLESS_QUANTITY_DIMENSIONS
        and right[0] in DIMENSIONLESS_QUANTITY_DIMENSIONS
    )


def additive_quantity_signature(
    left: QuantitySignature,
    right: QuantitySignature,
) -> QuantitySignature:
    """Return the shared quantity identity for a valid additive pair.

    ``measure`` is the producer-owned additive family. A missing family may
    inherit the other operand's family, but two different named families are
    never made compatible by discarding their identity.
    """

    if left[:4] != right[:4]:
        raise ValueError("additive operands have different identities")
    left_measure = left[4]
    right_measure = right[4]
    if left_measure is not None and right_measure is not None:
        if left_measure != right_measure:
            raise ValueError("additive operands belong to different additive families")
        return left
    return (*left[:4], left_measure or right_measure)


def infer_formula_quantity_signature(
    expression: str,
    input_signatures: tuple[QuantitySignature | None, ...],
) -> QuantitySignature:
    """Infer one expression's quantity identity and reject invalid arithmetic."""

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("invalid expression syntax") from exc

    def visit(node: ast.AST) -> QuantitySignature:
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Name):
            match = _VARIABLE_RE.fullmatch(node.id)
            if match is None:
                raise ValueError(f"unknown variable {node.id}")
            ordinal = int(match.group("ordinal"))
            if ordinal >= len(input_signatures):
                raise ValueError(f"input x{ordinal} is not declared")
            signature = input_signatures[ordinal]
            if signature is None:
                raise ValueError(f"input x{ordinal} has no canonical quantity")
            return signature
        if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
            return SCALAR_QUANTITY_SIGNATURE
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return visit(node.operand)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "round"
            and len(node.args) == 2
            and not node.keywords
        ):
            return visit(node.args[0])
        if isinstance(node, ast.BinOp):
            left = visit(node.left)
            right = visit(node.right)
            if isinstance(node.op, (ast.Add, ast.Sub)):
                return additive_quantity_signature(left, right)
            if isinstance(node.op, ast.Mult):
                left_dimensionless = left[0] in DIMENSIONLESS_QUANTITY_DIMENSIONS
                right_dimensionless = right[0] in DIMENSIONLESS_QUANTITY_DIMENSIONS
                if left_dimensionless and right_dimensionless:
                    return SCALAR_QUANTITY_SIGNATURE
                if left_dimensionless:
                    return right
                if right_dimensionless:
                    return left
                if left[3] is not None and left[3] == right[1]:
                    return (left[0], left[1], left[2], None, left[4])
                if right[3] is not None and right[3] == left[1]:
                    return (right[0], right[1], right[2], None, right[4])
                raise ValueError("multiplication requires a dimensionless operand")
            if isinstance(node.op, ast.Div):
                left_dimensionless = left[0] in DIMENSIONLESS_QUANTITY_DIMENSIONS
                right_dimensionless = right[0] in DIMENSIONLESS_QUANTITY_DIMENSIONS
                if left == right or (left_dimensionless and right_dimensionless):
                    return SCALAR_QUANTITY_SIGNATURE
                if right_dimensionless:
                    return left
                if right[0] == "count":
                    # A count is an attributed sample size, not an untyped
                    # constant. Dividing a total by that sample size produces
                    # the same displayed quantity dimension (for example,
                    # currency total / distinct activity-date count).
                    return left
                if right[0] == "duration" and left[0] in {"currency", "count"}:
                    return (left[0], left[1], left[2], right[1], left[4])
                if (
                    left[0] in {"currency", "count"}
                    and right[0] == left[0]
                    and right[1] == left[1]
                    and right[2] == left[2]
                    and left[3] is None
                    and right[3] is not None
                ):
                    return ("duration", right[3], None, None, None)
                raise ValueError(
                    "division requires matching identities or a dimensionless divisor"
                )
        raise ValueError(f"unsupported expression node {type(node).__name__}")

    return visit(tree)


__all__ = [
    "DIMENSIONLESS_QUANTITY_DIMENSIONS",
    "SCALAR_QUANTITY_SIGNATURE",
    "QuantitySignature",
    "additive_quantity_signature",
    "declared_quantity_signature",
    "infer_formula_quantity_signature",
    "quantity_signature",
    "quantity_signatures_compatible",
]
