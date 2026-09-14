"""Cash-flow projections, spending simulations, and Monte Carlo risk metrics."""

from __future__ import annotations

from math import isfinite
from typing import TYPE_CHECKING

import numpy as np

from vestry.agents.quant.engines.models import (
    LifeEventImpact,
    RunwayProjection,
    RunwayState,
    SpendingRiskAssessment,
)
from vestry.domain.financial_metrics import SavingsRate

MAX_MONTE_CARLO_SIMULATIONS = 50_000
MAX_MONTE_CARLO_MONTHS = 360

if TYPE_CHECKING:
    from vestry.agents.quant.engines.market_data import MarketDataEngine


def _runway_value(
    assets: float | None, monthly_depletion: float
) -> tuple[float | None, RunwayState]:
    if assets is None:
        return None, RunwayState.UNAVAILABLE
    if assets <= 0:
        return 0.0, RunwayState.DEPLETED
    if monthly_depletion <= 0:
        return None, RunwayState.NOT_DEPLETING
    return assets / monthly_depletion, RunwayState.FINITE


def validate_monte_carlo_controls(
    *,
    num_simulations: int,
    months: int,
) -> tuple[int, int]:
    try:
        simulations = int(num_simulations)
        horizon_months = int(months)
    except (TypeError, ValueError) as exc:
        raise ValueError("num_simulations and months must be integers") from exc

    if simulations < 1 or simulations > MAX_MONTE_CARLO_SIMULATIONS:
        raise ValueError(
            f"num_simulations must be between 1 and {MAX_MONTE_CARLO_SIMULATIONS}"
        )
    if horizon_months < 1 or horizon_months > MAX_MONTE_CARLO_MONTHS:
        raise ValueError(f"months must be between 1 and {MAX_MONTE_CARLO_MONTHS}")
    return simulations, horizon_months


