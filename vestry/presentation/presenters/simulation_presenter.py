"""
SimulationPresenter - Renders spending simulation results.

Used for "show_simulation_result" intent (e.g., "Can I afford X?").
"""

from __future__ import annotations

from vestry.agents.quant.models import SpendingSimulationReport
from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    MarkdownWidget,
    Section,
    SectionLayout,
    StatCardWidget,
    WidgetResponse,
)


class SimulationPresenter(BasePresenter):
    """
    Presenter for spending simulation results.

    Renders:
    - Verdict stat card (Safe/Warning/Critical)
    - Before/After comparison
    - Runway impact
    - Analysis summary
    """

    def render(self) -> WidgetResponse:
        """Render simulation result view."""
        sections: list[Section] = []

        # Get simulation data
        sim_data = self._get_simulation_data()

        # 1. Verdict section
        status = sim_data.get("status", "Unknown")
        status_display = self._get_status_display(status)

        verdict_widget = StatCardWidget(
            title="Verdict",
            value=status_display["label"],
            subtitle=status_display["subtitle"],
            status=status_display["status"],
        )
        sections.append(
            Section(id="verdict", layout="full", widgets=[verdict_widget])
        )

        # 2. Before/After comparison row
        comparison_widgets = [
            StatCardWidget(
                title="Assets Before",
                value=sim_data.get("liquid_assets_pre", 0),
                unit="HKD",
                status="ok",
            ),
            StatCardWidget(
                title="Assets After",
                value=sim_data.get("liquid_assets_post", 0),
                unit="HKD",
                status="ok" if sim_data.get("liquid_assets_post", 0) > 0 else "critical",
            ),
            StatCardWidget(
                title="Runway After",
                value=self._format_months(sim_data.get("runway_post_months", 0)),
                unit="months",
                status=self._runway_status(sim_data.get("runway_post_months", 0)),
            ),
        ]
        sections.append(
            Section(id="comparison", layout="row", widgets=comparison_widgets)
        )

        # 3. Expense details
        expense_widget = StatCardWidget(
            title=f"Expense ({sim_data.get('expense_currency', 'HKD')})",
            value=sim_data.get("expense_original", 0),
            subtitle=f"With {sim_data.get('safety_margin_pct', 0.05)*100:.0f}% buffer: HKD {sim_data.get('expense_buffered_hkd', 0):,.0f}",
            status="ok",
        )
        sections.append(
            Section(id="expense", layout="full", widgets=[expense_widget])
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

        # 5. Source links (if Scout provided URLs)
        if sources_section := self._sources_section():
            sections.append(sources_section)

        return self._create_response(sections)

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

