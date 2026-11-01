from __future__ import annotations

from decimal import Decimal
from itertools import permutations, product

import pytest

from vestry.attribution.contracts import CanonicalQuantity
from vestry.attribution.formula_semantics import (
    additive_quantity_signature,
    declared_quantity_signature,
    evaluate_decimal_expression,
    infer_formula_quantity_signature,
    period_conversion_expression,
    quantity_signature,
)
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observation_to_evidence,
)


@pytest.mark.parametrize(
    "values", permutations((Decimal("1000"), Decimal(".001"), Decimal("-1000")))
)
def test_aggregate_sum_is_exact_and_independent_of_member_order(values):
    result, used, additive = evaluate_decimal_expression(
        "sum(x0,x1,x2)", values, precision=3
    )
    assert result == Decimal(".001")
    assert used == {0, 1, 2}
    assert additive


def test_arithmetic_after_exact_sum_uses_the_scalar_precision():
    result, _, _ = evaluate_decimal_expression(
        "sum(x0,x1)/3", (Decimal("1000"), Decimal(".001")), precision=3
    )
    assert result == Decimal("333")


def test_power_rounds_at_a_near_halfway_boundary_before_composed_arithmetic():
    # Exact integer arithmetic supplies an oracle independent of both Decimal
    # power implementations and PostgreSQL.
    from decimal import localcontext

    base = Decimal("1.0033333333333333333333333333333333333")
    coefficient = int("".join(map(str, base.as_tuple().digits))) ** 98
    exact = Decimal((0, tuple(map(int, str(coefficient))), -37 * 98))
    with localcontext() as context:
        context.prec = 38
        expected = +exact
    actual, used, _ = evaluate_decimal_expression(
        "x0 ** x1", (base, Decimal(98)), precision=38
    )
    assert expected == Decimal("1.3855863799737706723573922373900608107")
    assert actual == expected
    assert used == {0, 1}


@pytest.mark.parametrize("expression", ["(-2)**0.5", "0**0"])
def test_undefined_power_remains_an_evaluation_error(expression):
    with pytest.raises(ValueError):
        evaluate_decimal_expression(expression, (), precision=38)


@pytest.mark.parametrize(
    "coefficient",
    [
        "12",
        "3*4",
        "6+6",
        "18-6",
        "abs(-12)",
        "sum(3,4,5)",
        "max(9,12)",
        "round(12.01,0)",
    ],
)
def test_closed_coefficients_scale_values_without_converting_cadence(coefficient):
    monthly = declared_quantity_signature(unit="HKD/month")
    annual = declared_quantity_signature(unit="HKD/year")
    for expression, inputs, relabelled in (
        (f"x0*({coefficient})", (monthly,), annual),
        (f"x0/({coefficient})", (annual,), monthly),
    ):
        assert infer_formula_quantity_signature(expression, inputs) == inputs[0]
        with pytest.raises(ValueError, match="output unit"):
            infer_formula_quantity_signature(
                expression, inputs, output_signature=relabelled
            )
        actual, used, _ = evaluate_decimal_expression(expression, (Decimal(120),))
        assert actual == (Decimal(1440) if expression[2] == "*" else Decimal(10))
        assert used == {0}


@pytest.mark.parametrize("coefficient", ["6+5", "6+7", "round(12.6,0)"])
def test_closed_coefficient_cannot_relabel_an_incorrect_cadence(coefficient):
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature(
            f"x0*({coefficient})",
            (declared_quantity_signature(unit="HKD/month"),),
            output_signature=declared_quantity_signature(unit="HKD/year"),
        )


@pytest.mark.parametrize("coefficient", ["6+6", "abs(-12)", "sum(3,4,5)"])
def test_closed_coefficient_cannot_create_time_or_currency(coefficient):
    money = declared_quantity_signature(unit="HKD")
    for expected in (
        declared_quantity_signature(unit="HKD/month"),
        declared_quantity_signature(unit="month"),
        declared_quantity_signature(unit="USD"),
    ):
        with pytest.raises(ValueError, match="output unit"):
            infer_formula_quantity_signature(
                f"x0/({coefficient})", (money,), output_signature=expected
            )


@pytest.mark.parametrize(
    "source,target,expression",
    [("day", "week", "x0/7"), ("year", "month", "x0*12"), ("month", "quarter", "x0/3")],
)
def test_arithmetic_scaling_does_not_convert_duration(source, target, expression):
    expected = declared_quantity_signature(unit=target)
    original = declared_quantity_signature(unit=source)
    assert infer_formula_quantity_signature(expression, (original,)) == original
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature(
            expression,
            (original,),
            output_signature=expected,
        )


