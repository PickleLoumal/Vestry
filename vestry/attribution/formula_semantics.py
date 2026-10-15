"""Shared quantity semantics for deterministic formula production and validation."""

from __future__ import annotations

import ast
import decimal
import io
import re
import tokenize
from collections.abc import Callable, Sequence
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any

from vestry.attribution.contracts import CanonicalQuantity
from vestry.attribution.quantity_parser import normalize_visible_unit

type QuantitySignature = tuple[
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
_PERIODS = {
    "month": ("calendar", 1),
    "quarter": ("calendar", 3),
    "year": ("calendar", 12),
    "day": ("day", 1),
    "week": ("day", 7),
}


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


def contextual_quantity_signatures(
    expression: str,
    quantities: tuple[CanonicalQuantity, ...],
    text_sources: tuple[bool, ...],
    *,
    output_unit: str | None = None,
    output_currency: str | None = None,
    output_per_unit: str | None = None,
) -> tuple[QuantitySignature | None, ...]:
    """Fill unspecified text units from authored arithmetic, not language rules.

    Try the literal units first so explicit conversions retain their meaning.
    Only raw text's absent dimension/currency/frequency can be contextualized;
    structured producer identities (including period totals) remain complete.
    This is dimensional inference, not verification of the author's meaning.
    """
    signatures = tuple(quantity_signature(item) for item in quantities)
    try:
        inferred = infer_formula_quantity_signature(expression, signatures)
    except ValueError:
        pass
    else:
        if (
            (output_unit is None or inferred[1] == normalize_visible_unit(output_unit))
            and (output_currency is None or inferred[2] == output_currency)
            and (output_per_unit is None or inferred[3] == output_per_unit)
        ):
            return signatures
    untyped = tuple(
        is_text and quantity.dimension == "scalar"
        for quantity, is_text in zip(quantities, text_sources, strict=True)
    )
    unknown_frequency = tuple(
        is_text and quantity.per_unit is None
        for quantity, is_text in zip(quantities, text_sources, strict=True)
    )
    # Constrain raw text at its authored additive boundary. Looking at every
    # source period in the expression confuses annual subscriptions converted
    # by /12 with the monthly result that is actually compared with the user.
    contextual = list(signatures)
    tree = ast.parse(expression, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, ast.BinOp) or not isinstance(
            node.op, (ast.Add, ast.Sub)
        ):
            continue
        for candidate, peer in ((node.left, node.right), (node.right, node.left)):
            if not isinstance(candidate, ast.Name):
                continue
            match = _VARIABLE_RE.fullmatch(candidate.id)
            if match is None:
                continue
            ordinal = int(match.group("ordinal"))
            if ordinal >= len(contextual) or not unknown_frequency[ordinal]:
                continue
            try:
                peer_signature = infer_formula_quantity_signature(
                    ast.get_source_segment(expression, peer),
                    tuple(contextual),
                    output_per_unit=output_per_unit,
                )
            except ValueError:
                continue
            current = contextual[ordinal]
            if (
                current is not None
                and peer_signature[0] == "currency"
                and (current[:3] == peer_signature[:3] or untyped[ordinal])
            ):
                contextual[ordinal] = (*peer_signature[:4], current[4])
    signatures = tuple(contextual)
    currencies = {item[2] for item in signatures if item and item[0] == "currency"}
    if output_currency:
        currencies.add(output_currency)
    currency = next(iter(currencies)) if len(currencies) == 1 else None
    periods = {
        signature[3]
        for signature, unknown in zip(signatures, unknown_frequency, strict=True)
        if signature is not None
        and signature[0] == "currency"
        and signature[3] is not None
        and not _CURRENCY_CODE_RE.fullmatch(signature[3])
        and not unknown
    }
    if expression.strip() == "x0" and len(quantities) == 1 and output_per_unit:
        # An identity expression can specify the missing unit of a text value.
        periods.add(output_per_unit)
    # Output cadence belongs to the complete expression. Propagating it into
    # raw inputs changes total - adjustment into total - rate before /N can
    # produce the requested rate. Only source operands constrain input cadence.
    if not periods:
        # A typed duration in the authored formula can constrain an unknown
        # text frequency too: monthly amount * months yields an amount. Never
        # reinterpret a structured producer's complete period-total identity.
        periods.update(
            signature[1]
            for signature in signatures
            if signature is not None and signature[0] == "duration"
        )
    direct_cadence = (
        len(signatures) == 1
        and expression.strip() == "x0"
        and output_per_unit is not None
        and normalize_visible_unit(output_unit) == signatures[0][1]
    )
    resolved = []
    for signature, scalar, unknown in zip(
        signatures, untyped, unknown_frequency, strict=True
    ):
        if scalar and currency:
            signature = ("currency", currency, currency, None, None)
        if (
            signature
            and unknown
            and signature[3] is None
            and len(periods) == 1
            and (signature[0] == "currency" or direct_cadence)
        ):
            signature = (*signature[:3], next(iter(periods)), signature[4])
        resolved.append(signature)
    return tuple(resolved)


def declared_quantity_signature(
    *,
    unit: str,
    currency: str | None = None,
    per_unit: str | None = None,
) -> QuantitySignature:
    normalized_unit = normalize_visible_unit(unit)
    normalized_currency = currency.strip().upper() if currency else None
    per_unit = normalize_visible_unit(per_unit)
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
    if normalized_unit in {"percent", "percentage_point"}:
        return ("percentage", normalized_unit, None, per_unit, None)
    if normalized_unit in {"day", "week", "month", "quarter", "year"}:
        canonical_duration = normalized_unit.removesuffix("s")
        return ("duration", canonical_duration, None, per_unit, None)
    if normalized_unit == "count":
        return ("count", "count", None, per_unit, None)
    if normalized_unit in {"ratio", "multiple", "x"}:
        return ("ratio", normalized_unit, None, per_unit, None)
    if normalized_unit in {"rate", "bps", "basis_points"}:
        return ("rate", normalized_unit, None, per_unit, None)
    return ("scalar", "1", None, per_unit, None)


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
    measures remain on the source operands; the result inherits a measure only
    when they agree or one operand does not declare one.
    """

    if left[0] == right[0] == "percentage" and left[1] != right[1]:
        # Absolute rates and their percentage-point adjustments share a scale.
        # The operation owns whether its output is a rate or a difference.
        left = (left[0], "percent", *left[2:])
        right = (right[0], "percent", *right[2:])
    if left[:4] != right[:4]:
        if left[:3] == right[:3]:
            correction = (
                "Convert both operands to amounts over the same duration, or rates "
                "per the same duration. Convert the total to a rate: publish "
                "total / number_of_periods "
                "with its currency/period unit. For a one-month HKD total, use "
                "total / 1 with unit=HKD/month, then add or subtract the monthly "
                "rate. Declaring a unit alone does not convert a total. "
                "Alternatively, rate * number_of_periods produces a total."
            )
        elif left[0] == right[0] == "currency":
            correction = (
                "Convert currencies with a bound exchange-rate source before "
                "adding or subtracting."
            )
        elif "scalar" in (left[0], right[0]):
            correction = (
                "A scalar has no currency or counting unit. For a measured amount or "
                "count, use its source reference. For an assumed amount or count, "
                "declare a simulation with a literal expression and currency/unit "
                "before using it; copying a source number does not bind that source."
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
    measure = (
        left_measure or right_measure
        if left_measure is None
        or right_measure is None
        or left_measure == right_measure
        else None
    )
    return (*left[:4], measure)


def infer_formula_quantity_signature(
    expression: str,
    input_signatures: tuple[QuantitySignature | None, ...],
    *,
    simulation_literals: bool = False,
    output_per_unit: str | None = None,
    output_signature: QuantitySignature | None = None,
) -> QuantitySignature:
    """Infer one expression's quantity identity and reject invalid arithmetic."""

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("invalid expression syntax") from exc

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

    def infer_multiplicative_signature(
        node: ast.BinOp, expected: QuantitySignature | None
    ) -> QuantitySignature:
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
        literal_scale = Fraction(1)
        has_duration_divisor = False
        literal_directions: set[int] = set()
        non_percent_literal_directions: set[int] = set()

        def collect(current: ast.AST, direction: int = 1) -> None:
            nonlocal literal_percent_scale, literal_scale, has_duration_divisor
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
            if isinstance(current, ast.Constant) and type(current.value) in {
                int,
                float,
            }:
                # Percent sources store 15, not 0.15. Ordinary /100 and *0.01
                # express the same scale conversion as a typed formula constant.
                literal = Decimal(ast.get_source_segment(expression, current))
                literal_percent_scale += {Decimal(100): 1, Decimal("0.01"): -1}.get(
                    literal, 0
                ) * direction
                if literal != 0:
                    literal_scale *= Fraction(literal) ** direction
                    literal_directions.add(direction)
                    if literal not in {Decimal(100), Decimal("0.01")}:
                        non_percent_literal_directions.add(direction)
            signature = visit(current)
            if (
                direction == -1
                and isinstance(current, ast.Constant)
                and type(current.value) in {int, float}
                and current.value > 0
                and not (
                    current.value == 100
                    and any(s and s[0] == "percentage" for s in input_signatures)
                )
            ):
                has_duration_divisor = True
            factors.append((signature, direction))

        collect(node)

        def converts_period(
            source: str | None, target: str | None, *, allow_calendar_days: bool = False
        ) -> bool:
            source_period = _PERIODS.get(source)
            target_period = _PERIODS.get(target)
            return bool(source_period and target_period) and (
                (
                    source_period[0] == target_period[0]
                    and literal_scale == Fraction(source_period[1], target_period[1])
                )
                or (
                    allow_calendar_days
                    and simulation_literals
                    and source_period[0] != target_period[0]
                    and literal_scale > 0
                    and literal_scale != 1
                )
            )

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
            if dimension in DIMENSIONLESS_QUANTITY_DIMENSIONS:
                continue
            # Counts scale amounts; they are not a second physical dimension.
            # Keep a count identity when the product itself only counts items.
            if dimension == "count" and any(
                s[0] not in DIMENSIONLESS_QUANTITY_DIMENSIONS | {"count"}
                for s, _ in factors
            ):
                continue
            if dimension == "duration":
                add_power(duration_powers, unit, direction)
                duration_examples.setdefault(unit, []).append((signature, direction))
                continue

            base_key = (dimension, unit, currency)
            add_power(base_powers, base_key, direction)
            base_examples.setdefault(base_key, []).append((signature, direction))

        if percentage_power > 0:
            percentage_power = max(0, percentage_power + min(literal_percent_scale, 0))
        elif percentage_power < 0:
            percentage_power = min(0, percentage_power + max(literal_percent_scale, 0))

        base_powers = {key: power for key, power in base_powers.items() if power}
        duration_powers = {
            unit: power for unit, power in duration_powers.items() if power
        }
        if len(duration_powers) == 2 and set(duration_powers.values()) == {-1, 1}:
            numerator = next(
                unit for unit, power in duration_powers.items() if power == 1
            )
            denominator = next(
                unit for unit, power in duration_powers.items() if power == -1
            )
            if converts_period(numerator, denominator, allow_calendar_days=True):
                # rate * elapsed / conversion_factor is the same calculation as
                # first publishing the converted duration and then multiplying.
                duration_powers.clear()
        if percentage_power and (
            base_powers or any(power > 0 for power in duration_powers.values())
        ):
            raise ValueError(
                "percentage scale must be converted to a ratio before applying "
                "it to a dimensional quantity"
            )

        # Resolve an untyped time factor from the declared result and the net
        # units of the whole chain. This applies equally to rate * 6 -> money
        # and assets / (rate * 6) -> ratio. Currency, explicit durations and
        # bound scalar inputs retain their identities; *100 used for percent
        # conversion cannot also supply the missing duration.
        if expected is not None and expected[3] is None and not duration_examples:
            expected_bases = (
                {}
                if expected[0] in DIMENSIONLESS_QUANTITY_DIMENSIONS
                else {(expected[0], expected[1], expected[2]): 1}
            )
            duration_literals = (
                non_percent_literal_directions
                if expected[0] == "percentage"
                else literal_directions
            )
            if (
                base_powers == expected_bases
                and len(duration_powers) == 1
                and -next(iter(duration_powers.values())) in duration_literals
            ):
                duration_powers.clear()

        def invalid() -> None:
            remaining = {
                **{unit: power for (_, unit, _), power in base_powers.items()},
                **duration_powers,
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
            if not duration_powers:
                if (
                    expected is not None
                    and expected[0] == "duration"
                    and literal_directions
                    and base_examples
                    and not duration_examples
                    and not percentage_power
                ):
                    return expected
                # A dimensionless ratio explicitly scaled by 100 has the same
                # percentage identity inline as when published in a prior row.
                # Multiplying money (or a plain scalar) by 100 is not a ratio.
                scaled_ratio = literal_percent_scale == 1 and (
                    bool(base_examples or duration_examples)
                    or any(s[0] in {"ratio", "rate"} for s, _ in factors)
                    or (
                        expected is not None
                        and expected[0] == "percentage"
                        and any(
                            isinstance(part, ast.BinOp)
                            and isinstance(part.op, ast.Div)
                            and expression_variables(
                                ast.get_source_segment(expression, part.right)
                            )
                            for part in ast.walk(node)
                        )
                    )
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
                    or duration_examples
                    or any(s[0] in {"percentage", "ratio", "rate"} for s, _ in factors)
                ):
                    # Keep normalized proportions through arithmetic. Collapsing
                    # percent / 100 to a plain scalar loses the scale when a
                    # complement or difference is later converted back to percent.
                    return ("ratio", "ratio", None, None, None)
                return SCALAR_QUANTITY_SIGNATURE
            numerators = [unit for unit, power in duration_powers.items() if power == 1]
            denominators = [
                unit for unit, power in duration_powers.items() if power == -1
            ]
            if len(numerators) + len(denominators) != len(duration_powers):
                invalid()
            if len(numerators) > 1 or len(denominators) > 1:
                invalid()
            per_unit = (
                (
                    (expected[3] if expected is not None else output_per_unit)
                    if converts_period(
                        expected[3] if expected is not None else output_per_unit,
                        denominators[0],
                    )
                    else denominators[0]
                )
                if denominators
                else None
            )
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
                    for signature, direction in duration_examples.get(duration_unit, [])
                    if direction > 0
                ),
                None,
            )
            if (
                per_unit is None
                and expected is not None
                and expected[0] == "duration"
                and converts_period(
                    duration_unit, expected[1], allow_calendar_days=True
                )
            ):
                duration_unit = expected[1]
            return ("duration", duration_unit, None, per_unit, measure)

        # A quotient of currency amounts is the same target/source identity
        # as a quoted FX rate; retain both units for subsequent conversions.
        if (
            len(base_powers) == 2
            and not duration_powers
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
        expected_period = expected[3] if expected is not None else output_per_unit
        if duration_powers:
            if len(duration_powers) != 1:
                invalid()
            duration_unit, duration_power = next(iter(duration_powers.items()))
            if duration_power != -1:
                invalid()
            per_unit = duration_unit
            # A declared or additive peer cadence supplies the target unit;
            # the authored arithmetic must contain the exact conversion scale.
            # Calendar months and years convert exactly. Days and weeks do too;
            # no fixed day count is assumed for a month or year.
            if converts_period(expected_period, per_unit):
                per_unit = expected_period

        elif base_key[0] == "currency" and has_duration_divisor:
            # A declared output cadence types an untyped divisor as a duration.
            # Allocation over future periods is just as valid as a historical
            # average; date parsing cannot establish the author's intent.
            # Existing rates and explicit duration operands keep their units.
            per_unit = expected_period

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
        # An untyped literal zero stays neutral through dimensionless
        # scaling. A measured zero keeps its currency and cadence.
        # Numeric evaluation still rejects division by zero.
        if left[0] in {"scalar", "ratio"} and literal_zero(node.left):
            return right
        if right[0] in {"scalar", "ratio"} and literal_zero(node.right):
            return left
        if left[:3] == right[:3] and left[3] != right[3]:
            converted_left = visit(node.left, right)
            if converted_left[:4] == right[:4]:
                left = converted_left
            else:
                right = visit(node.right, left)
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
        # Explicit scenario constants inherit the additive amount's
        # units. Source operands keep their own currency and cadence.
        if simulation_literals:
            if left[0] == "currency" and not expression_variables(
                ast.get_source_segment(expression, node.right)
            ):
                right = left
            elif right[0] == "currency" and not expression_variables(
                ast.get_source_segment(expression, node.left)
            ):
                left = right
        result = additive_quantity_signature(left, right)
        if (
            isinstance(node.op, ast.Sub)
            and left[0] == right[0] == "percentage"
            and left[1] == right[1] == "percent"
            and not isinstance(node.left, ast.Constant)
            and not isinstance(node.right, ast.Constant)
        ):
            result = (result[0], "percentage_point", *result[2:])
        return result

    def infer_additive_signature(node, expected):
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
                signatures[current] = visit(current, expected)
        return signatures[node]

    def visit(
        node: ast.AST, expected: QuantitySignature | None = None
    ) -> QuantitySignature:
        if isinstance(node, ast.Expression):
            return visit(node.body, expected)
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
            return visit(node.operand, expected)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "round"
            and len(node.args) == 2
            and not node.keywords
        ):
            return visit(node.args[0], expected)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and not node.keywords
        ):
            if node.func.id == "abs" and len(node.args) == 1:
                return visit(node.args[0], expected)
            if node.func.id in {"min", "max"} and len(node.args) >= 2:
                # Literal zero is the additive origin in any unit (clamping a
                # signed margin); a measured zero retains its own identity.
                signatures = [
                    signature
                    for arg in node.args
                    if not (
                        (signature := visit(arg, expected))[0] == "scalar"
                        and literal_zero(arg)
                    )
                ]
                if not signatures:
                    return SCALAR_QUANTITY_SIGNATURE
                result = signatures[0]
                if not all(result[:4] == item[:4] for item in signatures[1:]):
                    raise ValueError(
                        "Extrema require the same quantity identity for every operand"
                    )
                return result
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, (ast.Mult, ast.Div)):
                return infer_multiplicative_signature(node, expected)
            if isinstance(node.op, (ast.Add, ast.Sub)):
                return infer_additive_signature(node, expected)
        raise ValueError(f"unsupported expression node {type(node).__name__}")

    return visit(tree, output_signature)


