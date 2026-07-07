from __future__ import annotations

import math

import pytest

from vestry.agents.travel.calcs import (
    TravelBudgetInput,
    TravelScenarioInput,
    build_travel_budget,
    compare_travel_scenarios,
    compute_recovery_plan,
)


def test_build_travel_budget_includes_core_categories_and_contingency() -> None:
    budget = build_travel_budget(
        TravelBudgetInput(
            scenario_name="base",
            currency="HKD",
            fixed_transport=3200,
            nightly_lodging=900,
            nights=4,
            rooms=1,
            lodging_taxes_and_fees=400,
            daily_food_per_person=350,
            daily_local_transport_per_person=90,
            duration_days=5,
            party_size=2,
            payer_share=0.5,
            activities=1200,
            pre_trip_costs=500,
            hidden_costs=300,
            contingency_pct=0.10,
            prepaid_amount=1000,
        )
    )

    assert budget.subtotal_before_contingency == 11400
    assert budget.contingency == 1140
    assert budget.trip_total == 12540
    assert budget.remaining_to_pay == 11540
    assert budget.categories["lodging"] == 4000
    assert budget.categories["daily_variable"] == 2200


def test_build_travel_budget_rejects_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="party_size"):
        build_travel_budget(
            TravelBudgetInput(
                scenario_name="bad",
                currency="HKD",
                party_size=0,
                duration_days=3,
            )
        )

    with pytest.raises(ValueError, match="payer_share"):
        build_travel_budget(
            TravelBudgetInput(
                scenario_name="bad",
                currency="HKD",
                party_size=1,
                payer_share=1.5,
            )
        )

    with pytest.raises(ValueError, match="rooms"):
        build_travel_budget(
            TravelBudgetInput(
                scenario_name="bad",
                currency="HKD",
                party_size=1,
                rooms=0,
            )
        )


def test_build_travel_budget_rejects_non_finite_inputs() -> None:
    with pytest.raises(ValueError, match="fixed_transport"):
        build_travel_budget(
            TravelBudgetInput(
                scenario_name="bad",
                currency="HKD",
                fixed_transport=math.inf,
            )
        )

    with pytest.raises(ValueError, match="nightly_lodging"):
        build_travel_budget(
            TravelBudgetInput(
                scenario_name="bad",
                currency="HKD",
                nightly_lodging=math.nan,
            )
        )


def test_compare_travel_scenarios_recommends_largest_within_recovery_limit() -> None:
    scenarios = [
        TravelScenarioInput(name="lean", trip_total=8000, recovery_months=1),
        TravelScenarioInput(name="base", trip_total=14000, recovery_months=3),
        TravelScenarioInput(name="comfort", trip_total=22000, recovery_months=6),
    ]

    comparison = compare_travel_scenarios(
        scenarios,
        max_recovery_months=3,
        max_spend_to_liquid_assets_ratio=0.25,
        liquid_assets=80_000,
    )

    assert comparison.recommended_scenario == "base"
    assert [item.name for item in comparison.scenarios] == ["lean", "base", "comfort"]
    assert comparison.scenarios[0].is_within_threshold is True
    assert comparison.scenarios[1].is_within_threshold is True
    assert comparison.scenarios[2].is_within_threshold is False


def test_compare_travel_scenarios_recommendation_is_not_input_order_dependent() -> None:
    scenarios = [
        TravelScenarioInput(name="base", trip_total=14000, recovery_months=3),
        TravelScenarioInput(name="lean", trip_total=8000, recovery_months=1),
        TravelScenarioInput(name="comfort", trip_total=22000, recovery_months=6),
    ]

    comparison = compare_travel_scenarios(
        scenarios,
        max_recovery_months=3,
        max_spend_to_liquid_assets_ratio=0.25,
        liquid_assets=80_000,
    )

    assert comparison.recommended_scenario == "base"


def test_compare_travel_scenarios_rejects_non_finite_inputs() -> None:
    with pytest.raises(ValueError, match=r"scenarios\.0\.trip_total"):
        compare_travel_scenarios(
            [TravelScenarioInput(name="bad", trip_total=math.inf)],
            max_recovery_months=None,
            max_spend_to_liquid_assets_ratio=None,
            liquid_assets=80_000,
        )

    with pytest.raises(ValueError, match="liquid_assets"):
        compare_travel_scenarios(
            [TravelScenarioInput(name="base", trip_total=14_000)],
            max_recovery_months=None,
            max_spend_to_liquid_assets_ratio=None,
            liquid_assets=math.nan,
        )