def test_scenario_label_cannot_supply_a_calendar_conversion():
    days = declared_quantity_signature(unit="day")
    months = declared_quantity_signature(unit="month")
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature("x0/30", (days,), output_signature=months)
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature("x0/30", (days,), output_signature=months)
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature("x0", (days,), output_signature=months)
    # A literal conversion cannot overwrite the identity of another source.
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature(
            "x0/x1",
            (days, ("scalar", "1", None, None, None)),
            output_signature=months,
        )


@pytest.mark.parametrize(
    "period,duration,factor,simulation",
    [
        ("week", "day", "7", False),
        ("month", "day", "30", True),
        ("year", "month", "12", False),
    ],
)
def test_numeric_conversion_factor_cannot_cancel_different_duration_units(
    period, duration, factor, simulation
):
    rate = ("currency", "HKD", "HKD", period, None)
    elapsed = declared_quantity_signature(unit=duration)
    amount = ("currency", "HKD", "HKD", None, None)
    with pytest.raises(ValueError, match="Unresolved product units"):
        infer_formula_quantity_signature(
            f"x0*x1/{factor}",
            (rate, elapsed),
            output_signature=amount,
        )
    if simulation:
        with pytest.raises(ValueError, match="Unresolved product units"):
            infer_formula_quantity_signature(
                f"x0*x1/{factor}", (rate, elapsed), output_signature=amount
            )


def test_execution_and_persisted_scalar_quantities_have_one_identity():
    draft = observation_to_evidence(
        EvidenceObservation(
            source="calc",
            kind="derived",
            label="Target ratio",
            display_value="0.15",
            numeric_value=Decimal("0.15"),
            unit="scalar",
            locator="ratio",
        ),
        source_revision="ratio-source",
    )
    assert draft.quantity.canonical_unit == "1"
    legacy = CanonicalQuantity(
        decimal_value=Decimal("0.15"), dimension="scalar", canonical_unit="scalar"
    )
    assert quantity_signature(legacy) == quantity_signature(draft.quantity)
    money = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    assert (
        infer_formula_quantity_signature(
            "x0 / (1 - x1)", (money, quantity_signature(legacy))
        )
        == money
    )


@pytest.mark.parametrize(
    "expression",
    [
        "x0 * (1 - x1 / 100)",
        "x0 - x0 * x1 / 100",
        "x0 * (100 - x1) / 100",
        "x0 / (1 - x1 / 100)",
        "x0 * 100 / (100 - x1)",
        "x0 * (1 - x1 * 0.01)",
        "x0 * (1 - x1 / -100)",
    ],
)
def test_percentage_literals_and_typed_sources_share_scale_conversion(expression):
    money = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    percentage = ("percentage", "percent", None, None, "savings_rate_percent")
    assert infer_formula_quantity_signature(expression, (money, percentage)) == money


@pytest.mark.parametrize("expression", ["x0 * x1", "x0 * x1 / 100 * 100"])
def test_missing_percentage_conversion_is_still_a_unit_mismatch(expression):
    with pytest.raises(ValueError, match="percentage scale"):
        infer_formula_quantity_signature(
            expression,
            (
                ("currency", "HKD", "HKD", "month", "cash_flow_amount"),
                ("percentage", "percent", None, None, "savings_rate_percent"),
            ),
        )


def test_literal_hundred_does_not_change_currency_into_percentage():
    money = ("currency", "HKD", "HKD", None, "cash_flow_amount")
    assert infer_formula_quantity_signature("x0 * 100", (money,)) == money
    with pytest.raises(ValueError, match="different identities"):
        infer_formula_quantity_signature("x0 - 100", (money,))


@pytest.mark.parametrize(
    "expression",
    [
        "(x0-x1)/x0*100",
        "100*(x0-x1)/x0",
        "(x0-x1)/x0/0.01",
        "((x0-x1)/x0-(x0-x2)/x0)*100",
    ],
)
def test_percent_label_does_not_change_untyped_source_arithmetic(expression):
    scalar = ("scalar", "1", None, None, None)
    percent = ("percentage", "percent", None, None, None)
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature(
            expression, (scalar, scalar, scalar), output_signature=percent
        )
    assert (
        infer_formula_quantity_signature(expression, (scalar, scalar, scalar)) == scalar
    )


