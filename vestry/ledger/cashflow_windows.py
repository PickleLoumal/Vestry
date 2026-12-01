"""Canonical calendar windows for ledger cash-flow analysis."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from vestry.ledger.business_date import ledger_business_date
from vestry.temporal_types import PeriodComparisonMode


class CashFlowWindowMode(StrEnum):
    """Supported monthly cash-flow window semantics."""

    TRAILING_MONTHS = "trailing_months"
    COMPLETE_MONTHS = "complete_months"
    CUSTOM = "custom"


class CalendarMonthPeriodState(StrEnum):
    PARTIAL = "partial"
    COMPLETE = "complete"


def shift_calendar_month(day: date, offset: int) -> date:
    """Keep the calendar day, clamped to the target month's last day."""
    year, month_index = divmod(day.year * 12 + day.month - 1 + offset, 12)
    month = month_index + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def mtd_comparison_periods(as_of: date) -> dict[str, tuple[date, date]]:
    prior = shift_calendar_month(as_of, -1)
    return {
        "current": (as_of.replace(day=1), as_of),
        "prior": (prior.replace(day=1), prior),
    }


def _month_end(month_start: date) -> date:
    return date(
        month_start.year,
        month_start.month,
        monthrange(month_start.year, month_start.month)[1],
    )


