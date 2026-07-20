"""
Simple simulation utilities for QuantAgent.

██████╗ ███████╗██████╗ ██████╗ ███████╗ ██████╗ █████╗ ████████╗███████╗██████╗
██╔══██╗██╔════╝██╔══██╗██╔══██╗██╔════╝██╔════╝██╔══██╗╚══██╔══╝██╔════╝██╔══██╗
██║  ██║█████╗  ██████╔╝██████╔╝█████╗  ██║     ███████║   ██║   █████╗  ██║  ██║
██║  ██║██╔══╝  ██╔═══╝ ██╔══██╗██╔══╝  ██║     ██╔══██║   ██║   ██╔══╝  ██║  ██║
██████╔╝███████╗██║     ██║  ██║███████╗╚██████╗██║  ██║   ██║   ███████╗██████╔╝
╚═════╝ ╚══════╝╚═╝     ╚═╝  ╚═╝╚══════╝ ╚═════╝╚═╝  ╚═╝   ╚═╝   ╚══════╝╚═════╝

THIS MODULE IS DEPRECATED - DO NOT USE FOR NEW CODE.

All functionality has been migrated to professional financial engines:
  vestry/agents/quant/engines/

Migration path:
┌─────────────────────────────┬─────────────────────────────────────────────────┐
│ Old Function                │ New Engine Method                               │
├─────────────────────────────┼─────────────────────────────────────────────────┤
│ simulate_runway()           │ CashFlowEngine.project_runway()                 │
│ simulate_shock()            │ CashFlowEngine.simulate_life_event()            │
│ run_monte_carlo()           │ CashFlowEngine.calculate_bankruptcy_probability()│
│ simulate_discrete_expense() │ CashFlowEngine.simulate_life_event()            │
└─────────────────────────────┴─────────────────────────────────────────────────┘

Why engines are better:
- CashFlowEngine uses Cashflower (actuarial-grade DAG-based modeling)
- RiskModelEngine uses Riskfolio-Lib (professional CVaR/VaR calculations)
- ScoringEngine uses scipy (statistical z-scores, geometric mean)

This module is kept ONLY for backward compatibility.
It will be REMOVED in a future version.
"""

from __future__ import annotations

import warnings
from typing import Any

import numpy as np

# Emit deprecation warning on import
warnings.warn(
    "vestry.agents.quant.simulations is deprecated. "
    "Use vestry.agents.quant.engines.CashFlowEngine instead.",
    DeprecationWarning,
    stacklevel=2,
)


def simulate_runway(
    current_cash: float,
    monthly_burn: float,
    monthly_expense: float = 0.0,
    monthly_income: float = 0.0,
) -> dict[str, Any]:
    """
    Simulate how many months cash can last.

    Args:
        current_cash: Current cash balance
        monthly_burn: Average monthly burn (negative cash flow)
        monthly_expense: Average monthly expense
        monthly_income: Average monthly income

    Returns:
        Dictionary with months, status, and additional metrics
    """
    # If we have positive cash flow (income > expense), runway is theoretically infinite
    net_flow = monthly_income - monthly_expense

    if net_flow >= 0:
        # Positive cash flow: calculate how long until we run out if income stops
        # Return "emergency runway" (months_without_income) as primary value for practical use
        if monthly_expense > 0:
            months_without_income = current_cash / monthly_expense
            return {
                "months": round(
                    months_without_income, 1
                ),  # Practical: how long if income stops
                "status": "Safe",
                "net_flow": round(net_flow, 2),
                "scenario": "positive_cash_flow",
                "months_without_income": round(months_without_income, 1),
                "theoretical_runway": 9999.0,  # Theoretical: infinite if income continues
            }
        else:
            return {
                "months": 9999.0,
                "status": "Infinite",
                "net_flow": round(net_flow, 2),
                "scenario": "no_expenses",
                "theoretical_runway": 9999.0,
            }
    else:
        # Negative cash flow: burning cash
        burn_amt = abs(net_flow)  # Use actual net flow gap as burn
        if burn_amt > 0:
            # Only calculate if cash is positive
            if current_cash > 0:
                months = current_cash / burn_amt
                status = (
                    "Critical" if months < 3 else ("Warning" if months < 6 else "Safe")
                )
            else:
                months = 0.0
                status = "Debt"

            return {
                "months": round(months, 1),
                "status": status,
                "net_flow": round(net_flow, 2),
                "scenario": "burning_cash",
            }
        else:
            return {
                "months": 9999.0,
                "status": "Unknown",
                "net_flow": round(net_flow, 2),
                "scenario": "unknown",
            }