@pytest.mark.parametrize("expression", ["x0*100", "x0/x1", "x0/100"])
def test_percent_declaration_cannot_replace_missing_ratio_or_scale(expression):
    scalar = ("scalar", "1", None, None, None)
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature(
            expression,
            (scalar, scalar),
            output_signature=("percentage", "percent", None, None, None),
        )


@pytest.mark.parametrize(
    ("other", "repair", "wrong_repair"),
    [
        (("scalar", "1", None, None, None), "source reference", "same duration"),
        (
            ("currency", "USD", "USD", None, None),
            "exchange-rate source",
            "named simulation",
        ),
        (
            ("currency", "HKD", "HKD", "month", None),
            "typed duration",
            "named simulation",
        ),
    ],
)
def test_additive_failure_directs_repair_to_the_mismatched_dimension(
    other, repair, wrong_repair
):
    money = ("currency", "HKD", "HKD", None, None)
    with pytest.raises(ValueError) as error:
        infer_formula_quantity_signature("x0 + x1", (money, other))
    assert repair in str(error.value)
    assert wrong_repair not in str(error.value)


@pytest.mark.parametrize(
    "expression",
    [
        "x0 - 3000",
        "9000 - x0",
        "x0 - 3000 * 3",
        "x0 + (-3000)",
        "x0 - round(3000.10, 0)",
    ],
)
def test_scenario_constants_require_explicit_input_units(expression):
    money = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    with pytest.raises(ValueError, match="different identities"):
        infer_formula_quantity_signature(expression, (money,))


@pytest.mark.parametrize(
    "other",
    [
        ("currency", "USD", "USD", "month", "cash_flow_amount"),
        ("currency", "HKD", "HKD", "year", "cash_flow_amount"),
        ("scalar", "1", None, None, None),
    ],
)
def test_simulation_cannot_coerce_a_source_into_a_compatible_literal(other):
    money = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    with pytest.raises(ValueError, match="different identities"):
        infer_formula_quantity_signature(
            "x0 - x1",
            (money, other),
        )


@pytest.mark.parametrize("expression", ["0-x0", "x0-0", "+0+x0", "x0 + -0.0"])
@pytest.mark.parametrize(
    "signature",
    [
        ("currency", "HKD", "HKD", "month", "cash_flow_amount"),
        ("duration", "month", None, None, None),
        ("percentage", "percentage_point", None, None, None),
    ],
)
def test_literal_zero_preserves_unary_quantity_identity(expression, signature):
    assert infer_formula_quantity_signature(expression, (signature,)) == signature


def test_zero_identity_does_not_erase_source_units_or_round_a_small_constant_to_zero():
    money = ("currency", "HKD", "HKD", "month", None)
    scalar = ("scalar", "1", None, None, None)
    for expression, inputs in (("x0-x1", (money, scalar)), ("1e-999-x0", (money,))):
        with pytest.raises(ValueError, match="different identities"):
            infer_formula_quantity_signature(expression, inputs)


@pytest.mark.parametrize(
    "expression",
    [
        "x0 - 0 * (1 - x1 / 100)",
        "x0 + (1 - x1 / 100) * -0.0",
        "0 / (1 - x1 / 100) - x0",
    ],
)
def test_dimensionless_scaled_zero_keeps_the_additive_quantity(expression):
    money = ("currency", "HKD", "HKD", None, "cash_flow_amount")
    percent = ("percentage", "percent", None, None, None)
    assert infer_formula_quantity_signature(expression, (money, percent)) == money


@pytest.mark.parametrize(
    "other",
    [
        ("currency", "CNY", "CNY", None, "cash_flow_amount"),
        ("currency", "HKD", "HKD", "month", "cash_flow_amount"),
    ],
)
def test_zero_scaled_measured_input_retains_currency_and_cadence(other):
    money = ("currency", "HKD", "HKD", None, "cash_flow_amount")
    with pytest.raises(ValueError, match="different identities"):
        infer_formula_quantity_signature("x0 - 0 * x1", (money, other))


def test_rate_difference_is_in_points_and_relative_change_is_not():
    rate = ("percentage", "percent", None, None, None)
    point = ("percentage", "percentage_point", None, None, None)
    assert infer_formula_quantity_signature("x0-x1", (rate, rate)) == point
    assert infer_formula_quantity_signature("x0/2", (point,)) == point
    assert infer_formula_quantity_signature("x0+x1", (rate, point)) == rate
    assert infer_formula_quantity_signature("100-x0", (rate,)) == rate
    assert infer_formula_quantity_signature("(x0-x1)/x1", (rate, rate))[:2] == (
        "ratio",
        "ratio",
    )


