"""
GeneralPresenter - Consolidated presenter for GENERAL_ADVICE and DEEP_CONTEXT.

v4.0 Architecture:
- Consolidates metric_presenter, expense_presenter, cashflow_presenter, fallback_presenter
- Handles ResponseType.GENERAL_ADVICE and ResponseType.DEEP_CONTEXT
- Intelligently renders based on available data and strategist output
"""

from __future__ import annotations

from vestry.agents.quant.models import QuantReport
from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    MarkdownWidget,
    PieChartWidget,
    Section,
    StatCardWidget,
    TableWidget,
    WidgetResponse,
)


class GeneralPresenter(BasePresenter):
    """
    Consolidated presenter for general financial views.

    Handles:
    - GENERAL_ADVICE: Balance checks, runway queries, expense summaries
    - DEEP_CONTEXT: Concept explanations, eligibility checks

    Intelligently renders based on:
    1. data_highlights from Strategist
    2. Available quant data
    3. Analysis summary content
    """

    def render(self) -> WidgetResponse:
        """Render general financial view."""
        sections: list[Section] = []

        # Get strategist output
        data_highlights = self.strategist_output.get("data_highlights", {})
        analysis_summary = self.strategist_output.get("analysis_summary", "")
        detailed_analysis = self.strategist_output.get("detailed_analysis", "")
        tactical_options = self.strategist_output.get("tactical_options", [])

        # 1. Primary metric section (if specific metric highlighted)
        metric_section = self._build_metric_section(data_highlights)
        if metric_section:
            sections.append(metric_section)

        # 2. Analysis summary (always show if available)
        if analysis_summary:
            sections.append(
                Section(
                    id="analysis",
                    layout="full",
                    widgets=[MarkdownWidget(content=analysis_summary)],
                )
            )

        # 3. Detailed analysis (for DEEP_CONTEXT or complex queries)
        if detailed_analysis:
            sections.append(
                Section(
                    id="detailed_analysis",
                    layout="full",
                    widgets=[MarkdownWidget(title="Analysis", content=detailed_analysis)],
                )
            )

        # 4. Expense breakdown (if expense data available and relevant)
        expense_section = self._build_expense_section()
        if expense_section:
            sections.append(expense_section)

        # 5. Tactical options (if provided)
        if tactical_options:
            options_md = "\n".join(f"- {opt}" for opt in tactical_options)
            sections.append(
                Section(
                    id="options",
                    layout="full",
                    widgets=[MarkdownWidget(title="Recommendations", content=options_md)],
                )
            )

        # 6. Sources section (if Scout provided URLs)
        sources_section = self._sources_section()
        if sources_section:
            sections.append(sources_section)

        # Fallback if no sections
        if not sections:
            sections.append(
                Section(
                    id="fallback",
                    layout="full",
                    widgets=[
                        MarkdownWidget(
                            content="Your financial data has been analyzed. "
                            "Please refine your query for more specific insights."
                        )
                    ],
                )
            )

        return self._create_response(sections)

    def _build_metric_section(self, data_highlights: dict) -> Section | None:
        """Build metric section based on highlighted data."""
        widgets = []

        # Check for specific metric types in highlights
        if "runway_months" in data_highlights:
            runway = data_highlights["runway_months"]
            widgets.append(
                StatCardWidget(
                    title="Financial Runway",
                    value=self._format_months(runway),
                    unit="months",
                    status=self._runway_status(runway),
                )
            )

        if "total_assets" in data_highlights:
            assets = data_highlights["total_assets"]
            widgets.append(
                StatCardWidget(
                    title="Total Assets",
                    value=assets,
                    unit="HKD",
                    status="ok",
                )
            )

        if "net_worth" in data_highlights:
            nw = data_highlights["net_worth"]
            widgets.append(
                StatCardWidget(
                    title="Net Worth",
                    value=nw,
                    unit="HKD",
                    status="ok",
                )
            )

        if "total_expense" in data_highlights:
            expense = data_highlights["total_expense"]
            widgets.append(
                StatCardWidget(
                    title="Total Expense",
                    value=expense,
                    unit="HKD",
                    status="ok",
                )
            )

        # Fall back to quant data if no highlights
        if not widgets and isinstance(self.quant_data, QuantReport):
            metrics = self.quant_data.metrics

            if metrics.net_worth:
                widgets.append(
                    StatCardWidget(
                        title="Net Worth",
                        value=metrics.net_worth.net_worth,
                        unit="HKD",
                        status="ok",
                    )
                )

            if metrics.survival_runway:
                runway = metrics.survival_runway.months
                widgets.append(
                    StatCardWidget(
                        title="Financial Runway",
                        value=self._format_months(runway),
                        unit="months",
                        status=self._runway_status(runway),
                    )
                )

        if widgets:
            return Section(id="metrics", layout="row", widgets=widgets)
        return None

    def _build_expense_section(self) -> Section | None:
        """Build expense breakdown section if data available."""
        if not isinstance(self.quant_data, QuantReport):
            return None

        metrics = self.quant_data.metrics
        raw_data = metrics.top_expenses or []

        if not raw_data:
            return None

        # Convert to chart format
        colors = [
            "#6366F1", "#8B5CF6", "#EC4899", "#F43F5E",
            "#F97316", "#EAB308", "#22C55E", "#06B6D4",
        ]

        chart_data = []
        for i, item in enumerate(raw_data[:8]):
            if isinstance(item, tuple) and len(item) >= 2:
                name = str(item[0])
                value_str = str(item[1])
                try:
                    value = float(value_str.replace("HKD", "").replace(",", "").strip())
                except ValueError:
                    value = 0.0

                chart_data.append({
                    "name": name.split(":")[-1] if ":" in name else name,
                    "value": abs(value),
                    "color": colors[i % len(colors)],
                })

        if chart_data:
            return Section(
                id="expenses",
                layout="full",
                widgets=[
                    PieChartWidget(
                        title="Top Expenses",
                        data=sorted(chart_data, key=lambda x: x["value"], reverse=True),
                        show_legend=True,
                        donut=True,
                        currency="HKD",
                    )
                ],
            )
        return None

    def _runway_status(self, months: float | str) -> str:
        """Determine status color for runway."""
        if isinstance(months, str):
            return "ok"
        if months >= 12:
            return "ok"
        if months >= 6:
            return "warning"
        return "critical"