def simulate_shock(
    monthly_income: float,
    monthly_expense: float,
    income_drop_pct: float = 0.1,
    expense_increase_pct: float = 0.1,
) -> dict[str, float]:
    """
    Apply shock scenario: income down, expenses up.

    Args:
        monthly_income: Average monthly income
        monthly_expense: Average monthly expense
        income_drop_pct: Percentage income drop (0-1)
        expense_increase_pct: Percentage expense increase (0-1)

    Returns:
        Dictionary with baseline and shock scenario metrics
    """
    baseline_net = monthly_income - monthly_expense

    shock_income = monthly_income * (1 - income_drop_pct)
    shock_expense = monthly_expense * (1 + expense_increase_pct)
    shock_net = shock_income - shock_expense
    shock_burn = max(-shock_net, 0.0)  # Positive if burning cash

    return {
        "baseline_income": round(monthly_income, 2),
        "baseline_expense": round(monthly_expense, 2),
        "baseline_net": round(baseline_net, 2),
        "shock_income": round(shock_income, 2),
        "shock_expense": round(shock_expense, 2),
        "shock_net": round(shock_net, 2),
        "shock_burn": round(shock_burn, 2),
        "income_drop_pct": income_drop_pct,
        "expense_increase_pct": expense_increase_pct,
    }


def simulate_discrete_expense(
    current_liquid_assets: float,
    monthly_burn: float,
    expense_amount: float,
    expense_currency: str,
    reporting_currency: str,
    fx_rate: float = 1.0,
    safety_margin_pct: float = 0.05,
    monthly_expense: float = 0.0,
) -> dict[str, Any]:
    """
    Simulate a one-off (discrete) expense impact on liquidity and runway.
    Includes FX buffer logic.

    Args:
        current_liquid_assets: Net liquid assets (cash + liquid investments)
        monthly_burn: Average monthly burn rate (positive number). If 0 (saving), use avg_expense as proxy.
        expense_amount: The one-off expense amount in original currency.
        fx_rate: Exchange rate to Base Currency (e.g. JPY/HKD).
        safety_margin_pct: Buffer for FX volatility or underestimation (default 5%).
        monthly_expense: Average monthly expense (used for emergency runway if income stops).
    """
    # 1. Calculate Total Cost with Safety Margin
    base_cost = expense_amount * fx_rate
    buffered_cost = base_cost * (1 + safety_margin_pct)

    # 2. Pre-Expense State - use monthly_expense for emergency runway if no burn
    effective_burn = monthly_burn if monthly_burn > 0 else monthly_expense
    runway_pre = (
        current_liquid_assets / effective_burn if effective_burn > 0 else 9999.0
    )
    theoretical_runway_pre = 9999.0 if monthly_burn <= 0 else runway_pre

    # 3. Post-Expense State
    liquid_post = current_liquid_assets - buffered_cost
    runway_post = 9999.0
    theoretical_runway_post = 9999.0

    status = "Safe"

    if liquid_post <= 0:
        runway_post = 0.0
        theoretical_runway_post = 0.0
        status = "Bankrupt"
    elif effective_burn > 0:
        runway_post = liquid_post / effective_burn
        theoretical_runway_post = 9999.0 if monthly_burn <= 0 else runway_post

        # Status Logic based on 6-month safety line
        if runway_post < 3:
            status = "Critical"
        elif runway_post < 6:
            status = "Warning"
        else:
            status = "Safe"

    return {
        "expense_original": expense_amount,
        "expense_currency": expense_currency,
        "reporting_currency": reporting_currency,
        "fx_rate_used": fx_rate,
        "expense_reporting_amount": round(base_cost, 2),
        "expense_buffered_reporting_amount": round(buffered_cost, 2),
        "expense_base_hkd": round(base_cost, 2),
        "expense_buffered_hkd": round(buffered_cost, 2),
        "safety_margin_pct": safety_margin_pct,
        "liquid_assets_pre": round(current_liquid_assets, 2),
        "liquid_assets_post": round(liquid_post, 2),
        "runway_pre_months": round(runway_pre, 1) if runway_pre < 9999.0 else "Inf",
        "runway_post_months": round(runway_post, 1) if runway_post < 9999.0 else "Inf",
        "theoretical_runway": theoretical_runway_pre,  # For frontend toggle
        "status": status,
    }


