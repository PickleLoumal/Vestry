from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class TravelBudgetInput:
    scenario_name: str
    currency: str
    fixed_transport: float = 0.0
    nightly_lodging: float = 0.0
    nights: int = 0
    rooms: int = 1
    lodging_taxes_and_fees: float = 0.0
    daily_food_per_person: float = 0.0
    daily_local_transport_per_person: float = 0.0
    duration_days: int = 0
    party_size: int = 1
    payer_share: float = 1.0
    activities: float = 0.0
    pre_trip_costs: float = 0.0
    hidden_costs: float = 0.0
    contingency_pct: float = 0.0
    prepaid_amount: float = 0.0


@dataclass(frozen=True, slots=True)
class TravelBudget:
    scenario_name: str
    currency: str
    categories: dict[str, float]
    subtotal_before_contingency: float
    contingency: float
    trip_total: float
    remaining_to_pay: float


@dataclass(frozen=True, slots=True)
class TravelScenarioInput:
    name: str
    trip_total: float
    recovery_months: int | None = None


@dataclass(frozen=True, slots=True)
class TravelScenarioAssessment:
    name: str
    trip_total: float
    recovery_months: int | None
    spend_to_liquid_assets_ratio: float | None
    is_within_threshold: bool
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class TravelScenarioComparison:
    scenarios: list[TravelScenarioAssessment]
    recommended_scenario: str | None


@dataclass(frozen=True, slots=True)
class TravelRecoveryPlan:
    cash_recovery_gap: float
    monthly_recovery_capacity: float
    cash_recovery_months: int | None
    debt_payoff_months: int | None
    overall_recovery_months: int | None
    recommended_monthly_recovery_amount: float
    warnings: list[str] = field(default_factory=list)


def _money(value: float) -> float:
    return round(float(value), 2)


def _coerce_finite_number(field_name: str, value: float) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be numeric") from exc
    if not math.isfinite(numeric):
        raise ValueError(f"{field_name} must be finite")
    return numeric


def _validate_finite_non_negative(field_name: str, value: float) -> None:
    numeric = _coerce_finite_number(field_name, value)
    if numeric < 0:
        raise ValueError(f"{field_name} must be non-negative")


def _validate_finite_positive(field_name: str, value: float) -> None:
    numeric = _coerce_finite_number(field_name, value)
    if numeric <= 0:
        raise ValueError(f"{field_name} must be positive")


def _validate_budget_input(params: TravelBudgetInput) -> None:
    non_negative_fields = (
        "fixed_transport",
        "nightly_lodging",
        "nights",
        "rooms",
        "lodging_taxes_and_fees",
        "daily_food_per_person",
        "daily_local_transport_per_person",
        "duration_days",
        "activities",
        "pre_trip_costs",
        "hidden_costs",
        "contingency_pct",
        "prepaid_amount",
    )
    for field_name in non_negative_fields:
        _validate_finite_non_negative(field_name, getattr(params, field_name))
    _validate_finite_positive("rooms", params.rooms)
    _validate_finite_positive("party_size", params.party_size)
    payer_share = _coerce_finite_number("payer_share", params.payer_share)
    if not 0 <= payer_share <= 1:
        raise ValueError("payer_share must be between 0 and 1")


def build_travel_budget(params: TravelBudgetInput) -> TravelBudget:
    _validate_budget_input(params)
    lodging = (
        params.nightly_lodging * params.nights * params.rooms
        + params.lodging_taxes_and_fees
    )
    daily_variable = (
        (params.daily_food_per_person + params.daily_local_transport_per_person)
        * params.duration_days
        * params.party_size
        * params.payer_share
    )
    categories = {
        "fixed_transport": _money(params.fixed_transport),
        "lodging": _money(lodging),
        "daily_variable": _money(daily_variable),
        "activities": _money(params.activities),
        "pre_trip_costs": _money(params.pre_trip_costs),
        "hidden_costs": _money(params.hidden_costs),
    }
    subtotal = _money(sum(categories.values()))
    contingency = _money(subtotal * params.contingency_pct)
    trip_total = _money(subtotal + contingency)
    remaining_to_pay = _money(max(0.0, trip_total - params.prepaid_amount))

    return TravelBudget(
        scenario_name=params.scenario_name,
        currency=params.currency,
        categories=categories,
        subtotal_before_contingency=subtotal,
        contingency=contingency,
        trip_total=trip_total,
        remaining_to_pay=remaining_to_pay,
    )


