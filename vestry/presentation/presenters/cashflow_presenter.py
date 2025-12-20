"""
CashflowPresenter - Renders cash flow trend views.

Used for "show_cashflow_trend" intent.
"""

from __future__ import annotations

from vestry.agents.quant.models import QuantReport
from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    BarChartWidget,
    MarkdownWidget,
    Section,
    SectionLayout,
    StatCardWidget,
    WidgetResponse,
)


class CashflowPresenter(BasePresenter):
    """
    Presenter for cash flow trend visualization.

    Renders:
    - Summary stat cards (avg income, avg expense, net)
    - Monthly bar chart showing income vs expense
    - Analysis summary
    """

    def render(self) -> WidgetResponse:
        """Render cash flow trend view."""
        sections: list[Section] = []

        # Get cash flow data
        cash_flow_data = self._get_cash_flow_data()
        avg_income, avg_expense, avg_net = self._calculate_averages(cash_flow_data)

        # 1. Summary row with stat cards
        summary_widgets = [
            StatCardWidget(
                title="Avg Monthly Income",
                value=avg_income,
                unit="HKD",
                status="ok",
            ),
            StatCardWidget(
                title="Avg Monthly Expense",
                value=avg_expense,
                unit="HKD",
                status="ok",
            ),
            StatCardWidget(
                title="Avg Net Flow",
                value=avg_net,
                unit="HKD",
                trend="up" if avg_net > 0 else "down" if avg_net < 0 else "neutral",
                status="ok" if avg_net >= 0 else "warning",
            ),
        ]
        sections.append(
            Section(id="summary", layout="row", widgets=summary_widgets)
        )

        # 2. Monthly bar chart
        if cash_flow_data:
            bar_chart = BarChartWidget(
                title="Monthly Cash Flow",
                data=cash_flow_data,
                x_axis="period",
                bars=["income", "expense"],
                currency="HKD",
            )
            sections.append(
                Section(id="chart", layout="full", widgets=[bar_chart])
            )

        # 3. Analysis summary
        analysis_summary = self.strategist_output.get("analysis_summary", "")
        if analysis_summary:
            sections.append(
                Section(
                    id="analysis",
                    layout="full",
                    widgets=[MarkdownWidget(content=analysis_summary)],
                )
            )

        return self._create_response(sections)

    def _get_cash_flow_data(self) -> list[dict]:
        """Extract cash flow data from quant report."""
        if not isinstance(self.quant_data, QuantReport):
            return []

        cash_flow_items = self.quant_data.metrics.cash_flow or []

        return [
            {
                "period": item.period,
                "income": item.income,
                "expense": item.expense,
                "net": item.net,
            }
            for item in cash_flow_items
        ]

    def _calculate_averages(self, cash_flow_data: list[dict]) -> tuple[float, float, float]:
        """Calculate average income, expense, and net."""
        if not cash_flow_data:
            return 0.0, 0.0, 0.0

        count = len(cash_flow_data)
        avg_income = sum(cf["income"] for cf in cash_flow_data) / count
        avg_expense = sum(cf["expense"] for cf in cash_flow_data) / count
        avg_net = avg_income - avg_expense

        return avg_income, avg_expense, avg_net

