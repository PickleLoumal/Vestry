"""
Financial report schemas.

Pydantic models for quantitative analysis results.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vestry.domain.financial_metrics import MetricAvailability
from vestry.financial.models import DEFAULT_REPORT_WINDOW, ReportWindow


class FinancialPositionResponse(BaseModel):
    """Net-worth and liquid-cash position at one business-date boundary."""

    model_config = ConfigDict(strict=True)

    as_of: date
    net_worth: float | None
    liquid_assets: float | None
    reporting_currency: str


class OverviewMetricComparison(BaseModel):
    """Availability-aware comparison for one Overview period metric."""

    model_config = ConfigDict(strict=True)

    current: float | None
    baseline: float | None
    absolute_change: float | None
    percentage_change: float | None
    percentage_state: MetricAvailability
    percentage_unavailable_reason: (
        Literal["zero_baseline", "crosses_zero", "missing_position"] | None
    )
    basis: Literal["range_start", "prior_period"]


class OverviewPositionPoint(BaseModel):
    """Actual end-of-day position used by the Overview stock chart."""

    model_config = ConfigDict(strict=True)

    date: date
    net_worth: float | None
    liquid_assets: float | None


class OverviewFlowBucket(BaseModel):
    """Exact date-clipped flow bucket used by Overview flow charts."""

    model_config = ConfigDict(strict=True)

    start_date: date
    end_date: date
    income: float
    expense: float
    is_partial: bool


class OverviewPeriodResponse(BaseModel):
    """Canonical period read consumed by every date-aware Overview surface."""

    model_config = ConfigDict(strict=True)

    start_date: date
    end_date: date
    previous_start_date: date
    previous_end_date: date
    reporting_currency: str
    position_granularity: Literal["day", "month"]
    flow_granularity: Literal["day", "month"]
    positions: list[OverviewPositionPoint]
    flows: list[OverviewFlowBucket]
    net_worth: OverviewMetricComparison
    liquid_assets: OverviewMetricComparison | None
    income: OverviewMetricComparison
    expense: OverviewMetricComparison


class FinancialFlowSummaryRequest(BaseModel):
    """Complete-month flow read at the authenticated actor's business date."""

    model_config = ConfigDict(strict=True, extra="forbid")

    cash_flow_months: ReportWindow = Field(
        default=DEFAULT_REPORT_WINDOW,
        description="Complete cash-flow look-back: 3, 6, or 12 months.",
    )


class FinancialReportRequest(BaseModel):
    """Scope for the financial metrics snapshot."""

    model_config = ConfigDict(strict=True)

    cash_flow_months: ReportWindow = Field(
        default=DEFAULT_REPORT_WINDOW,
        description="Complete cash-flow look-back: 3, 6, or 12 months.",
    )
    account_id: str | None = Field(
        default=None,
        description="Optional account whose daily activity should be included.",
    )
    account_activity_days: int = Field(
        default=30,
        ge=7,
        le=365,
        description="Calendar days of activity to include for account_id.",
    )
    tag: str | None = Field(
        default=None,
        description="Optional exact canonical business-tag filter.",
    )
    overview_anchor_date: str | None = Field(
        default=None,
        description="ISO date anchoring daily overview windows.",
    )
    overview_range_start: str | None = Field(
        default=None,
        description="Optional ISO start date for a custom overview range.",
    )