@dataclass(frozen=True, slots=True)
class CashFlowWindow:
    """Resolved monthly window shared by repositories, analysis, and evidence."""

    mode: CashFlowWindowMode
    months: int
    as_of: date
    start_date: date
    end_date: date
    periods: tuple[str, ...]
    partial_periods: tuple[str, ...]

    @classmethod
    def resolve(
        cls,
        *,
        mode: CashFlowWindowMode | str,
        months: int,
        as_of: date,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> CashFlowWindow:
        try:
            normalized_mode = CashFlowWindowMode(mode)
        except ValueError as exc:
            allowed = ", ".join(item.value for item in CashFlowWindowMode)
            raise ValueError(
                f"cash-flow window mode must be one of: {allowed}"
            ) from exc

        if start_date is not None or end_date is not None:
            if start_date is None or end_date is None:
                raise ValueError(
                    "cash-flow start_date and end_date are required together"
                )
            if not start_date <= end_date <= as_of:
                raise ValueError(
                    "cash-flow dates must satisfy start_date <= end_date <= as_of"
                )
            normalized_mode = CashFlowWindowMode.CUSTOM
            months_safe = (
                (end_date.year - start_date.year) * 12
                + end_date.month
                - start_date.month
                + 1
            )
            anchor_month = end_date.replace(day=1)
        else:
            if normalized_mode is CashFlowWindowMode.CUSTOM:
                raise ValueError(
                    "custom cash-flow window requires start_date and end_date"
                )
            months_safe = int(months)
            if months_safe < 1:
                raise ValueError("cash-flow window months must be at least 1")
            current_month = date(as_of.year, as_of.month, 1)
            anchor_month = (
                shift_calendar_month(current_month, -1)
                if normalized_mode is CashFlowWindowMode.COMPLETE_MONTHS
                else current_month
            )
            start_date = shift_calendar_month(anchor_month, -(months_safe - 1))
            end_date = (
                _month_end(anchor_month)
                if normalized_mode is CashFlowWindowMode.COMPLETE_MONTHS
                else as_of
            )
        month_starts = tuple(
            shift_calendar_month(anchor_month, -offset) for offset in range(months_safe)
        )
        periods = tuple(f"{item.year}-{item.month:02d}" for item in month_starts)
        partial_periods = tuple(
            period
            for period, month_start in zip(periods, month_starts, strict=True)
            if start_date > month_start or end_date < _month_end(month_start)
        )
        return cls(
            mode=normalized_mode,
            months=months_safe,
            as_of=as_of,
            start_date=start_date,
            end_date=end_date,
            periods=periods,
            partial_periods=partial_periods,
        )

    def is_partial(self, period: str) -> bool:
        return period in self.partial_periods

    def metadata(self) -> dict[str, object]:
        return {
            "mode": self.mode.value,
            "months": self.months,
            "as_of": self.as_of.isoformat(),
            "start_date": self.start_date.isoformat(),
            "end_date": self.end_date.isoformat(),
            "periods": list(self.periods),
            "partial_periods": list(self.partial_periods),
        }


def amount_change(
    current: Decimal, previous: Decimal
) -> tuple[Decimal, Decimal | None]:
    delta = current - previous
    return delta, delta / previous * 100 if previous > 0 else None


def _prior_year(day: date) -> date:
    year = day.year - 1
    return day.replace(year=year, day=min(day.day, monthrange(year, day.month)[1]))


@dataclass(frozen=True, slots=True)
class PeriodComparisonWindow:
    """Current period and each distinct historical window used for comparison."""

    compare_to: PeriodComparisonMode
    current_start_date: date
    current_end_date: date
    trailing_periods: tuple[tuple[date, date], ...]
    period_state: CalendarMonthPeriodState | None = None

    @classmethod
    def resolve(
        cls,
        *,
        compare_to: PeriodComparisonMode,
        current_start_date: date | None,
        current_end_date: date | None,
        trailing_months: int = 1,
    ) -> PeriodComparisonWindow:
        if current_start_date is None or current_end_date is None:
            raise ValueError(
                "start_date and end_date are both required for period comparison"
            )
        if compare_to == "prev_period":
            span = current_end_date - current_start_date + timedelta(days=1)
            previous = current_start_date - span, current_start_date - timedelta(days=1)
            return cls(compare_to, current_start_date, current_end_date, (previous,))
        if compare_to == "yoy":
            previous = _prior_year(current_start_date), _prior_year(current_end_date)
            return cls(compare_to, current_start_date, current_end_date, (previous,))
        if compare_to != "calendar_month":
            raise ValueError(f"Unknown period comparison: {compare_to!r}")

        month_count = int(trailing_months)
        if not 1 <= month_count <= 12:
            raise ValueError("trailing_months must be between 1 and 12")
        if current_start_date.day != 1:
            raise ValueError(
                "calendar-month comparison requires a window starting on day 1"
            )
        if (
            current_start_date.year,
            current_start_date.month,
        ) != (current_end_date.year, current_end_date.month):
            raise ValueError(
                "calendar-month comparison requires one current calendar month"
            )
        current_month_end = _month_end(current_start_date)
        if current_end_date > current_month_end:
            raise ValueError("calendar-month comparison end exceeds the current month")

        period_state = (
            CalendarMonthPeriodState.COMPLETE
            if current_end_date == current_month_end
            else CalendarMonthPeriodState.PARTIAL
        )
        periods: list[tuple[date, date]] = []
        for offset in range(1, month_count + 1):
            period_start = shift_calendar_month(current_start_date, -offset)
            period_end = (
                _month_end(period_start)
                if period_state is CalendarMonthPeriodState.COMPLETE
                else shift_calendar_month(current_end_date, -offset)
            )
            periods.append((period_start, period_end))
        return cls(
            current_start_date=current_start_date,
            current_end_date=current_end_date,
            compare_to=compare_to,
            period_state=period_state,
            trailing_periods=tuple(periods),
        )

    @property
    def alignment(self) -> str | None:
        if self.period_state is None:
            return None
        return (
            "calendar_month"
            if self.period_state is CalendarMonthPeriodState.COMPLETE
            else "calendar_month_to_date"
        )

    def comparison(self, current: Decimal, previous: Decimal) -> dict[str, Any]:
        start, end = self.trailing_periods[0]
        change, percentage = amount_change(current, previous)
        return {
            "compare_to": self.compare_to,
            "current_start_date": self.current_start_date.isoformat(),
            "current_end_date": self.current_end_date.isoformat(),
            "previous_start_date": start.isoformat(),
            "previous_end_date": end.isoformat(),
            "prev_total": previous,
            "change_amount": change,
            "change_pct": percentage,
            "percentage_state": "unavailable" if percentage is None else "available",
            "percentage_unavailable_reason": "zero_baseline"
            if percentage is None
            else None,
        }


def resolve_period_bounds(
    *,
    period: str,
    start_date: str | None,
    end_date: str | None,
    as_of: date | None = None,
) -> tuple[date | None, date | None, str]:
    if start_date and end_date:
        return (
            date.fromisoformat(start_date),
            date.fromisoformat(end_date),
            f"{start_date}_to_{end_date}",
        )
    if start_date:
        return date.fromisoformat(start_date), None, f"from_{start_date}"
    if end_date:
        return None, date.fromisoformat(end_date), f"until_{end_date}"

    today = as_of or ledger_business_date()
    normalized = (period or "last_month").strip().lower()
    if normalized == "all_time":
        return None, today, "all_time"
    period_parts = normalized.split("_")
    if (
        len(period_parts) == 3
        and period_parts[0] == "last"
        and period_parts[2] == "months"
    ):
        try:
            month_count = int(period_parts[1])
        except ValueError:
            month_count = 0
        if month_count > 0:
            window = CashFlowWindow.resolve(
                mode=CashFlowWindowMode.TRAILING_MONTHS,
                months=month_count,
                as_of=today,
            )
            return (
                window.start_date,
                window.end_date,
                f"last_{month_count}_months",
            )
    if (
        len(period_parts) == 4
        and period_parts[0] == "last"
        and period_parts[2:] == ["complete", "months"]
    ):
        try:
            month_count = int(period_parts[1])
        except ValueError:
            month_count = 0
        if month_count > 0:
            window = CashFlowWindow.resolve(
                mode=CashFlowWindowMode.COMPLETE_MONTHS,
                months=month_count,
                as_of=today,
            )
            return (
                window.start_date,
                window.end_date,
                f"last_{month_count}_complete_months",
            )
    if normalized == "ytd":
        return date(today.year, 1, 1), today, "ytd"
    if normalized == "this_month":
        start = date(today.year, today.month, 1)
        return start, today, "this_month"
    if normalized == "last_year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31), "last_year"
    if normalized == "last_month":
        start_of_this_month = date(today.year, today.month, 1)
        last_day_prev_month = start_of_this_month - timedelta(days=1)
        start_prev_month = date(
            last_day_prev_month.year,
            last_day_prev_month.month,
            1,
        )
        return start_prev_month, last_day_prev_month, "last_month"
    raise ValueError(
        "Unsupported period token. Use last_month, this_month, ytd, "
        "last_<N>_months, last_<N>_complete_months, last_year, all_time, "
        "or provide start_date/end_date."
    )
