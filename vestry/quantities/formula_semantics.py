"""Shared quantity semantics for deterministic formula production and validation."""

from __future__ import annotations

import _pydecimal
import ast
import decimal
import io
import re
import statistics
import tokenize
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any

from vestry.financial_formulas import PERIODIC_FORMULAS, nper_has_finite_solution
from vestry.quantities.types import CanonicalQuantity
from vestry.quantities.units import normalize_visible_unit
from vestry.vql.sdk.ledger_client.presentation import DECIMAL_RATIO_UNITS


@dataclass(frozen=True)
class QuantityParameter:
    """An unevaluated currency/period coordinate in a compiled expression.

    The quantity algebra treats it as the same unit variable wherever the same
    source coordinate occurs. Concrete source quantities still use ISO/period
    strings; no placeholder currency is invented or stored.
    """

    kind: str
    coordinate: object


def _currency_coordinate(value):
    return (
        value.kind == "currency"
        if isinstance(value, QuantityParameter)
        else bool(_CURRENCY_CODE_RE.fullmatch(value))
    )


type QuantitySignature = tuple[
    str,
    str | QuantityParameter,
    str | QuantityParameter | None,
    str | QuantityParameter | None,
    str | None,
]

SCALAR_QUANTITY_SIGNATURE: QuantitySignature = ("scalar", "1", None, None, None)
DIMENSIONLESS_QUANTITY_DIMENSIONS = frozenset({"scalar", "percentage", "ratio", "rate"})
# Explicit changes of representation, shared by SQL execution and proof evaluation.
# Arithmetic constants do not declare whether a caller intended a scale conversion.
QUANTITY_SCALE_CONVERSIONS = {
    "percent_to_ratio": ("percentage", "ratio", "ratio", Decimal("0.01")),
    "ratio_to_percent": ("ratio", "percentage", "percent", Decimal("100")),
}
_VARIABLE_RE = re.compile(r"^x(?P<ordinal>[0-9]+)$")
_CURRENCY_CODE_RE = re.compile(r"^[A-Z]{3}$")
_COUNT_NAME_RE = re.compile(r"[a-z][a-z0-9_]*")
_PERIODS = {
    "month": ("calendar", 1),
    "quarter": ("calendar", 3),
    "year": ("calendar", 12),
    "day": ("day", 1),
    "week": ("day", 7),
}
DECLARED_UNIT_DIMENSIONS = {
    "percent": "percentage",
    "percentage_point": "percentage",
    **dict.fromkeys(_PERIODS, "duration"),
    "count": "count",
    "ratio": "ratio",
    "multiple": "ratio",
    "x": "ratio",
    "rate": "rate",
    "bps": "rate",
    "basis_points": "rate",
    "scalar": "scalar",
    "1": "scalar",
}


def quantity_unit_syntax() -> str:
    """Describe the unit parser's vocabulary without a second validator."""
    return (
        "Quantity unit: a three-uppercase-letter currency code, or "
        + ", ".join(DECLARED_UNIT_DIMENSIONS)
        + ". An optional /period denominator uses "
        + ", ".join(_PERIODS)
        + ", a currency, or a named counting unit. A lowercase identifier such as seat "
        "denotes a distinct count; EUR/seat multiplied by seat yields EUR."
    )


def period_conversion_expression(source: str | None, target: str) -> str:
    """Exact rate equivalence, without assuming days in a calendar month/year."""
    if source not in _PERIODS or target not in _PERIODS:
        raise ValueError("Period equivalence requires a typed recurring rate")
    source_family, source_length = _PERIODS[source]
    target_family, target_length = _PERIODS[target]
    if source_family != target_family:
        raise ValueError(
            "Calendar and fixed-day rates require a dated occurrence query, "
            "not an implicit conversion"
        )
    factor = Fraction(target_length, source_length)
    return "x0" if factor == 1 else f"x0*{factor.numerator}/{factor.denominator}"


def verify_period_equivalent(formula, output, source):
    """Replay an explicit rate operation, including its complete quantity identity."""
    original, actual = source.quantity, output.quantity
    if original is None or actual is None:
        return False
    expression = period_conversion_expression(original.per_unit, formula.per_unit)
    value, _, _ = evaluate_decimal_expression(expression, (original.decimal_value,))
    return value == actual.decimal_value and quantity_signature(actual) == (
        original.dimension,
        original.canonical_unit,
        original.currency,
        formula.per_unit,
        original.measure,
    )


