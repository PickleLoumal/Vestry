"""
MetricPresenter - Renders single metric displays.

Used for simple queries like "What's my balance?" or "How long is my runway?"
"""

from __future__ import annotations

from vestry.agents.quant.models import QuantReport
from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    MarkdownWidget,
    Section,
    SectionLayout,
    StatCardWidget,
    WidgetResponse,
)


class MetricPresenter(BasePresenter):
    """
    Presenter for single metric displays.

    Renders a prominent stat card with optional analysis summary.
    """

    def render(self) -> WidgetResponse:
        """Render single metric widget."""
        sections: list[Section] = []

        # Determine which metric to show based on strategist hints
        data_highlights = self.strategist_output.get("data_highlights", {})
        analysis_summary = self.strategist_output.get("analysis_summary", "")

        # Try to extract the primary metric
        metric_widget = self._build_primary_metric(data_highlights)

        # Primary metric section
        sections.append(
            Section(
                id="metric",
                layout="full",
                widgets=[metric_widget],
            )
        )

        # Add analysis summary if present
        if analysis_summary:
            sections.append(
                Section(
                    id="analysis",
                    layout="full",
                    widgets=[
                        MarkdownWidget(
                            content=analysis_summary,
                        )
                    ],
                )
            )

        return self._create_response(sections)

    def _build_primary_metric(self, data_highlights: dict) -> StatCardWidget:
        """Build the primary metric widget from quant data or highlights."""
        # Check for specific metric types in highlights
        if "runway_months" in data_highlights:
            runway = data_highlights["runway_months"]
            return StatCardWidget(
                title="Financial Runway",
                value=self._format_months(runway),
                unit="months",
                status=self._runway_status(runway),
            )

        if "total_expense" in data_highlights:
            expense = data_highlights["total_expense"]
            return StatCardWidget(
                title="Total Expense",
                value=expense,
                unit="HKD",
                status="ok",
            )

        if "total_assets" in data_highlights:
            assets = data_highlights["total_assets"]
            return StatCardWidget(
                title="Total Assets",
                value=assets,
                unit="HKD",
                status="ok",
            )

        if "net_worth" in data_highlights:
            nw = data_highlights["net_worth"]
            return StatCardWidget(
                title="Net Worth",
                value=nw,
                unit="HKD",
                status="ok",
            )

        # Fall back to quant data
        if isinstance(self.quant_data, QuantReport):
            metrics = self.quant_data.metrics

            # Check for net worth
            if metrics.net_worth:
                return StatCardWidget(
                    title="Net Worth",
                    value=metrics.net_worth.net_worth,
                    unit="HKD",
                    status="ok",
                )

            # Check for runway
            if metrics.survival_runway:
                runway = metrics.survival_runway.months
                return StatCardWidget(
                    title="Financial Runway",
                    value=self._format_months(runway),
                    unit="months",
                    status=self._runway_status(runway),
                )

        # Ultimate fallback
        return StatCardWidget(
            title="Balance",
            value="N/A",
            subtitle="No data available",
            status="warning",
        )

    def _runway_status(self, months: float | str) -> str:
        """Determine status color for runway."""
        if isinstance(months, str):
            return "ok"
        if months >= 12:
            return "ok"
        if months >= 6:
            return "warning"
        return "critical"