@pytest.mark.parametrize("cadence", ["day", "month", "year"])
def test_numeric_factors_preserve_source_dimensions_regardless_of_target(cadence):
    money = ("currency", "HKD", "HKD", None, None)
    rate = (*money[:3], cadence, None)
    duration = ("duration", cadence, None, None, None)
    scalar = ("scalar", "1", None, None, None)
    ratio = ("ratio", "ratio", None, None, None)
    cases = (
        [
            (expression, (source,), source)
            for expression in ("x0", "x0*1", "x0/1", "x0*6", "x0/6")
            for source in (money, rate)
        ]
        + [("x0/x1", (money, scalar), money)]
        + [
            (expression, (money, money), ratio)
            for expression in ("x0/x1", "3*x0/x1", "x0/(x1/3)", "x0/(x1*1)")
        ]
    )
    for expression, inputs, actual in cases:
        for expected in (None, money, rate, duration, ratio):
            if expected is None or expected == actual:
                assert (
                    infer_formula_quantity_signature(
                        expression, inputs, output_signature=expected
                    )
                    == actual
                )
            else:
                with pytest.raises(ValueError, match="output unit"):
                    infer_formula_quantity_signature(
                        expression, inputs, output_signature=expected
                    )
    with pytest.raises(ValueError, match="different identities"):
        infer_formula_quantity_signature("6*x0-x1", (rate, money))
    assert (
        infer_formula_quantity_signature("x2*x0-x1", (rate, money, duration)) == money
    )
    assert infer_formula_quantity_signature("x0/x1", (money, duration)) == rate
    assert infer_formula_quantity_signature("x0/x1", (money, rate)) == duration
    assert (
        infer_formula_quantity_signature(
            "6-x0/x1", (money, rate), output_signature=duration
        )
        == duration
    )
    percent = ("percentage", "percent", None, None, None)
    for expression in ("x0/(6*x1)*100", "x0/x1*100"):
        with pytest.raises(ValueError, match="output unit"):
            infer_formula_quantity_signature(
                expression, (money, rate), output_signature=percent
            )


def test_duration_context_does_not_reinterpret_bound_sources_or_currency():
    money = ("currency", "HKD", "HKD", None, None)
    monthly = (*money[:3], "month", None)
    scalar = ("scalar", "1", None, None, None)
    duration = ("duration", "month", None, None, None)
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature(
            "x0*x1", (monthly, scalar), output_signature=money
        )
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature(
            "x2*x0/x1", (money, money, scalar), output_signature=duration
        )
    for expression, signatures in (
        ("6*x0-x1", (monthly, ("currency", "USD", "USD", None, None))),
        ("x0-x1", (monthly, money)),
        ("x0-x1", (duration, scalar)),
        ("x0*x1-x2", (monthly, ("duration", "year", None, None, None), money)),
    ):
        with pytest.raises(ValueError):
            infer_formula_quantity_signature(
                expression, signatures, output_signature=money
            )


def test_literal_scale_uses_source_decimal_without_float_rounding():
    monthly = ("currency", "HKD", "HKD", "month", None)
    annual = (*monthly[:3], "year", None)
    assert (
        infer_formula_quantity_signature("x0/12.000000000000000001", (annual,))
        == annual
    )


@pytest.mark.parametrize("ratio", ["x0 / x1 * 100", "100 * x0 / x1", "x0 / x1 / 0.01"])
def test_inline_percentage_difference_matches_named_result(ratio):
    money = ("currency", "HKD", "HKD", None, "cash_flow_amount")
    target = ("percentage", "percent", None, None, "savings_rate_percent")
    inline = infer_formula_quantity_signature(f"({ratio}) - x2", (money, money, target))
    named = infer_formula_quantity_signature("x0 - x1", (target, target))
    assert inline[:4] == named[:4]
    assert infer_formula_quantity_signature(f"({ratio}) / 100", (money, money))[:2] == (
        "ratio",
        "ratio",
    )
    with pytest.raises(ValueError, match="different identities"):
        infer_formula_quantity_signature("x0 / x1 - x2", (money, money, target))