def expression_variables(expression: str) -> tuple[tokenize.TokenInfo, ...]:
    """Operand identifiers, excluding function calls and preserving exact text."""
    tokens = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(expression).readline):
            if token.type not in {tokenize.NL, tokenize.COMMENT}:
                tokens.append(token)
    except (tokenize.TokenError, IndentationError):
        # Failed historical calls still need reference rebinding. The arithmetic
        # evaluator, not this lexical scan, owns expression syntax validation.
        pass
    return tuple(
        token
        for index, token in enumerate(tokens)
        if token.type == tokenize.NAME
        and (index + 1 == len(tokens) or tokens[index + 1].string != "(")
        and (index == 0 or tokens[index - 1].string != ".")
        and (index + 1 == len(tokens) or tokens[index + 1].string != ".")
    )


def map_expression_variables(expression: str, replace: Callable[[str], str]) -> str:
    offsets = [0]
    for line in expression.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    for token in reversed(expression_variables(expression)):
        start = offsets[token.start[0] - 1] + token.start[1]
        end = offsets[token.end[0] - 1] + token.end[1]
        expression = expression[:start] + replace(token.string) + expression[end:]
    return expression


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


def pricing_basis(name: str) -> str:
    """Keep business counts distinct even when prose renders them as generic counts."""
    raw = name.strip().removeprefix("count:")
    unit = normalize_visible_unit(raw)
    return raw if unit == "count" else unit


def declared_quantity_signature(
    *,
    unit: str,
    currency: str | None = None,
    per_unit: str | None = None,
) -> QuantitySignature:
    numerator, separator, denominator = unit.partition("/")
    normalized_unit = normalize_visible_unit(numerator)
    normalized_currency = currency.strip().upper() if currency else None
    basis = denominator if separator else per_unit
    per_unit = pricing_basis(basis) if basis else None
    if separator and not (
        per_unit in DECLARED_UNIT_DIMENSIONS
        or (
            _COUNT_NAME_RE.fullmatch(per_unit or "")
            or _CURRENCY_CODE_RE.fullmatch(per_unit or "")
        )
    ):
        raise ValueError(f"Invalid quantity denominator: {unit!r}")
    if normalized_unit and _CURRENCY_CODE_RE.fullmatch(normalized_unit):
        normalized_currency = normalized_unit
        normalized_unit = "currency"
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
    if normalized_unit in {None, "scalar", "1"}:
        return ("scalar", "1", None, per_unit, None)
    name = pricing_basis(numerator)
    if _COUNT_NAME_RE.fullmatch(name) and name not in DECLARED_UNIT_DIMENSIONS:
        return ("count", f"count:{name}", None, per_unit, None)
    if dimension := DECLARED_UNIT_DIMENSIONS.get(normalized_unit):
        return (dimension, normalized_unit, None, per_unit, None)
    raise ValueError(f"Unknown quantity unit: {unit!r}")


def round_places(node: ast.Call, *, precision: int | None = None) -> int:
    """Read the optional decimal-place argument without evaluating it as a quantity."""
    if len(node.args) not in (1, 2) or node.keywords:
        raise ValueError("round requires a value and optional decimal places")
    if len(node.args) == 1:
        return 0
    places = node.args[1]
    if not isinstance(places, ast.Constant) or type(places.value) is not int:
        raise ValueError("round decimal places must be a nonnegative integer literal")
    if places.value < 0 or (precision is not None and places.value > precision):
        raise ValueError("round decimal places are outside formula precision")
    return places.value


