"""Canonical Overview period series built from actual ledger positions and flows."""

from __future__ import annotations

import asyncio
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from vestry.domain.financial_metrics import MetricAvailability
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.series_granularity import (
    SeriesGranularity,
    financial_flow_ranges,
    resolve_series_granularity,
)

_MAX_OVERVIEW_DAYS = 3660

ComparisonBasis = Literal["range_start", "prior_period"]
PercentageUnavailableReason = Literal[
    "zero_baseline", "crosses_zero", "missing_position"
]


class OverviewPeriodRangeError(ValueError):
    """A rejected caller date range with a safe public validation message."""


@dataclass(frozen=True, slots=True)
class OverviewMetricComparison:
    """Availability-aware comparison for one Overview metric."""

    current: float | None
    baseline: float | None
    absolute_change: float | None
    percentage_change: float | None
    percentage_state: MetricAvailability
    percentage_unavailable_reason: PercentageUnavailableReason | None
    basis: ComparisonBasis


@dataclass(frozen=True, slots=True)
class OverviewPositionPoint:
    """Actual end-of-day ledger position at one date."""

    date: date
    net_worth: float | None
    liquid_assets: float | None


@dataclass(frozen=True, slots=True)
class OverviewFlowBucket:
    """Income and expense for one exact, inclusive bucket."""

    start_date: date
    end_date: date
    income: float
    expense: float
    is_partial: bool


@dataclass(frozen=True, slots=True)
class OverviewPeriodSeries:
    """One internally consistent Overview period read."""

    start_date: date
    end_date: date
    previous_start_date: date
    previous_end_date: date
    reporting_currency: str
    position_granularity: SeriesGranularity
    flow_granularity: SeriesGranularity
    positions: tuple[OverviewPositionPoint, ...]
    flows: tuple[OverviewFlowBucket, ...]
    net_worth: OverviewMetricComparison
    liquid_assets: OverviewMetricComparison | None
    income: OverviewMetricComparison
    expense: OverviewMetricComparison


def _comparison(
    *,
    current: float | None,
    baseline: float | None,
    basis: ComparisonBasis,
) -> OverviewMetricComparison:
    if current is None or baseline is None:
        return OverviewMetricComparison(
            current=current,
            baseline=baseline,
            absolute_change=None,
            percentage_change=None,
            percentage_state=MetricAvailability.UNAVAILABLE,
            percentage_unavailable_reason="missing_position",
            basis=basis,
        )
    absolute_change = current - baseline
    reason: PercentageUnavailableReason | None = None
    if abs(baseline) < 1e-9:
        reason = "zero_baseline"
    elif current * baseline < 0:
        reason = "crosses_zero"

    if reason is not None:
        return OverviewMetricComparison(
            current=current,
            baseline=baseline,
            absolute_change=absolute_change,
            percentage_change=None,
            percentage_state=MetricAvailability.UNAVAILABLE,
            percentage_unavailable_reason=reason,
            basis=basis,
        )

    return OverviewMetricComparison(
        current=current,
        baseline=baseline,
        absolute_change=absolute_change,
        percentage_change=(absolute_change / abs(baseline)) * 100,
        percentage_state=MetricAvailability.AVAILABLE,
        percentage_unavailable_reason=None,
        basis=basis,
    )


def _month_end(value: date) -> date:
    return date(value.year, value.month, monthrange(value.year, value.month)[1])


def _position_dates(
    start_date: date,
    end_date: date,
) -> tuple[tuple[date, ...], SeriesGranularity]:
    day_count = (end_date - start_date).days + 1
    if resolve_series_granularity(start_date, end_date) == "day":
        return (
            tuple(start_date + timedelta(days=offset) for offset in range(day_count)),
            "day",
        )

    points = [start_date]
    cursor = _month_end(start_date)
    while cursor < end_date:
        if cursor > points[-1]:
            points.append(cursor)
        cursor = _month_end(cursor + timedelta(days=1))
    if points[-1] != end_date:
        points.append(end_date)
    return tuple(points), "month"


def _flow_ranges(
    start_date: date,
    end_date: date,
    granularity: SeriesGranularity,
) -> tuple[tuple[date, date], ...]:
    return financial_flow_ranges(start_date, end_date, granularity)


