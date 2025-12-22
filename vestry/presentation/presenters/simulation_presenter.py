"""
SimulationPresenter - Renders spending simulation results.

Used for "show_simulation_result" intent (e.g., "Can I afford X?").
"""

from __future__ import annotations

from typing import Any

from vestry.agents.quant.models import SpendingSimulationReport
from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    MarkdownWidget,
    Section,
    SectionLayout,
    StatCardWidget,
    TradeoffWidget,
    WidgetResponse,
)


class SimulationPresenter(BasePresenter):
    """
    Presenter for spending simulation results.

    Renders a professional financial memo layout.
    """

    def render(self) -> WidgetResponse:
        """Render simulation result view as a professional memo."""
        sections: list[Section] = []

        # 1. Analysis Summary (Main insight - Header style)
        analysis_summary = self.strategist_output.get("analysis_summary", "")
        if analysis_summary:
            sections.append(
                Section(
                    id="summary",
                    layout="full",
                    widgets=[MarkdownWidget(content=f"**{analysis_summary}**")],
                )
            )

        # 2. Detailed analysis (The Professional Memo body)
        detailed_analysis = self.strategist_output.get("detailed_analysis", "")
        if detailed_analysis:
            sections.append(
                Section(
                    id="memo_body",
                    layout="full",
                    widgets=[MarkdownWidget(content=detailed_analysis)],
                )
            )

        # 3. Source links (if Scout provided URLs)
        if sources_section := self._sources_section():
            sections.append(sources_section)

        return self._create_response(sections)

    def _get_risk_assessment(self) -> dict[str, Any]:
        """Extract risk assessment data from quant report."""
        # From SpendingSimulationReport.risk_assessment
        if isinstance(self.quant_data, SpendingSimulationReport):
            if hasattr(self.quant_data, 'risk_assessment') and self.quant_data.risk_assessment:
                return self.quant_data.risk_assessment.model_dump()
        
        # From strategist output (passed through pipeline)
        if self.strategist_output:
            if data_highlights := self.strategist_output.get("data_highlights"):
                return data_highlights
        
        return {}

    def _get_simulation_data(self) -> dict:
        """Extract simulation data from report."""
        from vestry.agents.quant.models import QuantReport

        # Handle SpendingSimulationReport (from simulation mode)
        if isinstance(self.quant_data, SpendingSimulationReport):
            return self.quant_data.simulation.model_dump()

        # Handle QuantReport (from deep_scan mode) - use net worth and runway data
        if isinstance(self.quant_data, QuantReport):
            metrics = self.quant_data.metrics
            net_worth = metrics.net_worth
            runway = metrics.survival_runway

            return {
                "status": runway.status if runway else "Unknown",
                "liquid_assets_pre": net_worth.total_assets if net_worth else 0,
                "liquid_assets_post": net_worth.total_assets if net_worth else 0,
                "runway_pre_months": runway.months if runway else 0,
                "runway_post_months": runway.months if runway else 0,
                "expense_original": 0,
                "expense_currency": "HKD",
                "expense_buffered_hkd": 0,
                "safety_margin_pct": 0.05,
            }

        return {}

    def _get_status_display(self, status: str) -> dict:
        """Get display properties for status."""
        status_map = {
            "Safe": {
                "label": "✅ Affordable",
                "subtitle": "This expense is within your means.",
                "status": "ok",
            },
            "Warning": {
                "label": "⚠️ Proceed with Caution",
                "subtitle": "This expense will significantly impact your runway.",
                "status": "warning",
            },
            "Critical": {
                "label": "🚨 High Risk",
                "subtitle": "This expense would leave you with insufficient runway.",
                "status": "critical",
            },
            "Bankrupt": {
                "label": "❌ Not Affordable",
                "subtitle": "You don't have enough assets for this expense.",
                "status": "critical",
            },
        }
        return status_map.get(status, {
            "label": status,
            "subtitle": "",
            "status": "warning",
        })

    def _runway_status(self, months: float | str) -> str:
        """Determine status color for runway."""
        if isinstance(months, str):
            return "ok"
        if months >= 12:
            return "ok"
        if months >= 6:
            return "warning"
        return "critical"

