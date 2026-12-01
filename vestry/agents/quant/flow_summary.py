"""Canonical flow projection for consumers that do not need a full deep scan."""

from __future__ import annotations

from datetime import date

from vestry.agents.quant.models import (
    DEFAULT_DEEP_SCAN_WINDOW,
    DeepScanWindow,
    QuantFlowMetrics,
    QuantFlowSummary,
    validate_deep_scan_window,
)
from vestry.agents.quant.reports import build_flow_report_parts
from vestry.domain.financial_metrics import MonthlyCashFlow
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository


class QuantFlowSummaryReader:
    def __init__(self, repo: LedgerAnalyticsRepository) -> None:
        self.repo = repo

    async def read(
        self,
        *,
        cash_flow_months: DeepScanWindow = DEFAULT_DEEP_SCAN_WINDOW,
        as_of: date | None = None,
    ) -> QuantFlowSummary:
        months = validate_deep_scan_window(cash_flow_months)
        analysis_date = as_of or ledger_business_date()
        inputs = await self.repo.get_flow_summary_inputs(
            window=CashFlowWindow.resolve(
                mode=CashFlowWindowMode.COMPLETE_MONTHS,
                months=months,
                as_of=analysis_date,
            )
        )
        scope = inputs.scope
        monthly = MonthlyCashFlow.from_rows(inputs.cash_flow)
        parts = build_flow_report_parts(
            cash_flow=monthly,
            reporting_currency=scope.reporting_currency,
            expense_mtd_month=inputs.expense_mtd,
            income_mtd_month=inputs.income_mtd,
        )
        return QuantFlowSummary(
            reporting_currency=scope.reporting_currency,
            as_of=analysis_date.isoformat(),
            cash_flow_months=months,
            metrics=QuantFlowMetrics(
                cash_flow=parts.cash_flow,
                avg_monthly_expense=monthly.average.expense,
                expense_mtd_month=parts.expense_mtd,
                income_mtd_month=parts.income_mtd,
            ),
        )
