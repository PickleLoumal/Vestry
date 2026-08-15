"""Canonical historical scenario definitions shared by financial engines."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True, slots=True)
class HistoricalDrawdownScenario:
    """One inclusive market-observation window for a named stress scenario."""

    scenario_id: str
    start_date: date
    end_date: date

    @property
    def duration_months(self) -> int:
        return (
            (self.end_date.year - self.start_date.year) * 12
            + self.end_date.month
            - self.start_date.month
            + 1
        )

    @property
    def provider_end_exclusive(self) -> date:
        return self.end_date + timedelta(days=1)


_HISTORICAL_DRAWDOWN_SCENARIOS = {
    scenario.scenario_id: scenario
    for scenario in (
        HistoricalDrawdownScenario(
            scenario_id="2020_covid",
            start_date=date(2020, 2, 1),
            end_date=date(2020, 4, 30),
        ),
        HistoricalDrawdownScenario(
            scenario_id="2008_gfc",
            start_date=date(2008, 9, 1),
            end_date=date(2009, 3, 31),
        ),
        HistoricalDrawdownScenario(
            scenario_id="2022_rate_hike",
            start_date=date(2022, 1, 1),
            end_date=date(2022, 12, 31),
        ),
    )
}

HISTORICAL_DRAWDOWN_SCENARIOS = tuple(_HISTORICAL_DRAWDOWN_SCENARIOS)


def historical_drawdown_scenario(
    scenario_id: str,
) -> HistoricalDrawdownScenario | None:
    """Return the immutable definition for a supported scenario identifier."""

    return _HISTORICAL_DRAWDOWN_SCENARIOS.get(scenario_id)


__all__ = [
    "HISTORICAL_DRAWDOWN_SCENARIOS",
    "HistoricalDrawdownScenario",
    "historical_drawdown_scenario",
]