def compare_travel_scenarios(
    scenarios: list[TravelScenarioInput],
    *,
    max_recovery_months: int | None,
    max_spend_to_liquid_assets_ratio: float | None,
    liquid_assets: float | None,
) -> TravelScenarioComparison:
    if max_recovery_months is not None:
        _validate_finite_non_negative("max_recovery_months", max_recovery_months)
    if max_spend_to_liquid_assets_ratio is not None:
        _validate_finite_non_negative(
            "max_spend_to_liquid_assets_ratio",
            max_spend_to_liquid_assets_ratio,
        )
    if liquid_assets is not None:
        _validate_finite_non_negative("liquid_assets", liquid_assets)

    assessments: list[TravelScenarioAssessment] = []

    for idx, scenario in enumerate(scenarios):
        _validate_finite_non_negative(
            f"scenarios.{idx}.trip_total",
            scenario.trip_total,
        )
        if scenario.recovery_months is not None:
            _validate_finite_non_negative(
                f"scenarios.{idx}.recovery_months",
                scenario.recovery_months,
            )
        ratio = (
            scenario.trip_total / liquid_assets
            if liquid_assets and liquid_assets > 0
            else None
        )
        warnings: list[str] = []
        within = True
        if max_recovery_months is not None:
            if scenario.recovery_months is None:
                within = False
                warnings.append("missing_recovery_months")
            elif scenario.recovery_months > max_recovery_months:
                within = False
                warnings.append("recovery_exceeds_threshold")
        if max_spend_to_liquid_assets_ratio is not None:
            if ratio is None:
                within = False
                warnings.append("missing_liquid_assets")
            elif ratio > max_spend_to_liquid_assets_ratio:
                within = False
                warnings.append("spend_ratio_exceeds_threshold")

        assessments.append(
            TravelScenarioAssessment(
                name=scenario.name,
                trip_total=scenario.trip_total,
                recovery_months=scenario.recovery_months,
                spend_to_liquid_assets_ratio=ratio,
                is_within_threshold=within,
                warnings=warnings,
            )
        )

    eligible = [scenario for scenario in assessments if scenario.is_within_threshold]
    recommended = (
        max(eligible, key=lambda scenario: scenario.trip_total).name
        if eligible
        else None
    )

    return TravelScenarioComparison(
        scenarios=assessments,
        recommended_scenario=recommended,
    )


def _debt_payoff_months(
    principal: float,
    annual_rate: float,
    monthly_payment: float,
) -> int | None:
    if principal <= 0:
        return 0
    if monthly_payment <= 0:
        return None
    normalized_annual_rate = annual_rate / 100 if annual_rate > 1 else annual_rate
    monthly_rate = normalized_annual_rate / 12
    balance = float(principal)
    for month in range(1, 601):
        balance *= 1 + monthly_rate
        balance -= monthly_payment
        if balance <= 0:
            return month
    return None


def compute_recovery_plan(
    *,
    trip_spend: float,
    post_trip_liquid_assets: float,
    target_cash_buffer: float,
    monthly_income: float,
    monthly_expense: float,
    minimum_debt_payments: float = 0.0,
    travel_debt_principal: float = 0.0,
    travel_debt_apr: float | None = None,
    extra_debt_payment_capacity: float | None = None,
) -> TravelRecoveryPlan:
    non_negative_values = {
        "trip_spend": trip_spend,
        "post_trip_liquid_assets": post_trip_liquid_assets,
        "target_cash_buffer": target_cash_buffer,
        "monthly_income": monthly_income,
        "monthly_expense": monthly_expense,
        "minimum_debt_payments": minimum_debt_payments,
        "travel_debt_principal": travel_debt_principal,
    }
    if travel_debt_apr is not None:
        non_negative_values["travel_debt_apr"] = travel_debt_apr
    if extra_debt_payment_capacity is not None:
        non_negative_values["extra_debt_payment_capacity"] = extra_debt_payment_capacity
    for field_name, value in non_negative_values.items():
        _validate_finite_non_negative(field_name, value)

    del trip_spend  # The spend is represented through post-trip assets and debt.
    warnings: list[str] = []
    cash_gap = _money(max(0.0, target_cash_buffer - post_trip_liquid_assets))
    recovery_surplus = monthly_income - monthly_expense - minimum_debt_payments
    capacity = _money(max(0.0, recovery_surplus))

    cash_months: int | None
    if cash_gap == 0:
        cash_months = 0
    elif capacity <= 0:
        cash_months = None
        warnings.append("no_natural_recovery_capacity")
    else:
        cash_months = math.ceil(cash_gap / capacity)

    debt_months: int | None = 0
    if travel_debt_principal > 0:
        if travel_debt_apr is None:
            debt_months = None
            warnings.append("missing_travel_debt_apr")
        else:
            payment_capacity = (
                capacity
                if extra_debt_payment_capacity is None
                else extra_debt_payment_capacity
            )
            debt_months = _debt_payoff_months(
                travel_debt_principal,
                travel_debt_apr,
                payment_capacity,
            )
            if debt_months is None:
                warnings.append("debt_not_payable_with_capacity")

    known_months = [m for m in (cash_months, debt_months) if m is not None]
    if len(known_months) != 2:
        overall = None
    elif (
        extra_debt_payment_capacity is None
        and cash_gap > 0
        and travel_debt_principal > 0
    ):
        overall = cash_months + debt_months
    else:
        overall = max(known_months)

    return TravelRecoveryPlan(
        cash_recovery_gap=cash_gap,
        monthly_recovery_capacity=capacity,
        cash_recovery_months=cash_months,
        debt_payoff_months=debt_months,
        overall_recovery_months=overall,
        recommended_monthly_recovery_amount=capacity,
        warnings=warnings,
    )