def test_recovery_plan_calculates_cash_and_debt_recovery_months() -> None:
    plan = compute_recovery_plan(
        trip_spend=12_000,
        post_trip_liquid_assets=38_000,
        target_cash_buffer=50_000,
        monthly_income=40_000,
        monthly_expense=34_000,
        minimum_debt_payments=1_000,
        travel_debt_principal=6_000,
        travel_debt_apr=0.24,
        extra_debt_payment_capacity=2_000,
    )

    assert plan.cash_recovery_gap == 12_000
    assert plan.monthly_recovery_capacity == 5_000
    assert plan.cash_recovery_months == 3
    assert plan.debt_payoff_months == 4
    assert plan.overall_recovery_months == 4
    assert plan.warnings == []


def test_recovery_plan_rejects_negative_inputs() -> None:
    with pytest.raises(ValueError, match="monthly_income"):
        compute_recovery_plan(
            trip_spend=12_000,
            post_trip_liquid_assets=38_000,
            target_cash_buffer=50_000,
            monthly_income=-1,
            monthly_expense=34_000,
        )


def test_recovery_plan_rejects_non_finite_inputs() -> None:
    with pytest.raises(ValueError, match="post_trip_liquid_assets"):
        compute_recovery_plan(
            trip_spend=12_000,
            post_trip_liquid_assets=math.inf,
            target_cash_buffer=50_000,
            monthly_income=40_000,
            monthly_expense=34_000,
        )


def test_recovery_plan_warns_when_no_natural_recovery_capacity() -> None:
    plan = compute_recovery_plan(
        trip_spend=10_000,
        post_trip_liquid_assets=20_000,
        target_cash_buffer=30_000,
        monthly_income=25_000,
        monthly_expense=25_000,
        minimum_debt_payments=500,
    )

    assert plan.cash_recovery_gap == 10_000
    assert plan.monthly_recovery_capacity == 0
    assert plan.cash_recovery_months is None
    assert plan.overall_recovery_months is None
    assert "no_natural_recovery_capacity" in plan.warnings


def test_recovery_plan_accepts_percentage_style_apr() -> None:
    decimal_apr = compute_recovery_plan(
        trip_spend=12_000,
        post_trip_liquid_assets=50_000,
        target_cash_buffer=50_000,
        monthly_income=40_000,
        monthly_expense=34_000,
        travel_debt_principal=6_000,
        travel_debt_apr=0.24,
        extra_debt_payment_capacity=2_000,
    )
    percentage_apr = compute_recovery_plan(
        trip_spend=12_000,
        post_trip_liquid_assets=50_000,
        target_cash_buffer=50_000,
        monthly_income=40_000,
        monthly_expense=34_000,
        travel_debt_principal=6_000,
        travel_debt_apr=24,
        extra_debt_payment_capacity=2_000,
    )

    assert percentage_apr.debt_payoff_months == decimal_apr.debt_payoff_months


def test_recovery_plan_does_not_double_count_capacity_for_cash_and_debt() -> None:
    plan = compute_recovery_plan(
        trip_spend=12_000,
        post_trip_liquid_assets=38_000,
        target_cash_buffer=50_000,
        monthly_income=40_000,
        monthly_expense=34_000,
        travel_debt_principal=6_000,
        travel_debt_apr=0.24,
    )

    assert plan.cash_recovery_months == 2
    assert plan.debt_payoff_months == 2
    assert plan.overall_recovery_months == 4


def test_recovery_plan_respects_zero_extra_debt_payment_capacity() -> None:
    plan = compute_recovery_plan(
        trip_spend=12_000,
        post_trip_liquid_assets=50_000,
        target_cash_buffer=50_000,
        monthly_income=40_000,
        monthly_expense=34_000,
        travel_debt_principal=6_000,
        travel_debt_apr=0.24,
        extra_debt_payment_capacity=0,
    )

    assert plan.debt_payoff_months is None
    assert "debt_not_payable_with_capacity" in plan.warnings