@pytest.mark.parametrize(
    "expression", ["(1-x0/100)*100", "100*(1-x0*0.01)", "(1-x0/100)/0.01"]
)
def test_percentage_complement_retains_scale_through_intermediate_ratio(expression):
    percent = declared_quantity_signature(unit="percent")
    normalized = infer_formula_quantity_signature("x0/100", (percent,))
    complement = infer_formula_quantity_signature("1-x0", (normalized,))
    named = infer_formula_quantity_signature("x0*100", (complement,))

    assert infer_formula_quantity_signature(expression, (percent,)) == named == percent
    money = declared_quantity_signature(unit="currency", currency="HKD")
    assert infer_formula_quantity_signature("x0*(1-x1/100)", (money, percent)) == money


def test_money_ratio_difference_can_be_expressed_as_percentage():
    money = declared_quantity_signature(unit="currency", currency="HKD")
    assert infer_formula_quantity_signature(
        "(1-x0/x1)*100", (money, money)
    ) == declared_quantity_signature(unit="percent")


def test_reserve_target_minus_assets_keeps_units_without_inventing_a_measure() -> None:
    assert infer_formula_quantity_signature(
        "x0 * x1 - x2",
        (
            ("duration", "month", None, None, None),
            ("currency", "HKD", "HKD", "month", "cash_flow_amount"),
            ("currency", "HKD", "HKD", None, "liquid_assets_amount"),
        ),
    ) == ("currency", "HKD", "HKD", None, None)


@pytest.mark.parametrize("currency, per_unit", [("USD", None), ("HKD", "month")])
def test_metric_labels_do_not_relax_currency_or_frequency(currency, per_unit):
    with pytest.raises(ValueError, match="different identities"):
        infer_formula_quantity_signature(
            "x0 - x1",
            (
                ("currency", "HKD", "HKD", None, "reserve_target"),
                ("currency", currency, currency, per_unit, "liquid_assets_amount"),
            ),
        )


def test_addition_does_not_invent_an_unknown_additive_measure() -> None:
    assert infer_formula_quantity_signature(
        "x0 - x1",
        (
            ("currency", "HKD", "HKD", None, "cash_flow_amount"),
            ("currency", "HKD", "HKD", None, None),
        ),
    ) == ("currency", "HKD", "HKD", None, None)


@pytest.mark.parametrize(
    "measures",
    product((None, "assets", "liabilities", "settlement_remaining_due"), repeat=3),
)
def test_measure_metadata_join_is_associative_commutative_and_idempotent(measures):
    a, b, c = [("currency", "HKD", "HKD", None, m) for m in measures]
    join = additive_quantity_signature
    assert join(a, a) == a
    assert join(a, b) == join(b, a)
    assert join(join(a, b), c) == join(a, join(b, c))
    expected = measures[0] if len(set(measures)) == 1 else None
    assert join(join(a, b), c)[4] == expected
    assert infer_formula_quantity_signature("(x0-x1)-x2", (a, b, c)) == (
        infer_formula_quantity_signature("x0-(x1+x2)", (a, b, c))
    )


@pytest.mark.parametrize("numerator, denominator", [("HKD", "CNY"), ("CNY", "HKD")])
def test_currency_amount_quotient_retains_conversion_pair(numerator, denominator):
    assert infer_formula_quantity_signature(
        "x0 / x1",
        (
            ("currency", numerator, numerator, None, "cash_flow_amount"),
            ("currency", denominator, denominator, None, "cash_flow_amount"),
        ),
    ) == ("currency", numerator, numerator, denominator, "fx_rate")


def test_currency_quotient_composes_with_another_conversion():
    assert infer_formula_quantity_signature(
        "x0 / x1 * x2",
        (
            ("currency", "HKD", "HKD", None, "cash_flow_amount"),
            ("currency", "CNY", "CNY", None, "cash_flow_amount"),
            ("currency", "CNY", "CNY", "USD", "fx_rate"),
        ),
    ) == ("currency", "HKD", "HKD", "USD", "fx_rate")


def test_currency_quotient_does_not_erase_unmatched_cadence():
    with pytest.raises(ValueError, match="Unresolved product units"):
        infer_formula_quantity_signature(
            "x0 / x1",
            (
                ("currency", "HKD", "HKD", "month", "cash_flow_amount"),
                ("currency", "CNY", "CNY", None, "cash_flow_amount"),
            ),
        )


