"""
QuantAgent orchestration: hydrate ledger -> analyze -> simulate -> report.
Includes logic fixes for empty data and multi-currency normalization.
"""
from __future__ import annotations

from typing import Any

from vestry.agents.quant.analytics import (
    DEFAULT_RATES,
    calculate_burn_stats,
    calculate_rebalancing,
    detect_duplicate_transactions,
    detect_monthly_anomalies,
    monthly_cash_flow,
    query_expenses,
    query_income,
    query_liquid_assets,
    query_net_worth,
    sum_assets,
)
from vestry.agents.quant.loader import hydrate_ledger
from vestry.agents.quant.reports import build_report
from vestry.agents.quant.simulations import (
    run_monte_carlo,
    simulate_discrete_expense,
    simulate_runway,
    simulate_shock,
)


class QuantAgent:
    def __init__(self, limit: int = 1000, max_pages: int = 50):
        self.limit = limit
        self.max_pages = max_pages

    async def perform_deep_scan(
        self,
        cash_flow_series: list[float] | None = None,
        current_cash: float = 0.0,
        cash_flow_months: int = 12,
        shock_income_drop_pct: float = 0.2,
        shock_expense_increase_pct: float = 0.15,
        fx_rates: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """
        Execute a full scan with currency normalization.
        """
        # Use provided rates or fall back to defaults
        rates = fx_rates or DEFAULT_RATES

        # 1. Hydrate
        entries, options_map, tx_count = await hydrate_ledger(self.limit, self.max_pages)

        # 2. Analyze (Pass rates for normalization)
        expenses = query_expenses(entries, options_map, rates=rates)
        incomes = query_income(entries, options_map, rates=rates)
        cash_flow = monthly_cash_flow(entries, options_map, months=cash_flow_months, rates=rates)

        # 3. Safe Averages (Fixing Division by Zero)
        count = len(cash_flow)
        if count > 0:
            avg_income = sum(cf["income"] for cf in cash_flow) / count
            avg_expense = sum(cf["expense"] for cf in cash_flow) / count
        else:
            avg_income = 0.0
            avg_expense = 0.0
        
        avg_net = avg_income - avg_expense

        # 4. Burn Logic
        # Treat negative net as burn. If we saved money (net > 0), burn contribution is 0.
        burn_series = [max(-cf["net"], 0.0) for cf in cash_flow]
        
        if cash_flow_series:
            burn_series = [float(x) for x in cash_flow_series]
            
        burn_stats = calculate_burn_stats(burn_series)
        
        # --- Net Worth (Moved Up for Runway Calc) ---
        net_worth = await query_net_worth(entries, options_map, rates=rates)

        # 5. Assets & Runway
        # Use Total Assets (Liquid) as proxy for cash buffer
        derived_cash = net_worth.get("total_assets", 0.0)
        cash_for_runway = current_cash if current_cash else derived_cash
        
        # Use actual average burn (expense > income) for projection
        current_burn = abs(avg_net) if avg_net < 0 else 0.0

        runway = simulate_runway(
            current_cash=cash_for_runway,
            monthly_burn=current_burn,
            monthly_expense=avg_expense,
            monthly_income=avg_income,
        )
        
        shock_case = simulate_shock(
            monthly_income=avg_income,
            monthly_expense=avg_expense,
            income_drop_pct=shock_income_drop_pct,
            expense_increase_pct=shock_expense_increase_pct,
        )
        
        anomalies = {
            "monthly_expense_spikes": detect_monthly_anomalies(cash_flow),
            "duplicate_transactions": detect_duplicate_transactions(entries, rates=rates),
        }

        # --- Rebalancing & Monte Carlo ---
        rebalancing = calculate_rebalancing(
            assets_breakdown=net_worth["assets_breakdown"],
            total_assets=net_worth["total_assets"]
        )
        
        # Monte Carlo: Simulate Growth of Investable Assets
        # Use Total Assets as starting point to show portfolio growth potential.
        # Using Net Worth (which is negative due to mortgage) would result in 0% success rate.
        monte_carlo = run_monte_carlo(
            current_net_worth=net_worth["total_assets"], 
            monthly_net_flow=avg_net
        )

        return build_report(
            expenses=expenses,
            incomes=incomes,
            cash_flow=cash_flow,
            burn_stats=burn_stats,
            runway=runway,
            shock_case=shock_case,
            anomalies=anomalies,
            tx_count=tx_count,
            net_worth=net_worth,
            rebalancing=rebalancing,
            monte_carlo=monte_carlo,
        )

    async def simulate_spending_plan(
        self,
        expense_amount: float,
        expense_currency: str = "HKD",
        fx_rate: float = 1.0,
        safety_margin_pct: float = 0.05,
    ) -> dict[str, Any]:
        """
        Simulate a specific spending plan (discrete event) with rigorous liquidity checks.
        """
        # 1. Hydrate
        entries, options_map, _ = await hydrate_ledger(self.limit, self.max_pages)

        # 2. Get Liquid Assets (Strict)
        liquid_data = await query_liquid_assets(entries, options_map)
        liquid_assets = liquid_data["liquid_assets"]
        
        # 3. Get Burn Rate Context
        cash_flow = monthly_cash_flow(entries, options_map, months=12)
        if cash_flow:
            avg_expense = sum(cf["expense"] for cf in cash_flow) / len(cash_flow)
            avg_income = sum(cf["income"] for cf in cash_flow) / len(cash_flow)
            avg_net = avg_income - avg_expense
        else:
            avg_expense = 0.0
            avg_income = 0.0
            avg_net = 0.0
            
        # Survival Burn: "If income stops, how long do I last?"
        survival_burn = avg_expense
        
        # 4. Run Simulation
        simulation = simulate_discrete_expense(
            current_liquid_assets=liquid_assets,
            monthly_burn=survival_burn,
            expense_amount=expense_amount,
            expense_currency=expense_currency,
            fx_rate=fx_rate,
            safety_margin_pct=safety_margin_pct
        )
        
        return {
            "simulation": simulation,
            "metrics": {
                "liquid_assets_breakdown": liquid_data,
                "avg_monthly_income": avg_income,
                "avg_monthly_expense": avg_expense,
                "avg_monthly_net_flow": avg_net
            }
        }