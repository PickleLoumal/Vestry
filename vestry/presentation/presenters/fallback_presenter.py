"""
FallbackPresenter - Default presenter for unknown intents.

Used when display_intent doesn't match any registered presenter.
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


class FallbackPresenter(BasePresenter):
    """
    Fallback presenter for unknown display intents.

    Renders a generic view with available data and analysis summary.
    """

    def render(self) -> WidgetResponse:
        """Render fallback view."""
        sections: list[Section] = []

        # 1. Try to show key metrics if available
        if isinstance(self.quant_data, QuantReport):
            metrics = self.quant_data.metrics
            summary_widgets = []

            if metrics.net_worth:
                summary_widgets.append(
                    StatCardWidget(
                        title="Net Worth",
                        value=metrics.net_worth.net_worth,
                        unit="HKD",
                        status="ok",
                    )
                )

            if metrics.survival_runway:
                summary_widgets.append(
                    StatCardWidget(
                        title="Runway",
                        value=self._format_months(metrics.survival_runway.months),
                        unit="months",
                        status="ok",
                    )
                )

            if metrics.avg_monthly_expense:
                summary_widgets.append(
                    StatCardWidget(
                        title="Monthly Expense",
                        value=metrics.avg_monthly_expense,
                        unit="HKD",
                        status="ok",
                    )
                )

            if summary_widgets:
                sections.append(
                    Section(id="summary", layout="row", widgets=summary_widgets)
                )

        # 2. Analysis summary
        analysis_summary = self.strategist_output.get("analysis_summary", "")
        if analysis_summary:
            sections.append(
                Section(
                    id="analysis",
                    layout="full",
                    widgets=[MarkdownWidget(content=analysis_summary)],
                )
            )
        else:
            # If no analysis, show a default message
            sections.append(
                Section(
                    id="analysis",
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

