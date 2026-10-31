"""Canonical ledger-backed financial metrics for Vestry reads and dashboards."""

from __future__ import annotations

import time
from datetime import date
from decimal import Decimal
from typing import Any

from vestry.agents.quant.analytics import (
    cash_flow_has_activity,
    extract_liquid_assets_from_net_worth,
)
from vestry.agents.quant.models import (
    DEFAULT_DEEP_SCAN_WINDOW,
    AccountActivityDayPoint,
    AccountActivitySeries,
    DeepScanWindow,
    QuantReport,
    validate_deep_scan_window,
)
from vestry.agents.quant.reports import build_report
from vestry.domain.financial_metrics import (
    RunwayMetric,
    calculate_burn_statistics,
    calculate_survival_runway,
)
from vestry.ledger.analysis_scope import CategoryView, FinancialAnalysisScope
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.logging import get_logger
from vestry.market.tools import MarketDataProvider
from vestry.orchestrator.runtime_context import get_runtime_user_id

logger = get_logger(__name__)


class QuantAgent:
    """Own canonical ledger reads and stable, deterministic financial metrics."""

    def __init__(self, *, market_data_provider: MarketDataProvider) -> None:
        self._market_data_provider = market_data_provider
        self._default_sql_repo = LedgerAnalyticsRepository(
            market_data_provider=market_data_provider
        )
        self._sql_repo_override: Any | None = None

    @property
    def sql_repo(self) -> LedgerAnalyticsRepository:
        if self._sql_repo_override is not None:
            return self._sql_repo_override
        owner_user_id = get_runtime_user_id() or get_ledger_owner_user_id()
        if owner_user_id:
            return LedgerAnalyticsRepository(
                market_data_provider=self._market_data_provider,
                owner_user_id=owner_user_id,
            )
        return self._default_sql_repo

    @property
    def market_data_provider(self) -> MarketDataProvider:
        """Return the process-owned market provider used by canonical reads."""
        return self._market_data_provider

    @sql_repo.setter
    def sql_repo(self, value: Any) -> None:
        self._sql_repo_override = value

    @staticmethod
    def _runway_from_snapshot(
        *,
        cash_flow: list[dict[str, Any]],
        net_worth: dict[str, Any],
        average_income: Decimal,
        average_expense: Decimal,
    ) -> RunwayMetric:
        if not cash_flow_has_activity(cash_flow):
            return RunwayMetric.unavailable()
        liquid_assets = extract_liquid_assets_from_net_worth(net_worth)
        if liquid_assets is None:
            return RunwayMetric.unavailable()
        return calculate_survival_runway(
            liquid_assets=liquid_assets,
            average_monthly_income=average_income,
            average_monthly_expense=average_expense,
        )

    async def perform_deep_scan(
        self,
        cash_flow_months: DeepScanWindow = DEFAULT_DEEP_SCAN_WINDOW,
        account_id: str | None = None,
        account_activity_days: int = 30,
        tag: str | None = None,
        overview_anchor_date: str | None = None,
        overview_range_start: str | None = None,
        as_of: str | date | None = None,
        window: CashFlowWindow | None = None,
    ) -> QuantReport:
        """Read one canonical snapshot and calculate stable dashboard metrics."""

        if window is None:
            cash_flow_months = validate_deep_scan_window(cash_flow_months)
        if (
            type(account_activity_days) is not int
            or not 7 <= account_activity_days <= 365
        ):
            raise ValueError(
                "account_activity_days must be an integer from 7 through 365"
            )

        analysis_date = (
            window.as_of
            if window is not None
            else (date.fromisoformat(as_of) if isinstance(as_of, str) else as_of)
            or ledger_business_date()
        )
        started_at = time.time()
        repo = self.sql_repo
        await repo.connect()
        tag_filter = (tag or "").strip() or None
        overview_anchor = (
            date.fromisoformat(overview_anchor_date)
            if overview_anchor_date
            else analysis_date
        )
        overview_start = (
            date.fromisoformat(overview_range_start) if overview_range_start else None
        )
        cash_flow_window = window or CashFlowWindow.resolve(
            mode=CashFlowWindowMode.COMPLETE_MONTHS,
            months=cash_flow_months,
            as_of=analysis_date,
        )
        inputs = await self._health_report_inputs(
            repo=repo, window=cash_flow_window, tag=tag_filter
        )
        expense_1m = await repo.get_expense_daily_windows_1m(
            tag_filter, anchor_date=overview_anchor, range_start=overview_start
        )
        expense_mtd = await repo.get_expense_mtd_vs_prior_mtd(
            tag_filter, as_of=analysis_date
        )
        income_1m = await repo.get_income_daily_windows_1m(
            tag_filter, anchor_date=overview_anchor, range_start=overview_start
        )
        income_mtd = await repo.get_income_mtd_vs_prior_mtd(
            tag_filter, as_of=analysis_date
        )
        account_activity = await self._account_activity(
            repo=repo,
            account_id=account_id,
            account_activity_days=account_activity_days,
        )

        logger.info(
            "quant_deep_scan_complete",
            duration_ms=int((time.time() - started_at) * 1000),
            cash_flow_months=len(inputs["cash_flow"]),
            expense_categories=len(inputs["expenses"]),
            income_sources=len(inputs["incomes"]),
        )
        return build_report(
            **inputs,
            account_activity=account_activity,
            expense_overview_1m=expense_1m,
            expense_mtd_month=expense_mtd,
            income_overview_1m=income_1m,
            income_mtd_month=income_mtd,
        )

    async def perform_health(self, *, window: CashFlowWindow) -> QuantReport:
        """Calculate the requested financial window without dashboard reads."""
        repo = self.sql_repo
        await repo.connect()
        inputs = await self._health_report_inputs(repo=repo, window=window)
        return build_report(**inputs)

    async def _health_report_inputs(
        self, *, repo, window: CashFlowWindow, tag: str | None = None
    ) -> dict[str, Any]:
        """The shared window calculation used by VQL and the Quant dashboard."""
        analysis_date = window.as_of
        analysis_scope = FinancialAnalysisScope.create(
            ledger_id=await repo.resolved_ledger_id(),
            window=window,
            reporting_currency=await repo.get_reporting_currency(),
            category_view=CategoryView.ROOT,
        )

        async def optional(
            coroutine: Any,
            default: Any,
            *,
            source: str,
        ) -> tuple[Any, str | None]:
            try:
                return await coroutine, None
            except Exception as exc:
                logger.warning(
                    "quant_optional_source_unavailable",
                    source=source,
                    error=str(exc),
                )
                return default, source

        cashflow_breakdowns = await repo.get_cashflow_breakdowns(
            scope=analysis_scope, tag=tag
        )
        resilience_floor_read = await optional(
            repo.get_resilience_floor_inputs(as_of=analysis_date, horizon_days=30),
            {},
            source="resilience_floor_inputs",
        )
        cash_flow, expenses, incomes, fixed_cash_flow, daily_cash_flow = (
            cashflow_breakdowns
        )
        resilience_floor_inputs, resilience_floor_failed_source = resilience_floor_read

        count = len(cash_flow)
        average_income = (
            sum(Decimal(str(row["income"])) for row in cash_flow) / count
            if count
            else Decimal(0)
        )
        average_expense = (
            sum(Decimal(str(row["expense"])) for row in cash_flow) / count
            if count
            else Decimal(0)
        )

        net_worth = await repo.get_net_worth(
            avg_monthly_expense=average_expense,
            as_of=analysis_date,
        )
        reporting_currency = (
            str(net_worth.get("reporting_currency") or "").strip().upper()
        )
        if not reporting_currency:
            raise RuntimeError("canonical ledger reporting currency is missing")
        if reporting_currency != analysis_scope.reporting_currency:
            raise RuntimeError("analysis scope reporting currency changed")

        necessary_by_period: dict[str, Decimal] = {}
        for row in (*fixed_cash_flow, *daily_cash_flow):
            period = str(row["period"])
            necessary_by_period[period] = necessary_by_period.get(
                period, Decimal(0)
            ) + Decimal(str(row["expense"]))
        cash_flow_periods = [str(row["period"]) for row in cash_flow]
        necessary_monthly_expense = (
            sum(
                necessary_by_period.get(period, Decimal(0))
                for period in cash_flow_periods
            )
            / len(cash_flow_periods)
            if cash_flow_periods
            else Decimal(0)
        )

        resilience_floor = self._resilience_floor(
            inputs=resilience_floor_inputs,
            necessary_monthly_expense=necessary_monthly_expense,
            reporting_currency=reporting_currency,
        )
        runway = self._runway_from_snapshot(
            cash_flow=cash_flow,
            net_worth=net_worth,
            average_income=average_income,
            average_expense=average_expense,
        )
        return {
            "expenses": expenses[:10],
            "incomes": incomes[:10],
            "cash_flow": cash_flow,
            "burn_stats": calculate_burn_statistics(
                [max(-float(row["net"]), 0.0) for row in cash_flow]
            ),
            "runway": runway,
            "tx_count": sum(int(row["transaction_count"]) for row in cash_flow),
            "reporting_currency": reporting_currency,
            "net_worth": net_worth,
            "resilience_floor": resilience_floor,
            "analysis_scope": analysis_scope.metadata(),
            "source_issues": (
                [resilience_floor_failed_source]
                if resilience_floor_failed_source
                else []
            ),
        }

    @staticmethod
    def _resilience_floor(
        *,
        inputs: dict[str, Any],
        necessary_monthly_expense: Decimal,
        reporting_currency: str,
    ) -> dict[str, Any] | None:
        target_months = inputs.get("target_months")
        if target_months is None:
            return None
        input_currency = str(inputs["currency"])
        if input_currency != reporting_currency:
            raise RuntimeError("resilience floor reporting currency changed")
        target = Decimal(str(target_months))
        necessary = Decimal(str(necessary_monthly_expense))
        upcoming_30d = Decimal(str(inputs["upcoming_deterministic_payments_30d"]))
        debt_service_30d = Decimal(str(inputs["minimum_debt_service_30d"]))

        def money(value: Decimal) -> float:
            return float(quantize_currency_amount(value, reporting_currency))

        return {
            "value": money(necessary * target + upcoming_30d + debt_service_30d),
            "currency": reporting_currency,
            "necessary_monthly_expense": money(necessary),
            "target_months": float(target),
            "upcoming_deterministic_payments_30d": money(upcoming_30d),
            "minimum_debt_service_30d": money(debt_service_30d),
            "horizon_days": int(inputs["horizon_days"]),
            "as_of": str(inputs["as_of"]),
            "method": (
                "necessary_monthly_expense * target_months "
                "+ upcoming_deterministic_payments_30d "
                "+ minimum_debt_service_30d"
            ),
        }

    @staticmethod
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