def test_fx_conversion_cancels_source_currency() -> None:
    assert infer_formula_quantity_signature(
        "x0 * x1",
        (
            ("currency", "CNY", "CNY", None, "subscription_amount"),
            ("currency", "HKD", "HKD", "CNY", "fx_rate"),
        ),
    ) == ("currency", "HKD", "HKD", None, "subscription_amount")


def test_fx_converted_terms_sum_with_native_amounts() -> None:
    assert infer_formula_quantity_signature(
        "x0 * x1 + x2",
        (
            ("currency", "CNY", "CNY", None, "subscription_amount"),
            ("currency", "HKD", "HKD", "CNY", "fx_rate"),
            ("currency", "HKD", "HKD", None, "subscription_amount"),
        ),
    ) == ("currency", "HKD", "HKD", None, "subscription_amount")


def test_fx_conversion_division_produces_source_currency() -> None:
    assert infer_formula_quantity_signature(
        "x0 / x1",
        (
            ("currency", "HKD", "HKD", None, "subscription_amount"),
            ("currency", "HKD", "HKD", "CNY", "fx_rate"),
        ),
    ) == ("currency", "CNY", "CNY", None, "subscription_amount")


def test_fx_conversion_preserves_duration_denominator() -> None:
    assert infer_formula_quantity_signature(
        "x0 * x1",
        (
            ("currency", "CNY", "CNY", "month", "subscription_amount"),
            ("currency", "HKD", "HKD", "CNY", "fx_rate"),
        ),
    ) == ("currency", "HKD", "HKD", "month", "subscription_amount")


def test_mismatched_fx_pair_still_fails() -> None:
    with pytest.raises(ValueError, match="Unresolved product units") as error:
        infer_formula_quantity_signature(
            "x0 * x1",
            (
                ("currency", "USD", "USD", None, "subscription_amount"),
                ("currency", "HKD", "HKD", "CNY", "fx_rate"),
            ),
        )

    assert all(unit in str(error.value) for unit in ("USD", "HKD", "CNY"))


def test_multiplicative_chain_reduces_matching_duration_dimensions() -> None:
    signatures = (
        ("currency", "HKD", "HKD", None, "budget_amount"),
        ("duration", "day", None, None, "analysis_horizon"),
        ("duration", "day", None, None, "analysis_horizon"),
    )

    assert infer_formula_quantity_signature(
        "x0 * x1 / x2",
        signatures,
    ) == ("currency", "HKD", "HKD", None, "budget_amount")

    with pytest.raises(ValueError, match="Unresolved product units"):
        infer_formula_quantity_signature("x0 * x1", signatures[:2])


@pytest.mark.parametrize("unit,divisor", [("month", 3), ("day", 29), ("year", 2)])
@pytest.mark.parametrize("expression", ["(x0+x1)/{n}", "x0/{n}+x1/{n}", "-(x0+x1)/{n}"])
def test_declared_cadence_cannot_turn_arithmetic_average_into_a_time_rate(
    unit, divisor, expression
):
    money = ("currency", "HKD", "HKD", None, "cash_flow_amount")
    signature = infer_formula_quantity_signature(
        expression.format(n=divisor),
        (money, money),
    )
    assert signature == money
    with pytest.raises(ValueError, match="output unit"):
        infer_formula_quantity_signature(
            expression.format(n=divisor),
            (money, money),
            output_signature=declared_quantity_signature(unit=f"HKD/{unit}"),
        )
    assert (
        infer_formula_quantity_signature(expression.format(n=divisor), (money, money))
        == money
    )


@pytest.mark.parametrize("expression", ["x0*3", "x0+x1", "x0/x1"])
def test_output_cadence_does_not_retype_an_expression_without_a_duration_divisor(
    expression,
):
    money = ("currency", "HKD", "HKD", None, "cash_flow_amount")
    result = infer_formula_quantity_signature(expression, (money, money))
    assert result[3] is None


def test_duration_inference_preserves_existing_frequency_and_percentage_conversion():
    annual = ("currency", "HKD", "HKD", "year", "cash_flow_amount")
    assert infer_formula_quantity_signature("x0/3", (annual,)) == annual
    amount = (*annual[:3], None, annual[4])
    percent = ("percentage", "percent", None, None, None)
    assert (
        infer_formula_quantity_signature(
            "x0*(1-x1/100)/3",
            (amount, percent),
        )
        == amount
    )
    # A scale conversion cannot also become an allocation duration.
    assert (
        infer_formula_quantity_signature(
            "x0*x1/100",
            (amount, percent),
        )
        == amount
    )