__all__ = [
    "DIMENSIONLESS_QUANTITY_DIMENSIONS",
    "SCALAR_QUANTITY_SIGNATURE",
    "QuantitySignature",
    "additive_quantity_signature",
    "contextual_quantity_signatures",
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
) -> tuple[Decimal, set[int], bool]:
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("invalid expression syntax") from exc
    rounding = getattr(decimal, rounding_mode, None)
    if not isinstance(rounding, str):
        raise ValueError("unknown Decimal rounding mode")
    used: set[int] = set()
    additive = False

    computed: dict[ast.AST, Decimal] = {}

    def evaluate_node(node: ast.AST) -> Decimal:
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
            return value if isinstance(node.op, ast.UAdd) else -value
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "round"
            and len(node.args) == 2
            and not node.keywords
        ):
            places_node = node.args[1]
            if (
                not isinstance(places_node, ast.Constant)
                or type(places_node.value) is not int
            ):
                raise ValueError("round decimal places must be an integer literal")
            places = places_node.value
            if places < 0 or places > precision:
                raise ValueError("round decimal places are outside formula precision")
            quantum = Decimal(1).scaleb(-places)
            return computed[node.args[0]].quantize(quantum, rounding=rounding)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and not node.keywords
        ):
            if node.func.id == "abs" and len(node.args) == 1:
                return abs(computed[node.args[0]])
            if node.func.id in {"min", "max"} and len(node.args) >= 2:
                operands = [computed[arg] for arg in node.args]
                return (min if node.func.id == "min" else max)(operands)
        if isinstance(node, ast.BinOp):
            left = computed[node.left]
            right = computed[node.right]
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
                children = list(node.args)
            else:
                children = []
            pending.append((node, True))
            pending.extend((child, False) for child in reversed(children))
        result = computed[tree]
    if not result.is_finite():
        raise ValueError("formula result is not finite")
    return result, used, additive
