from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.attribution.contracts import CanonicalQuantity
from vestry.attribution.formula_semantics import (
    contextual_quantity_signatures,
    declared_quantity_signature,
    evaluate_decimal_expression,
    infer_formula_quantity_signature,
    quantity_signature,
)
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observation_to_evidence,
)


@pytest.mark.parametrize(
    "source,target,expression",
    [("day", "week", "x0/7"), ("year", "month", "x0*12"), ("month", "quarter", "x0/3")],
)
def test_duration_conversion_uses_the_same_scale_as_rate_conversion(
    source, target, expression
):
    expected = declared_quantity_signature(unit=target)
    assert (
        infer_formula_quantity_signature(
            expression,
            (declared_quantity_signature(unit=source),),
            output_signature=expected,
        )
        == expected
    )


def test_calendar_day_conversion_is_an_explicit_scenario_not_an_observed_duration():
    days = declared_quantity_signature(unit="day")
    months = declared_quantity_signature(unit="month")
    assert (
        infer_formula_quantity_signature("x0/30", (days,), output_signature=months)
        == days
    )
    assert (
        infer_formula_quantity_signature(
            "x0/30", (days,), simulation_literals=True, output_signature=months
        )
        == months
    )
    assert (
        infer_formula_quantity_signature(
            "x0", (days,), simulation_literals=True, output_signature=months
        )
        == days
    )
    # A literal conversion cannot overwrite the identity of another source.
    assert (
        infer_formula_quantity_signature(
            "x0/x1",
            (days, ("scalar", "1", None, None, None)),
            simulation_literals=True,
            output_signature=months,
        )
        == days
    )


