"""
FallbackPresenter - Default presenter for unknown intents.

Used when display_intent doesn't match any registered presenter.
"""

from __future__ import annotations

from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    MarkdownWidget,
    Section,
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

        # NOTE: Key metrics (Net Worth, Runway, Monthly Expense) are now displayed
        # exclusively in the WealthSidebar to avoid duplication. The SDUI content
        # area focuses on analysis and advice.

        # 1. Analysis summary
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

