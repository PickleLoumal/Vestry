"""Canonical semantics for derived household financial metrics."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any


def _decimal(value: Decimal | int | float | str) -> Decimal:
    result = value if isinstance(value, Decimal) else Decimal(str(value))
    if not result.is_finite():
        raise ValueError("financial metric inputs must be finite")
    return result


@dataclass(frozen=True, slots=True)
class SavingsRate:
    """Savings rate represented explicitly as both ratio and percentage points."""

    ratio: float | None
    percent: float | None

    @classmethod
    def from_flows(
        cls,
        *,
        net: Decimal | int | float | str,
        income: Decimal | int | float | str,
    ) -> SavingsRate:
        net_value = _decimal(net)
        income_value = _decimal(income)
        if income_value <= 0:
            return cls(ratio=None, percent=None)
        ratio = net_value / income_value
        return cls(ratio=float(ratio), percent=float(ratio * Decimal("100")))

    def rounded(
        self, *, ratio_digits: int = 4, percent_digits: int = 2
    ) -> dict[str, float | None]:
        return {
            "savings_rate_ratio": (
                float(round(self.ratio, ratio_digits))
                if self.ratio is not None
                else None
            ),
            "savings_rate_percent": (
                float(round(self.percent, percent_digits))
                if self.percent is not None
                else None
            ),
        }


class MetricAvailability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


def liquid_asset_total(
    positions: Iterable[tuple[Decimal, bool | None]],
) -> Decimal | None:
    """Sum explicitly liquid positive assets; an unclassified asset is unknown."""
    total = Decimal("0")
    for amount, is_liquid in positions:
        if amount <= 0:
            continue
        if is_liquid is None:
            return None
        if is_liquid:
            total += amount
    return total


@dataclass(frozen=True, slots=True)
class LiquidityCoverage:
    """Liquid assets divided by an explicit monthly-expense basis."""

    state: MetricAvailability
    months: Decimal | None
    liquid_assets: Decimal | None
    average_monthly_expense: Decimal | None
    reason: str | None = None

    @classmethod
    def calculate(
        cls,
        *,
        liquid_assets: Decimal | int | float | str | None,
        average_monthly_expense: Decimal | int | float | str | None,
    ) -> LiquidityCoverage:
        assets = _decimal(liquid_assets) if liquid_assets is not None else None
        if assets is None:
            return cls(
                state=MetricAvailability.UNAVAILABLE,
                months=None,
                liquid_assets=None,
                average_monthly_expense=(
                    _decimal(average_monthly_expense)
                    if average_monthly_expense is not None
                    else None
                ),
                reason="unclassified_account_liquidity",
            )
        if average_monthly_expense is None:
            return cls(
                state=MetricAvailability.UNAVAILABLE,
                months=None,
                liquid_assets=assets,
                average_monthly_expense=None,
                reason="missing_expense_basis",
            )
        expenses = _decimal(average_monthly_expense)
        if expenses <= 0:
            return cls(
                state=MetricAvailability.UNAVAILABLE,
                months=None,
                liquid_assets=assets,
                average_monthly_expense=expenses,
                reason="non_positive_expense_basis",
            )
        return cls(
            state=MetricAvailability.AVAILABLE,
            months=assets / expenses,
            liquid_assets=assets,
            average_monthly_expense=expenses,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "months": float(self.months) if self.months is not None else None,
            "liquid_assets": (
                float(self.liquid_assets) if self.liquid_assets is not None else None
            ),
            "average_monthly_expense": (
                float(self.average_monthly_expense)
                if self.average_monthly_expense is not None
                else None
            ),
            "reason": self.reason,
        }