def _is_partial_month(
    start_date: date,
    end_date: date,
    granularity: SeriesGranularity,
) -> bool:
    if granularity == "day":
        return False
    return start_date.day != 1 or end_date != _month_end(end_date)


class QuantOverviewPeriodReader:
    """Own all Overview date, position, flow, and comparison semantics."""

    def __init__(self, repository: LedgerAnalyticsRepository) -> None:
        self._repository = repository

    async def read(self, *, start_date: date, end_date: date) -> OverviewPeriodSeries:
        if end_date < start_date:
            raise OverviewPeriodRangeError("end_date must be on or after start_date")
        day_count = (end_date - start_date).days + 1
        if day_count > _MAX_OVERVIEW_DAYS:
            raise OverviewPeriodRangeError(
                f"Overview period cannot exceed {_MAX_OVERVIEW_DAYS} days"
            )

        previous_end = start_date - timedelta(days=1)
        previous_start = previous_end - timedelta(days=day_count - 1)
        position_dates, position_granularity = _position_dates(start_date, end_date)
        flow_ranges = _flow_ranges(start_date, end_date, position_granularity)

        position_task = self._repository.get_position_series(
            position_dates=position_dates
        )
        current_flow_task = self._repository.get_cashflow_period(
            start_date=start_date,
            end_date=end_date,
            buckets=flow_ranges,
        )
        previous_flow_task = self._repository.get_cashflow_period(
            start_date=previous_start,
            end_date=previous_end,
            buckets=((previous_start, previous_end),),
        )
        position_basis, current_flow, previous_flow = await asyncio.gather(
            position_task,
            current_flow_task,
            previous_flow_task,
        )

        raw_positions = [position_basis["positions"][as_of] for as_of in position_dates]
        currencies = {str(position_basis["reporting_currency"])} | {
            str(current_flow["reporting_currency"]),
            str(previous_flow["reporting_currency"]),
        }
        if len(currencies) != 1:
            raise RuntimeError(
                "Overview period reporting currency changed during the read"
            )
        reporting_currency = currencies.pop()

        positions = tuple(
            OverviewPositionPoint(
                date=as_of,
                net_worth=float(position["net_worth"])
                if position["net_worth"] is not None
                else None,
                liquid_assets=(
                    float(liquid_assets)
                    if (
                        liquid_assets := (
                            position.get("financial_structure") or {}
                        ).get("liquid_assets")
                    )
                    is not None
                    else None
                ),
            )
            for as_of, position in zip(position_dates, raw_positions, strict=True)
        )
        flows = tuple(
            OverviewFlowBucket(
                start_date=raw_bucket["start_date"],
                end_date=raw_bucket["end_date"],
                income=float(raw_bucket["income"]),
                expense=float(raw_bucket["expense"]),
                is_partial=_is_partial_month(
                    raw_bucket["start_date"],
                    raw_bucket["end_date"],
                    position_granularity,
                ),
            )
            for raw_bucket in current_flow["buckets"]
        )

        first_position = positions[0]
        last_position = positions[-1]
        previous_bucket = previous_flow["buckets"][0]
        return OverviewPeriodSeries(
            start_date=start_date,
            end_date=end_date,
            previous_start_date=previous_start,
            previous_end_date=previous_end,
            reporting_currency=reporting_currency,
            position_granularity=position_granularity,
            flow_granularity=position_granularity,
            positions=positions,
            flows=flows,
            net_worth=_comparison(
                current=last_position.net_worth,
                baseline=first_position.net_worth,
                basis="range_start",
            ),
            liquid_assets=(
                _comparison(
                    current=last_position.liquid_assets,
                    baseline=first_position.liquid_assets,
                    basis="range_start",
                )
                if last_position.liquid_assets is not None
                and first_position.liquid_assets is not None
                else None
            ),
            income=_comparison(
                current=float(current_flow["income"]),
                baseline=float(previous_bucket["income"]),
                basis="prior_period",
            ),
            expense=_comparison(
                current=float(current_flow["expense"]),
                baseline=float(previous_bucket["expense"]),
                basis="prior_period",
            ),
        )
