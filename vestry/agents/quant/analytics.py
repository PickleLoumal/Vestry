"""
Core analytics helpers for QuantAgent on PostgreSQL ledger.

This module intentionally avoids legacy external ledger dependencies.
"""

from __future__ import annotations

import re
from typing import Any

from vestry.agents.quant.engines.scoring import (
    ScoringEngine,
    calculate_profile_confidence,
    liquidity_score_sigmoid,
    liquidity_tier_from_score,
    normalize_net_worth,
)
from vestry.config import settings
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository

# Default fallback rates (base: HKD).
DEFAULT_RATES = {
    "HKD": 1.0,
    "USD": 7.8,
    "CNY": 1.08,
    "JPY": 0.05,
    "EUR": 8.5,
    "GBP": 9.8,
}


def _generate_diagnosis_tags(
    *,
    net_worth: float,
    operational_net_worth: float,
    liquidity_coverage_months: float,
    debt_quality_score: float,
    mortgage_debt: float,
    total_liabilities: float,
) -> list[str]:
    """
    Generate descriptive diagnosis tags for legacy compatibility.
    """
    tags: list[str] = []
    liquidity_score = liquidity_score_sigmoid(liquidity_coverage_months)
    tags.append(liquidity_tier_from_score(liquidity_score))

    if total_liabilities > 0:
        mortgage_ratio = mortgage_debt / total_liabilities
        if mortgage_ratio >= 0.9:
            tags.append("Mortgage_Dominant")
        elif mortgage_ratio >= 0.7:
            tags.append("Mortgage_Heavy")
        elif mortgage_ratio > 0.3:
            tags.append("Mixed_Debt")
        else:
            tags.append("Consumer_Debt_Heavy")
    else:
        tags.append("Debt_Free")

    if debt_quality_score >= 90:
        tags.append("Healthy_Leverage")
    elif debt_quality_score >= 70:
        tags.append("Moderate_Leverage")
    else:
        tags.append("Risky_Leverage")

    if operational_net_worth > 0 and net_worth < 0:
        tags.append("Positive_Operational")
    elif net_worth > 0:
        tags.append("Asset_Rich")
    elif net_worth < 0 and operational_net_worth < 0:
        tags.append("True_Negative_Worth")

    return tags


def _determine_financial_profile(
    *,
    net_worth: float,
    operational_net_worth: float,
    liquidity_coverage_months: float,
    debt_quality_score: float,
    liquid_assets: float,
    total_assets: float,
) -> dict[str, str | float | bool | list[str]]:
    """
    Determine profile for legacy compatibility.
    """
    liquidity_score = liquidity_score_sigmoid(liquidity_coverage_months)
    debt_health_score = debt_quality_score / 100.0
    net_worth_score = normalize_net_worth(net_worth)

    if (
        net_worth < 0
        and operational_net_worth > 0
        and liquidity_coverage_months > 6
        and debt_quality_score > 70
    ):
        confidence = calculate_profile_confidence(
            {
                "liquidity": liquidity_score,
                "debt_health": debt_health_score,
                "operational": 1.0,
            }
        )
        return {
            "profile_type": "high_income_asset_builder",
            "confidence": round(confidence, 2),
            "key_characteristics": [
                "Negative net worth primarily from mortgage",
                f"Strong operational net worth: {operational_net_worth:,.0f}",
                f"Liquidity coverage: {liquidity_coverage_months:.1f} months",
            ],
            "optimization_focus": [
                "Investment acceleration",
                "Tax-advantaged accounts",
                "Mortgage vs investment arbitrage",
            ],
            "special_routing": True,
            "routing_reason": "positive_operational_with_structured_debt",
        }

    if net_worth > 0 and liquidity_coverage_months > 6:
        confidence = calculate_profile_confidence(
            {
                "liquidity": liquidity_score,
                "net_worth": net_worth_score,
            }
        )
        return {
            "profile_type": "wealth_accumulator",
            "confidence": round(confidence, 2),
            "key_characteristics": [
                f"Positive net worth: {net_worth:,.0f}",
                f"Healthy liquidity: {liquidity_coverage_months:.1f} months",
            ],
            "optimization_focus": [
                "Asset allocation optimization",
                "Tax efficiency",
                "Long-term growth",
            ],
            "special_routing": False,
            "routing_reason": "standard_wealth_management",
        }

    if liquidity_coverage_months < 6:
        confidence = calculate_profile_confidence(
            {
                "liquidity_deficit": 1.0 - liquidity_score,
            }
        )
        return {
            "profile_type": "cash_flow_optimizer",
            "confidence": round(confidence, 2),
            "key_characteristics": [
                f"Limited liquidity: {liquidity_coverage_months:.1f} months",
                "Needs emergency fund building",
            ],
            "optimization_focus": [
                "Emergency fund building",
                "Expense reduction",
                "Income diversification",
            ],
            "special_routing": True,
            "routing_reason": "liquidity_improvement_needed",
        }

    if debt_quality_score < 70 and net_worth < 0:
        confidence = calculate_profile_confidence(
            {
                "debt_concern": 1.0 - debt_health_score,
            }
        )
        return {
            "profile_type": "debt_manager",
            "confidence": round(confidence, 2),
            "key_characteristics": [
                f"Debt quality concerns: {debt_quality_score:.0f}%",
                "High proportion of consumer debt",
            ],
            "optimization_focus": [
                "Debt consolidation",
                "High-interest debt payoff",
                "Credit improvement",
            ],
            "special_routing": True,
            "routing_reason": "debt_restructuring_needed",
        }

    confidence = calculate_profile_confidence(
        {
            "liquidity": liquidity_score,
            "debt_health": debt_health_score,
            "net_worth": max(0.3, net_worth_score),
        }
    )
    _ = liquid_assets / total_assets if total_assets > 0 else 0.0
    return {
        "profile_type": "balanced_financials",
        "confidence": round(confidence, 2),
        "key_characteristics": [
            f"Net worth: {net_worth:,.0f}",
            f"Liquidity: {liquidity_coverage_months:.1f} months",
        ],
        "optimization_focus": [
            "Continue current trajectory",
            "Optimize where possible",
        ],
        "special_routing": False,
        "routing_reason": "standard_analysis",
    }


