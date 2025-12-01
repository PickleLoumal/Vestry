"""
Simple simulation utilities for QuantAgent.
"""
from __future__ import annotations

from typing import Any, Dict, List
import numpy as np


def simulate_runway(
    current_cash: float,
    monthly_burn: float,
    monthly_expense: float = 0.0,
    monthly_income: float = 0.0,
) -> Dict[str, Any]:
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
        if monthly_expense > 0:
            months_without_income = current_cash / monthly_expense
            status = "Healthy" if months_without_income >= 12 else ("Safe" if months_without_income >= 6 else "Warning")
            return {
                "months": round(months_without_income, 1),
                "status": status,
                "net_flow": round(net_flow, 2),
                "scenario": "months_without_income",
            }
        else:
            return {
                "months": float("inf"),
                "status": "Infinite",
                "net_flow": round(net_flow, 2),
                "scenario": "no_expenses",
            }
    else:
        # Negative cash flow: burning cash
        if monthly_burn > 0:
            months = current_cash / monthly_burn
            status = "Critical" if months < 3 else ("Warning" if months < 6 else "Safe")
            return {
                "months": round(months, 1),
                "status": status,
                "net_flow": round(net_flow, 2),
                "scenario": "burning_cash",
            }
        else:
            return {
                "months": float("inf"),
                "status": "Unknown",
                "net_flow": round(net_flow, 2),
                "scenario": "unknown",
            }


def simulate_shock(
    monthly_income: float,
    monthly_expense: float,
    income_drop_pct: float = 0.1,
    expense_increase_pct: float = 0.1,
) -> Dict[str, float]:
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


def run_monte_carlo(
    current_net_worth: float,
    monthly_net_flow: float,
    iterations: int = 1000,
    years: int = 10,
    risk_volatility: float = 0.15, # 15% annual volatility
    expected_return: float = 0.07 # 7% annual return
) -> Dict[str, Any]:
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
            annual_return = expected_return - 0.5 * (risk_volatility ** 2) + risk_volatility * shock
            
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
        simulated_paths.append({
            "year": year,
            "p10": np.percentile(year_values, 10),
            "p50": np.percentile(year_values, 50),
            "p90": np.percentile(year_values, 90)
        })
        
    return {
        "iterations": iterations,
        "confidence_interval_95": (round(ci_low, 2), round(ci_high, 2)),
        "median_outcome": round(median_outcome, 2),
        "success_rate": round(success_rate, 2),
        "simulated_paths": simulated_paths
    }