def quantity_literal(
    node: ast.Call, expression: str
) -> tuple[Decimal, QuantitySignature]:
    """Construct a constant magnitude and unit, not a cast of measured sources."""
    if (
        len(node.args) != 2
        or node.keywords
        or not isinstance(node.args[1], ast.Constant)
        or not isinstance(node.args[1].value, str)
    ):
        raise ValueError("quantity(number, 'unit') requires a numeric literal and unit")
    magnitude = node.args[0]
    number = magnitude.operand if isinstance(magnitude, ast.UnaryOp) else magnitude
    if (
        not isinstance(number, ast.Constant)
        or type(number.value) not in {int, float}
        or (
            isinstance(magnitude, ast.UnaryOp)
            and not isinstance(magnitude.op, (ast.UAdd, ast.USub))
        )
    ):
        raise ValueError(
            "quantity constructs a literal; source values retain their units"
        )
    value = Decimal(ast.get_source_segment(expression, number))
    if isinstance(magnitude, ast.UnaryOp) and isinstance(magnitude.op, ast.USub):
        value = value.copy_negate()
    return value, declared_quantity_signature(unit=node.args[1].value)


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
        left[0] in {"scalar", "ratio", "rate"}
        and right[0] in {"scalar", "ratio", "rate"}
        and left[1] in DECIMAL_RATIO_UNITS
        and right[1] in DECIMAL_RATIO_UNITS
        and left[3] == right[3]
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
    """Validate units; metric names describe provenance, not physical dimensions.

    A reserve target and an asset balance can form a funding gap. Their distinct
    measures remain on the source operands. Only shared metadata survives:
    unknown or mixed meaning cannot become a later operand's specific measure.
    """

    if left[0] == right[0] == "percentage" and left[1] != right[1]:
        # Absolute rates and their percentage-point adjustments share a scale.
        # The operation owns whether its output is a rate or a difference.
        left = (left[0], "percent", *left[2:])
        right = (right[0], "percent", *right[2:])
    if left[:4] != right[:4]:
        if left[:3] == right[:3]:
            correction = (
                "Amounts and rates have different units. Divide an amount by a "
                "typed duration to obtain a rate, or multiply a rate by a typed "
                "duration to obtain an amount."
            )
        elif left[0] == right[0] == "currency":
            correction = (
                "Convert currencies with a bound exchange-rate source before "
                "adding or subtracting."
            )
        elif "scalar" in (left[0], right[0]):
            correction = (
                "A scalar has no currency or counting unit. Use a source reference "
                "with the corresponding unit; copying a source number does not "
                "bind that source."
            )
        else:
            correction = (
                "These dimensions cannot be added or subtracted; "
                "use a dimensionally valid formula."
            )
        raise ValueError(
            "additive operands have different identities: "
            f"left={quantity_signature_payload(left)}, "
            f"right={quantity_signature_payload(right)}. {correction}"
        )
    left_measure = left[4]
    right_measure = right[4]
    # Dated projections declare two independent conservation equations.
    # A cash movement rolls a liquid position forward. Recognized income and
    # expense accumulate separately, even when all three share a currency.
    measures = {left_measure, right_measure}
    if "recognized_flow" in measures and measures & {
        "liquid_balance",
        "liquid_movement",
    }:
        raise ValueError(
            "Recognized flows and cash effects are distinct. Use net_change for "
            "period surplus and cash_change for liquid balances."
        )
    measure = left_measure if left_measure == right_measure else None
    return (*left[:4], measure)


