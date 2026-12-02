"""Canonical ledger-backed financial metrics for Vestry reads and dashboards."""

from __future__ import annotations

import time
from datetime import date

from vestry.application.services.financial_analysis import health_inputs
from vestry.financial.models import (
    DEFAULT_REPORT_WINDOW,
    AccountActivityDayPoint,
    AccountActivitySeries,
    FinancialReport,
    ReportWindow,
    validate_report_window,
)
from vestry.financial.reports import build_report
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.logging import get_logger

logger = get_logger(__name__)


async def dashboard_report(
    repo: LedgerAnalyticsRepository,
    *,
    cash_flow_months: ReportWindow = DEFAULT_REPORT_WINDOW,
    account_id: str | None = None,
    account_activity_days: int = 30,
    tag: str | None = None,
    overview_anchor_date: str | None = None,
    overview_range_start: str | None = None,
    as_of: str | date | None = None,
    window: CashFlowWindow | None = None,
) -> FinancialReport:
    """Read one canonical snapshot and calculate stable dashboard metrics."""

    if window is None:
        cash_flow_months = validate_report_window(cash_flow_months)
    if type(account_activity_days) is not int or not 7 <= account_activity_days <= 365:
        raise ValueError("account_activity_days must be an integer from 7 through 365")

    analysis_date = (
        window.as_of
        if window is not None
        else (date.fromisoformat(as_of) if isinstance(as_of, str) else as_of)
        or ledger_business_date()
    )
    started_at = time.time()
    await repo.connect()
    tag_filter = (tag or "").strip() or None
    cash_flow_window = window or CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS,
        months=cash_flow_months,
        as_of=analysis_date,
    )
    inputs = await health_inputs(
        repo=repo, window=cash_flow_window, tag=tag_filter, include_categories=True
    )
    daily_windows = {}
    if overview_anchor_date or overview_range_start:
        daily_windows = await repo.get_daily_flow_windows(
            tag_filter,
            anchor_date=date.fromisoformat(overview_anchor_date)
            if overview_anchor_date
            else analysis_date,
            range_start=date.fromisoformat(overview_range_start)
            if overview_range_start
            else None,
        )
    comparisons = await repo.get_mtd_comparisons(tag_filter, as_of=analysis_date)
    account_activity = await _account_activity(
        repo=repo,
        account_id=account_id,
        account_activity_days=account_activity_days,
    )

    logger.info(
        "financial_report_complete",
        duration_ms=int((time.time() - started_at) * 1000),
        cash_flow_months=len(inputs["cash_flow"].rows),
        expense_categories=len(inputs["expenses"]),
        income_sources=len(inputs["incomes"]),
    )
    return build_report(
        **inputs,
        account_activity=account_activity,
        expense_overview_1m=daily_windows.get("expense"),
        expense_mtd_month=comparisons["expense"],
        income_overview_1m=daily_windows.get("income"),
        income_mtd_month=comparisons["income"],
    )


async def _account_activity(
    *,
    repo: LedgerAnalyticsRepository,
    account_id: str | None,
    account_activity_days: int,
) -> AccountActivitySeries | None:
    normalized_account_id = (account_id or "").strip()
    if not normalized_account_id:
        return None
    raw = await repo.get_account_activity_series(
        normalized_account_id,
        account_activity_days,
    )
    return AccountActivitySeries(
        reporting_currency=raw["reporting_currency"],
        account_id=raw["account_id"],
        days=[AccountActivityDayPoint(**point) for point in raw["days"]],
        period_total_gross=raw["period_total_gross"],
        today_vs_yesterday_delta=raw["today_vs_yesterday_delta"],
        half_over_half_trend_pct=raw["half_over_half_trend_pct"],
    )
