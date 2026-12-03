"""Canonical semantics for derived household financial metrics."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext
from enum import StrEnum
from math import isfinite
from statistics import fmean, median, stdev
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

NetWorthPositionKind = Literal[
    "asset_balance",
    "overdraft_liability",
    "credit_balance_asset",
    "card_debt",
    "liability_balance",
    "zero_balance",
    "installment_commitment",
]


def _decimal(value: Decimal | int | float | str) -> Decimal:
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("financial metric inputs must be numeric") from exc
    if not result.is_finite():
        raise ValueError("financial metric inputs must be finite")
    return result


def assert_finite_numbers(value: Any, *, path: str = "value") -> None:
    """Reject non-finite numbers anywhere in a JSON-shaped financial payload."""

    if value is None or isinstance(value, bool):
        return
    if isinstance(value, float) and not isfinite(value):
        raise ValueError(f"{path} contains a non-finite number")
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError(f"{path} contains a non-finite decimal")
    if isinstance(value, dict):
        for key, item in value.items():
            assert_finite_numbers(item, path=f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            assert_finite_numbers(item, path=f"{path}.{index}")


def _non_negative_decimal(
    name: str,
    value: Decimal | int | float | str,
) -> Decimal:
    try:
        result = _decimal(value)
    except (ArithmeticError, ValueError) as exc:
        raise ValueError(f"{name} must be a non-negative finite number") from exc
    if result < 0:
        raise ValueError(f"{name} must be a non-negative finite number")
    return result


def _json_decimal(value: Decimal | int | float | str) -> Decimal:
    result = _decimal(value)
    if not isfinite(float(result)):
        raise ValueError("financial metric value must fit a finite JSON number")
    return result


@dataclass(frozen=True, slots=True)
class CashFlowAmounts:
    income: Decimal
    expense: Decimal
    net: Decimal


@dataclass(frozen=True, slots=True)
class MonthlyCashFlow:
    """Window totals and arithmetic means over every supplied calendar month."""

    rows: Sequence[dict[str, Any]]
    total: CashFlowAmounts
    average: CashFlowAmounts

    @classmethod
    def from_rows(cls, rows: Sequence[dict[str, Any]]) -> MonthlyCashFlow:
        # Match the Decimal precision used to replay published financial formulas.
        with localcontext(prec=28, rounding=ROUND_HALF_EVEN):
            income = sum((_decimal(row["income"]) for row in rows), Decimal(0))
            expense = sum((_decimal(row["expense"]) for row in rows), Decimal(0))
            total = CashFlowAmounts(income, expense, income - expense)
            months = len(rows)
            average = (
                CashFlowAmounts(
                    total.income / months, total.expense / months, total.net / months
                )
                if months
                else total
            )
        return cls(rows=rows, total=total, average=average)


class MetricAvailability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class SavingsRate:
    """Savings rate represented explicitly as both a ratio and a percentage."""

    state: MetricAvailability
    ratio: Decimal | None
    percent: Decimal | None
    net: Decimal
    income: Decimal
    reason: str | None = None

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
            return cls(
                state=MetricAvailability.UNAVAILABLE,
                ratio=None,
                percent=None,
                net=net_value,
                income=income_value,
                reason="non_positive_income",
            )
        ratio = net_value / income_value
        return cls(
            state=MetricAvailability.AVAILABLE,
            ratio=ratio,
            percent=ratio * Decimal("100"),
            net=net_value,
            income=income_value,
        )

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
                reason="missing_liquidity_data",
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

    @classmethod
    def unavailable(
        cls,
        *,
        liquid_assets: Decimal | None,
        average_monthly_expense: Decimal | None,
        reason: str,
    ) -> LiquidityCoverage:
        return cls(
            state=MetricAvailability.UNAVAILABLE,
            months=None,
            liquid_assets=liquid_assets,
            average_monthly_expense=average_monthly_expense,
            reason=reason,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "months": self.months,
            "liquid_assets": self.liquid_assets,
            "average_monthly_expense": self.average_monthly_expense,
            "reason": self.reason,
        }


_JsonDecimal = Annotated[
    Decimal,
    PlainSerializer(float, return_type=float, when_used="json"),
]


class RunwayState(StrEnum):
    """Why a survival-runway month value is present or absent."""

    FINITE = "finite"
    NOT_DEPLETING = "not_depleting"
    DEPLETED = "depleted"
    UNAVAILABLE = "unavailable"


class RunwayMetric(BaseModel):
    """Canonical income-stable survival runway from one cash-flow baseline."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    months: _JsonDecimal | None = Field(
        ...,
        ge=0,
        description="Finite depletion time; null when assets are not depleting.",
        json_schema_extra={"unit": "month"},
    )
    state: RunwayState
    monthly_net_burn: Decimal | None = Field(
        ...,
        ge=0,
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "month",
        },
    )

    @field_validator("months", "monthly_net_burn", mode="before")
    @classmethod
    def validate_decimal(
        cls,
        value: Decimal | int | float | str | None,
    ) -> Decimal | None:
        return _json_decimal(value) if value is not None else None

    @model_validator(mode="after")
    def validate_state(self) -> RunwayMetric:
        if self.state is RunwayState.FINITE:
            if self.months is None or self.months <= 0 or not self.monthly_net_burn:
                raise ValueError("finite runway requires months and positive net burn")
        elif self.state is RunwayState.DEPLETED:
            if self.months != 0 or not self.monthly_net_burn:
                raise ValueError(
                    "depleted runway requires zero months and positive burn"
                )
        elif self.state is RunwayState.NOT_DEPLETING:
            if self.months is not None or self.monthly_net_burn != 0:
                raise ValueError(
                    "non-depleting runway cannot contain months or net burn"
                )
        elif self.months is not None or self.monthly_net_burn is not None:
            raise ValueError("unavailable runway cannot contain numeric values")
        return self

    @classmethod
    def from_net_flow(
        cls,
        *,
        liquid_assets: Decimal | int | float | str,
        average_net: Decimal | int | float | str,
    ) -> RunwayMetric:
        """Depletion time from the signed monthly average net cash flow."""
        assets = _non_negative_decimal("liquid_assets", liquid_assets)
        monthly_net_burn = max(-_decimal(average_net), Decimal(0))
        if monthly_net_burn == 0:
            return cls(
                months=None,
                state=RunwayState.NOT_DEPLETING,
                monthly_net_burn=monthly_net_burn,
            )

        months = assets / monthly_net_burn
        return cls(
            months=months,
            state=RunwayState.DEPLETED if months == 0 else RunwayState.FINITE,
            monthly_net_burn=monthly_net_burn,
        )

    @classmethod
    def unavailable(cls) -> RunwayMetric:
        return cls(
            months=None,
            state=RunwayState.UNAVAILABLE,
            monthly_net_burn=None,
        )


def calculate_burn_statistics(
    burn_series: list[float],
) -> dict[str, float]:
    """Return canonical descriptive statistics for monthly net burn."""

    if any(not isfinite(value) or value < 0 for value in burn_series):
        raise ValueError("burn_series values must be non-negative finite numbers")
    if not burn_series:
        return {
            "mean": 0.0,
            "median": 0.0,
            "std": 0.0,
            "mad": 0.0,
        }

    mean = fmean(burn_series)
    standard_deviation = stdev(burn_series) if len(burn_series) > 1 else 0.0
    center = median(burn_series)
    median_absolute_deviation = (
        median(abs(value - center) for value in burn_series)
        if len(burn_series) > 1
        else 0.0
    )
    return {
        "mean": mean,
        "median": center,
        "std": standard_deviation,
        "mad": median_absolute_deviation,
    }


__all__ = [
    "CashFlowAmounts",
    "LiquidityCoverage",
    "MetricAvailability",
    "MonthlyCashFlow",
    "RunwayMetric",
    "RunwayState",
    "SavingsRate",
    "assert_finite_numbers",
    "calculate_burn_statistics",
]
