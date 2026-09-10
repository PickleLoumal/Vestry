"""Shared quantity semantics for deterministic formula production and validation."""

from __future__ import annotations

import ast
import re
from collections.abc import Sequence
from typing import Any, TypeAlias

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
_CURRENCY_CODE_RE = re.compile(r"^[A-Z]{3}$")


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


def quantity_signature_payload(signature: QuantitySignature) -> dict[str, str | None]:
    dimension, unit, currency, per_unit, measure = signature
    return {
        "dimension": dimension,
        "unit": unit,
        "currency": currency,
        "per_unit": per_unit,
        "measure": measure,
    }


def formula_quantity_identity_error_details(
    *,
    input_names: Sequence[str],
    input_signatures: Sequence[QuantitySignature],
    expected_signature: QuantitySignature,
    error: ValueError,
    inferred_signature: QuantitySignature | None = None,
) -> dict[str, Any]:
    """Expose stable identities and correction classes for formula repair."""

    operands = [
        {"input": name, **quantity_signature_payload(signature)}
        for name, signature in zip(input_names, input_signatures, strict=True)
    ]
    message = str(error)
    if "percentage scale" in message:
        corrections = [
            "divide_percent_scale_input_by_ratio_to_percentage_conversion_before_applying_as_ratio"
        ]
    elif (
        "additive operands have different identities" in message
        and len(input_signatures) >= 2
        and len({signature[3] for signature in input_signatures}) > 1
    ):
        corrections = [
            "normalize_period_totals_to_the_same_calendar_unit_before_addition_or_subtraction"
        ]
    elif "declared output identity" in message:
        corrections = ["align_declared_output_with_the_expression_quantity_identity"]
    else:
        corrections = ["normalize_formula_operands_to_compatible_quantity_identities"]
    return {
        "actual_identity": {
            "operands": operands,
            **(
                {"result": quantity_signature_payload(inferred_signature)}
                if inferred_signature
                else {}
            ),
        },
        "expected_identity": quantity_signature_payload(expected_signature),
        "available_corrections": corrections,
    }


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

    def infer_multiplicative_signature(node: ast.BinOp) -> QuantitySignature:
        """Reduce a complete multiplication/division chain by its net units.

        Evaluating the AST pair-by-pair makes dimensional validity depend on
        operand order: ``currency * day / day`` used to fail at the temporary
        ``currency * day`` node even though the complete expression is
        currency-valued. Flattening only the multiplicative chain preserves
        additive-family checks inside each factor while allowing matching
        numerator and denominator units to cancel.
        """

        factors: list[tuple[QuantitySignature, int]] = []

        def collect(current: ast.AST, direction: int = 1) -> None:
            if isinstance(current, ast.BinOp) and isinstance(current.op, ast.Mult):
                collect(current.left, direction)
                collect(current.right, direction)
                return
            if isinstance(current, ast.BinOp) and isinstance(current.op, ast.Div):
                collect(current.left, direction)
                collect(current.right, -direction)
                return
            factors.append((visit(current), direction))

        collect(node)

        base_powers: dict[tuple[str, str, str | None], int] = {}
        duration_powers: dict[str, int] = {}
        base_examples: dict[
            tuple[str, str, str | None], list[tuple[QuantitySignature, int]]
        ] = {}
        duration_examples: dict[str, list[tuple[QuantitySignature, int]]] = {}
        percentage_power = 0

        def add_power(mapping: dict[object, int], key: object, amount: int) -> None:
            mapping[key] = mapping.get(key, 0) + amount

        for signature, direction in factors:
            dimension, unit, currency, per_unit, _measure = signature
            if dimension == "percentage" or _measure == "ratio_to_percentage":
                percentage_power += direction
            if dimension in DIMENSIONLESS_QUANTITY_DIMENSIONS:
                continue
            if dimension == "duration":
                add_power(duration_powers, unit, direction)
                duration_examples.setdefault(unit, []).append((signature, direction))
                continue

            base_key = (dimension, unit, currency)
            add_power(base_powers, base_key, direction)
            base_examples.setdefault(base_key, []).append((signature, direction))
            if per_unit is not None:
                if _CURRENCY_CODE_RE.fullmatch(per_unit):
                    # A currency-valued per_unit marks an FX-style conversion
                    # factor (target amount per one source-currency unit). Its
                    # denominator must cancel in the currency power space, not
                    # the duration space, so CNY * (HKD per CNY) nets to HKD.
                    denominator_key = ("currency", per_unit, per_unit)
                    add_power(base_powers, denominator_key, -direction)
                    base_examples.setdefault(denominator_key, []).append(
                        (signature, -direction)
                    )
                else:
                    add_power(duration_powers, per_unit, -direction)

        # Dividing by an attributed sample count preserves the numerator's
        # displayed quantity identity. This is the existing count contract,
        # now applied after the whole chain has been collected.
        for key, power in tuple(base_powers.items()):
            if key[0] == "count" and power < 0:
                base_powers[key] = 0

        base_powers = {key: power for key, power in base_powers.items() if power}
        duration_powers = {
            unit: power for unit, power in duration_powers.items() if power
        }
        if percentage_power and (base_powers or duration_powers):
            raise ValueError(
                "percentage scale must be converted to a ratio before applying "
                "it to a dimensional quantity"
            )

        has_multiplicative_remainder = any(
            power > 1 for power in (*base_powers.values(), *duration_powers.values())
        ) or (
            bool(base_powers)
            and any(power > 0 for power in duration_powers.values())
        )

        def invalid() -> None:
            if has_multiplicative_remainder:
                raise ValueError("multiplication requires a dimensionless operand")
            raise ValueError(
                "division requires matching identities or a dimensionless divisor"
            )

        if not base_powers:
            if not duration_powers:
                if percentage_power == 1:
                    return ("percentage", "percent", None, None, None)
                return SCALAR_QUANTITY_SIGNATURE
            if len(duration_powers) != 1:
                invalid()
            duration_unit, power = next(iter(duration_powers.items()))
            if power != 1:
                invalid()
            measure = next(
                (
                    signature[4]
                    for signature, direction in duration_examples.get(
                        duration_unit, []
                    )
                    if direction > 0
                ),
                None,
            )
            return ("duration", duration_unit, None, None, measure)

        if len(base_powers) != 1:
            invalid()
        base_key, power = next(iter(base_powers.items()))
        if power != 1:
            invalid()

        per_unit: str | None = None
        if duration_powers:
            if len(duration_powers) != 1:
                invalid()
            duration_unit, duration_power = next(iter(duration_powers.items()))
            if duration_power != -1:
                invalid()
            per_unit = duration_unit

        example = next(
            (
                signature
                for signature, direction in base_examples[base_key]
                if direction > 0
            ),
            base_examples[base_key][0][0],
        )
        measure = example[4]
        if example[3] is not None and _CURRENCY_CODE_RE.fullmatch(example[3]):
            # The surviving factor is an FX conversion (target amount per one
            # source-currency unit). FX is a unit change, not a family change:
            # the additive family belongs to the amount whose currency canceled
            # against the FX factor — the denominator key when multiplying, the
            # FX numerator key when dividing by the rate.
            for canceled_key in (
                ("currency", example[3], example[3]),
                (example[0], example[1], example[2]),
            ):
                converted_amount = next(
                    (
                        signature
                        for signature, direction in base_examples.get(
                            canceled_key, []
                        )
                        if direction > 0 and signature is not example
                    ),
                    None,
                )
                if converted_amount is not None:
                    measure = converted_amount[4]
                    break
        return (base_key[0], base_key[1], base_key[2], per_unit, measure)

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
            if isinstance(node.op, (ast.Mult, ast.Div)):
                return infer_multiplicative_signature(node)
            left = visit(node.left)
            right = visit(node.right)
            if isinstance(node.op, (ast.Add, ast.Sub)):
                return additive_quantity_signature(left, right)
        raise ValueError(f"unsupported expression node {type(node).__name__}")

    return visit(tree)


__all__ = [
    "DIMENSIONLESS_QUANTITY_DIMENSIONS",
    "SCALAR_QUANTITY_SIGNATURE",
    "QuantitySignature",
    "additive_quantity_signature",
    "declared_quantity_signature",
    "formula_quantity_identity_error_details",
    "infer_formula_quantity_signature",
    "quantity_signature",
    "quantity_signature_payload",
    "quantity_signatures_compatible",
]