def infer_formula_quantity_signature(
    expression: str,
    input_signatures: tuple[QuantitySignature | None, ...],
    *,
    output_signature: QuantitySignature | None = None,
    parameter_bindings: dict[QuantityParameter, object] | None = None,
) -> QuantitySignature:
    """Infer one expression's quantity identity and reject invalid arithmetic."""

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("invalid expression syntax") from exc

    bindings = parameter_bindings if parameter_bindings is not None else {}

    def resolve(value):
        while isinstance(value, QuantityParameter) and value in bindings:
            value = bindings[value]
        return value

    def normalize(signature):
        resolved = tuple(resolve(value) for value in signature)
        # A symbolic currency quotient can become dimensionless when its
        # parameters are instantiated by another part of the expression.
        if resolved[0] == "currency" and resolved[2] == resolved[3]:
            return ("ratio", "ratio", None, None, None)
        if resolved[0] in {"ratio", "rate"} and resolved[1] in DECIMAL_RATIO_UNITS:
            return ("ratio", "ratio", *resolved[2:])
        return resolved

    def equate(left, right):
        left, right = resolve(left), resolve(right)
        if left == right:
            return
        if not isinstance(left, QuantityParameter):
            left, right = right, left
        if not isinstance(left, QuantityParameter):
            return
        if isinstance(right, QuantityParameter):
            if left.kind != right.kind:
                return
        elif left.kind == "currency":
            if not isinstance(right, str) or not _CURRENCY_CODE_RE.fullmatch(right):
                return
        elif right is not None and right not in _PERIODS:
            return
        bindings[left] = right

    def same_units(left, right):
        left, right = normalize(left), normalize(right)
        if left[0] == right[0]:
            for a, b in zip(left[1:4], right[1:4], strict=True):
                equate(a, b)
        return normalize(left), normalize(right)

    def literal_zero(node: ast.AST) -> bool:
        while isinstance(node, ast.UnaryOp) and isinstance(
            node.op, (ast.UAdd, ast.USub)
        ):
            node = node.operand
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mult):
                return literal_zero(node.left) or literal_zero(node.right)
            if isinstance(node.op, ast.Div):
                return literal_zero(node.left)
        return (
            isinstance(node, ast.Constant)
            and type(node.value) in {int, float}
            and Decimal(ast.get_source_segment(expression, node)).is_zero()
        )

    def infer_multiplicative_signature(node: ast.BinOp) -> QuantitySignature:
        """Reduce a complete multiplication/division chain by its net units.

        Evaluating the AST pair-by-pair makes dimensional validity depend on
        operand order: ``currency * day / day`` used to fail at the temporary
        ``currency * day`` node even though the complete expression is
        currency-valued. Flattening only the multiplicative chain preserves
        additive unit checks inside each factor while allowing matching
        numerator and denominator units to cancel.
        """

        factors: list[tuple[QuantitySignature, int]] = []
        literal_percent_scale = 0

        def collect(current: ast.AST, direction: int = 1) -> None:
            nonlocal literal_percent_scale
            if isinstance(current, ast.BinOp) and isinstance(current.op, ast.Mult):
                collect(current.left, direction)
                collect(current.right, direction)
                return
            if isinstance(current, ast.BinOp) and isinstance(current.op, ast.Div):
                collect(current.left, direction)
                collect(current.right, -direction)
                return
            if isinstance(current, ast.UnaryOp) and isinstance(
                current.op, (ast.UAdd, ast.USub)
            ):
                collect(current.operand, direction)
                return
            surface = ast.get_source_segment(expression, current)
            if not expression_variables(surface):
                # Percent sources store 15, not 0.15. Ordinary /100 and *0.01
                # express the same scale conversion as a typed formula constant.
                # Closed arithmetic factors use the numeric evaluator too:
                # x*(6+6) and x*12 must have the same quantity identity.
                literal = (
                    Decimal(surface)
                    if isinstance(current, ast.Constant)
                    and type(current.value) in {int, float}
                    else evaluate_decimal_expression(surface, ())[0]
                ).copy_abs()
                literal_percent_scale += {Decimal(100): 1, Decimal("0.01"): -1}.get(
                    literal, 0
                ) * direction
            signature = visit(current)
            factors.append((signature, direction))

        collect(node)

        base_powers: dict[tuple[str, str, str | None], int] = {}
        basis_powers: dict[str, int] = {}
        base_examples: dict[
            tuple[str, str, str | None], list[tuple[QuantitySignature, int]]
        ] = {}
        basis_examples: dict[str, list[tuple[QuantitySignature, int]]] = {}
        percentage_power = 0

        def add_power(mapping: dict[object, int], key: object, amount: int) -> None:
            mapping[key] = mapping.get(key, 0) + amount

        for signature, direction in factors:
            signature = normalize(signature)
            dimension, unit, currency, per_unit, _measure = signature
            if dimension == "percentage" or _measure == "ratio_to_percentage":
                percentage_power += direction
            if per_unit is not None:
                if _currency_coordinate(per_unit):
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
                    add_power(basis_powers, per_unit, -direction)
            if dimension in DIMENSIONLESS_QUANTITY_DIMENSIONS:
                continue
            # A generic row count scales an amount. A named count carries the
            # pricing basis and cancels only a denominator with that name.
            if (
                dimension == "count"
                and unit == "count"
                and any(
                    s[0] not in DIMENSIONLESS_QUANTITY_DIMENSIONS | {"count"}
                    for s, _ in factors
                )
            ):
                continue
            named_count = (
                dimension == "count"
                and isinstance(unit, str)
                and unit.startswith("count:")
            )
            if dimension == "duration" or named_count:
                if dimension == "count":
                    unit = unit.removeprefix("count:")
                add_power(basis_powers, unit, direction)
                basis_examples.setdefault(unit, []).append((signature, direction))
                continue

            base_key = (dimension, unit, currency)
            add_power(base_powers, base_key, direction)
            base_examples.setdefault(base_key, []).append((signature, direction))

        if percentage_power * literal_percent_scale < 0:
            # Normalizing a percent operand consumes the corresponding scale
            # factor. Only the remainder can scale the resulting ratio again.
            conversion = min(abs(percentage_power), abs(literal_percent_scale))
            direction = 1 if percentage_power > 0 else -1
            percentage_power -= direction * conversion
            literal_percent_scale += direction * conversion

        base_powers = {key: power for key, power in base_powers.items() if power}
        basis_powers = {unit: power for unit, power in basis_powers.items() if power}
        if percentage_power and (
            base_powers or any(power > 0 for power in basis_powers.values())
        ):
            raise ValueError(
                "percentage scale must be converted to a ratio before applying "
                "it to a dimensional quantity"
            )

        def invalid() -> None:
            remaining = {
                **{unit: power for (_, unit, _), power in base_powers.items()},
                **basis_powers,
            }
            raise ValueError(
                f"Unresolved product units {remaining} in "
                f"{ast.get_source_segment(expression, node)!r}. "
                "Positive powers are numerator units; "
                "negative powers are denominators. "
                "Numeric literals have no source currency or cadence. "
                "Bind the actual amounts by their source references before converting "
                "currency or period; copying their numbers is not a source binding."
            )

        if not base_powers:
            if not basis_powers:
                # A dimensionless ratio explicitly scaled by 100 has the same
                # percentage identity inline as when published in a prior row.
                # Multiplying money (or a plain scalar) by 100 is not a ratio.
                scaled_ratio = literal_percent_scale == 1 and (
                    bool(base_examples or basis_examples)
                    or any(s[0] in {"ratio", "rate"} for s, _ in factors)
                )
                if percentage_power == 1 or scaled_ratio:
                    units = {s[1] for s, _ in factors if s[0] == "percentage"}
                    unit = (
                        "percentage_point"
                        if units == {"percentage_point"} and not scaled_ratio
                        else "percent"
                    )
                    return ("percentage", unit, None, None, None)
                if not percentage_power and (
                    base_examples
                    or basis_examples
                    or any(s[0] in {"percentage", "ratio", "rate"} for s, _ in factors)
                ):
                    # Keep normalized proportions through arithmetic. Collapsing
                    # percent / 100 to a plain scalar loses the scale when a
                    # complement or difference is later converted back to percent.
                    return ("ratio", "ratio", None, None, None)
                return SCALAR_QUANTITY_SIGNATURE
            numerators = [unit for unit, power in basis_powers.items() if power == 1]
            denominators = [unit for unit, power in basis_powers.items() if power == -1]
            if len(numerators) + len(denominators) != len(basis_powers):
                invalid()
            if len(numerators) > 1 or len(denominators) > 1:
                invalid()
            per_unit = denominators[0] if denominators else None
            if not numerators:
                if percentage_power == 1:
                    units = {s[1] for s, _ in factors if s[0] == "percentage"}
                    unit = (
                        "percentage_point"
                        if units == {"percentage_point"}
                        else "percent"
                    )
                    return ("percentage", unit, None, per_unit, None)
                if percentage_power:
                    invalid()
                dimensionless_sources = [
                    s
                    for s, direction in factors
                    if direction > 0 and s[0] in {"ratio", "rate"}
                ]
                numerator = (
                    dimensionless_sources[0]
                    if len(dimensionless_sources) == 1
                    else SCALAR_QUANTITY_SIGNATURE
                )
                return (*numerator[:3], per_unit, numerator[4])
            duration_unit = numerators[0]
            measure = next(
                (
                    signature[4]
                    for signature, direction in basis_examples.get(duration_unit, [])
                    if direction > 0
                ),
                None,
            )
            if (
                isinstance(duration_unit, str)
                and duration_unit not in DECLARED_UNIT_DIMENSIONS
                and _COUNT_NAME_RE.fullmatch(duration_unit)
            ):
                return ("count", f"count:{duration_unit}", None, per_unit, measure)
            return ("duration", duration_unit, None, per_unit, measure)

        # A quotient of currency amounts is the same target/source identity
        # as a quoted FX rate; retain both units for subsequent conversions.
        if (
            len(base_powers) == 2
            and not basis_powers
            and set(base_powers.values()) == {-1, 1}
            and all(key[0] == "currency" for key in base_powers)
        ):
            target = next(key for key, power in base_powers.items() if power == 1)
            source = next(key for key, power in base_powers.items() if power == -1)
            return ("currency", target[1], target[2], source[1], "fx_rate")

        if len(base_powers) != 1:
            invalid()
        base_key, power = next(iter(base_powers.items()))
        if power != 1:
            invalid()

        per_unit: str | None = None
        if basis_powers:
            if len(basis_powers) != 1:
                invalid()
            duration_unit, duration_power = next(iter(basis_powers.items()))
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
        if example[3] is not None and _currency_coordinate(example[3]):
            # The surviving factor is an FX conversion (target amount per one
            # source-currency unit). FX preserves the source measure:
            # it belongs to the amount whose currency canceled
            # against the FX factor — the denominator key when multiplying, the
            # FX numerator key when dividing by the rate.
            for canceled_key in (
                ("currency", example[3], example[3]),
                (example[0], example[1], example[2]),
            ):
                converted_amount = next(
                    (
                        signature
                        for signature, direction in base_examples.get(canceled_key, [])
                        if direction > 0 and signature is not example
                    ),
                    None,
                )
                if converted_amount is not None:
                    measure = converted_amount[4]
                    break
        return (base_key[0], base_key[1], base_key[2], per_unit, measure)

    def combine_additive(node, left, right):
        left, right = same_units(left, right)
        # An untyped literal zero stays neutral through dimensionless
        # scaling. A measured zero keeps its currency and cadence.
        # Numeric evaluation still rejects division by zero.
        if left[0] in {"scalar", "ratio"} and literal_zero(node.left):
            return right
        if right[0] in {"scalar", "ratio"} and literal_zero(node.right):
            return left
        # Counting/time offsets and percentage points inherit the
        # operand's unit. Source operands retain their own identity.
        literal_dimensions = {
            "duration",
            "percentage",
            "ratio",
            "rate",
            "count",
        }
        if right[0] in literal_dimensions and isinstance(node.left, ast.Constant):
            left = right
        if left[0] in literal_dimensions and isinstance(node.right, ast.Constant):
            right = left
        result = additive_quantity_signature(left, right)
        if {left[4], right[4]} == {"liquid_balance", "liquid_movement"}:
            if isinstance(node.op, ast.Sub) and left[4] == "liquid_movement":
                raise ValueError("Subtract movements from a liquid balance")
            return (*result[:4], "liquid_balance")
        if left[4] == right[4] == "liquid_balance" and isinstance(node.op, ast.Sub):
            return (*result[:4], "liquid_movement")
        if (
            isinstance(node.op, ast.Sub)
            and left[0] == right[0] == "percentage"
            and left[1] == right[1] == "percent"
            and not isinstance(node.left, ast.Constant)
            and not isinstance(node.right, ast.Constant)
        ):
            result = (result[0], "percentage_point", *result[2:])
        return result

    def infer_additive_signature(node):
        # Preserve AST evaluation order without using one Python frame per row.
        signatures = {}
        pending = [(node, False)]
        while pending:
            current, expanded = pending.pop()
            if isinstance(current, ast.BinOp) and isinstance(
                current.op, (ast.Add, ast.Sub)
            ):
                if not expanded:
                    pending.extend(
                        ((current, True), (current.right, False), (current.left, False))
                    )
                else:
                    signatures[current] = combine_additive(
                        current, signatures[current.left], signatures[current.right]
                    )
            else:
                signatures[current] = visit(current)
        return signatures[node]

    def normalize_dimensionless(signature):
        signature = normalize(signature)
        if signature[0] == "currency" and signature[3] is not None:
            equate(signature[2], signature[3])
        return normalize(signature)

    def require_dimensionless(*signatures):
        if any(
            normalized[0] not in {"scalar", "ratio", "count"}
            or (normalized[0] == "count" and normalized[1] != "count")
            or normalized[3] is not None
            for normalized in map(normalize_dimensionless, signatures)
        ):
            raise ValueError(
                "Exponentiation and logarithms require dimensionless ratios; "
                "normalize percentage scales and time intervals first"
            )

    def infer_periodic(node):
        name = node.func.id
        formula = PERIODIC_FORMULAS[name]
        if not formula.minimum_arguments <= len(node.args) <= 5:
            raise ValueError(f"{name} takes {formula.minimum_arguments} to 5 arguments")
        if len(node.args) == 5 and not (
            isinstance(node.args[4], ast.Constant)
            and type(node.args[4].value) in {int, float}
            and node.args[4].value in {0, 1}
        ):
            raise ValueError(f"{name} payment timing is literal 0 (end) or 1 (begin)")
        signatures = [normalize(visit(arg)) for arg in node.args]
        rate = normalize_dimensionless(signatures[0])
        if rate[:2] not in {("scalar", "1"), ("ratio", "ratio")}:
            raise ValueError(f"{name} rate is a decimal ratio per payment period")
        period = rate[3]
        if (
            period is not None
            and period not in _PERIODS
            and not isinstance(period, QuantityParameter)
        ):
            raise ValueError(f"{name} requires a time cadence, not a currency quotient")
        if name != "nper":
            duration = signatures[1]
            if duration[0] == "duration":
                equate(period, duration[1])
                period = resolve(period) if period is not None else duration[1]
                if period != resolve(duration[1]):
                    raise ValueError(
                        f"{name} rate and duration use different payment periods"
                    )
            else:
                require_dimensionless(duration)
        payment_index = 1 if name == "nper" else 2 if name in {"fv", "pv"} else None
        money_indices = (1, 2, 3) if name == "nper" else (2, 3)
        amounts = []
        for index in money_indices:
            if index >= len(signatures):
                continue
            shape = signatures[index]
            if shape[0] == "scalar" and literal_zero(node.args[index]):
                continue
            if shape[0] != "currency":
                raise ValueError(f"{name} cash flows require currency-valued inputs")
            if index == payment_index and shape[3] is not None:
                if shape[3] not in _PERIODS and not isinstance(
                    shape[3], QuantityParameter
                ):
                    raise ValueError(f"{name} payment requires a time cadence")
                equate(period, shape[3])
                period = resolve(period) if period is not None else shape[3]
                if period != resolve(shape[3]):
                    raise ValueError(
                        f"{name} payment and rate/duration cadences differ"
                    )
            elif index != payment_index and shape[3] is not None:
                raise ValueError(
                    f"{name} present/future capital is an amount, not a rate"
                )
            amounts.append((shape[0], shape[1], shape[2], None, None))
        if not amounts:
            raise ValueError(f"{name} requires a monetary source or typed zero")
        money = amounts[0]
        for other in amounts[1:]:
            money = additive_quantity_signature(*same_units(money, other))
        if name == "nper":
            return (
                ("duration", period, None, None, None)
                if period
                else ("count", "count", None, None, None)
            )
        return (*money[:3], period if name == "pmt" else None, None)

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
            return normalize(signature)
        if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
            return SCALAR_QUANTITY_SIGNATURE
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return visit(node.operand)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "quantity"
        ):
            return quantity_literal(node, expression)[1]
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "round"
        ):
            round_places(node)
            return visit(node.args[0])
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and not node.keywords
        ):
            if node.func.id in PERIODIC_FORMULAS:
                return infer_periodic(node)
            if node.func.id in QUANTITY_SCALE_CONVERSIONS and len(node.args) == 1:
                source_dimension, dimension, unit, _ = QUANTITY_SCALE_CONVERSIONS[
                    node.func.id
                ]
                source = visit(node.args[0])
                source = (
                    normalize_dimensionless(source)
                    if source_dimension == "ratio"
                    else normalize(source)
                )
                if source[0] not in {source_dimension, "scalar"}:
                    raise ValueError(
                        f"{node.func.id} requires {source_dimension}, got {source[0]}"
                    )
                return (dimension, unit, None, source[3], None)
            if node.func.id in {"ln", "exp"} and len(node.args) == 1:
                require_dimensionless(visit(node.args[0]))
                return SCALAR_QUANTITY_SIGNATURE
            if node.func.id == "abs" and len(node.args) == 1:
                return visit(node.args[0])
            if node.func.id in {"sum", "median"} and node.args:
                signatures = [visit(arg) for arg in node.args]
                result = signatures[0]
                for signature in signatures[1:]:
                    left, right = same_units(result, signature)
                    if left != right:
                        raise ValueError(
                            "Aggregation requires compatible quantity identities"
                        )
                    result = left
                return normalize(result)
            if node.func.id in {"min", "max"} and len(node.args) >= 2:
                # Literal zero is the additive origin in any unit (clamping a
                # signed margin); a measured zero retains its own identity.
                signatures = [
                    signature
                    for arg in node.args
                    if not (
                        (signature := visit(arg))[0] == "scalar" and literal_zero(arg)
                    )
                ]
                if not signatures:
                    return SCALAR_QUANTITY_SIGNATURE
                result = signatures[0]
                for item in signatures[1:]:
                    left, right = same_units(result, item)
                    if left[:4] != right[:4]:
                        raise ValueError(
                            "Extrema require the same quantity identity "
                            "for every operand"
                        )
                    result = left
                return normalize(result)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Pow):
                base, exponent = visit(node.left), visit(node.right)
                require_dimensionless(base, exponent)
                # A power of a normalized ratio remains a ratio. Retain its
                # scale through compounding and later percentage conversion;
                # the exponent does not supply the result's quantity kind.
                if normalize(base)[0] == "ratio":
                    return ("ratio", "ratio", None, None, None)
                return SCALAR_QUANTITY_SIGNATURE
            if isinstance(node.op, (ast.Mult, ast.Div)):
                return infer_multiplicative_signature(node)
            if isinstance(node.op, (ast.Add, ast.Sub)):
                return infer_additive_signature(node)
        raise ValueError(f"unsupported expression node {type(node).__name__}")

    inferred = normalize(visit(tree))
    if output_signature is not None and not quantity_signatures_compatible(
        inferred, output_signature
    ):
        raise ValueError(
            "Formula output unit does not match its operands: "
            f"inferred={quantity_signature_payload(inferred)}, "
            f"declared={quantity_signature_payload(output_signature)}"
        )
    return inferred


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