async def detect_primary_currency(
    fallback_currency: str = "HKD",
    rates: dict[str, float] = DEFAULT_RATES,  # kept for compatibility
) -> str:
    """
    Detect base currency from ledger analytics summary.
    """
    _ = rates
    try:
        repo = LedgerAnalyticsRepository()
        summary = await repo.get_balance_summary(include_breakdown=False)
        currency = summary.get("currency")
        if isinstance(currency, str) and currency.strip():
            return currency.strip().upper()
    except Exception:
        pass
    return fallback_currency


def _amount_to_float_base(value: Any, rates: dict[str, float] = DEFAULT_RATES, base_currency: str = "HKD") -> float:
    """
    Best-effort converter preserved for backward compatibility.
    """
    _ = rates, base_currency
    try:
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value)
        match = re.search(r"[-+]?[0-9]*\.?[0-9]+", text)
        if match:
            return float(match.group(0))
    except Exception:
        pass
    return 0.0


def query_expenses(entries, options_map, rates: dict[str, float] = DEFAULT_RATES, base_currency: str = "HKD") -> list[tuple[str, str]]:
    """
    Deprecated sync helper retained for import compatibility.
    """
    _ = entries, options_map, rates, base_currency
    return []


def query_income(entries, options_map, rates: dict[str, float] = DEFAULT_RATES, base_currency: str = "HKD") -> list[tuple[str, str]]:
    """
    Deprecated sync helper retained for import compatibility.
    """
    _ = entries, options_map, rates, base_currency
    return []


def monthly_cash_flow(
    entries,
    options_map,
    months: int = 12,
    rates: dict[str, float] = DEFAULT_RATES,
    base_currency: str = "HKD",
) -> list[dict[str, float]]:
    """
    Deprecated sync helper retained for import compatibility.
    """
    _ = entries, options_map, months, rates, base_currency
    return []


def sum_assets(entries, options_map, rates: dict[str, float] = DEFAULT_RATES, base_currency: str = "HKD") -> float:
    _ = entries, options_map, rates, base_currency
    return 0.0


def calculate_burn_stats(burn_series: list[float]) -> dict[str, float | str]:
    return ScoringEngine.calculate_burn_stats(burn_series)


def detect_monthly_anomalies(cash_flow: list[dict[str, float]]) -> list[dict[str, str | float]]:
    if not cash_flow:
        return []
    expenses = [cf.get("expense", 0.0) for cf in cash_flow]
    periods = [cf.get("period", f"month_{i}") for i, cf in enumerate(cash_flow)]
    raw_anomalies = ScoringEngine.detect_anomalies(
        values=expenses,
        z_threshold=2.5,
        labels=periods,
    )
    return [
        {
            "period": a["label"],
            "expense": a["value"],
            "zscore": a["zscore"],
        }
        for a in raw_anomalies
    ]


def detect_duplicate_transactions(
    entries: list[Any],
    rates: dict[str, float] = DEFAULT_RATES,
    base_currency: str = "HKD",
) -> list[dict[str, str | float | None]]:
    """
    Deprecated duplicate detector retained as a no-op.
    """
    _ = entries, rates, base_currency
    return []


async def query_net_worth(
    entries,
    options_map,
    rates: dict[str, float] = DEFAULT_RATES,
    avg_monthly_expense: float = 0.0,
    base_currency: str | None = None,
) -> dict[str, Any]:
    _ = entries, options_map, rates, base_currency
    repo = LedgerAnalyticsRepository()
    return await repo.get_net_worth(avg_monthly_expense=avg_monthly_expense)


