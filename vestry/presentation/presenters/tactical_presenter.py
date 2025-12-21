"""
TacticalPresenter - Renders tactical advice views.

Used for "show_tactical_advice" intent (complex decisions requiring options).
"""

from __future__ import annotations

from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    MarkdownWidget,
    Section,
    TacticalOptionsWidget,
    WidgetResponse,
)


class TacticalPresenter(BasePresenter):
    """
    Presenter for tactical advice and recommendations.

    Renders:
    - Key metrics summary
    - Tactical options list
    - Detailed analysis
    """

    def render(self) -> WidgetResponse:
        """Render tactical advice view."""
        sections: list[Section] = []

        # NOTE: Key metrics (Net Worth, Runway, Monthly Burn) are now displayed
        # exclusively in the WealthSidebar to avoid duplication. The SDUI content
        # area focuses on analysis, advice, and tactical options.
        # The sidebar receives QuantMetrics via SSOT (Single Source of Truth).

        # 2. Tactical options
        tactical_options = self._get_tactical_options()
        if tactical_options:
            options_data = [
                {
                    "title": f"Option {i+1}",
                    "description": option,
                    "risk_level": "medium",
                }
                for i, option in enumerate(tactical_options)
            ]

            options_widget = TacticalOptionsWidget(
                title="Recommended Actions",
                options=options_data,
                show_risk_badge=True,
            )
            sections.append(
                Section(id="options", layout="full", widgets=[options_widget])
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

        # 4. Detailed analysis (if available)
        detailed_analysis = self.strategist_output.get("detailed_analysis", "")
        if detailed_analysis:
            sections.append(
                Section(
                    id="details",
                    title="Detailed Analysis",
                    layout="full",
                    widgets=[MarkdownWidget(content=detailed_analysis)],
                    collapsed=True,
                )
            )

        # 5. Source links (if Scout provided URLs)
        if sources_section := self._sources_section():
            sections.append(sources_section)

        return self._create_response(sections)

    def _runway_status(self, months: float | str) -> str:
        """Determine status color for runway."""
        if isinstance(months, str):
            return "ok"
        if months >= 12:
            return "ok"
        if months >= 6:
            return "warning"
        return "critical"

