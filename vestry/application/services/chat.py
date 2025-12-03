"""
Chat Analysis Service.

Handles spending scenario analysis using Scout + Quant + Strategist.
"""

from __future__ import annotations

from typing import Any

from vestry.agents.quant.agent import QuantAgent
from vestry.agents.scout.agent import ScoutAgent
from vestry.agents.scout.models import ScoutTask
from vestry.agents.strategist import StrategistAgent


class ChatAnalysisService:
    """
    Service for chat-based spending analysis.

    Coordinates Scout (market intel), Quant (financial simulation),
    and Strategist (LLM synthesis) for comprehensive analysis.
    """

    async def analyze_spending_scenario(
        self,
        scenario_query: str,
        proposed_expense: float,
        expense_currency: str = "HKD",
        portfolio_context: list[str] | None = None,
    ) -> dict[str, Any]:
        """
        Analyze a spending scenario with full agent pipeline.

        Args:
            scenario_query: User's question about the spending scenario.
            proposed_expense: Amount of proposed expense.
            expense_currency: Currency code (e.g., "HKD", "USD", "JPY").
            portfolio_context: List of currencies/tickers in portfolio.

        Returns:
            Comprehensive analysis including:
            - current_position: Current financial status
            - post_trip_projection: Projected impact
            - assessment: Strategist's recommendation
            - scout_intel: Market intelligence data
        """
        scout = ScoutAgent()
        quant = QuantAgent()
        strategist = StrategistAgent()

        try:
            # Phase 1: Scout - Gather market intelligence
            scout_task = ScoutTask(
                query=scenario_query,
                context=[
                    f"proposed_expense:{expense_currency}{proposed_expense}",
                    "destination:Tokyo,Japan",
                    "timeframe:next_month",
                ],
                depth="deep",
            )

            scout_intel = await scout.gather(
                task=scout_task,
                portfolio=portfolio_context or ["HKD", "JPY", "USD"],
            )

            # Extract FX rate from market data
            jpy_rate = self._extract_jpy_rate(scout_intel.market_data)

            # Phase 2: Quant - Financial simulation
            fx_rate_for_sim = self._calculate_fx_rate(
                expense_currency, jpy_rate
            )

            quant_result = await quant.simulate_spending_plan(
                expense_amount=proposed_expense,
                expense_currency=expense_currency,
                fx_rate=fx_rate_for_sim,
                safety_margin_pct=0.05,  # 5% buffer
            )

            sim = quant_result["simulation"]
            metrics = quant_result["metrics"]

            # Phase 3: Strategist - LLM synthesis
            strat_report = await strategist.synthesize(
                scout=scout_intel.model_dump(),
                quant=quant_result,
                issues=[],
                user_query=scenario_query,
            )

            # Build response
            return self._build_response(
                scenario_query=scenario_query,
                proposed_expense=proposed_expense,
                expense_currency=expense_currency,
                sim=sim,
                metrics=metrics,
                strat_report=strat_report,
                scout_intel=scout_intel,
            )

        finally:
            await scout.close()
            await strategist.close()

    def _extract_jpy_rate(self, market_data: dict[str, Any]) -> float | None:
        """Extract JPY exchange rate from market data."""
        for ticker, data in market_data.items():
            if "JPY" in ticker.upper():
                return data.price
        return None

    def _calculate_fx_rate(
        self,
        expense_currency: str,
        jpy_rate: float | None,
    ) -> float:
        """Calculate FX rate for simulation."""
        if expense_currency == "JPY" and jpy_rate:
            # jpy_rate is USD/JPY (e.g. 156)
            # HKD is ~7.8 USD
            # 1 JPY = (1/156) USD * 7.8 HKD/USD = 7.8/156 HKD
            return 7.8 / jpy_rate
        if expense_currency == "USD":
            return 7.8
        return 1.0

    def _build_response(
        self,
        scenario_query: str,
        proposed_expense: float,
        expense_currency: str,
        sim: dict[str, Any],
        metrics: dict[str, Any],
        strat_report: dict[str, Any],
        scout_intel: Any,
    ) -> dict[str, Any]:
        """Build the final API response structure."""
        return {
            "query": scenario_query,
            "proposed_expense": {
                "amount": proposed_expense,
                "currency": expense_currency,
                "hkd_equivalent": sim["expense_base_hkd"],
            },
            "current_position": {
                "liquid_assets": sim["liquid_assets_pre"],
                "avg_monthly_income": metrics["avg_monthly_income"],
                "avg_monthly_expense": metrics["avg_monthly_expense"],
                "avg_net_flow": metrics["avg_monthly_net_flow"],
                "current_runway_months": sim["runway_pre_months"],
            },
            "post_trip_projection": {
                "simulated_expense": metrics["avg_monthly_expense"]
                + sim["expense_buffered_hkd"],
                "simulated_net_flow": metrics["avg_monthly_net_flow"]
                - sim["expense_buffered_hkd"],
                "new_runway_months": sim["runway_post_months"],
                "cash_after_trip": sim["liquid_assets_post"],
            },
            "assessment": strat_report["assessment"],
            "tactical_options": strat_report["tactical_options"],
            "scout_intel": {
                "summary": scout_intel.summary,
                "signals": [s.model_dump() for s in scout_intel.signals],
                "market_data": {
                    k: v.model_dump() for k, v in scout_intel.market_data.items()
                },
            },
        }

