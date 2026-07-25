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
    ) -> CashFlowWindow:
        try:
            normalized_mode = CashFlowWindowMode(mode)
        except ValueError as exc:
            allowed = ", ".join(item.value for item in CashFlowWindowMode)
            raise ValueError(
                f"cash-flow window mode must be one of: {allowed}"
            ) from exc

        months_safe = int(months)
        if months_safe < 1:
            raise ValueError("cash-flow window months must be at least 1")

        current_month = date(as_of.year, as_of.month, 1)
        anchor_month = (
            _shift_month(current_month, -1)
            if normalized_mode is CashFlowWindowMode.COMPLETE_MONTHS
            else current_month
        )
        month_starts = tuple(
            _shift_month(anchor_month, -offset) for offset in range(months_safe)
        )
        periods = tuple(f"{item.year}-{item.month:02d}" for item in month_starts)
        start_date = month_starts[-1]
        end_date = (
            _month_end(anchor_month)
            if normalized_mode is CashFlowWindowMode.COMPLETE_MONTHS
            else as_of
        )
        current_period = f"{as_of.year}-{as_of.month:02d}"
        partial_periods = (
            (current_period,)
            if normalized_mode is CashFlowWindowMode.TRAILING_MONTHS
            and as_of < _month_end(current_month)
            else ()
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