class CashFlowEngine:
    """Deterministic cash-flow projections and stochastic risk simulations."""

    def __init__(self, market_data: MarketDataEngine | None = None):
        """
        Initialize cash flow engine.

        Args:
            market_data: Optional market data engine for macro context
        """
        self.market_data = market_data

    def project_runway(
        self,
        liquid_assets: float | None,
        monthly_income: float,
        monthly_expense: float,
        monthly_burn: float | None = None,
    ) -> RunwayProjection:
        """Project income-stable runway using one deterministic burn baseline.

        Args:
            liquid_assets: Current liquid assets
            monthly_income: Base monthly income
            monthly_expense: Base monthly expense
            monthly_burn: Optional observed burn override

        Returns:
            RunwayProjection with deterministic sensitivity bands
        """
        return self._project_runway_deterministic(
            liquid_assets,
            monthly_income,
            monthly_expense,
            monthly_burn,
        )

    def _project_runway_deterministic(
        self,
        liquid_assets: float | None,
        monthly_income: float,
        monthly_expense: float,
        monthly_burn: float | None = None,
    ) -> RunwayProjection:
        """Calculate a linear runway with explicit sensitivity bands."""
        values = {
            "liquid_assets": liquid_assets,
            "monthly_income": monthly_income,
            "monthly_expense": monthly_expense,
            "monthly_burn": monthly_burn,
        }
        for name, value in values.items():
            if value is not None and (not isfinite(value) or value < 0):
                raise ValueError(f"{name} must be a non-negative finite number")

        net_flow = monthly_income - monthly_expense
        burn_rate = monthly_burn if monthly_burn is not None else max(-net_flow, 0.0)
        months, runway_state = _runway_value(liquid_assets, burn_rate)

        if runway_state is RunwayState.UNAVAILABLE:
            return RunwayProjection(
                base_scenario_months=None,
                base_scenario_state=RunwayState.UNAVAILABLE,
                optimistic_scenario_months=None,
                optimistic_scenario_state=RunwayState.UNAVAILABLE,
                pessimistic_scenario_months=None,
                pessimistic_scenario_state=RunwayState.UNAVAILABLE,
                status="UNAVAILABLE",
                recommendation="Classify account liquidity before calculating runway.",
            )
        if months is None:
            # Positive cash flow: under the income-stable assumption, assets do
            # not deplete. Emergency coverage is reported separately by spending
            # simulation and balance facts, not through this runway metric.
            return RunwayProjection(
                base_scenario_months=None,
                base_scenario_state=RunwayState.NOT_DEPLETING,
                optimistic_scenario_months=None,
                optimistic_scenario_state=RunwayState.NOT_DEPLETING,
                pessimistic_scenario_months=None,
                pessimistic_scenario_state=RunwayState.NOT_DEPLETING,
                status="SAFE",
                recommendation="当前平均净现金流为正，收入稳定口径下流动资产不耗尽",
            )
        else:
            # A positive explicit burn takes precedence over the income/expense
            # baseline so the executed scenario matches the authored override.
            status = "SAFE"
            recommendation = "当前采用的月度净消耗为正，请关注现金流"
            if months < 3:
                status = "BANKRUPT"
                recommendation = "紧急：需要立即削减支出或增加收入"
            elif months < 6:
                status = "CRITICAL"
                recommendation = "高风险：建议制定严格的支出削减计划"
            elif months < 12:
                status = "WARNING"
                recommendation = "注意：建议开始减少非必要支出"

            return RunwayProjection(
                base_scenario_months=months,
                base_scenario_state=runway_state,
                optimistic_scenario_months=months * 1.2,
                optimistic_scenario_state=runway_state,
                pessimistic_scenario_months=months * 0.8,
                pessimistic_scenario_state=runway_state,
                status=status,
                recommendation=recommendation,
            )

    def simulate_life_event(
        self,
        event_type: str,
        liquid_assets: float | None,
        monthly_income: float,
        monthly_expense: float,
        event_params: dict[str, float] | None = None,
    ) -> LifeEventImpact:
        """
        Simulate impact of a life event on financial runway.

        Args:
            event_type: Event type (job_loss, child_birth, retirement, income_shock)
            liquid_assets: Current liquid assets
            monthly_income: Monthly income before event
            monthly_expense: Monthly expense before event
            event_params: Optional parameters for the event
                - income_reduction_pct: Percentage reduction in income
                - expense_increase_pct: Percentage increase in expense
                - duration_months: How long the event lasts

        Returns:
            LifeEventImpact with before/after comparison
        """
        params = event_params or {}
        income_reduction_pct = params.get("income_reduction_pct", 0.0)
        expense_increase_pct = params.get("expense_increase_pct", 0.0)

        # Calculate baseline
        baseline_net = monthly_income - monthly_expense
        baseline_burn = abs(baseline_net) if baseline_net < 0 else 0.0

        # Apply event impact
        shocked_income = monthly_income * (1 - income_reduction_pct)
        shocked_expense = monthly_expense * (1 + expense_increase_pct)
        shocked_net = shocked_income - shocked_expense

        runway_before, runway_before_state = _runway_value(liquid_assets, baseline_burn)
        shocked_burn = abs(shocked_net) if shocked_net < 0 else 0.0
        runway_after, runway_after_state = _runway_value(liquid_assets, shocked_burn)

        # Calculate recovery months (when would the user recover to normal)
        if liquid_assets is None:
            recovery_months = None
        elif shocked_net < 0:
            recovery_months = int(
                max(0, (liquid_assets * 0.5) / abs(shocked_net))
            )  # Time to half liquidity
        else:
            recovery_months = 0  # No recovery needed if still positive

        # Determine status change
        def get_status(months: float | None) -> str:
            if months is None:
                return "SAFE"
            if months < 3:
                return "BANKRUPT"
            elif months < 6:
                return "CRITICAL"
            elif months < 12:
                return "WARNING"
            return "SAFE"

        status_before = get_status(runway_before)
        status_after = get_status(runway_after)

        status_change = None
        if status_before != status_after:
            status_change = f"{status_before} -> {status_after}"

        return LifeEventImpact(
            event_type=event_type,
            runway_before=runway_before,
            runway_before_state=runway_before_state,
            runway_after=runway_after,
            runway_after_state=runway_after_state,
            impact_months=(
                runway_after - runway_before
                if runway_before is not None and runway_after is not None
                else None
            ),
            monthly_impact=shocked_net,
            recovery_months=recovery_months,
            status_change=status_change,
        )

    def calculate_bankruptcy_probability(
        self,
        liquid_assets: float,
        monthly_income: float,
        monthly_expense: float,
        num_simulations: int = 10000,
        months: int = 120,
    ) -> dict[str, float]:
        """
        Calculate bankruptcy probability using Monte Carlo simulation.

        Args:
            liquid_assets: Current liquid assets
            monthly_income: Monthly income
            monthly_expense: Monthly expense
            num_simulations: Number of Monte Carlo iterations
            months: Projection horizon in months

        Returns:
            Dictionary with:
            - bankruptcy_probability: Probability of going bankrupt
            - median_final_assets: Median final assets across simulations
            - percentile_5: 5th percentile (worst case)
            - percentile_95: 95th percentile (best case)
            - num_simulations: Number of simulations run
        """
        num_simulations, months = validate_monte_carlo_controls(
            num_simulations=num_simulations,
            months=months,
        )

        # Run Monte Carlo simulation
        bankruptcy_prob, final_assets, yearly_paths = (
            self._monte_carlo_bankruptcy_detailed(
                liquid_assets, monthly_income, monthly_expense, num_simulations, months
            )
        )

        return {
            "bankruptcy_probability": bankruptcy_prob,
            "median_final_assets": float(np.median(final_assets))
            if final_assets
            else 0.0,
            "percentile_5": float(np.percentile(final_assets, 5))
            if final_assets
            else 0.0,
            "percentile_95": float(np.percentile(final_assets, 95))
            if final_assets
            else 0.0,
            "num_simulations": num_simulations,
            "yearly_paths": yearly_paths,  # For chart visualization
        }

    def _monte_carlo_bankruptcy_detailed(
        self,
        liquid_assets: float,
        monthly_income: float,
        monthly_expense: float,
        iterations: int,
        months: int,
    ) -> tuple[float, list[float], list[dict[str, float]]]:
        """
        Run Monte Carlo simulation for bankruptcy probability.

        Uses numpy for efficient vectorized simulation.

        Returns:
            Tuple of (bankruptcy_probability, list of final assets, yearly_paths with p10/p50/p90)
        """
        bankruptcies = 0
        final_assets_list = []

        # Track assets at each year-end for all simulations
        last_year_bucket = (months + 11) // 12
        yearly_snapshots: list[list[float]] = [[] for _ in range(last_year_bucket + 1)]

        # Volatility assumptions (calibrated for stable employment)
        income_volatility = 0.05  # 5% monthly income volatility (was 10%)
        expense_volatility = 0.03  # 3% monthly expense volatility (was 5%)
        inflation_rate = 0.02 / 12  # 2% annual inflation (was 2.5%)

        rng = np.random.default_rng()

        for _ in range(iterations):
            assets = liquid_assets
            went_bankrupt = False
            yearly_snapshots[0].append(assets)  # Year 0 = starting assets

            for month in range(months):
                # Stochastic income (can drop to 0 with small probability)
                income_shock = rng.normal(1.0, income_volatility)
                job_loss = (
                    rng.random() < 0.001
                )  # 0.1% monthly job loss risk (~1.2% annual)
                income = 0.0 if job_loss else monthly_income * max(0, income_shock)

                # Stochastic expense (inflation + volatility)
                expense_shock = rng.normal(1.0, expense_volatility)
                expense = (
                    monthly_expense
                    * (1 + inflation_rate) ** month
                    * max(0.8, expense_shock)
                )

                # Update assets
                assets = assets + income - expense

                if assets <= 0:
                    bankruptcies += 1
                    went_bankrupt = True
                    # Fill remaining years with 0
                    current_year = (month // 12) + 1
                    for y in range(current_year, last_year_bucket + 1):
                        yearly_snapshots[y].append(0.0)
                    break

                # Record year-end snapshots
                if (month + 1) % 12 == 0 or month + 1 == months:
                    year_idx = min((month + 12) // 12, last_year_bucket)
                    yearly_snapshots[year_idx].append(assets)

            # If didn't go bankrupt, record final assets
            if not went_bankrupt:
                final_assets_list.append(assets)
            else:
                final_assets_list.append(0.0)

        # Calculate percentiles for each year
        yearly_paths = []
        for year_idx in range(last_year_bucket + 1):
            snapshots = yearly_snapshots[year_idx]
            if snapshots:
                yearly_paths.append(
                    {
                        "year": year_idx,
                        "p10": float(np.percentile(snapshots, 10)),
                        "p50": float(np.percentile(snapshots, 50)),
                        "p90": float(np.percentile(snapshots, 90)),
                    }
                )

        return bankruptcies / iterations, final_assets_list, yearly_paths

    def simulate_discrete_expense(
        self,
        current_liquid_assets: float,
        monthly_burn: float,
        expense_amount: float,
        expense_currency: str,
        reporting_currency: str,
        fx_rate: float | None = None,
        safety_margin_pct: float = 0.05,
        monthly_expense: float = 0.0,
    ) -> dict[str, float | str | None]:
        """
        Simulate a one-off (discrete) expense impact on liquidity and runway.

        Includes FX buffer logic for cross-currency purchases.

        Args:
            current_liquid_assets: Net liquid assets (cash + liquid investments)
            monthly_burn: Average monthly burn rate (positive number). If 0 (saving), use monthly_expense.
            expense_amount: The one-off expense amount in original currency.
            expense_currency: Currency of the expense.
            fx_rate: Exchange rate to Base Currency (e.g. JPY/HKD).
            safety_margin_pct: Buffer for FX volatility (default 5%).
            monthly_expense: Average monthly expense (for runway if income stops).

        Returns:
            Dictionary with expense details and runway impact.
        """
        expense_currency = expense_currency.strip().upper()
        reporting_currency = reporting_currency.strip().upper()
        if len(expense_currency) != 3 or len(reporting_currency) != 3:
            raise ValueError("expense and reporting currencies must be ISO codes")
        if fx_rate is None:
            if expense_currency != reporting_currency:
                raise ValueError("fx_rate is required for cross-currency spending")
            fx_rate = 1.0
        if not isfinite(expense_amount) or expense_amount <= 0:
            raise ValueError("expense_amount must be a positive finite number")
        if not isfinite(fx_rate) or fx_rate <= 0:
            raise ValueError("fx_rate must be a positive finite number")
        if not isfinite(safety_margin_pct) or not 0 <= safety_margin_pct <= 1:
            raise ValueError("safety_margin_pct must be between 0 and 1")

        # 1. Calculate Total Cost with Safety Margin
        base_cost = expense_amount * fx_rate
        buffered_cost = base_cost * (1 + safety_margin_pct)

        liquid_post = current_liquid_assets - buffered_cost

        def _coverage(
            assets: float,
            monthly_depletion: float,
        ) -> tuple[float | None, RunwayState]:
            if assets <= 0:
                return 0.0, RunwayState.DEPLETED
            if monthly_depletion <= 0:
                return None, RunwayState.NOT_DEPLETING
            return assets / monthly_depletion, RunwayState.FINITE

        emergency_pre, emergency_pre_state = _coverage(
            current_liquid_assets, monthly_expense
        )
        emergency_post, emergency_post_state = _coverage(
            liquid_post, monthly_expense
        )
        net_burn_pre, net_burn_pre_state = _coverage(
            current_liquid_assets, monthly_burn
        )
        net_burn_post, net_burn_post_state = _coverage(liquid_post, monthly_burn)

        status = "Safe"

        if liquid_post <= 0:
            status = "Bankrupt"
        else:
            risk_months = (
                emergency_post if emergency_post is not None else net_burn_post
            )
            if risk_months is None:
                status = "Unavailable"
            elif risk_months < 3:
                status = "Critical"
            elif risk_months < 6:
                status = "Warning"

        return {
            "expense_original": expense_amount,
            "expense_currency": expense_currency,
            "reporting_currency": reporting_currency,
            "fx_rate_used": fx_rate,
            "expense_reporting_amount": round(base_cost, 2),
            "expense_buffered_reporting_amount": round(buffered_cost, 2),
            "safety_margin_pct": safety_margin_pct,
            "liquid_assets_pre": round(current_liquid_assets, 2),
            "liquid_assets_post": round(liquid_post, 2),
            "emergency_coverage_pre_months": (
                round(emergency_pre, 1) if emergency_pre is not None else None
            ),
            "emergency_coverage_post_months": (
                round(emergency_post, 1) if emergency_post is not None else None
            ),
            "emergency_coverage_pre_state": emergency_pre_state.value,
            "emergency_coverage_post_state": emergency_post_state.value,
            "net_burn_runway_pre_months": (
                round(net_burn_pre, 1) if net_burn_pre is not None else None
            ),
            "net_burn_runway_post_months": (
                round(net_burn_post, 1) if net_burn_post is not None else None
            ),
            "net_burn_runway_pre_state": net_burn_pre_state.value,
            "net_burn_runway_post_state": net_burn_post_state.value,
            "status": status,
        }

    def simulate_spending_with_risk(
        self,
        financial_snapshot: dict,
        expense_amount: float,
        expense_currency: str,
        fx_rate: float | None = None,
        safety_margin_pct: float = 0.05,
        investment_return_rate: float = 0.07,
        projection_years: int = 10,
    ) -> SpendingRiskAssessment:
        """
        Comprehensive spending simulation with multi-dimensional risk assessment.

        Aggregates existing engine calculations into a complete risk profile.
        This is the PRIMARY simulation method for spending decisions.

        Architecture:
        - Uses simulate_discrete_expense() for core simulation
        - Uses calculate_bankruptcy_probability() for Monte Carlo
        - Calculates concentration risk and opportunity cost using numpy-financial
        - Returns structured SpendingRiskAssessment for Strategist

        Args:
            financial_snapshot: From analytics.get_financial_snapshot()
            expense_amount: Expense amount in original currency
            expense_currency: Currency of the expense
            fx_rate: Exchange rate to reporting currency
            safety_margin_pct: FX volatility buffer
            investment_return_rate: Annual return assumption for opportunity cost
            projection_years: Years for opportunity cost projection

        Returns:
            SpendingRiskAssessment with complete risk profile
        """
        # === Extract data from snapshot ===
        liquid_assets = financial_snapshot.get("liquid_assets")
        if liquid_assets is None:
            raise ValueError("Account liquidity is unclassified")
        avg_income = financial_snapshot.get("avg_income", 0.0)
        avg_expense = financial_snapshot.get("avg_expense", 0.0)
        avg_net = financial_snapshot.get("avg_net", 0.0)
        net_worth_data = financial_snapshot.get("net_worth_data", {})
        reporting_currency = (
            str(net_worth_data.get("reporting_currency") or "").strip().upper()
        )
        if not reporting_currency:
            raise ValueError("financial snapshot reporting currency is required")

        net_worth = net_worth_data.get("net_worth", 0.0)
        financial_structure = net_worth_data.get("financial_structure", {})
        debt_quality_score = (
            financial_structure.get("debt_quality_score")
            if financial_structure
            else None
        )

        # === Core Simulation (existing method) ===
        actual_burn = max(0, avg_expense - avg_income)
        sim_result = self.simulate_discrete_expense(
            current_liquid_assets=liquid_assets,
            monthly_burn=actual_burn,
            expense_amount=expense_amount,
            expense_currency=expense_currency,
            reporting_currency=reporting_currency,
            fx_rate=fx_rate,
            safety_margin_pct=safety_margin_pct,
            monthly_expense=avg_expense,
        )

        # Parse simulation results
        expense_base = sim_result["expense_buffered_reporting_amount"]
        liquid_pre = sim_result.get("liquid_assets_pre", liquid_assets)
        liquid_post = sim_result.get("liquid_assets_post", liquid_assets - expense_base)
        status = sim_result.get("status", "Unknown")

        # Separate the two assumptions explicitly:
        # - emergency coverage assumes income stops and monthly expenses continue
        # - net-burn runway assumes income continues at the recent average
        emergency_coverage_pre, emergency_coverage_pre_state = _runway_value(
            liquid_pre, avg_expense
        )
        emergency_coverage_post, emergency_coverage_post_state = _runway_value(
            liquid_post, avg_expense
        )
        net_burn_runway_pre, net_burn_runway_pre_state = _runway_value(
            liquid_pre, actual_burn
        )
        net_burn_runway_post, net_burn_runway_post_state = _runway_value(
            liquid_post, actual_burn
        )
        recovery_months_to_restore_spend = (
            expense_base / avg_net if avg_net > 0 else None
        )

        # === Concentration Risk ===
        if net_worth > 0:
            concentration_ratio = min(1.0, expense_base / net_worth)
        elif liquid_assets > 0:
            concentration_ratio = min(1.0, expense_base / liquid_assets)
        else:
            concentration_ratio = 1.0

        if concentration_ratio < 0.10:
            concentration_risk_level = "Low"
        elif concentration_ratio < 0.20:
            concentration_risk_level = "Medium"
        elif concentration_ratio < 0.50:
            concentration_risk_level = "High"
        else:
            concentration_risk_level = "Extreme"

        # === Opportunity Cost (using numpy-financial) ===
        # Future value of expense_base at investment_return_rate over projection_years
        try:
            import numpy_financial as npf

            # FV = PV * (1 + r)^n
            opportunity_cost_10yr = float(
                npf.fv(
                    rate=investment_return_rate,
                    nper=projection_years,
                    pmt=0,
                    pv=-expense_base,  # Negative because it's an investment
                )
            )
        except Exception:
            # Fallback: simple compound interest
            opportunity_cost_10yr = expense_base * (
                (1 + investment_return_rate) ** projection_years
            )

        opportunity_cost_ratio = (
            opportunity_cost_10yr / expense_base if expense_base > 0 else 0
        )

        if liquid_post <= 0:
            status = "Bankrupt"
        elif emergency_coverage_post is not None and emergency_coverage_post < 3:
            status = "Critical"
        elif emergency_coverage_post is not None and emergency_coverage_post < 6:
            status = "Warning"
        else:
            status = "Safe"

        # === Liquidity Coverage ===
        liquidity_coverage_pre = emergency_coverage_pre
        liquidity_coverage_post = emergency_coverage_post

        if liquidity_coverage_post is None or liquidity_coverage_post >= 6:
            emergency_fund_status = "Healthy"
        elif liquidity_coverage_post >= 3:
            emergency_fund_status = "Adequate"
        elif liquidity_coverage_post >= 1:
            emergency_fund_status = "Low"
        else:
            emergency_fund_status = "Critical"

        # === Savings Rate ===
        savings_rate = SavingsRate.from_flows(net=avg_net, income=avg_income)

        # === Monte Carlo (optional, only if meaningful) ===
        success_rate_pre = None
        success_rate_post = None
        success_rate_impact = None

        if liquid_assets > 0 and avg_expense > 0:
            try:
                mc_pre = self.calculate_bankruptcy_probability(
                    liquid_assets=liquid_pre,
                    monthly_income=avg_income,
                    monthly_expense=avg_expense,
                    num_simulations=1000,
                    months=60,
                )
                mc_post = self.calculate_bankruptcy_probability(
                    liquid_assets=liquid_post,
                    monthly_income=avg_income,
                    monthly_expense=avg_expense,
                    num_simulations=1000,
                    months=60,
                )
                success_rate_pre = round(
                    (1 - mc_pre.get("bankruptcy_probability", 0)) * 100, 1
                )
                success_rate_post = round(
                    (1 - mc_post.get("bankruptcy_probability", 0)) * 100, 1
                )
                success_rate_impact = success_rate_post - success_rate_pre
            except Exception:
                pass

        # === Generate Bull/Bear Factors ===
        bull_factors = []
        bear_factors = []

        # Bull factors (reasons to approve)
        if emergency_coverage_post is None:
            bull_factors.append("Emergency coverage is not depleting because expenses are zero")
        elif emergency_coverage_post > 18:
            bull_factors.append(
                f"Strong emergency coverage: {emergency_coverage_post:.1f} months remaining"
            )
        if net_burn_runway_post_state is RunwayState.NOT_DEPLETING:
            bull_factors.append(
                "Income-stable runway is not depleting because average net flow is positive"
            )
        elif net_burn_runway_post is not None and net_burn_runway_post > 12:
            bull_factors.append(
                f"Strong income-stable runway: {net_burn_runway_post:.1f} months remaining"
            )
        if (
            recovery_months_to_restore_spend is not None
            and recovery_months_to_restore_spend <= 3
        ):
            bull_factors.append(
                f"Fast recovery: {recovery_months_to_restore_spend:.1f} months to restore spend"
            )
        if concentration_ratio < 0.10:
            bull_factors.append(
                f"Low concentration: only {concentration_ratio * 100:.1f}% of net worth"
            )
        if savings_rate.ratio is not None and savings_rate.ratio > 0.20:
            bull_factors.append(
                f"Healthy savings rate: {savings_rate.percent:.1f}%"
            )
        if emergency_fund_status == "Healthy":
            bull_factors.append(
                f"Emergency fund intact: {liquidity_coverage_post:.1f} months"
            )
        if debt_quality_score and debt_quality_score > 80:
            bull_factors.append(f"Healthy debt structure: {debt_quality_score:.0f}/100")

        # Bear factors (reasons to reject)
        if emergency_coverage_post is not None and emergency_coverage_post < 6:
            bear_factors.append(
                f"Low emergency coverage: only {emergency_coverage_post:.1f} months remaining"
            )
        if concentration_ratio > 0.20:
            bear_factors.append(
                f"High concentration: {concentration_ratio * 100:.1f}% of net worth"
            )
        if opportunity_cost_ratio > 1.5:
            bear_factors.append(
                f"High opportunity cost: {expense_currency} {opportunity_cost_10yr:,.0f} in 10 years"
            )
        if emergency_fund_status in ("Low", "Critical"):
            bear_factors.append(
                f"Emergency fund depleted: only {liquidity_coverage_post:.1f} months"
            )
        if (
            recovery_months_to_restore_spend is not None
            and recovery_months_to_restore_spend > 6
        ):
            bear_factors.append(
                f"Slow recovery: {recovery_months_to_restore_spend:.1f} months to restore spend"
            )
        if success_rate_impact and success_rate_impact < -5:
            bear_factors.append(
                f"Increased bankruptcy risk: {abs(success_rate_impact):.1f}% higher"
            )

        # === Overall Recommendation ===
        if status == "Bankrupt":
            recommendation = "Reject"
        elif status == "Critical" or concentration_ratio > 0.50:
            recommendation = "Reject"
        elif (
            status == "Warning"
            or concentration_ratio > 0.20
            or (
                emergency_coverage_post is not None
                and emergency_coverage_post < 6
            )
        ):
            recommendation = "Caution"
        else:
            recommendation = "Approve"

        # === Generate LaTeX Formulas ===
        formulas = {
            "opportunity_cost": (
                f"\\text{{Opportunity Cost}} = P \\times (1 + r)^n = "
                f"{expense_currency}\\,{expense_base:,.0f} \\times (1 + 0.07)^{{10}} = "
                f"{expense_currency}\\,{opportunity_cost_10yr:,.0f}"
            ),
            "concentration_ratio": (
                f"\\text{{Concentration}} = \\frac{{\\text{{Expense}}}}{{\\text{{Net Worth}}}} = "
                f"\\frac{{{expense_currency}\\,{expense_base:,.0f}}}{{{expense_currency}\\,{net_worth:,.0f}}} = "
                f"{concentration_ratio * 100:.1f}\\%"
            ),
        }
        if emergency_coverage_post is not None:
            formulas["emergency_coverage_post"] = (
                f"\\text{{Emergency Coverage}}_{{\\text{{post}}}} = "
                f"\\frac{{\\text{{Liquid Assets}}_{{\\text{{post}}}}}}"
                f"{{\\text{{Avg Monthly Expense}}}} = "
                f"\\frac{{{expense_currency}\\,{liquid_post:,.0f}}}"
                f"{{{expense_currency}\\,{avg_expense:,.0f}}} = "
                f"{emergency_coverage_post:.1f}\\text{{ months}}"
            )
        if recovery_months_to_restore_spend is not None:
            formulas["recovery_months_to_restore_spend"] = (
                f"\\text{{Recovery Months}} = "
                f"\\frac{{\\text{{Candidate Spend}}}}{{\\text{{Avg Monthly Net Flow}}}} = "
                f"\\frac{{{expense_currency}\\,{expense_base:,.0f}}}{{{expense_currency}\\,{avg_net:,.0f}}} = "
                f"{recovery_months_to_restore_spend:.1f}\\text{{ months}}"
            )

        return SpendingRiskAssessment(
            expense_amount=expense_base,
            expense_currency=expense_currency,
            liquid_assets_pre=liquid_pre,
            liquid_assets_post=liquid_post,
            emergency_coverage_pre_months=emergency_coverage_pre,
            emergency_coverage_post_months=emergency_coverage_post,
            emergency_coverage_pre_state=emergency_coverage_pre_state,
            emergency_coverage_post_state=emergency_coverage_post_state,
            net_burn_runway_pre_months=net_burn_runway_pre,
            net_burn_runway_post_months=net_burn_runway_post,
            net_burn_runway_pre_state=net_burn_runway_pre_state,
            net_burn_runway_post_state=net_burn_runway_post_state,
            recovery_months_to_restore_spend=recovery_months_to_restore_spend,
            status=status,
            concentration_ratio=concentration_ratio,
            concentration_risk_level=concentration_risk_level,
            opportunity_cost_10yr=opportunity_cost_10yr,
            opportunity_cost_ratio=opportunity_cost_ratio,
            liquidity_coverage_pre=liquidity_coverage_pre,
            liquidity_coverage_post=liquidity_coverage_post,
            emergency_fund_status=emergency_fund_status,
            net_worth=net_worth,
            savings_rate_ratio=savings_rate.ratio,
            savings_rate_percent=savings_rate.percent,
            debt_quality_score=debt_quality_score,
            success_rate_pre=success_rate_pre,
            success_rate_post=success_rate_post,
            formulas=formulas,
            success_rate_impact=success_rate_impact,
            bull_factors=bull_factors,
            bear_factors=bear_factors,
            recommendation=recommendation,
        )