@pytest.mark.parametrize("expression", ["x0+x1/12", "x1/12+x0", "x0+x1/6/2"])
def test_additive_peer_does_not_convert_another_operands_cadence(expression):
    monthly = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    annual = (*monthly[:3], "year", monthly[4])
    with pytest.raises(ValueError, match="different identities"):
        infer_formula_quantity_signature(expression, (monthly, annual))


@pytest.mark.parametrize("period, divisor", [("year", 12), ("quarter", 3)])
def test_fx_and_cadence_conversion_commute_with_source_bound_arithmetic(
    period, divisor
):
    monthly = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    annual = ("currency", "CNY", "CNY", period, "cash_flow_amount")
    fx = ("currency", "HKD", "HKD", "CNY", "fx_rate")
    for expression in (f"x0 + x1*x2/{divisor}", f"x1/{divisor}*x2 + x0"):
        with pytest.raises(ValueError, match="different identities"):
            infer_formula_quantity_signature(expression, (monthly, annual, fx))
    converted = (*annual[:3], "month", annual[4])
    assert (
        infer_formula_quantity_signature("x0+x1*x2", (monthly, converted, fx))
        == monthly
    )


@pytest.mark.parametrize(
    "source,target,expression",
    [
        ("year", "month", "x0/12"),
        ("month", "year", "x0*12"),
        ("quarter", "month", "x0/3"),
        ("month", "quarter", "x0*3"),
        ("year", "quarter", "x0/4"),
        ("quarter", "year", "x0*4"),
        ("week", "day", "x0/7"),
        ("day", "week", "x0*7"),
    ],
)
def test_explicit_rate_cadence_has_an_exact_scale(source, target, expression):
    amount = ("currency", "HKD", "HKD", source, "cash_flow_amount")
    assert infer_formula_quantity_signature(expression, (amount,)) == amount
    expected, _, _ = evaluate_decimal_expression(expression, (Decimal(120),))
    actual, _, _ = evaluate_decimal_expression(
        period_conversion_expression(source, target), (Decimal(120),)
    )
    assert actual == expected


@pytest.mark.parametrize("period, divisor", [("year", 12), ("quarter", 3)])
def test_rate_conversion_does_not_accept_missing_or_wrong_factors(period, divisor):
    monthly = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    annual = (*monthly[:3], period, monthly[4])
    for expression in ("x0+x1", f"x0+x1/{divisor - 1}", f"x0+x1/{divisor + 1}"):
        with pytest.raises(ValueError, match="different identities"):
            infer_formula_quantity_signature(expression, (monthly, annual))


@pytest.mark.parametrize(
    "unit", ["day", "percent", "percentage_point", "count", "ratio", "rate", "scalar"]
)
def test_every_quantity_family_retains_its_declared_denominator(unit):
    assert declared_quantity_signature(unit=unit, per_unit="months")[3] == "month"


@pytest.mark.parametrize("expression", ["x0*x1", "x1*x0", "x0/(1/x1)"])
def test_named_calendar_convention_converts_runway_without_erasing_units(expression):
    months = ("duration", "month", None, None, "coverage")
    days_per_month = ("duration", "day", None, "month", None)
    assert infer_formula_quantity_signature(expression, (months, days_per_month))[
        :4
    ] == (
        "duration",
        "day",
        None,
        None,
    )
    assert (
        infer_formula_quantity_signature("x0*2", (days_per_month,))[:4]
        == days_per_month[:4]
    )
    with pytest.raises(ValueError, match="Unresolved product units"):
        infer_formula_quantity_signature(
            "x0*x1", (months, ("duration", "day", None, None, None))
        )


def test_annual_interest_keeps_frequency_and_percentage_scale():
    cash = ("currency", "CNY", "CNY", None, "loan_principal")
    apr = ("percentage", "percent", None, "year", None)
    year = ("duration", "year", None, None, None)
    assert infer_formula_quantity_signature("x0*x1/100", (cash, apr))[:4] == (
        "currency",
        "CNY",
        "CNY",
        "year",
    )
    assert (
        infer_formula_quantity_signature("x0*x1*x2/100", (cash, apr, year))[:4]
        == cash[:4]
    )
    assert infer_formula_quantity_signature("x0/2", (apr,))[:4] == apr[:4]
    assert infer_formula_quantity_signature("x0/12", (apr,))[:4] == (
        "percentage",
        "percent",
        None,
        "year",
    )
    assert infer_formula_quantity_signature("x0*x1", (apr, year))[:4] == (
        "percentage",
        "percent",
        None,
        None,
    )
    with pytest.raises(ValueError, match="percentage scale"):
        infer_formula_quantity_signature("x0*x1", (cash, apr))