@pytest.mark.parametrize(
    "period,duration,factor,simulation",
    [
        ("week", "day", "7", False),
        ("month", "day", "30", True),
        ("year", "month", "12", False),
    ],
)
def test_inline_duration_conversion_matches_a_separately_published_duration(
    period, duration, factor, simulation
):
    rate = ("currency", "HKD", "HKD", period, None)
    elapsed = declared_quantity_signature(unit=duration)
    amount = ("currency", "HKD", "HKD", None, None)
    assert (
        infer_formula_quantity_signature(
            f"x0*x1/{factor}",
            (rate, elapsed),
            simulation_literals=simulation,
            output_signature=amount,
        )
        == amount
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
def test_declared_percent_preserves_source_bound_scalar_ratios(expression):
    scalar = ("scalar", "1", None, None, None)
    percent = ("percentage", "percent", None, None, None)
    assert (
        infer_formula_quantity_signature(
            expression, (scalar, scalar, scalar), output_signature=percent
        )
        == percent
    )
    # A quotient of text quantities does not acquire economic meaning or
    # percentage scaling unless the author declares that output identity.
    assert (
        infer_formula_quantity_signature(expression, (scalar, scalar, scalar)) == scalar
    )


@pytest.mark.parametrize("expression", ["x0*100", "x0/x1", "x0/100"])
def test_percent_declaration_cannot_replace_missing_ratio_or_scale(expression):
    scalar = ("scalar", "1", None, None, None)
    assert (
        infer_formula_quantity_signature(
            expression,
            (scalar, scalar),
            output_signature=("percentage", "percent", None, None, None),
        )
        == scalar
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
            "total / 1 with unit=HKD/month",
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
def test_explicit_simulation_infers_literal_currency_but_keeps_source_identity(
    expression,
):
    money = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    assert (
        infer_formula_quantity_signature(
            expression,
            (money,),
            simulation_literals=True,
        )
        == money
    )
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
            simulation_literals=True,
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
def test_inline_duration_and_named_duration_have_identical_quantity_arithmetic(cadence):
    money = ("currency", "HKD", "HKD", None, None)
    rate = (*money[:3], cadence, None)
    duration = ("duration", cadence, None, None, None)
    assert infer_formula_quantity_signature(
        "6*x0-x1", (rate, money), output_signature=money
    ) == infer_formula_quantity_signature("x2*x0-x1", (rate, money, duration))
    assert (
        infer_formula_quantity_signature("6*x0", (rate,), output_signature=money)
        == money
    )
    assert infer_formula_quantity_signature(
        "3*x0/x1", (money, money), output_signature=duration
    ) == infer_formula_quantity_signature("x2*x0/x1", (money, money, duration))
    assert (
        infer_formula_quantity_signature(
            "x0/(x1/3)", (money, money), output_signature=duration
        )
        == duration
    )
    assert (
        infer_formula_quantity_signature(
            "6-x0/x1", (money, rate), output_signature=duration
        )
        == duration
    )
    percent = ("percentage", "percent", None, None, None)
    assert infer_formula_quantity_signature(
        "x0/(6*x1)*100", (money, rate), output_signature=percent
    ) == infer_formula_quantity_signature("x0/x1*100", (money, money))
    assert (
        infer_formula_quantity_signature(
            "x0/x1*100", (money, rate), output_signature=percent
        )
        == duration
    )


def test_duration_context_does_not_reinterpret_bound_sources_or_currency():
    money = ("currency", "HKD", "HKD", None, None)
    monthly = (*money[:3], "month", None)
    scalar = ("scalar", "1", None, None, None)
    duration = ("duration", "month", None, None, None)
    assert (
        infer_formula_quantity_signature(
            "x0*x1", (monthly, scalar), output_signature=money
        )
        == monthly
    )
    assert infer_formula_quantity_signature(
        "x2*x0/x1", (money, money, scalar), output_signature=duration
    ) == ("ratio", "ratio", None, None, None)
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
        infer_formula_quantity_signature(
            "x0/12.000000000000000001", (annual,), output_per_unit="month"
        )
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


def test_addition_inherits_one_missing_additive_family() -> None:
    assert infer_formula_quantity_signature(
        "x0 - x1",
        (
            ("currency", "HKD", "HKD", None, "cash_flow_amount"),
            ("currency", "HKD", "HKD", None, None),
        ),
    ) == ("currency", "HKD", "HKD", None, "cash_flow_amount")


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


@pytest.mark.parametrize(
    ("expression", "frequency", "text_source", "currency", "valid"),
    [
        ("x0-x1", None, True, "HKD", True),
        ("x0-x1/x2", None, True, "HKD", True),
        ("x0-x1", None, False, "HKD", False),
        ("x0-x1", "year", True, "HKD", False),
        ("x0-x1", None, True, "USD", False),
    ],
)
def test_text_frequency_interpretation_preserves_explicit_unit_arithmetic(
    expression, frequency, text_source, currency, valid
):
    from vestry.attribution.formula_semantics import contextual_quantity_signatures

    quantities = (
        CanonicalQuantity(
            decimal_value=Decimal("15776.68"),
            dimension="currency",
            canonical_unit="HKD",
            currency="HKD",
            per_unit="month",
        ),
        CanonicalQuantity(
            decimal_value=Decimal("3000"),
            dimension="currency",
            canonical_unit=currency,
            currency=currency,
            per_unit=frequency,
        ),
        CanonicalQuantity(
            decimal_value=Decimal("3"), dimension="duration", canonical_unit="month"
        ),
    )
    signatures = contextual_quantity_signatures(
        expression,
        quantities,
        (False, text_source, False),
        output_currency="HKD",
        output_per_unit="month",
    )
    if valid:
        assert infer_formula_quantity_signature(expression, signatures)[:4] == (
            "currency",
            "HKD",
            "HKD",
            "month",
        )
    else:
        with pytest.raises(ValueError, match="different identities"):
            infer_formula_quantity_signature(expression, signatures)
    assert quantities[1].per_unit == frequency


@pytest.mark.parametrize(
    "text_source,frequency", [(True, None), (False, None), (True, "year")]
)
@pytest.mark.parametrize("expression", ["x0*x1", "x1*x0", "(x0*x1)-x2"])
def test_authored_duration_constrains_only_unspecified_text_frequency(
    text_source, frequency, expression
):
    from vestry.attribution.formula_semantics import contextual_quantity_signatures

    quantities = (
        CanonicalQuantity(
            decimal_value=Decimal("3000"),
            dimension="currency",
            canonical_unit="HKD",
            currency="HKD",
            per_unit=frequency,
        ),
        CanonicalQuantity(
            decimal_value=Decimal("3"), dimension="duration", canonical_unit="month"
        ),
        CanonicalQuantity(
            decimal_value=Decimal("1000"),
            dimension="currency",
            canonical_unit="HKD",
            currency="HKD",
        ),
    )
    signatures = contextual_quantity_signatures(
        expression, quantities, (text_source, False, False), output_currency="HKD"
    )
    if text_source and frequency is None:
        assert infer_formula_quantity_signature(expression, signatures)[:4] == (
            "currency",
            "HKD",
            "HKD",
            None,
        )
    else:
        with pytest.raises(ValueError):
            infer_formula_quantity_signature(expression, signatures)
    assert quantities[0].per_unit == frequency


@pytest.mark.parametrize("unit,divisor", [("month", 3), ("day", 29), ("year", 2)])
@pytest.mark.parametrize("expression", ["(x0+x1)/{n}", "x0/{n}+x1/{n}", "-(x0+x1)/{n}"])
def test_declared_cadence_applies_to_historical_average_and_future_allocation(
    unit, divisor, expression
):
    money = ("currency", "HKD", "HKD", None, "cash_flow_amount")
    signature = infer_formula_quantity_signature(
        expression.format(n=divisor),
        (money, money),
        output_per_unit=unit,
    )
    assert signature == (*money[:3], unit, money[4])
    assert (
        infer_formula_quantity_signature(expression.format(n=divisor), (money, money))
        == money
    )


@pytest.mark.parametrize("expression", ["x0*3", "x0+x1", "x0/x1"])
def test_output_cadence_does_not_retype_an_expression_without_a_duration_divisor(
    expression,
):
    money = ("currency", "HKD", "HKD", None, "cash_flow_amount")
    result = infer_formula_quantity_signature(
        expression, (money, money), output_per_unit="month"
    )
    assert result[3] is None


def test_duration_inference_preserves_existing_frequency_and_percentage_conversion():
    annual = ("currency", "HKD", "HKD", "year", "cash_flow_amount")
    assert (
        infer_formula_quantity_signature("x0/3", (annual,), output_per_unit="month")
        == annual
    )
    amount = (*annual[:3], None, annual[4])
    percent = ("percentage", "percent", None, None, None)
    assert infer_formula_quantity_signature(
        "x0*(1-x1/100)/3",
        (amount, percent),
        output_per_unit="month",
    ) == (*amount[:3], "month", amount[4])
    # A scale conversion cannot also become an allocation duration.
    assert (
        infer_formula_quantity_signature(
            "x0*x1/100",
            (amount, percent),
            output_per_unit="month",
        )
        == amount
    )


@pytest.mark.parametrize("expression", ["x0+x1/12", "x1/12+x0", "x0+x1/6/2"])
def test_rate_conversion_uses_additive_peer_and_exact_calendar_scale(expression):
    monthly = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    annual = (*monthly[:3], "year", monthly[4])
    assert infer_formula_quantity_signature(expression, (monthly, annual)) == monthly


@pytest.mark.parametrize("period, divisor", [("year", 12), ("quarter", 3)])
def test_fx_and_cadence_conversion_commute_with_source_bound_arithmetic(
    period, divisor
):
    monthly = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    annual = ("currency", "CNY", "CNY", period, "cash_flow_amount")
    fx = ("currency", "HKD", "HKD", "CNY", "fx_rate")
    for expression in (f"x0 + x1*x2/{divisor}", f"x1/{divisor}*x2 + x0"):
        assert (
            infer_formula_quantity_signature(expression, (monthly, annual, fx))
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
    assert infer_formula_quantity_signature(
        expression, (amount,), output_per_unit=target
    ) == (*amount[:3], target, amount[4])


@pytest.mark.parametrize("period, divisor", [("year", 12), ("quarter", 3)])
def test_rate_conversion_does_not_accept_missing_or_wrong_factors(period, divisor):
    monthly = ("currency", "HKD", "HKD", "month", "cash_flow_amount")
    annual = (*monthly[:3], period, monthly[4])
    for expression in ("x0+x1", f"x0+x1/{divisor - 1}", f"x0+x1/{divisor + 1}"):
        with pytest.raises(ValueError, match="different identities"):
            infer_formula_quantity_signature(expression, (monthly, annual))


def test_declared_percentage_constrains_unknown_user_amount_cadence():
    from vestry.attribution.formula_semantics import contextual_quantity_signatures

    text = CanonicalQuantity(
        decimal_value=Decimal("3000"),
        dimension="currency",
        currency="HKD",
        canonical_unit="HKD",
    )
    monthly = CanonicalQuantity(
        decimal_value=Decimal("5757.91"),
        dimension="currency",
        currency="HKD",
        canonical_unit="HKD",
        per_unit="month",
    )
    expression = "x0/x1*100"
    signatures = contextual_quantity_signatures(
        expression, (text, monthly), (True, False), output_unit="percent"
    )
    assert infer_formula_quantity_signature(expression, signatures)[0] == "percentage"
    # The same known period amount is not reinterpreted as a monthly rate.
    structured = contextual_quantity_signatures(
        expression, (text, monthly), (False, False), output_unit="percent"
    )
    assert infer_formula_quantity_signature(expression, structured)[0] == "duration"


@pytest.mark.parametrize("expression,period", [("x0-x1", None), ("(x0-x1)/3", "month")])
def test_output_cadence_does_not_turn_a_text_adjustment_into_an_input_rate(
    expression, period
):
    from vestry.attribution.formula_semantics import contextual_quantity_signatures

    amounts = tuple(
        CanonicalQuantity(
            decimal_value=Decimal(value),
            dimension="currency",
            currency="HKD",
            canonical_unit="HKD",
        )
        for value in ("17616.98", "2000")
    )
    signatures = contextual_quantity_signatures(
        expression,
        amounts,
        (False, True),
        output_currency="HKD",
        output_per_unit="month",
    )
    assert infer_formula_quantity_signature(
        expression, signatures, output_per_unit="month"
    )[:4] == ("currency", "HKD", "HKD", period)


@pytest.mark.parametrize("text_target", [True, False])
def test_fx_denominator_does_not_block_contextual_monthly_target(text_target):
    from vestry.attribution.formula_semantics import contextual_quantity_signatures

    quantities = tuple(
        CanonicalQuantity(
            decimal_value=Decimal(value),
            dimension="currency",
            canonical_unit=currency,
            currency=currency,
            per_unit=per_unit,
        )
        for value, currency, per_unit in (
            ("200", "USD", "month"),
            ("7.84", "HKD", "USD"),
            ("1000", "HKD", None),
        )
    )
    signatures = contextual_quantity_signatures(
        "x0*x1-x2",
        quantities,
        (False, False, text_target),
        output_currency="HKD",
        output_per_unit="month",
    )
    if text_target:
        assert infer_formula_quantity_signature("x0*x1-x2", signatures)[:4] == (
            "currency",
            "HKD",
            "HKD",
            "month",
        )
    else:
        with pytest.raises(ValueError, match="different identities"):
            infer_formula_quantity_signature("x0*x1-x2", signatures)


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
    assert infer_formula_quantity_signature("x0/12", (apr,), output_per_unit="month")[
        :4
    ] == (
        "percentage",
        "percent",
        None,
        "month",
    )
    assert infer_formula_quantity_signature("x0*x1", (apr, year))[:4] == (
        "percentage",
        "percent",
        None,
        None,
    )
    with pytest.raises(ValueError, match="percentage scale"):
        infer_formula_quantity_signature("x0*x1", (cash, apr))


def test_raw_rate_cadence_is_interpreted_only_by_explicit_source_copy():
    percent = CanonicalQuantity(
        decimal_value=Decimal("6"), dimension="percentage", canonical_unit="percent"
    )
    raw = contextual_quantity_signatures(
        "x0", (percent,), (True,), output_unit="percent", output_per_unit="year"
    )
    structured = contextual_quantity_signatures(
        "x0", (percent,), (False,), output_unit="percent", output_per_unit="year"
    )
    assert raw[0][3] == "year"
    assert structured[0][3] is None
    assert percent.per_unit is None
    # The same fee cannot acquire frequency from a dimensional result.
    cash = CanonicalQuantity(
        decimal_value=Decimal("100"),
        dimension="currency",
        canonical_unit="CNY",
        currency="CNY",
    )
    signatures = contextual_quantity_signatures(
        "x0*x1/100",
        (cash, percent),
        (False, True),
        output_currency="CNY",
        output_per_unit="year",
    )
    assert signatures[1][3] is None


@pytest.mark.parametrize("is_text", [True, False])
def test_user_comparison_uses_converted_peer_cadence_not_all_source_periods(is_text):
    quantities = tuple(
        CanonicalQuantity(
            decimal_value=Decimal(value),
            dimension="currency",
            canonical_unit="HKD",
            currency="HKD",
            per_unit=period,
        )
        for value, period in (("100", "month"), ("1200", "year"), ("200", None))
    )
    expression = "x0+x1/12-x2"
    signatures = contextual_quantity_signatures(
        expression,
        quantities,
        (False, False, is_text),
        output_currency="HKD",
        output_per_unit="month",
    )
    if is_text:
        assert infer_formula_quantity_signature(expression, signatures)[3] == "month"
    else:
        with pytest.raises(ValueError, match="different identities"):
            infer_formula_quantity_signature(expression, signatures)
    assert quantities[2].per_unit is None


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
