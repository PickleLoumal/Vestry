"""
SimulationContractBuilder - Transforms SpendingSimulationReport to StrategicSimulationMatrix.

This builder converts raw Quant simulation data into a structured contract
for frontend rendering via ContractRenderer.

Architecture Note:
- Input: SpendingSimulationReport (from Quant Agent)
- Output: StrategicSimulationMatrix (Contract schema)
- Used when: Strategist selects "simulation_matrix" output type

Design Decisions:
1. Two scenarios: "Buy Now" vs "Delay & Save"
2. 10-year projection horizon (configurable)
3. Sensitivity analysis on key variables
4. Monte Carlo iterations if available from Quant
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from vestry.logging import get_logger
from vestry.presentation.schemas.contracts import (
    DecisionMetrics,
    MonetaryAmount,
    Scenario,
    ScenarioOutcome,
    SensitivityAnalysis,
    StrategicSimulationMatrix,
)

if TYPE_CHECKING:
    from vestry.agents.quant.engines.models import SpendingRiskAssessment
    from vestry.agents.quant.models import SpendingSimulationReport

logger = get_logger(__name__)


class SimulationContractBuilder:
    """
    Builder for StrategicSimulationMatrix contracts.

    Transforms SpendingSimulationReport into a comparison matrix showing:
    - Scenario A: Buy Now (immediate purchase)
    - Scenario B: Delay & Save (invest the amount instead)

    Usage:
        builder = SimulationContractBuilder(report, item_name="iPhone 16")
        contract = builder.build()
    """

    # Configuration constants
    DEFAULT_HORIZON_YEARS = 10
    DEFAULT_ANNUAL_RETURN = 0.07  # 7% annual return for opportunity cost
    DEFAULT_CURRENCY = "HKD"

    def __init__(
        self,
        report: SpendingSimulationReport,
        item_name: str = "the item",
        horizon_years: int = DEFAULT_HORIZON_YEARS,
        annual_return: float = DEFAULT_ANNUAL_RETURN,
    ) -> None:
        """
        Initialize the builder with simulation report.

        Args:
            report: SpendingSimulationReport from Quant Agent
            item_name: Name of the item being purchased (for display)
            horizon_years: Projection horizon for comparison
            annual_return: Assumed annual return for opportunity cost calculation
        """
        self.report = report
        self.item_name = item_name
        self.horizon_years = horizon_years
        self.annual_return = annual_return

        # Extract key data
        self.simulation = report.simulation
        self.risk_assessment = report.risk_assessment
        # Use base currency for all monetary values (simulation is buffered in HKD)
        self.currency = self.DEFAULT_CURRENCY

    def build(self) -> StrategicSimulationMatrix:
        """
        Build the StrategicSimulationMatrix contract.

        Returns:
            StrategicSimulationMatrix ready for frontend rendering
        """
        logger.info(
            "building_simulation_matrix",
            item_name=self.item_name,
            expense_amount=self.simulation.expense_original,
        )

        scenarios = self._build_scenarios()
        decision_metrics = self._build_decision_metrics(scenarios)
        sensitivity_analysis = self._build_sensitivity_analysis()

        return StrategicSimulationMatrix(
            simulation_title=f"Purchase Analysis: {self.item_name}",
            simulation_horizon=f"{self.horizon_years} years",
            scenarios=scenarios,
            decision_metrics=decision_metrics,
            sensitivity_analysis=sensitivity_analysis,
            monte_carlo_iterations=self._get_monte_carlo_iterations(),
            data_sources=self._get_data_sources(),
        )

    def _build_scenarios(self) -> list[Scenario]:
        """Build the two comparison scenarios."""
        scenario_buy_now = self._build_buy_now_scenario()
        scenario_delay = self._build_delay_scenario()

        return [scenario_buy_now, scenario_delay]

    def _build_buy_now_scenario(self) -> Scenario:
        """Build Scenario A: Buy Now."""
        # Get values from simulation
        expense_amount = self.simulation.expense_buffered_hkd
        liquid_post = self.simulation.liquid_assets_post
        runway_post = self._parse_runway(self.simulation.runway_post_months)

        # Determine risk level from status
        risk_level = self._status_to_risk_level(self.simulation.status)

        # Build assumptions from risk assessment if available
        assumptions = self._build_buy_now_assumptions()

        # Calculate projected net worth (simplified: liquid assets - no growth)
        # In buy-now scenario, the money is spent, so we don't compound it
        projected_net_worth = liquid_post

        return Scenario(
            scenario_id="A",
            scenario_name="Buy Now",
            description=f"Purchase {self.item_name} immediately for {self.currency} {expense_amount:,.0f}",
            outcome=ScenarioOutcome(
                net_worth_outcome=MonetaryAmount(
                    amount=Decimal(str(projected_net_worth)),
                    currency=self.currency,
                    confidence_interval="baseline",
                ),
                liquidity_score=self._calculate_liquidity_score(runway_post),
                risk_level=risk_level,
                key_assumptions=assumptions,
            ),
        )

    def _build_delay_scenario(self) -> Scenario:
        """Build Scenario B: Delay & Save (invest instead)."""
        expense_amount = self.simulation.expense_buffered_hkd
        liquid_pre = self.simulation.liquid_assets_pre
        runway_pre = self._parse_runway(self.simulation.runway_pre_months)

        # Calculate future value if invested
        opportunity_cost = self._calculate_opportunity_cost(expense_amount)
        projected_net_worth = liquid_pre + opportunity_cost - expense_amount

        # Delay scenario has lower risk (preserves liquidity)
        risk_level = self._calculate_delay_risk_level()

        assumptions = self._build_delay_assumptions(opportunity_cost)

        return Scenario(
            scenario_id="B",
            scenario_name="Delay & Invest",
            description=f"Invest {self.currency} {expense_amount:,.0f} instead, defer purchase by {self.horizon_years} years",
            outcome=ScenarioOutcome(
                net_worth_outcome=MonetaryAmount(
                    amount=Decimal(str(projected_net_worth)),
                    currency=self.currency,
                    confidence_interval=f"±{int(self.annual_return * 100)}% volatility",
                ),
                liquidity_score=self._calculate_liquidity_score(runway_pre),
                risk_level=risk_level,
                key_assumptions=assumptions,
            ),
        )

    def _build_decision_metrics(self, scenarios: list[Scenario]) -> DecisionMetrics:
        """Build decision metrics comparing scenarios."""
        buy_now = scenarios[0]
        delay = scenarios[1]

        # Calculate crossover point (when buy-now becomes favorable)
        crossover = self._calculate_crossover_point()

        # Determine recommended scenario
        recommended, confidence = self._determine_recommendation(buy_now, delay)

        return DecisionMetrics(
            crossover_point=crossover,
            break_even_horizon=f"{self.horizon_years} years",
            recommended_scenario=recommended,
            confidence_level=confidence,
        )

    def _build_sensitivity_analysis(self) -> list[SensitivityAnalysis]:
        """Build sensitivity analysis for key variables."""
        analyses = []

        # 1. Expense amount sensitivity
        expense_amount = self.simulation.expense_buffered_hkd
        analyses.append(
            SensitivityAnalysis(
                variable="Purchase Price",
                base_value=f"{self.currency} {expense_amount:,.0f}",
                impact_statement=self._expense_sensitivity_impact(),
            )
        )

        # 2. Investment return sensitivity
        analyses.append(
            SensitivityAnalysis(
                variable="Investment Return",
                base_value=f"{self.annual_return * 100:.0f}% annual",
                impact_statement=self._return_sensitivity_impact(),
            )
        )

        # 3. Time horizon sensitivity
        analyses.append(
            SensitivityAnalysis(
                variable="Time Horizon",
                base_value=f"{self.horizon_years} years",
                impact_statement="Longer horizon favors delay; shorter horizon favors immediate purchase",
            )
        )

        # 4. Income stability (if risk assessment available)
        if self.risk_assessment:
            savings_rate = self.risk_assessment.savings_rate
            if savings_rate is not None:
                analyses.append(
                    SensitivityAnalysis(
                        variable="Savings Rate",
                        base_value=f"{savings_rate:.1f}%",
                        impact_statement="Higher savings rate reduces purchase risk; lower rate increases risk",
                    )
                )

        return analyses

    # =========================================================================
    # Helper Methods - Value Calculations
    # =========================================================================

    def _calculate_opportunity_cost(self, principal: float) -> float:
        """Calculate opportunity cost using compound interest."""
        # FV = PV * (1 + r)^n
        return principal * ((1 + self.annual_return) ** self.horizon_years - 1)

    def _parse_runway(self, runway: float | str) -> float:
        """Parse runway value, handling 'Inf' string."""
        if isinstance(runway, str):
            return float("inf") if runway.lower() == "inf" else 999
        return runway

    def _calculate_liquidity_score(self, runway_months: float) -> int:
        """Convert runway months to liquidity score (0-100)."""
        if runway_months == float("inf"):
            return 100

        # Scale: 0 months = 0, 24+ months = 100
        score = min(100, max(0, int(runway_months / 24 * 100)))
        return score

    def _status_to_risk_level(
        self, status: str
    ) -> "Literal['low', 'medium', 'high']":
        """Convert simulation status to risk level."""
        status_lower = status.lower()
        if status_lower == "safe":
            return "low"
        elif status_lower == "warning":
            return "medium"
        else:  # Critical, Bankrupt
            return "high"

    def _calculate_delay_risk_level(
        self,
    ) -> "Literal['low', 'medium', 'high']":
        """Calculate risk level for delay scenario."""
        # Delay scenario preserves liquidity, so generally lower risk
        if self.risk_assessment:
            concentration = self.risk_assessment.concentration_ratio
            if concentration < 0.05:
                return "low"
            elif concentration < 0.15:
                return "low"
            else:
                return "medium"
        return "low"

    def _calculate_crossover_point(self) -> str | None:
        """Calculate when buy-now becomes favorable."""
        # Simple heuristic: if item is depreciating or consumable, buy-now may be favorable
        # For now, return a sensible default based on concentration
        if self.risk_assessment:
            concentration = self.risk_assessment.concentration_ratio
            if concentration < 0.05:
                return "Immediate purchase is favorable for essential items"
            elif concentration < 0.15:
                return f"~{self.horizon_years // 2} years if prices appreciate"
            else:
                return "Delay is consistently favorable due to high concentration"
        return None

    def _determine_recommendation(
        self, buy_now: Scenario, delay: Scenario
    ) -> tuple[str, int]:
        """Determine recommended scenario and confidence."""
        if self.risk_assessment:
            recommendation = self.risk_assessment.recommendation.lower()
            concentration = self.risk_assessment.concentration_ratio

            if recommendation == "approve":
                return "A", 75  # Buy now with moderate confidence
            elif recommendation == "caution":
                # Close call - slightly favor delay
                return "B", 55
            else:  # Reject
                return "B", 85  # Strongly recommend delay

        # Default: moderate preference for delay
        return "B", 60

    # =========================================================================
    # Helper Methods - Text Generation
    # =========================================================================

    def _build_buy_now_assumptions(self) -> list[str]:
        """Build key assumptions for buy-now scenario."""
        assumptions = [
            f"• Immediate outflow of {self.currency} {self.simulation.expense_buffered_hkd:,.0f}",
            f"• Post-purchase runway: {self._format_runway(self.simulation.runway_post_months)}",
        ]

        if self.risk_assessment:
            assumptions.append(
                f"• Concentration: {self.risk_assessment.concentration_ratio * 100:.1f}% of net worth"
            )
            if self.risk_assessment.emergency_fund_status:
                assumptions.append(
                    f"• Emergency fund: {self.risk_assessment.emergency_fund_status}"
                )

        return assumptions

    def _build_delay_assumptions(self, opportunity_cost: float) -> list[str]:
        """Build key assumptions for delay scenario."""
        return [
            f"• {self.annual_return * 100:.0f}% annual investment return assumed",
            f"• Projected gain: {self.currency} {opportunity_cost:,.0f} over {self.horizon_years} years",
            "• Liquidity preserved, emergency fund intact",
            "• Assumes stable income and expense patterns",
        ]

    def _expense_sensitivity_impact(self) -> str:
        """Generate expense sensitivity impact statement."""
        if self.risk_assessment:
            concentration = self.risk_assessment.concentration_ratio
            if concentration < 0.1:
                return "±20% price change has minimal impact on recommendation"
            elif concentration < 0.2:
                return "±20% price change could shift recommendation"
            else:
                return "Any price increase significantly worsens risk profile"
        return "Price changes proportionally affect concentration risk"

    def _return_sensitivity_impact(self) -> str:
        """Generate return sensitivity impact statement."""
        low_return = self._calculate_opportunity_cost(
            self.simulation.expense_buffered_hkd
        ) * (4 / 7)  # ~4% vs 7%
        high_return = self._calculate_opportunity_cost(
            self.simulation.expense_buffered_hkd
        ) * (10 / 7)  # ~10% vs 7%

        return (
            f"At 4% return: gain drops to ~{self.currency} {low_return:,.0f}; "
            f"at 10%: gain rises to ~{self.currency} {high_return:,.0f}"
        )

    def _format_runway(self, runway: float | str) -> str:
        """Format runway for display."""
        if isinstance(runway, str):
            return "Unlimited" if runway.lower() == "inf" else runway
        if runway == float("inf"):
            return "Unlimited"
        if runway > 120:
            return f"{runway / 12:.0f}+ years"
        return f"{runway:.0f} months"

    def _get_monte_carlo_iterations(self) -> int | None:
        """Get Monte Carlo iterations if available."""
        # Check if risk assessment has success rate data (implies MC was run)
        if self.risk_assessment and self.risk_assessment.success_rate_pre is not None:
            return 1000  # Default MC iteration count
        return None

    def _get_data_sources(self) -> list[str]:
        """Get list of data sources used."""
        sources = ["Beancount Ledger", "Quant Agent Simulation"]
        if self.risk_assessment:
            sources.append("Risk Assessment Engine")
        return sources


# =============================================================================
# Factory Functions
# =============================================================================


def build_simulation_matrix(
    report: SpendingSimulationReport,
    item_name: str = "the item",
) -> StrategicSimulationMatrix:
    """
    Convenience function to build a simulation matrix.

    Args:
        report: SpendingSimulationReport from Quant Agent
        item_name: Name of the item being purchased

    Returns:
        StrategicSimulationMatrix contract
    """
    builder = SimulationContractBuilder(report, item_name=item_name)
    return builder.build()