def run_monte_carlo(
    current_net_worth: float,
    monthly_net_flow: float,
    iterations: int = 1000,
    years: int = 10,
    risk_volatility: float = 0.15,  # 15% annual volatility
    expected_return: float = 0.07,  # 7% annual return
) -> dict[str, Any]:
    """
    Run a simple Monte Carlo simulation for net worth projection.

    Args:
        current_net_worth: Starting capital
        monthly_net_flow: Monthly savings (or burn if negative) added to portfolio
        iterations: Number of simulation runs
        years: Projection horizon
        risk_volatility: Annual standard deviation of returns
        expected_return: Annual expected mean return

    Returns:
        Dictionary with simulation stats and path percentiles
    """
    # Annualize contributions
    annual_contribution = monthly_net_flow * 12

    # Store end values for each iteration
    end_values = []

    # Store yearly paths for percentiles: paths[year][iteration]
    # Initialize with current net worth
    paths = np.zeros((iterations, years + 1))
    paths[:, 0] = current_net_worth

    for i in range(iterations):
        balance = current_net_worth
        for year in range(1, years + 1):
            # Random return for this year (log-normal distribution approximation)
            # r = mu - 0.5*sigma^2 + sigma*Z
            # Z ~ N(0,1)
            shock = np.random.normal(0, 1)
            annual_return = (
                expected_return - 0.5 * (risk_volatility**2) + risk_volatility * shock
            )

            # Apply return
            balance = balance * (1 + annual_return) + annual_contribution

            # Prevent negative wealth for simplicity in log context (optional, but realistic bankruptcy)
            # balance = max(balance, 0)

            paths[i, year] = balance

        end_values.append(balance)

    # Calculate stats
    end_values_arr = np.array(end_values)
    median_outcome = np.median(end_values_arr)

    # Success rate: probability of having more than 0 (or some target)
    # Here we define success as "Ending Wealth > Starting Wealth" or just "Not Bankrupt"
    # Let's use "Not Bankrupt" (>0)
    success_rate = np.sum(end_values_arr > 0) / iterations

    # Confidence Interval (95%)
    ci_low = np.percentile(end_values_arr, 2.5)
    ci_high = np.percentile(end_values_arr, 97.5)

    # Percentile Paths for Charting (P10, P50, P90)
    simulated_paths = []
    for year in range(1, years + 1):
        year_values = paths[:, year]
        simulated_paths.append(
            {
                "year": year,
                "p10": np.percentile(year_values, 10),
                "p50": np.percentile(year_values, 50),
                "p90": np.percentile(year_values, 90),
            }
        )

    return {
        "iterations": iterations,
        "confidence_interval_95": (round(ci_low, 2), round(ci_high, 2)),
        "median_outcome": round(median_outcome, 2),
        "success_rate": round(success_rate, 2),
        "simulated_paths": simulated_paths,
    }