def test_shortfall_zero_clamp_preserves_currency_and_rejects_measured_zero_mismatch():
    money = ("currency", "HKD", "HKD", None, None)
    assert infer_formula_quantity_signature("max(0, -x0)", (money,)) == money
    with pytest.raises(ValueError, match="same quantity identity"):
        infer_formula_quantity_signature(
            "max(x1, -x0)", (money, ("currency", "USD", "USD", None, None))
        )


def test_observed_cashflow_extrema_use_every_source():
    inputs = tuple(Decimal(x) for x in ("18000", "24000", "17000"))
    for expression, expected in [
        ("min(x0,x1,x2)", "17000"),
        ("max(x0,x1,x2)", "24000"),
        ("max(x0,x1,x2)-min(x0,x1,x2)", "7000"),
    ]:
        result, used, _ = evaluate_decimal_expression(expression, inputs)
        assert result == Decimal(expected)
        assert used == frozenset({0, 1, 2})
        assert infer_formula_quantity_signature(expression, (EXPENSE,) * 3) == EXPENSE


def test_income_expense_contributions_and_change_magnitude():
    change, used, _ = evaluate_decimal_expression(
        "x0-x1", (Decimal("-2400"), Decimal("-300"))
    )
    assert change == Decimal("-2100")
    assert used == frozenset({0, 1})
    assert evaluate_decimal_expression(
        "abs(x0-x1)", (Decimal("-2400"), Decimal("-300"))
    )[0] == Decimal("2100")
    assert infer_formula_quantity_signature("abs(x0-x1)", (EXPENSE, EXPENSE)) == EXPENSE


@pytest.mark.parametrize(
    "other",
    [
        ("currency", "HKD", "HKD", "month", None),
        ("currency", "CNY", "CNY", None, None),
        ("percentage", "percent", None, None, None),
    ],
)
def test_extrema_cannot_compare_incompatible_units(other):
    with pytest.raises(ValueError, match="same quantity identity"):
        infer_formula_quantity_signature("min(x0,x1)", (EXPENSE, other))


@pytest.mark.parametrize(
    "expression",
    [
        "min(x0)",
        "max()",
        "abs(x0,x1)",
        "min(x0,x1,key=x2)",
        "x0.copy_abs()",
        "eval(x0)",
    ],
)
def test_whitelist_rejects_unsupported_calls(expression):
    with pytest.raises(ValueError):
        evaluate_decimal_expression(
            expression, (Decimal("1"), Decimal("2"), Decimal("3"))
        )


EXPENSE = ("currency", "CNY", "CNY", "month", "cash_flow_amount")


@pytest.mark.parametrize("function", ["min", "max"])
@pytest.mark.parametrize(
    "other", [("ratio", "ratio", None, None, None), ("scalar", "1", None, None, None)]
)
def test_extrema_do_not_compare_unconverted_percentage_scales(function, other):
    percent = ("percentage", "percent", None, None, None)
    with pytest.raises(ValueError, match="same quantity identity"):
        infer_formula_quantity_signature(f"{function}(x0,x1)", (percent, other))
    ratio = ("ratio", "ratio", None, None, None)
    assert (
        infer_formula_quantity_signature(f"{function}(x0,x1*100)", (percent, ratio))[:4]
        == percent[:4]
    )


@pytest.mark.parametrize("operator", ["+", "-"])
def test_two_thousand_source_formula_preserves_order_and_identity(operator):
    values = tuple(Decimal(i) for i in range(1, 2001))
    expression = operator.join(f"x{i}" for i in range(len(values)))
    expected = values[0]
    for value in values[1:]:
        expected = expected + value if operator == "+" else expected - value
    result, used, additive = evaluate_decimal_expression(expression, values)
    assert result == expected
    assert used == set(range(2000))
    assert additive
    assert infer_formula_quantity_signature(expression, (EXPENSE,) * 2000) == EXPENSE
    with pytest.raises(ValueError):
        infer_formula_quantity_signature(
            expression,
            (EXPENSE,) * 1999
            + (("currency", "USD", "USD", "month", "cash_flow_amount"),),
        )