def evaluate_decimal_expression(
    expression: str,
    values: tuple[Decimal, ...],
    *,
    precision: int = 28,
    rounding_mode: str = "ROUND_HALF_EVEN",
) -> tuple[Decimal | None, set[int], bool]:
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("invalid expression syntax") from exc
    rounding = getattr(decimal, rounding_mode, None)
    if not isinstance(rounding, str):
        raise ValueError("unknown Decimal rounding mode")
    used: set[int] = set()
    additive = False

    computed: dict[ast.AST, Decimal | None] = {}

    def evaluate_node(node: ast.AST) -> Decimal | None:
        nonlocal additive
        if isinstance(node, ast.Expression):
            return computed[node.body]
        if isinstance(node, ast.Name):
            match = _VARIABLE_RE.fullmatch(node.id)
            if match is None:
                raise ValueError(f"unknown variable {node.id}")
            ordinal = int(match.group("ordinal"))
            if ordinal >= len(values):
                raise ValueError(f"input x{ordinal} is not declared")
            used.add(ordinal)
            return values[ordinal]
        if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
            surface = ast.get_source_segment(expression, node)
            if surface is None:
                raise ValueError("numeric literal has no source representation")
            return Decimal(surface)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = computed[node.operand]
            if value is None:
                return None
            return value if isinstance(node.op, ast.UAdd) else -value
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "quantity"
        ):
            return quantity_literal(node, expression)[0]
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "round"
        ):
            places = round_places(node, precision=precision)
            value = computed[node.args[0]]
            if value is None or value.as_tuple().exponent >= -places:
                return value
            quantum = Decimal(1).scaleb(-places)
            with localcontext() as context:
                # Scale rounding may retain more integer digits than the surrounding
                # significant-digit arithmetic, including a carry into the next digit.
                context.prec = max(precision, value.adjusted() + places + 2)
                return value.quantize(quantum, rounding=rounding)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and not node.keywords
        ):
            arguments = tuple(computed[arg] for arg in node.args)
            if any(value is None for value in arguments):
                # PostgreSQL GREATEST/LEAST ignore NULL; other numeric
                # operations propagate the undefined operand.
                if node.func.id in {"min", "max"}:
                    present = [value for value in arguments if value is not None]
                    return (
                        (min if node.func.id == "min" else max)(present)
                        if present
                        else None
                    )
                return None
            if node.func.id in PERIODIC_FORMULAS:
                formula = PERIODIC_FORMULAS[node.func.id]
                args = arguments
                args += (Decimal(0),) * (5 - len(args))
                if node.func.id == "nper" and not nper_has_finite_solution(*args):
                    return None
                body = (
                    formula.zero_rate_expression
                    if args[0].is_zero()
                    else formula.expression
                )
                return evaluate_decimal_expression(
                    body, args, precision=precision, rounding_mode=rounding_mode
                )[0]
            if node.func.id in QUANTITY_SCALE_CONVERSIONS and len(node.args) == 1:
                return (
                    computed[node.args[0]] * QUANTITY_SCALE_CONVERSIONS[node.func.id][3]
                )
            if node.func.id == "abs" and len(node.args) == 1:
                return abs(computed[node.args[0]])
            if node.func.id in {"ln", "exp"} and len(node.args) == 1:
                operand = computed[node.args[0]]
                return operand.ln() if node.func.id == "ln" else operand.exp()
            if node.func.id == "sum" and node.args:
                additive = True
                operands = [computed[arg] for arg in node.args]
                # PostgreSQL NUMERIC SUM is exact, unlike sequential Decimal
                # addition in the surrounding scalar-expression context. Keep
                # every input digit and enough carry digits for the population.
                # A later division or arithmetic operation owns its rounding.
                with localcontext() as accumulator:
                    accumulator.prec = (
                        max(value.adjusted() for value in operands)
                        - min(value.as_tuple().exponent for value in operands)
                        + 1
                        + len(str(len(operands)))
                    )
                    return sum(operands, Decimal(0))
            if node.func.id == "median" and node.args:
                return statistics.median(computed[arg] for arg in node.args)
            if node.func.id in {"min", "max"} and len(node.args) >= 2:
                operands = [computed[arg] for arg in node.args]
                return (min if node.func.id == "min" else max)(operands)
        if isinstance(node, ast.BinOp):
            left = computed[node.left]
            right = computed[node.right]
            if left is None or right is None:
                return None
            if isinstance(node.op, ast.Add):
                additive = True
                return left + right
            if isinstance(node.op, ast.Sub):
                additive = True
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.Pow):
                # The C Decimal power is only almost always correctly rounded.
                # Use CPython's correctly rounded reference operation for proof
                # evaluation; PostgreSQL remains the query execution owner.
                power_context = _pydecimal.Context(prec=precision, rounding=rounding)
                try:
                    result = power_context.power(
                        _pydecimal.Decimal(left.as_tuple()),
                        _pydecimal.Decimal(right.as_tuple()),
                    )
                except _pydecimal.DecimalException as exc:
                    raise ValueError(str(exc)) from exc
                return Decimal(result.as_tuple())
        raise ValueError(f"unsupported expression node {type(node).__name__}")

    with localcontext() as context:
        context.prec = precision
        context.rounding = rounding
        pending = [(tree, False)]
        while pending:
            node, expanded = pending.pop()
            if expanded:
                computed[node] = evaluate_node(node)
                continue
            if isinstance(node, ast.Expression):
                children = [node.body]
            elif isinstance(node, ast.BinOp):
                children = [node.left, node.right]
            elif isinstance(node, ast.UnaryOp):
                children = [node.operand]
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "quantity":
                    children = []
                elif isinstance(node.func, ast.Name) and node.func.id == "round":
                    children = node.args[:1]
                else:
                    children = node.args
            else:
                children = []
            pending.append((node, True))
            pending.extend((child, False) for child in reversed(children))
        result = computed[tree]
    if result is not None and not result.is_finite():
        raise ValueError("formula result is not finite")
    return result, used, additive
