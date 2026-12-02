"""Canonical flow projection for consumers that do not need a full financial report."""

from __future__ import annotations

from datetime import date

from vestry.domain.financial_metrics import MonthlyCashFlow
from vestry.financial.models import (
    DEFAULT_REPORT_WINDOW,
    FinancialFlowMetrics,
    FinancialFlowSummary,
    ReportWindow,
    validate_report_window,
)
from vestry.financial.reports import month_to_date_amounts
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository


class FinancialFlowSummaryReader:
    def __init__(self, repo: LedgerAnalyticsRepository) -> None:
        self.repo = repo

    async def read(
        self,
        *,
        cash_flow_months: ReportWindow = DEFAULT_REPORT_WINDOW,
        as_of: date | None = None,
    ) -> FinancialFlowSummary:
        months = validate_report_window(cash_flow_months)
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
        expense, income = month_to_date_amounts(
            reporting_currency=scope.reporting_currency,
            expense_mtd_month=inputs.expense_mtd,
            income_mtd_month=inputs.income_mtd,
        )
        return FinancialFlowSummary(
            reporting_currency=scope.reporting_currency,
            as_of=analysis_date.isoformat(),
            cash_flow_months=months,
            metrics=FinancialFlowMetrics(
                cash_flow=monthly.rows,
                avg_monthly_expense=monthly.average.expense,
                expense_mtd_month=expense,
                income_mtd_month=income,
            ),
        )
