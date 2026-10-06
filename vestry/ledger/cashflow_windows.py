"""Canonical calendar windows for ledger cash-flow analysis."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class CashFlowWindowMode(StrEnum):
    """Supported monthly cash-flow window semantics."""

    TRAILING_MONTHS = "trailing_months"
    COMPLETE_MONTHS = "complete_months"
    CUSTOM = "custom"


class CalendarMonthPeriodState(StrEnum):
    PARTIAL = "partial"
    COMPLETE = "complete"


def _shift_month(month_start: date, offset: int) -> date:
    month_index = month_start.year * 12 + (month_start.month - 1) + offset
    return date(month_index // 12, month_index % 12 + 1, 1)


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
                _shift_month(current_month, -1)
                if normalized_mode is CashFlowWindowMode.COMPLETE_MONTHS
                else current_month
            )
            start_date = _shift_month(anchor_month, -(months_safe - 1))
            end_date = (
                _month_end(anchor_month)
                if normalized_mode is CashFlowWindowMode.COMPLETE_MONTHS
                else as_of
            )
        month_starts = tuple(
            _shift_month(anchor_month, -offset) for offset in range(months_safe)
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


@dataclass(frozen=True, slots=True)
class CalendarMonthComparisonWindow:
    """Aligned calendar-month observations for one current-period comparison."""

    current_start_date: date
    current_end_date: date
    period_state: CalendarMonthPeriodState
    trailing_periods: tuple[tuple[date, date], ...]

    @classmethod
    def resolve(
        cls,
        *,
        current_start_date: date,
        current_end_date: date,
        trailing_months: int,
    ) -> CalendarMonthComparisonWindow:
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
            period_start = _shift_month(current_start_date, -offset)
            period_end = (
                _month_end(period_start)
                if period_state is CalendarMonthPeriodState.COMPLETE
                else date(
                    period_start.year,
                    period_start.month,
                    min(
                        current_end_date.day,
                        monthrange(period_start.year, period_start.month)[1],
                    ),
                )
            )
            periods.append((period_start, period_end))
        return cls(
            current_start_date=current_start_date,
            current_end_date=current_end_date,
            period_state=period_state,
            trailing_periods=tuple(periods),
        )

    @property
    def alignment(self) -> str:
        return (
            "calendar_month"
            if self.period_state is CalendarMonthPeriodState.COMPLETE
            else "calendar_month_to_date"
        )
