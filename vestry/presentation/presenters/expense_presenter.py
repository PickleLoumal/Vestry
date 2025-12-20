"""
ExpensePresenter - Renders expense/income breakdown views.

Used for "show_expense_breakdown" and "show_income_breakdown" intents.
"""

from __future__ import annotations

from vestry.agents.quant.models import QuantReport
from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    MarkdownWidget,
    PieChartWidget,
    Section,
    SectionLayout,
    StatCardWidget,
    TableWidget,
    WidgetResponse,
)


class ExpensePresenter(BasePresenter):
    """
    Presenter for expense and income breakdown views.

    Renders:
    - Summary stat cards (total, top category)
    - Pie chart breakdown
    - Detailed table
    - Analysis summary
    """

    def render(self) -> WidgetResponse:
        """Render expense breakdown view."""
        sections: list[Section] = []

        # Determine if this is expense or income mode
        display_intent = self.strategist_output.get("display_intent", "show_expense_breakdown")
        is_income = "income" in display_intent.lower()

        # Get data
        data_list = self._get_category_data(is_income)
        total_value = sum(item["value"] for item in data_list) if data_list else 0
        top_category = data_list[0]["name"] if data_list else "N/A"

        # 1. Summary row with stat cards
        summary_widgets = [
            StatCardWidget(
                title="Total Income" if is_income else "Total Expense",
                value=total_value,
                unit="HKD",
                status="ok",
            ),
            StatCardWidget(
                title="Top Source" if is_income else "Top Category",
                value=top_category,
                subtitle=self._format_currency(data_list[0]["value"]) if data_list else "",
                status="ok",
            ),
        ]
        sections.append(
            Section(id="summary", layout="row", widgets=summary_widgets)
        )

        # 2. Pie chart breakdown
        if data_list:
            pie_chart = PieChartWidget(
                title="Income Breakdown" if is_income else "Expense Breakdown",
                data=data_list[:8],  # Limit to top 8 for readability
                show_legend=True,
                donut=True,
                currency="HKD",
            )
            sections.append(
                Section(id="breakdown", layout="full", widgets=[pie_chart])
            )

        # 3. Detailed table
        if data_list:
            table = TableWidget(
                title="Details",
                columns=[
                    {"key": "name", "label": "Category"},
                    {"key": "value", "label": "Amount", "align": "right"},
                    {"key": "percentage", "label": "%", "align": "right"},
                ],
                rows=[
                    {
                        "name": item["name"],
                        "value": f"HKD {item['value']:,.0f}",
                        "percentage": f"{item['value'] / total_value * 100:.1f}%" if total_value else "0%",
                    }
                    for item in data_list[:10]
                ],
                max_rows=10,
                show_total=True,
            )
            sections.append(
                Section(id="details", layout="full", widgets=[table])
            )

        # 4. Analysis summary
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

    def _get_category_data(self, is_income: bool) -> list[dict]:
        """Extract category breakdown from quant data."""
        if not isinstance(self.quant_data, QuantReport):
            return []

        metrics = self.quant_data.metrics

        if is_income:
            raw_data = metrics.income_summary or []
        else:
            raw_data = metrics.top_expenses or []

        # Convert tuples to dicts with colors
        colors = [
            "#6366F1",  # Indigo
            "#8B5CF6",  # Purple
            "#EC4899",  # Pink
            "#F43F5E",  # Rose
            "#F97316",  # Orange
            "#EAB308",  # Yellow
            "#22C55E",  # Green
            "#06B6D4",  # Cyan
        ]

        result = []
        for i, item in enumerate(raw_data):
            if isinstance(item, tuple) and len(item) >= 2:
                name = str(item[0])
                # Handle string values like "HKD 1,234"
                value_str = str(item[1])
                try:
                    # Remove currency prefix and commas
                    value = float(value_str.replace("HKD", "").replace(",", "").strip())
                except ValueError:
                    value = 0.0

                result.append({
                    "name": name.split(":")[-1] if ":" in name else name,  # Take last part of account path
                    "value": abs(value),  # Expenses are typically negative
                    "color": colors[i % len(colors)],
                })

        return sorted(result, key=lambda x: x["value"], reverse=True)

