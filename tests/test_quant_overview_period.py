from __future__ import annotations

from datetime import date

import pytest

from vestry.agents.quant.overview_period import QuantOverviewPeriodReader
from vestry.domain.financial_metrics import MetricAvailability


class _OverviewRepository:
    def __init__(
        self,
        *,
        positions: dict[date, float],
        current_income: float,
        current_expense: float,
        previous_income: float,
        previous_expense: float,
    ) -> None:
        self.positions = positions
        self.current_income = current_income
        self.current_expense = current_expense
        self.previous_income = previous_income
        self.previous_expense = previous_expense

    async def get_position_series(
        self, *, position_dates: tuple[date, ...]
    ) -> dict[str, object]:
        return {
            "reporting_currency": "HKD",
            "positions": {
                as_of: {
                    "net_worth": self.positions[as_of],
                    "reporting_currency": "HKD",
                    "financial_structure": {
                        "liquid_assets": self.positions[as_of] + 1000
                    },
                }
                for as_of in position_dates
            },
        }

    async def get_cashflow_period(
        self,
        *,
        start_date: date,
        end_date: date,
        buckets: tuple[tuple[date, date], ...],
    ) -> dict[str, object]:
        _ = end_date
        is_current = start_date >= date(2026, 1, 1)
        income = self.current_income if is_current else self.previous_income
        expense = self.current_expense if is_current else self.previous_expense
        bucket_count = len(buckets)
        return {
            "reporting_currency": "HKD",
            "income": income,
            "expense": expense,
            "buckets": [
                {
                    "start_date": bucket_start,
                    "end_date": bucket_end,
                    "income": income / bucket_count,
                    "expense": expense / bucket_count,
                }
                for bucket_start, bucket_end in buckets
            ],
        }


@pytest.mark.asyncio
async def test_reader_clips_midmonth_range_and_uses_actual_positions() -> None:
    repository = _OverviewRepository(
        positions={
            date(2026, 4, 30): 90_104.93,
            date(2026, 5, 31): 76_515.82,
            date(2026, 6, 30): 82_496.54,
            date(2026, 7, 30): 93_144.81,
        },
        current_income=97_453.97,
        current_expense=93_181.59,
        previous_income=122_876.38,
        previous_expense=110_241.37,
    )

    result = await QuantOverviewPeriodReader(repository).read(
        start_date=date(2026, 4, 30),
        end_date=date(2026, 7, 30),
    )

    assert [point.date for point in result.positions] == [
        date(2026, 4, 30),
        date(2026, 5, 31),
        date(2026, 6, 30),
        date(2026, 7, 30),
    ]
    assert [(bucket.start_date, bucket.end_date) for bucket in result.flows] == [
        (date(2026, 4, 30), date(2026, 4, 30)),
        (date(2026, 5, 1), date(2026, 5, 31)),
        (date(2026, 6, 1), date(2026, 6, 30)),
        (date(2026, 7, 1), date(2026, 7, 30)),
    ]
    assert [bucket.is_partial for bucket in result.flows] == [
        True,
        False,
        False,
        True,
    ]
    assert result.net_worth.current == pytest.approx(93_144.81)
    assert result.net_worth.baseline == pytest.approx(90_104.93)
    assert result.net_worth.percentage_change == pytest.approx(3.3737, rel=1e-4)
    assert result.income.current == pytest.approx(97_453.97)
    assert result.expense.current == pytest.approx(93_181.59)


@pytest.mark.asyncio
async def test_reader_marks_cross_zero_position_percentage_unavailable() -> None:
    position_dates = [
        date(2026, 1, 30),
        date(2026, 1, 31),
        date(2026, 2, 28),
        date(2026, 3, 31),
        date(2026, 4, 30),
        date(2026, 5, 31),
        date(2026, 6, 30),
        date(2026, 7, 30),
    ]
    repository = _OverviewRepository(
        positions={
            position_date: (-5_092.46 if index == 0 else 90_000 + index)
            for index, position_date in enumerate(position_dates)
        },
        current_income=220_330.34,
        current_expense=202_863.14,
        previous_income=23_331.23,
        previous_expense=18_432.51,
    )

    result = await QuantOverviewPeriodReader(repository).read(
        start_date=date(2026, 1, 30),
        end_date=date(2026, 7, 30),
    )

    assert result.net_worth.percentage_state is MetricAvailability.UNAVAILABLE
    assert result.net_worth.percentage_change is None
    assert result.net_worth.percentage_unavailable_reason == "crosses_zero"
    assert result.net_worth.absolute_change == pytest.approx(95_099.46)


@pytest.mark.asyncio
async def test_reader_rejects_reversed_range() -> None:
    repository = _OverviewRepository(
        positions={},
        current_income=0,
        current_expense=0,
        previous_income=0,
        previous_expense=0,
    )

    with pytest.raises(ValueError, match="end_date"):
        await QuantOverviewPeriodReader(repository).read(
            start_date=date(2026, 7, 30),
            end_date=date(2026, 4, 30),
        )