async def query_liquid_assets(
    entries,
    options_map,
    rates: dict[str, float] = DEFAULT_RATES,
    base_currency: str | None = None,
) -> dict[str, float]:
    _ = entries, options_map, rates, base_currency
    repo = LedgerAnalyticsRepository()
    net_worth = await repo.get_net_worth(avg_monthly_expense=0.0)
    financial_structure = net_worth.get("financial_structure", {})
    liquid_assets = float(financial_structure.get("liquid_assets", 0.0))
    total_assets = float(net_worth.get("total_assets", 0.0))
    return {
        "liquid_assets": liquid_assets,
        "illiquid_assets": max(0.0, total_assets - liquid_assets),
        "total_assets": total_assets,
        "base_currency": str(net_worth.get("base_currency", settings.default_base_currency)),
    }


async def get_financial_snapshot(
    months: int = 12,
    rates: dict[str, float] = DEFAULT_RATES,
) -> dict[str, float | dict | list]:
    _ = rates
    repo = LedgerAnalyticsRepository()
    cash_flow_list = await repo.get_monthly_cashflow(months=months)

    if cash_flow_list:
        avg_expense = sum(cf.get("expense", 0.0) for cf in cash_flow_list) / len(cash_flow_list)
        avg_income = sum(cf.get("income", 0.0) for cf in cash_flow_list) / len(cash_flow_list)
        avg_net = avg_income - avg_expense
    else:
        avg_expense = 0.0
        avg_income = 0.0
        avg_net = 0.0

    net_worth_data = await repo.get_net_worth(avg_monthly_expense=avg_expense)
    financial_structure = net_worth_data.get("financial_structure", {})
    liquid_assets = float(financial_structure.get("liquid_assets", 0.0))
    if liquid_assets == 0:
        liquid_assets = float(net_worth_data.get("total_assets", 0.0))

    base_currency = str(net_worth_data.get("base_currency", settings.default_base_currency))
    return {
        "net_worth_data": net_worth_data,
        "cash_flow": cash_flow_list,
        "avg_income": avg_income,
        "avg_expense": avg_expense,
        "avg_net": avg_net,
        "liquid_assets": liquid_assets,
        "base_currency": base_currency,
    }


def calculate_rebalancing(
    assets_breakdown: list[dict[str, str | float]],
    total_assets: float,
) -> dict[str, float | list[dict[str, str | float]]]:
    _ = total_assets

    def classify_account(name: str) -> str:
        name_lower = name.lower()
        if any(kw in name_lower for kw in ["credit", "amex", "visa", "mastercard", "card"]):
            return "exclude"
        if any(kw in name_lower for kw in ["wallet", "checking", "current"]):
            return "cash"
        if any(kw in name_lower for kw in ["brokerage", "ibkr", "stock", "etf", "fund"]):
            return "stocks"
        if any(kw in name_lower for kw in ["mpf", "retirement", "401k", "ira", "pension"]):
            return "retirement"
        if any(kw in name_lower for kw in ["btc", "crypto", "ledger", "bitcoin", "eth"]):
            return "crypto"
        if any(kw in name_lower for kw in ["deposit", "savings", "td"]):
            return "fixed_income"
        return "other"

    target_allocation = {
        "stocks": 0.50,
        "retirement": 0.25,
        "crypto": 0.10,
        "fixed_income": 0.15,
        "other": 0.00,
    }

    investment_accounts: list[dict[str, Any]] = []
    investment_total = 0.0
    for asset in assets_breakdown:
        name = str(asset["name"])
        category = classify_account(name)
        if category in {"stocks", "retirement", "crypto", "fixed_income"}:
            value = float(asset["value"])
            investment_accounts.append({"name": name, "value": value, "category": category})
            investment_total += value

    if investment_total == 0:
        return {"targets": [], "total_rebalance_amount": 0.0}

    targets: list[dict[str, str | float]] = []
    total_rebalance_amount = 0.0
    drift_threshold = 0.05
    for acc in investment_accounts:
        name = acc["name"]
        category = acc["category"]
        current_val = float(acc["value"])
        current_alloc = current_val / investment_total
        desired_alloc = target_allocation.get(category, 0.0)
        drift = current_alloc - desired_alloc

        action = "Hold"
        amount = 0.0
        if drift > drift_threshold:
            action = "Sell"
            amount = drift * investment_total
        elif drift < -drift_threshold:
            action = "Buy"
            amount = abs(drift) * investment_total

        total_rebalance_amount += amount
        targets.append(
            {
                "asset_class": name,
                "current_allocation": round(current_alloc, 4),
                "target_allocation": desired_alloc,
                "drift": round(drift, 4),
                "action": action,
                "amount": round(amount, 2),
            }
        )

    targets.sort(key=lambda x: abs(float(x["drift"])), reverse=True)
    return {
        "targets": targets,
        "total_rebalance_amount": round(total_rebalance_amount, 2),
    }
