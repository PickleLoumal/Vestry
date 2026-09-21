"""Budget pace projection with plan-aware historical trajectories."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any

from vestry.ledger.currencies import quantize_currency_amount

BUDGET_PACE_TOLERANCE_PCT = Decimal("2")
BUDGET_HISTORY_WINDOW_MONTHS = 6
BUDGET_HISTORY_EXPECTED_SAMPLES = 3
BUDGET_HISTORY_RISK_SAMPLES = 5
BUDGET_HISTORY_RECENCY_TAU_MONTHS = 3.0


@dataclass(frozen=True)
class BudgetHistoryMonth:
    """One complete historical month represented as daily spend buckets."""

    month_start: date
    daily_total_spend: tuple[Decimal, ...]
    daily_fixed_spend: tuple[Decimal, ...]

    def __post_init__(self) -> None:
        if not self.daily_total_spend:
            raise ValueError("daily_total_spend must contain at least one day")
        if len(self.daily_total_spend) != len(self.daily_fixed_spend):
            raise ValueError("historical total and fixed series must have equal length")

    @property
    def day_count(self) -> int:
        return len(self.daily_total_spend)

    @property
    def total_spend(self) -> Decimal:
        return sum(self.daily_total_spend, Decimal("0"))

    @property
    def daily_variable_spend(self) -> tuple[Decimal, ...]:
        return tuple(
            max(total - fixed, Decimal("0"))
            for total, fixed in zip(
                self.daily_total_spend,
                self.daily_fixed_spend,
                strict=True,
            )
        )


@dataclass(frozen=True)
class _WeightedHistoryMonth:
    month: BudgetHistoryMonth
    weight: float


class BudgetPaceCalculator:
    """Calculate current budget pace, projection, run-out risk, and headroom."""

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
        history: Sequence[BudgetHistoryMonth] = (),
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
        actual_spend = max(spent, Decimal("0"))
        normalized_fixed_allowance = min(max(fixed_allowance, Decimal("0")), budget)
        normalized_fixed_spend = min(max(fixed_spend, Decimal("0")), actual_spend)
        fixed_pace_basis = min(
            max(normalized_fixed_allowance, normalized_fixed_spend),
            budget,
        )
        fixed_remaining = max(
            normalized_fixed_allowance - normalized_fixed_spend,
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
        projected_month_end_amount = linear["projected_month_end_amount"]
        eta_date = linear["eta_date"]
        eta_status = linear["eta_status"]
        eta_basis = linear["eta_basis"]
        historical_risk_pct: float | None = None
        historical_risk_band: str | None = None
        historical_eta_date: str | None = None
        historical_unavailable_reason: str | None = "insufficient_history"
        historical_p25: float | None = None
        historical_p50: float | None = None
        historical_p75: float | None = None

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
            historical_eta_date = historical["eta_date"]
            eta_date = historical["eta_date"]
            eta_status = historical["eta_status"]
            eta_basis = "historical"
            if len(valid_history) >= BUDGET_HISTORY_RISK_SAMPLES:
                historical_risk_pct = historical["risk_pct"]
                historical_risk_band = cls._risk_band(Decimal(str(historical_risk_pct)))
                historical_unavailable_reason = None

        if actual_spend >= budget > 0:
            eta_date = as_of_date.isoformat()
            eta_status = "already_over_budget"
            eta_basis = "actual"
            projected_month_end_amount = max(
                float(actual_spend),
                projected_month_end_amount or 0.0,
            )
            if len(valid_history) >= BUDGET_HISTORY_RISK_SAMPLES:
                historical_risk_pct = 100.0
                historical_risk_band = "critical"
                historical_unavailable_reason = None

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

        return {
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
        history: Sequence[BudgetHistoryMonth],
        *,
        period_start: date,
    ) -> list[_WeightedHistoryMonth]:
        valid: list[_WeightedHistoryMonth] = []
        for month in history:
            if month.month_start >= period_start or month.total_spend <= 0:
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
        future_days = max((period_end - as_of_date).days, 0)
        committed_now = spent + fixed_remaining

        projections: list[float] = []
        weights: list[float] = []
        runout_weight = 0.0
        total_weight = 0.0
        crossing_dates: list[float] = []
        crossing_weights: list[float] = []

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
            projection = float(projected_end)
            projections.append(projection)
            weights.append(item.weight)
            total_weight += item.weight

            if projected_end >= budget:
                runout_weight += item.weight
                crossing_date = cls._scenario_crossing_date(
                    as_of_date=as_of_date,
                    period_days=period_days,
                    observed_days=observed_days,
                    future_days=future_days,
                    starting_amount=committed_now,
                    budget=budget,
                    daily_variable_spend=variable,
                )
                if crossing_date is not None:
                    crossing_dates.append(float(crossing_date.toordinal()))
                    crossing_weights.append(item.weight)

        if total_weight <= 0:
            return None

        decision_probability = cls._clamp(
            (runout_weight + 0.5) / (total_weight + 1.0),
            0.0,
            1.0,
        )
        eta_date: str | None = None
        eta_status = "lasts_until_month_end"
        if committed_now >= budget:
            eta_date = as_of_date.isoformat()
            eta_status = "runs_out_before_month_end"
        elif decision_probability >= 0.5 and crossing_dates:
            ordinal = round(cls._weighted_median(crossing_dates, crossing_weights))
            eta_date = date.fromordinal(ordinal).isoformat()
            eta_status = "runs_out_before_month_end"

        return {
            "risk_pct": round(decision_probability * 100, 2),
            "eta_date": eta_date,
            "eta_status": eta_status,
            "p25": cls._weighted_quantile(projections, weights, 0.25),
            "p50": cls._weighted_quantile(projections, weights, 0.50),
            "p75": cls._weighted_quantile(projections, weights, 0.75),
        }

    @classmethod
    def _scenario_crossing_date(
        cls,
        *,
        as_of_date: date,
        period_days: int,
        observed_days: int,
        future_days: int,
        starting_amount: Decimal,
        budget: Decimal,
        daily_variable_spend: Sequence[Decimal],
    ) -> date | None:
        if starting_amount >= budget:
            return as_of_date

        amount = starting_amount
        previous_fraction = cls._clamp(observed_days / period_days, 0.0, 1.0)
        previous_cumulative = cls._cumulative_at_fraction(
            daily_variable_spend,
            previous_fraction,
        )
        for day_offset in range(1, future_days + 1):
            fraction = cls._clamp(
                (observed_days + day_offset) / period_days,
                0.0,
                1.0,
            )
            cumulative = cls._cumulative_at_fraction(daily_variable_spend, fraction)
            amount += max(cumulative - previous_cumulative, Decimal("0"))
            if amount >= budget:
                return as_of_date + timedelta(days=day_offset)
            previous_cumulative = cumulative
        return None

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
    ) -> dict[str, Any]:
        if budget <= 0:
            return {
                "projected_month_end_amount": None,
                "eta_date": None,
                "eta_status": "no_budget",
                "eta_basis": "none",
            }
        if as_of_date < period_start:
            return {
                "projected_month_end_amount": float(fixed_remaining),
                "eta_date": None,
                "eta_status": "not_started",
                "eta_basis": "none",
            }
        if as_of_date > period_end:
            return {
                "projected_month_end_amount": float(spent),
                "eta_date": None,
                "eta_status": "period_complete",
                "eta_basis": "none",
            }
        if spent >= budget:
            return {
                "projected_month_end_amount": float(spent),
                "eta_date": as_of_date.isoformat(),
                "eta_status": "already_over_budget",
                "eta_basis": "actual",
            }
        if as_of_date == period_start:
            return {
                "projected_month_end_amount": None,
                "eta_date": None,
                "eta_status": "available_after_first_elapsed_day",
                "eta_basis": "none",
            }

        observed_days = max((as_of_date - period_start).days + 1, 1)
        future_days = max((period_end - as_of_date).days, 0)
        daily_rate = variable_spent / Decimal(observed_days)
        projected_end = spent + fixed_remaining + daily_rate * Decimal(future_days)
        capacity_for_variable = budget - spent - fixed_remaining
        if capacity_for_variable <= 0:
            return {
                "projected_month_end_amount": float(projected_end),
                "eta_date": as_of_date.isoformat(),
                "eta_status": "runs_out_before_month_end",
                "eta_basis": "current_rate",
            }
        if daily_rate <= 0:
            return {
                "projected_month_end_amount": float(projected_end),
                "eta_date": None,
                "eta_status": "lasts_until_month_end",
                "eta_basis": "current_rate",
            }

        days_until_runout = int(
            (capacity_for_variable / daily_rate).to_integral_value(
                rounding=ROUND_CEILING
            )
        )
        runout_date = as_of_date + timedelta(days=days_until_runout)
        if runout_date <= period_end:
            return {
                "projected_month_end_amount": float(projected_end),
                "eta_date": runout_date.isoformat(),
                "eta_status": "runs_out_before_month_end",
                "eta_basis": "current_rate",
            }
        return {
            "projected_month_end_amount": float(projected_end),
            "eta_date": None,
            "eta_status": "lasts_until_month_end",
            "eta_basis": "current_rate",
        }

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
        clipped = BudgetPaceCalculator._clamp(fraction, 0.0, 1.0)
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
    def _weighted_median(values: Sequence[float], weights: Sequence[float]) -> float:
        return BudgetPaceCalculator._weighted_quantile(values, weights, 0.5)

    @staticmethod
    def _weighted_quantile(
        values: Sequence[float],
        weights: Sequence[float],
        quantile: float,
    ) -> float:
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
            BudgetPaceCalculator._clamp(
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
    def _money(value: Decimal | int | float | str, currency: str) -> float:
        return float(quantize_currency_amount(Decimal(str(value)), currency))

    @staticmethod
    def _pct(value: Decimal) -> float:
        return round(float(value), 2)

    @staticmethod
    def _clamp(value: float, lower: float, upper: float) -> float:
        return min(upper, max(lower, value))


__all__ = [
    "BUDGET_HISTORY_EXPECTED_SAMPLES",
    "BUDGET_HISTORY_RISK_SAMPLES",
    "BUDGET_HISTORY_WINDOW_MONTHS",
    "BUDGET_PACE_TOLERANCE_PCT",
    "BudgetHistoryMonth",
    "BudgetPaceCalculator",
]
