"""
SimulationPresenter - Renders spending simulation results.

Used for "show_simulation_result" intent (e.g., "Can I afford X?").

Renders:
- Analysis Summary (Header)
- Detailed Analysis (CFO Memo body)
- Tactical Options (Recommended Actions)
- TradeoffWidget (Risk Assessment with Bull/Bear factors) - if simulation data available
- Source Links (Citations)
"""

from __future__ import annotations

from typing import Any

from vestry.agents.quant.models import SpendingSimulationReport
from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    MarkdownWidget,
    Section,
    TacticalOptionsWidget,
    TradeoffWidget,
    WidgetResponse,
)


class SimulationPresenter(BasePresenter):
    """
    Presenter for spending simulation results.

    Renders a professional financial memo layout with:
    - Summary + Detailed analysis (from Strategist)
    - Tactical options (Recommended Actions)
    - TradeoffWidget (if risk_assessment available from Quant)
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

        # 3. Tactical options (Recommended Actions) - ALWAYS show if available
        tactical_options = self._get_tactical_options()
        if tactical_options:
            options_data = [
                {
                    "title": f"Option {i+1}",
                    "description": option,
                    "risk_level": self._infer_option_risk_level(option),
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

        # 4. TradeoffWidget removed - IMPACT Card in TranscriptRow.tsx handles this
        # The tradeoff data is passed via metadata.quant_data for frontend's IMPACT Card
        

        # 5. Source links (if Scout provided URLs)
        if sources_section := self._sources_section():
            sections.append(sources_section)
        
        response = self._create_response(sections)
        
        
        return response

    def _infer_option_risk_level(self, option: str) -> str:
        """Infer risk level from option text."""
        option_lower = option.lower()
        if any(kw in option_lower for kw in ["immediately", "now", "approve", "book"]):
            return "low"
        elif any(kw in option_lower for kw in ["defer", "wait", "caution", "consider"]):
            return "medium"
        elif any(kw in option_lower for kw in ["reject", "avoid", "not recommended"]):
            return "high"
        return "medium"

    def _build_tradeoff_widget(self) -> TradeoffWidget | None:
        """Build TradeoffWidget from risk assessment data."""
        risk_assessment = self._get_risk_assessment()
        if not risk_assessment:
            return None

        # Determine verdict from risk assessment
        status = risk_assessment.get("status", "").lower()
        concentration = risk_assessment.get("concentration_ratio", 0)
        
        if status in ("safe", "approve") or concentration < 0.1:
            verdict = "approve"
            verdict_label = "Approved"
        elif status in ("warning", "caution") or concentration < 0.3:
            verdict = "caution"
            verdict_label = "Proceed with Caution"
        else:
            verdict = "reject"
            verdict_label = "Not Recommended"

        # Extract bull/bear factors from risk assessment or strategist hints
        bull_factors = self._extract_bull_factors(risk_assessment)
        bear_factors = self._extract_bear_factors(risk_assessment)

        return TradeoffWidget(
            verdict=verdict,
            verdict_label=verdict_label,
            bull_factors=bull_factors,
            bear_factors=bear_factors,
            concentration_pct=risk_assessment.get("concentration_ratio", 0) * 100 if risk_assessment.get("concentration_ratio") else None,
            opportunity_cost=risk_assessment.get("opportunity_cost_10yr"),
            runway_post=risk_assessment.get("runway_post_months"),
            currency="HKD",
        )

    def _extract_bull_factors(self, risk_assessment: dict[str, Any]) -> list[str]:
        """Extract positive factors from risk assessment."""
        factors = []
        
        concentration = risk_assessment.get("concentration_ratio", 0)
        if concentration < 0.05:
            factors.append(f"Minimal concentration ({concentration*100:.1f}% of net worth)")
        elif concentration < 0.1:
            factors.append(f"Low concentration ({concentration*100:.1f}% of net worth)")
        
        runway_post = risk_assessment.get("runway_post_months", 0)
        if runway_post > 60:
            factors.append(f"Strong post-expense runway ({runway_post:.0f} months)")
        elif runway_post > 24:
            factors.append(f"Adequate runway preserved ({runway_post:.0f} months)")
        
        liquidity_coverage = risk_assessment.get("liquidity_coverage_post", 0)
        if liquidity_coverage > 12:
            factors.append(f"Healthy liquidity coverage ({liquidity_coverage:.0f} months)")
        
        debt_quality = risk_assessment.get("debt_quality_score", 0)
        if debt_quality and debt_quality > 90:
            factors.append(f"Pristine debt structure ({debt_quality:.0f}/100)")
        
        return factors[:4]  # Limit to 4 factors

    def _extract_bear_factors(self, risk_assessment: dict[str, Any]) -> list[str]:
        """Extract negative factors from risk assessment."""
        factors = []
        
        opportunity_cost = risk_assessment.get("opportunity_cost_10yr", 0)
        if opportunity_cost > 0:
            factors.append(f"Opportunity cost: HKD {opportunity_cost:,.0f} over 10 years")
        
        concentration = risk_assessment.get("concentration_ratio", 0)
        if concentration > 0.2:
            factors.append(f"High concentration risk ({concentration*100:.1f}% of net worth)")
        
        runway_post = risk_assessment.get("runway_post_months", 0)
        if 0 < runway_post < 12:
            factors.append(f"Low post-expense runway ({runway_post:.0f} months)")
        
        status = risk_assessment.get("emergency_fund_status", "")
        if status.lower() in ("low", "critical"):
            factors.append(f"Emergency fund status: {status}")
        
        return factors[:4]  # Limit to 4 factors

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

