"""Immutable replay semantics for published v1 financial proofs."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, ClassVar

from pydantic import validate_call

from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.spending_curve import spending_curve
from vestry.ledger.spending_forecast import SpendingHistoryMonth

BUDGET_PACE_TOLERANCE_PCT = Decimal("2")
BUDGET_HISTORY_WINDOW_MONTHS = 6
BUDGET_HISTORY_EXPECTED_SAMPLES = 3
BUDGET_HISTORY_RISK_SAMPLES = 5
BUDGET_HISTORY_RECENCY_TAU_MONTHS = 3.0


@dataclass(frozen=True)
class _WeightedHistoryMonth:
    month: SpendingHistoryMonth
    weight: float


class _BudgetFormula:
    """Calculate current budget pace, projection, run-out risk, and headroom."""

    output_units: ClassVar[dict[str, str]] = {
        "status": "string",
        "health": "string",
        "expected_amount": "currency",
        "reserve_amount": "currency",
        "deficit_amount": "currency",
        "projected_month_end_amount": "currency",
        "projected_remaining_spend": "currency",
        "historical_projected_p25_amount": "currency",
        "historical_projected_p50_amount": "currency",
        "historical_projected_p75_amount": "currency",
        "expected_pct": "percent",
        "actual_pct": "percent",
        "delta_pct": "percent",
        "historical_risk_pct": "percent",
        "historical_blend_weight": "ratio",
        "headroom_ratio": "ratio",
        "historical_effective_sample_count": "count",
        "historical_sample_count": "count",
        "historical_expected_sample_count": "count",
        "historical_expected_required_sample_count": "count",
        "historical_required_sample_count": "count",
        "historical_window_months": "month",
        "eta_date": "date",
        "historical_eta_date": "date",
        "expected_basis": "string",
        "eta_status": "string",
        "eta_basis": "string",
        "historical_risk_band": "string",
        "historical_unavailable_reason": "string",
        "projection_method": "string",
    }

    @classmethod
    def calculate(
        cls,
        *,
        period_start: date,
        period_end: date,
        as_of_date: date,
        currency: str,
        total_amount: Decimal,
        spent: Decimal,
        fixed_allowance: Decimal = Decimal("0"),
        fixed_spend: Decimal = Decimal("0"),
        history: Sequence[SpendingHistoryMonth] = (),
        daily_spend: Sequence[Decimal] | None = None,
        variable_daily_rate: Decimal | None = None,
        require_daily_rate: bool = False,
        fixed_pending: Decimal = Decimal("0"),
        commitments: Sequence[dict[str, Any]] = (),
    ) -> dict[str, Any]:
        period_day_count = max((period_end - period_start).days + 1, 0)
        elapsed_day_count = cls._elapsed_day_count(
            period_start=period_start,
            period_end=period_end,
            as_of_date=as_of_date,
        )
        elapsed_ratio = (
            Decimal(elapsed_day_count) / Decimal(period_day_count)
            if period_day_count > 0
            else Decimal("0")
        )

        budget = max(total_amount, Decimal("0"))
        actual_spend = spent
        normalized_fixed_allowance = min(max(fixed_allowance, Decimal("0")), budget)
        normalized_fixed_spend = fixed_spend
        fixed_pace_basis = min(
            max(normalized_fixed_allowance, normalized_fixed_spend),
            budget,
        )
        fixed_remaining = max(
            normalized_fixed_allowance - max(normalized_fixed_spend, Decimal("0")),
            fixed_pending,
            Decimal("0"),
        )
        variable_budget = max(budget - fixed_pace_basis, Decimal("0"))
        current_variable_spend = max(
            actual_spend - normalized_fixed_spend,
            Decimal("0"),
        )

        valid_history = cls._valid_history(
            history,
            period_start=period_start,
        )
        expected_history = [
            item
            for item in valid_history
            if sum(item.month.daily_variable_spend, Decimal("0")) > 0
        ]

        planned_variable_ratio = min(max(elapsed_ratio, Decimal("0")), Decimal("1"))
        expected_basis = "planned"
        expected_sample_count = len(expected_history)
        effective_sample_count = cls._effective_sample_count(valid_history)
        historical_weight = 0.0
        blended_variable_ratio = planned_variable_ratio

        if expected_sample_count >= BUDGET_HISTORY_EXPECTED_SAMPLES:
            historical_shape = cls._weighted_median(
                [
                    float(
                        cls._cumulative_at_fraction(
                            item.month.daily_variable_spend,
                            float(planned_variable_ratio),
                        )
                        / sum(item.month.daily_variable_spend, Decimal("0"))
                    )
                    for item in expected_history
                ],
                [item.weight for item in expected_history],
            )
            expected_effective_sample_count = cls._effective_sample_count(
                expected_history
            )
            historical_weight = cls._clamp(
                (expected_effective_sample_count - 2.0) / 6.0,
                0.0,
                1.0,
            )
            # Historical front-loading may tighten the marker, but it must not
            # make an unsustainable variable-spend pace look acceptable.
            blended_variable_ratio = Decimal(
                str(
                    cls._clamp(
                        historical_weight * historical_shape
                        + (1.0 - historical_weight) * float(planned_variable_ratio),
                        0.0,
                        float(planned_variable_ratio),
                    )
                )
            )
            expected_basis = "historical_blend"

        expected_amount = min(
            budget,
            fixed_pace_basis + variable_budget * blended_variable_ratio,
        )
        expected_pct = (
            expected_amount / budget * Decimal("100") if budget > 0 else Decimal("0")
        )
        actual_pct = (
            actual_spend / budget * Decimal("100") if budget > 0 else Decimal("0")
        )
        delta_pct = actual_pct - expected_pct
        pace_amount = actual_spend - expected_amount

        status = cls._status(
            budget=budget,
            as_of_date=as_of_date,
            period_start=period_start,
            period_end=period_end,
            delta_pct=delta_pct,
        )

        linear = cls._linear_projection(
            period_start=period_start,
            period_end=period_end,
            as_of_date=as_of_date,
            budget=budget,
            spent=actual_spend,
            variable_spent=current_variable_spend,
            fixed_remaining=fixed_remaining,
            daily_rate=variable_daily_rate,
            require_daily_rate=require_daily_rate,
        )
        historical = cls._historical_projection(
            period_start=period_start,
            period_end=period_end,
            as_of_date=as_of_date,
            budget=budget,
            spent=actual_spend,
            fixed_remaining=fixed_remaining,
            history=valid_history,
        )

        projection_method = "current_rate"
        projected_month_end_amount = linear
        variable_path = None
        historical_risk_pct: float | None = None
        historical_risk_band: str | None = None
        historical_eta_date: str | None = None
        historical_unavailable_reason: str | None = "insufficient_history"
        historical_p25: Decimal | None = None
        historical_p50: Decimal | None = None
        historical_p75: Decimal | None = None

        if budget <= 0:
            historical_unavailable_reason = "no_budget"
        elif not (period_start <= as_of_date <= period_end):
            historical_unavailable_reason = "not_current_month"
        elif historical is not None:
            projection_method = "historical"
            projected_month_end_amount = historical["p50"]
            historical_p25 = historical["p25"]
            historical_p50 = historical["p50"]
            historical_p75 = historical["p75"]
            variable_path = historical["variable_path"]
            if len(valid_history) >= BUDGET_HISTORY_RISK_SAMPLES:
                historical_risk_pct = historical["risk_pct"]
                historical_risk_band = cls._risk_band(Decimal(str(historical_risk_pct)))
                historical_unavailable_reason = None

        if actual_spend >= budget > 0:
            projected_month_end_amount = max(
                actual_spend,
                projected_month_end_amount or Decimal(0),
            )
            if len(valid_history) >= BUDGET_HISTORY_RISK_SAMPLES:
                historical_risk_pct = 100.0
                historical_risk_band = "critical"
                historical_unavailable_reason = None

        if as_of_date >= period_end and budget > 0:
            projected_month_end_amount = actual_spend
            historical_risk_pct = None
            historical_risk_band = None
            historical_unavailable_reason = "period_complete"

        projected_remaining_spend = max(
            Decimal(str(projected_month_end_amount or 0)) - actual_spend,
            Decimal("0"),
        )
        remaining_capacity = max(budget - actual_spend, Decimal("0"))
        headroom_ratio = (
            remaining_capacity / projected_remaining_spend
            if remaining_capacity > 0 and projected_remaining_spend > 0
            else None
        )

        eta_date = spending_curve(
            period_start=period_start,
            period_end=period_end,
            as_of_date=as_of_date,
            budget=budget,
            spent=actual_spend,
            daily_spend=daily_spend,
            projected_amount=projected_month_end_amount,
            currency=currency,
            commitments=commitments,
            variable_path=variable_path,
        )["exhaustion_date"]
        if budget <= 0:
            eta_status = "no_budget"
        elif as_of_date < period_start:
            eta_status = "not_started"
        elif as_of_date > period_end:
            eta_status = "period_complete"
        elif actual_spend >= budget:
            eta_status = "already_over_budget"
            eta_date = eta_date or as_of_date.isoformat()
        elif eta_date:
            eta_status = "runs_out_before_month_end"
        elif projected_month_end_amount is None:
            eta_status = "available_after_first_elapsed_day"
        else:
            eta_status = "lasts_until_month_end"
        eta_basis = (
            "actual"
            if actual_spend >= budget > 0
            else projection_method
            if projected_month_end_amount is not None
            else "none"
        )
        historical_eta_date = eta_date if projection_method == "historical" else None
        health = _health(
            budget=budget,
            spent=actual_spend,
            status=status,
            projected=projected_month_end_amount,
            risk_band=historical_risk_band,
        )
        return {
            "health": health,
            "status": status,
            "expected_amount": cls._money(expected_amount, currency),
            "expected_pct": cls._pct(expected_pct),
            "actual_pct": cls._pct(actual_pct),
            "delta_pct": cls._pct(delta_pct),
            "reserve_amount": cls._money(max(-pace_amount, Decimal("0")), currency),
            "deficit_amount": cls._money(max(pace_amount, Decimal("0")), currency),
            "expected_basis": expected_basis,
            "historical_blend_weight": round(historical_weight, 4),
            "projected_month_end_amount": (
                cls._money(projected_month_end_amount, currency)
                if projected_month_end_amount is not None
                else None
            ),
            "projected_remaining_spend": cls._money(
                projected_remaining_spend, currency
            ),
            "headroom_ratio": (
                round(float(headroom_ratio), 2) if headroom_ratio is not None else None
            ),
            "eta_date": eta_date,
            "eta_status": eta_status,
            "eta_basis": eta_basis,
            "historical_risk_pct": historical_risk_pct,
            "historical_risk_band": historical_risk_band,
            "historical_sample_count": len(valid_history),
            "historical_expected_sample_count": expected_sample_count,
            "historical_expected_required_sample_count": (
                BUDGET_HISTORY_EXPECTED_SAMPLES
            ),
            "historical_required_sample_count": BUDGET_HISTORY_RISK_SAMPLES,
            "historical_effective_sample_count": round(effective_sample_count, 2),
            "historical_window_months": BUDGET_HISTORY_WINDOW_MONTHS,
            "historical_projected_p25_amount": (
                cls._money(historical_p25, currency)
                if historical_p25 is not None
                else None
            ),
            "historical_projected_p50_amount": (
                cls._money(historical_p50, currency)
                if historical_p50 is not None
                else None
            ),
            "historical_projected_p75_amount": (
                cls._money(historical_p75, currency)
                if historical_p75 is not None
                else None
            ),
            "historical_eta_date": historical_eta_date,
            "historical_unavailable_reason": historical_unavailable_reason,
            "projection_method": projection_method,
        }

    @classmethod
    def _valid_history(
        cls,
        history: Sequence[SpendingHistoryMonth],
        *,
        period_start: date,
    ) -> list[_WeightedHistoryMonth]:
        valid: list[_WeightedHistoryMonth] = []
        for month in history:
            if month.month_start >= period_start:
                continue
            age = cls._month_distance(month.month_start, period_start)
            if age <= 0:
                continue
            weight = math.exp(-float(age) / BUDGET_HISTORY_RECENCY_TAU_MONTHS)
            valid.append(_WeightedHistoryMonth(month=month, weight=weight))
        valid.sort(key=lambda item: item.month.month_start)
        return valid

    @classmethod
    def _historical_projection(
        cls,
        *,
        period_start: date,
        period_end: date,
        as_of_date: date,
        budget: Decimal,
        spent: Decimal,
        fixed_remaining: Decimal,
        history: Sequence[_WeightedHistoryMonth],
    ) -> dict[str, Any] | None:
        if budget <= 0 or not (period_start <= as_of_date <= period_end):
            return None
        if len(history) < BUDGET_HISTORY_EXPECTED_SAMPLES:
            return None

        period_days = max((period_end - period_start).days + 1, 1)
        elapsed_days = max((as_of_date - period_start).days, 0)
        observed_days = min(elapsed_days + 1, period_days)
        current_fraction = cls._clamp(observed_days / period_days, 0.0, 1.0)
        committed_now = spent + fixed_remaining

        projections: list[Decimal] = []
        variable_paths: list[list[Decimal]] = []
        weights: list[float] = []
        runout_weight = 0.0
        total_weight = 0.0

        for item in history:
            variable = item.month.daily_variable_spend
            current_historical = cls._cumulative_at_fraction(
                variable,
                current_fraction,
            )
            future_variable = max(
                sum(variable, Decimal("0")) - current_historical,
                Decimal("0"),
            )
            # Anchor each historical trajectory at current observed spend, then
            # replay only its remaining variable-spend shape.
            projected_end = committed_now + future_variable
            projections.append(projected_end)
            variable_paths.append(
                [
                    max(
                        cls._cumulative_at_fraction(
                            variable, (observed_days + step) / period_days
                        )
                        - current_historical,
                        Decimal(0),
                    )
                    for step in range(1, period_days - observed_days + 1)
                ]
            )
            weights.append(item.weight)
            total_weight += item.weight

            if projected_end >= budget:
                runout_weight += item.weight

        if total_weight <= 0:
            return None

        decision_probability = cls._clamp(
            (runout_weight + 0.5) / (total_weight + 1.0),
            0.0,
            1.0,
        )
        return {
            "risk_pct": round(decision_probability * 100, 2),
            "variable_path": [
                cls._weighted_quantile(
                    [path[index] for path in variable_paths], weights, 0.5
                )
                for index in range(period_days - observed_days)
            ],
            "p25": cls._weighted_quantile(projections, weights, 0.25),
            "p50": cls._weighted_quantile(projections, weights, 0.50),
            "p75": cls._weighted_quantile(projections, weights, 0.75),
        }

    @classmethod
    def _linear_projection(
        cls,
        *,
        period_start: date,
        period_end: date,
        as_of_date: date,
        budget: Decimal,
        spent: Decimal,
        variable_spent: Decimal,
        fixed_remaining: Decimal,
        daily_rate: Decimal | None = None,
        require_daily_rate: bool = False,
    ) -> Decimal | None:
        if budget <= 0:
            return None
        if as_of_date < period_start:
            return None
        if as_of_date > period_end:
            return spent
        if as_of_date == period_start or (require_daily_rate and daily_rate is None):
            return None

        observed_days = max((as_of_date - period_start).days + 1, 1)
        future_days = max((period_end - as_of_date).days, 0)
        daily_rate = (
            daily_rate
            if daily_rate is not None
            else variable_spent / Decimal(observed_days)
        )
        projected_end = spent + fixed_remaining + daily_rate * Decimal(future_days)
        return projected_end

    @staticmethod
    def _status(
        *,
        budget: Decimal,
        as_of_date: date,
        period_start: date,
        period_end: date,
        delta_pct: Decimal,
    ) -> str:
        if budget <= 0:
            return "no_budget"
        if as_of_date < period_start:
            return "future"
        if as_of_date > period_end:
            return "past"
        if abs(delta_pct) <= BUDGET_PACE_TOLERANCE_PCT:
            return "on_pace"
        return "reserve" if delta_pct < 0 else "deficit"

    @staticmethod
    def _elapsed_day_count(
        *,
        period_start: date,
        period_end: date,
        as_of_date: date,
    ) -> int:
        period_day_count = max((period_end - period_start).days + 1, 0)
        if as_of_date <= period_start:
            return 0
        if as_of_date > period_end:
            return period_day_count
        return (as_of_date - period_start).days

    @staticmethod
    def _cumulative_at_fraction(
        daily_values: Sequence[Decimal],
        fraction: float,
    ) -> Decimal:
        if not daily_values:
            return Decimal("0")
        clipped = _BudgetFormula._clamp(fraction, 0.0, 1.0)
        scaled = clipped * len(daily_values)
        completed_days = min(math.floor(scaled), len(daily_values))
        cumulative = sum(daily_values[:completed_days], Decimal("0"))
        if completed_days >= len(daily_values):
            return cumulative
        partial = Decimal(str(scaled - completed_days))
        return cumulative + daily_values[completed_days] * partial

    @staticmethod
    def _month_distance(older: date, newer: date) -> int:
        return (newer.year - older.year) * 12 + newer.month - older.month

    @staticmethod
    def _effective_sample_count(
        history: Sequence[_WeightedHistoryMonth],
    ) -> float:
        total_weight = sum(item.weight for item in history)
        total_squared = sum(item.weight * item.weight for item in history)
        if total_squared <= 0:
            return 0.0
        return total_weight * total_weight / total_squared

    @staticmethod
    def _weighted_median[T: (float, Decimal)](
        values: Sequence[T], weights: Sequence[float]
    ) -> T:
        return _BudgetFormula._weighted_quantile(values, weights, 0.5)

    @staticmethod
    def _weighted_quantile[T: (float, Decimal)](
        values: Sequence[T],
        weights: Sequence[float],
        quantile: float,
    ) -> T:
        if len(values) != len(weights) or not values:
            return 0.0
        pairs = sorted(
            (
                (value, max(weight, 0.0))
                for value, weight in zip(values, weights, strict=True)
            ),
            key=lambda pair: pair[0],
        )
        total_weight = sum(weight for _, weight in pairs)
        if total_weight <= 0:
            ordered = [value for value, _ in pairs]
            index = min(
                len(ordered) - 1,
                max(0, round((len(ordered) - 1) * quantile)),
            )
            return ordered[index]
        threshold = (
            _BudgetFormula._clamp(
                quantile,
                0.0,
                1.0,
            )
            * total_weight
        )
        cumulative = 0.0
        for value, weight in pairs:
            cumulative += weight
            if cumulative >= threshold:
                return value
        return pairs[-1][0]

    @staticmethod
    def _risk_band(risk_pct: Decimal) -> str:
        if risk_pct < Decimal("25"):
            return "low"
        if risk_pct < Decimal("50"):
            return "watch"
        if risk_pct < Decimal("75"):
            return "high"
        return "critical"

    @staticmethod
    def _money(value: Decimal | int | float | str, currency: str) -> Decimal:
        return quantize_currency_amount(Decimal(str(value)), currency)

    @staticmethod
    def _pct(value: Decimal) -> float:
        return round(float(value), 2)

    @staticmethod
    def _clamp(value: float, lower: float, upper: float) -> float:
        return min(upper, max(lower, value))


def _health(*, budget, spent, status, projected, risk_band):
    """One decision policy; pace deviation is not an exhaustion probability."""
    if budget <= 0:
        return "no_budget"
    if status == "future":
        return "not_started"
    if spent >= budget:
        return "exhausted"
    if status == "past":
        return "complete"
    if risk_band is not None:
        return {
            "low": "on_track",
            "watch": "watch",
            "high": "at_risk",
            "critical": "critical",
        }[risk_band]
    if projected is None:
        return "unknown"
    return "at_risk" if Decimal(str(projected)) >= budget else "on_track"


@validate_call
def _evaluate_captured_forecast(
    *,
    period_start: date,
    period_end: date,
    as_of_date: date,
    allocated: Decimal,
    spent: Decimal,
    daily_spend: Sequence[Decimal] | None,
    currency: str,
    daily_fixed_spend: Sequence[Decimal] | None = None,
    commitments: Sequence[dict[str, Any]] | None = (),
    fixed_allowance: Decimal = Decimal(0),
    history: Sequence[SpendingHistoryMonth] = (),
) -> dict[str, Any]:
    days = (period_end - period_start).days + 1
    if days <= 0:
        raise ValueError("budget forecast requires a nonempty period")
    if not allocated.is_finite() or not spent.is_finite() or allocated < 0:
        raise ValueError(
            "budget forecast requires finite amounts and a nonnegative allocation"
        )
    state = (
        "future"
        if as_of_date < period_start
        else "past"
        if as_of_date > period_end
        else "current"
    )
    observed = max(0, min(days, (as_of_date - period_start).days + 1))
    completed = max(0, observed - 1) if state == "current" else observed
    remaining_days = days - observed
    valid_daily = daily_spend is not None and len(daily_spend) == observed
    if valid_daily:
        valid_daily = (
            all(value.is_finite() for value in daily_spend)
            and sum(daily_spend, Decimal(0)) == spent
        )
    daily = list(daily_spend) if valid_daily else None

    fixed = (
        list(daily_fixed_spend)
        if daily_fixed_spend is not None
        else [Decimal(0)] * observed
    )
    if len(fixed) != observed or any(not value.is_finite() for value in fixed):
        raise ValueError("fixed daily spend must match the observed period")
    unique: dict[str, dict[str, Any]] = {}
    for item in commitments or ():
        key = item["occurrence_key"]
        if key in unique:
            if unique[key] != item:
                raise ValueError("conflicting budget commitment identity")
            continue
        if (
            not period_start <= item["due_date"] <= period_end
            or not item["amount"].is_finite()
            or item["amount"] < 0
        ):
            raise ValueError("invalid budget commitment")
        unique[key] = item
    pending = (
        sum((item["amount"] for item in unique.values()), Decimal(0))
        if commitments is not None
        else None
    )
    rate = None
    if daily is not None and completed > 0:
        rate = max(
            Decimal(0),
            sum((daily[i] - fixed[i] for i in range(completed)), Decimal(0))
            / Decimal(completed),
        )
    pace = _BudgetFormula.calculate(
        period_start=period_start,
        period_end=period_end,
        as_of_date=as_of_date,
        currency=currency,
        total_amount=allocated,
        spent=spent,
        fixed_allowance=fixed_allowance,
        fixed_spend=sum(fixed, Decimal(0)),
        fixed_pending=pending or Decimal(0),
        history=history,
        daily_spend=daily,
        variable_daily_rate=rate,
        require_daily_rate=True,
        commitments=list(unique.values())
        if state == "current" and remaining_days > 0
        else (),
    )
    if pending is None and state == "current" and pace["health"] == "on_track":
        # Missing schedule/FX evidence cannot certify a favorable outcome.
        pace["health"] = "unknown"
    return pace


def _budget_pace(arguments):
    return _BudgetFormula.calculate(
        period_start=date.fromisoformat(arguments["period_start"]),
        period_end=date.fromisoformat(arguments["period_end"]),
        as_of_date=date.fromisoformat(arguments["as_of_date"]),
        currency=arguments["currency"],
        total_amount=Decimal(arguments["total_amount"]),
        spent=Decimal(arguments["spent"]),
        fixed_allowance=Decimal(arguments["fixed_allowance"]),
        fixed_spend=Decimal(arguments["fixed_spend"]),
        history=[
            SpendingHistoryMonth(
                month_start=date.fromisoformat(month["month_start"]),
                daily_total_spend=tuple(map(Decimal, month["daily_total_spend"])),
                daily_fixed_spend=tuple(map(Decimal, month["daily_fixed_spend"])),
            )
            for month in arguments["history"]
        ],
    )


def _budget_forecast(arguments):
    arguments = dict(arguments)
    if arguments["commitments"] is not None:
        arguments["commitments"] = [
            {
                **item,
                "amount": Decimal(item["amount"]),
                "due_date": date.fromisoformat(item["due_date"]),
            }
            for item in arguments["commitments"]
        ]
    return _evaluate_captured_forecast(**arguments)


CAPTURED_FORMULAS = {
    "budget-pace-v1": (_budget_pace, _BudgetFormula.output_units),
    "budget-forecast-v1": (_budget_forecast, _BudgetFormula.output_units),
}
