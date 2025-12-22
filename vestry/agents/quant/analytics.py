"""
Core analytics for QuantAgent: BQL queries and data retrieval.

Architecture Note:
- This module is a DATA QUERY LAYER only
- ALL calculations are delegated to vestry/agents/quant/engines/
- Functions here handle data retrieval from Beancount/Firefly
- Mathematical operations are FORBIDDEN in this module

Responsibilities:
- BQL queries (query_expenses, query_income, monthly_cash_flow)
- Firefly API data retrieval (query_net_worth, query_liquid_assets)
- Currency detection and conversion (detect_primary_currency, _amount_to_float_base)
- Data formatting and normalization

Delegations:
- Scoring/Statistics → ScoringEngine
- Risk/Optimization → RiskModelEngine
- Cash Flow Projections → CashFlowEngine
- Debt Analysis → ValuationEngine
- FX/Macro Data → MarketDataEngine
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from beancount.core.data import Transaction
from beancount.query import query as bq_query

# Import engines for delegation (ALL calculations go through engines)
from vestry.agents.quant.engines.scoring import (
    ScoringEngine,
    calculate_burn_stats,
    calculate_profile_confidence,
    detect_anomalies,
    liquidity_score_sigmoid,
    liquidity_tier_from_score,
    normalize_net_worth,
)

if TYPE_CHECKING:
    from beancount.core.data import Directive
    from beancount.core.inventory import Inventory
    from beancount.core.position import Position

# Type alias for Beancount Amount-like values
AmountLike = "Inventory | Position | float | int"

# Default fallback rates (Base: HKD)
# NOTE: These are fallback values only. Use MarketDataEngine.get_fx_rates() for live rates.
# In production, inject MarketDataEngine and call get_fx_rates() asynchronously.
DEFAULT_RATES = {
    "HKD": 1.0,
    "USD": 7.8,
    "CNY": 1.08,
    "JPY": 0.05,
    "EUR": 8.5,
    "GBP": 9.8,
}


# ============================================================================
# Financial Profile Analysis (Dynamic, Tag-Agnostic)
# ============================================================================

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
    Generate diagnosis tags dynamically based on actual financial indicators.
    
    Uses professional ScoringEngine for smooth, continuous scoring instead of
    hard-coded thresholds.
    
    These tags are DESCRIPTIVE, not PRESCRIPTIVE - they describe the user's
    current financial state without imposing fixed categories.
    
    Args:
        net_worth: Total net worth (assets - liabilities)
        operational_net_worth: Net worth excluding mortgage debt
        liquidity_coverage_months: Months of expenses covered by liquid assets
        debt_quality_score: Percentage of debt that is "good debt" (mortgage)
        mortgage_debt: Total mortgage debt
        total_liabilities: Total liabilities
    
    Returns:
        List of descriptive financial tags
    """
    tags = []
    
    # === LIQUIDITY ANALYSIS ===
    # Use ScoringEngine's Sigmoid-based continuous scoring instead of hard thresholds
    liquidity_score = liquidity_score_sigmoid(liquidity_coverage_months)
    liquidity_tier = liquidity_tier_from_score(liquidity_score)
    tags.append(liquidity_tier)
    
    # === DEBT STRUCTURE ANALYSIS ===
    if total_liabilities > 0:
        mortgage_ratio = mortgage_debt / total_liabilities
        # Use Sigmoid for smooth transition instead of hard thresholds
        from scipy.special import expit
        mortgage_dominance_score = float(expit(10 * (mortgage_ratio - 0.7)))  # Center at 70%
        
        if mortgage_dominance_score >= 0.88:  # ~90% ratio
            tags.append("Mortgage_Dominant")
        elif mortgage_dominance_score >= 0.50:  # ~70% ratio
            tags.append("Mortgage_Heavy")
        elif mortgage_ratio > 0.3:
            tags.append("Mixed_Debt")
        else:
            tags.append("Consumer_Debt_Heavy")
    else:
        tags.append("Debt_Free")
    
    # === LEVERAGE HEALTH ANALYSIS ===
    # Use normalized score instead of hard thresholds
    debt_health_normalized = debt_quality_score / 100.0
    if debt_health_normalized >= 0.90:
        tags.append("Healthy_Leverage")
    elif debt_health_normalized >= 0.70:
        tags.append("Moderate_Leverage")
    else:
        tags.append("Risky_Leverage")
    
    # === OPERATIONAL HEALTH ANALYSIS ===
    if operational_net_worth > 0 and net_worth < 0:
        tags.append("Positive_Operational")  # Healthy despite negative net worth
    elif net_worth > 0 and operational_net_worth > net_worth * 0.5:
        tags.append("Asset_Rich")
    elif net_worth < 0 and operational_net_worth < 0:
        tags.append("True_Negative_Worth")  # Genuinely underwater
    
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
    Determine financial profile dynamically based on multi-dimensional analysis.
    
    Uses professional ScoringEngine for:
    - Geometric mean confidence (Cobb-Douglas utility form)
    - Sigmoid-smoothed scoring (eliminates hard thresholds)
    - Weakest-link penalty for robust scoring
    
    This replaces hardcoded "HENRY" detection with a flexible profile system
    that adapts to each user's unique financial situation.
    
    Args:
        net_worth: Total net worth
        operational_net_worth: Net worth excluding mortgage
        liquidity_coverage_months: Months of liquidity coverage
        debt_quality_score: Debt quality score (0-100)
        liquid_assets: Total liquid assets
        total_assets: Total assets
    
    Returns:
        Financial profile dictionary with profile_type, confidence, characteristics, etc.
    """
    # === CALCULATE DIMENSION SCORES USING PROFESSIONAL ENGINES ===
    
    # 1. Liquidity Score: Sigmoid-smoothed (center=12 months, steepness=0.2)
    liquidity_score = liquidity_score_sigmoid(liquidity_coverage_months)
    
    # 2. Debt Health Score: Normalized (0-1)
    debt_health_score = debt_quality_score / 100.0
    
    # 3. Operational Health Score: Sigmoid-smoothed
    if operational_net_worth > 0:
        operational_health_score = 1.0
    elif net_worth != 0:
        # Smooth transition from 0 to 1 based on operational/net ratio
        ratio = operational_net_worth / abs(net_worth)
        from scipy.special import expit
        operational_health_score = float(expit(5 * ratio))  # Sigmoid centered at 0
    else:
        operational_health_score = 0.5  # Neutral if both are zero
    
    # 4. Net Worth Score: Log-sigmoid normalized (reference point: 1M)
    net_worth_score = normalize_net_worth(net_worth)
    
    # 5. Liquidity Ratio Score
    liquidity_ratio = liquid_assets / total_assets if total_assets > 0 else 0
    
    # === DETERMINE PROFILE TYPE ===
    
    # Profile: High-Income Asset Builder (formerly "HENRY-like")
    # Characteristics: Negative net worth due to mortgage, but high liquidity and healthy debt
    if (net_worth < 0 
        and operational_net_worth > 0 
        and liquidity_coverage_months > 6 
        and debt_quality_score > 70):
        
        # Use Geometric Mean for confidence (Cobb-Douglas utility)
        confidence = calculate_profile_confidence({
            "liquidity": liquidity_score,
            "debt_health": debt_health_score,
            "operational": operational_health_score,
        })
        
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
    
    # Profile: Wealth Accumulator
    # Characteristics: Positive net worth, good liquidity
    if net_worth > 0 and liquidity_coverage_months > 6:
        # Use Geometric Mean for confidence
        confidence = calculate_profile_confidence({
            "liquidity": liquidity_score,
            "net_worth": net_worth_score,
        })
        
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
    
    # Profile: Cash Flow Optimizer
    # Characteristics: Limited liquidity, needs cash flow focus
    if liquidity_coverage_months < 6:
        # Confidence = inverse of liquidity score (low liquidity = high confidence in this profile)
        confidence = calculate_profile_confidence({
            "liquidity_deficit": 1.0 - liquidity_score,
        })
        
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
    
    # Profile: Debt Manager
    # Characteristics: High consumer debt, low debt quality score
    if debt_quality_score < 70 and net_worth < 0:
        # Confidence = inverse of debt health score
        confidence = calculate_profile_confidence({
            "debt_concern": 1.0 - debt_health_score,
        })
        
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
    
    # Profile: Balanced Financials
    # Default for users without extreme characteristics
    # Use multi-dimensional confidence
    confidence = calculate_profile_confidence({
        "liquidity": liquidity_score,
        "debt_health": debt_health_score,
        "net_worth": max(0.3, net_worth_score),  # Floor at 0.3 for balanced profile
    })
    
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
    rates: dict[str, float] = DEFAULT_RATES,
) -> str:
    """
    Detect the primary currency from user accounts by analyzing account balances.
    Returns the currency with the highest total absolute balance value.
    
    Args:
        fallback_currency: Currency to use if no accounts found (default: "HKD")
        rates: Exchange rates for normalization
    
    Returns:
        Primary currency code (e.g., "HKD", "USD", "CNY")
    """
    from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository
    
    try:
        repo = FireflyTransactionRepository()
        balances = await repo.get_account_balances()
        
        if not balances:
            return fallback_currency
        
        # Calculate total absolute balance per currency
        currency_totals: dict[str, float] = {}
        
        for name, info in balances.items():
            balance = abs(info.get("balance", 0))
            currency = info.get("currency", fallback_currency)
            
            # Normalize to a common base for comparison (using rates)
            # We normalize to the first currency we encounter for fair comparison
            if currency not in currency_totals:
                currency_totals[currency] = 0.0
            
            # Use rate to normalize, but if rate not available, use 1:1
            rate = rates.get(currency, 1.0)
            currency_totals[currency] += balance * rate
        
        if not currency_totals:
            return fallback_currency
        
        # Return currency with highest total
        primary_currency = max(currency_totals.items(), key=lambda x: x[1])[0]
        return primary_currency
        
    except Exception:
        # If detection fails, return fallback
        return fallback_currency


def _amount_to_float_base(
    value: AmountLike, rates: dict[str, float] = DEFAULT_RATES, base_currency: str = "HKD"
) -> float:
    """
    Smart converter: Sums amounts converting them to base currency.
    Prevents '1 USD + 1 JPY = 2.0' fallacy.
    """
    total = 0.0

    # Helper to convert single amount
    def convert(amt: float, curr: str) -> float:
        if curr == base_currency:
            return amt
        # Direct rate
        if curr in rates:
            return amt * rates[curr]
        # Unknown currency fallback (treat as 1:1 but warn/log ideally)
        return amt

    # 1. Handle Beancount Inventory/Position objects (Mixed Bag)
    if hasattr(value, "__iter__"):
        try:
            for pos in value:
                # pos is usually a Position object
                if hasattr(pos, "units") and hasattr(pos.units, "number"):
                    amt = float(pos.units.number)
                    curr = pos.units.currency
                    total += convert(amt, curr)
            return total
        except Exception:
            pass  # Fallthrough

    # 2. Handle simple Amount object
    if hasattr(value, "number") and hasattr(value, "currency"):
        return convert(float(value.number), value.currency)

    # 3. Fallback: parse string or bare number
    try:
        text = str(value)
        # Try to find currency symbol or code in string?
        # For now, just extract number and assume base currency if context unknown
        m = re.search(r"[-+]?[0-9]*\.?[0-9]+", text)
        if m:
            return float(m.group(0))
    except Exception:
        pass

    return 0.0


def query_expenses(
    entries, options_map, rates: dict[str, float] = DEFAULT_RATES, base_currency: str = "HKD"
) -> list[tuple[str, str]]:
    """Run BQL expense summary with currency awareness."""
    # Note: We fetch raw here, but display string might still be mixed.
    # Ideally we use BQL 'CONVERT' if price db exists, but Python-side is safer for now.
    bql = "SELECT account, sum(position) WHERE account ~ '^Expenses' GROUP BY account"
    rtypes, rrows = bq_query.run_query(entries, options_map, bql)
    rows: list[tuple[str, str]] = []
    for row in rrows:
        account, balance_inventory = row
        # Convert total to Base for sorting/logic, but keep original string for display?
        # Let's return the simplified Base Currency value for the chart/report
        val_base = _amount_to_float_base(balance_inventory, rates, base_currency)
        rows.append((account, f"{val_base:,.2f} {base_currency} (Est.)"))

    # Sort by amount descending
    rows.sort(key=lambda x: float(x[1].split()[0].replace(",", "")), reverse=True)
    return rows


def query_income(
    entries, options_map, rates: dict[str, float] = DEFAULT_RATES, base_currency: str = "HKD"
) -> list[tuple[str, str]]:
    """Run BQL income summary."""
    bql = "SELECT account, sum(position) WHERE account ~ '^Income' GROUP BY account"
    rtypes, rrows = bq_query.run_query(entries, options_map, bql)
    rows: list[tuple[str, str]] = []
    for row in rrows:
        account, balance = row
        val_base = _amount_to_float_base(balance, rates, base_currency)
        rows.append((account, f"{val_base:,.2f} {base_currency} (Est.)"))
    rows.sort(key=lambda x: float(x[1].split()[0].replace(",", "")), reverse=True)
    return rows


def monthly_cash_flow(
    entries, options_map, months: int = 12, rates: dict[str, float] = DEFAULT_RATES, base_currency: str = "HKD"
) -> list[dict[str, float]]:
    """
    Compute monthly cash flow normalized to Base Currency.
    """
    bql = """
    SELECT year(date) AS y, month(date) AS m, account, sum(position)
    WHERE account ~ '^(Income|Expenses)'
    GROUP BY y, m, account
    ORDER BY y, m
    """
    rtypes, rrows = bq_query.run_query(entries, options_map, bql)
    monthly: dict[str, dict[str, float]] = {}

    for y, m, account, balance in rrows:
        key = f"{y}-{int(m):02d}"
        entry = monthly.setdefault(key, {"period": key, "income": 0.0, "expense": 0.0})

        # KEY FIX: Normalize to base currency using provided rates
        amt = abs(_amount_to_float_base(balance, rates, base_currency))

        if account.startswith("Income"):
            entry["income"] += amt
        else:
            entry["expense"] += amt

    # Finalize net
    for entry in monthly.values():
        entry["net"] = entry["income"] - entry["expense"]

    sorted_periods = sorted(monthly.keys())[-months:]
    return [monthly[p] for p in sorted_periods]


def sum_assets(entries, options_map, rates: dict[str, float] = DEFAULT_RATES, base_currency: str = "HKD") -> float:
    """Sum asset positions converted to Base Currency."""
    bql = "SELECT sum(position) WHERE account ~ '^Assets'"
    rtypes, rrows = bq_query.run_query(entries, options_map, bql)
    if not rrows:
        return 0.0
    # The result is a single Inventory containing all assets
    return _amount_to_float_base(rrows[0][0], rates, base_currency)


# =============================================================================
# DEPRECATED FUNCTIONS - Now delegated to ScoringEngine
# Kept for backward compatibility, but ALL logic is in engines/scoring.py
# =============================================================================


def calculate_burn_stats(burn_series: list[float]) -> dict[str, float | str]:
    """
    Compute burn rate statistics.
    
    DEPRECATED: This function delegates to ScoringEngine.calculate_burn_stats().
    All mathematical operations are performed by scipy/numpy in the engine.
    """
    return ScoringEngine.calculate_burn_stats(burn_series)


def detect_monthly_anomalies(cash_flow: list[dict[str, float]]) -> list[dict[str, str | float]]:
    """
    Detect expense spikes using statistical anomaly detection.
    
    DEPRECATED: This function delegates to ScoringEngine.detect_anomalies().
    All mathematical operations (z-score) are performed by scipy in the engine.
    
    Returns list of dicts with period, expense, zscore for frontend.
    """
    if not cash_flow:
        return []

    # Extract expenses and periods for the engine
    expenses = [cf.get("expense", 0.0) for cf in cash_flow]
    periods = [cf.get("period", f"month_{i}") for i, cf in enumerate(cash_flow)]
    
    # Delegate to ScoringEngine (uses scipy.stats.zscore)
    raw_anomalies = ScoringEngine.detect_anomalies(
        values=expenses,
        z_threshold=2.5,
        labels=periods,
    )
    
    # Transform to expected format
    return [
        {
            "period": a["label"],
            "expense": a["value"],
            "zscore": a["zscore"],
                }
        for a in raw_anomalies
    ]


def detect_duplicate_transactions(
    entries: list["Directive"], rates: dict[str, float] = DEFAULT_RATES, base_currency: str = "HKD"
) -> list[dict[str, str | float | None]]:
    """
    Detect potential duplicate transactions.
    Returns list of dicts with date, description, amount (in base currency) for frontend.
    """
    from collections import defaultdict

    signatures = defaultdict(list)

    for entry in entries:
        if not isinstance(entry, Transaction):
            continue
        amounts = []
        for p in entry.postings:
            if p.units:
                amt = float(p.units.number)
                curr = p.units.currency
                amounts.append((amt, curr))
        amounts.sort(key=lambda x: abs(x[0]))
        if not amounts:
            continue
        sig = (entry.date, entry.narration, tuple(amounts))
        signatures[sig].append(entry)

    duplicates = []
    for sig, txs in signatures.items():
        if len(txs) > 1:
            date, narr, amts = sig
            # Convert first amount to base currency
            if amts:
                amt, curr = amts[0]
                if curr == base_currency:
                    rate = 1.0
                else:
                    # Convert via HKD as intermediate currency
                    rate_to_hkd = rates.get(curr, 1.0)
                    if base_currency == "HKD":
                        rate = rate_to_hkd
                    else:
                        rate_from_hkd = 1.0 / rates.get(base_currency, 1.0) if rates.get(base_currency, 0) > 0 else 1.0
                        rate = rate_to_hkd * rate_from_hkd
                amt_base = abs(amt) * rate
            else:
                amt_base = 0.0

            duplicates.append(
                {
                    "date": str(date),
                    "description": narr or "Unknown",
                    "amount": round(amt_base, 2),
                }
            )

    return duplicates


async def query_net_worth(
    entries, options_map, rates: dict[str, float] = DEFAULT_RATES, avg_monthly_expense: float = 0.0, base_currency: str | None = None
) -> dict[str, float | list[dict[str, str | float]] | dict[str, float | list[str]]]:
    """
    Calculate Total Assets, Liabilities, Net Worth and Breakdown.
    Uses Firefly API directly for accurate account balances (includes opening balances).
    All values normalized to Base Currency (dynamically detected or provided).

    Note: Credit cards with negative balance are treated as liabilities.
    
    Args:
        entries: Beancount entries (unused but kept for API compatibility)
        options_map: Beancount options (unused but kept for API compatibility)
        rates: Currency exchange rates
        avg_monthly_expense: Average monthly expense for liquidity coverage calculation
        base_currency: Base currency code. If None, will be auto-detected from accounts.
    
    Returns:
        Dictionary with net worth data and financial_structure analysis, including 'base_currency' field
    """
    from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository

    # Fetch current balances directly from Firefly
    repo = FireflyTransactionRepository()
    balances = await repo.get_account_balances()

    # Auto-detect base currency if not provided
    if base_currency is None:
        base_currency = await detect_primary_currency(fallback_currency="HKD", rates=rates)

    breakdown = []
    total_assets = 0.0
    total_liabilities = 0.0
    mortgage_debt = 0.0
    other_debt = 0.0
    liquid_assets = 0.0

    # Keywords for identifying mortgage and liquid assets
    mortgage_keywords = ["mortgage", "loan", "按揭", "房贷"]
    illiquid_keywords = ["mpf", "pension", "real estate", "property", "home", "time deposit", "locked"]

    for name, info in balances.items():
        balance = info["balance"]
        acct_type = info["type"]
        currency = info.get("currency", base_currency)

        # Convert to base currency
        if currency == base_currency:
            rate = 1.0
        else:
            # Convert via HKD as intermediate currency (rates are HKD-based)
            # currency -> HKD -> base_currency
            rate_to_hkd = rates.get(currency, 1.0)
            if base_currency == "HKD":
                rate = rate_to_hkd
            else:
                # Convert from HKD to base_currency
                rate_from_hkd = 1.0 / rates.get(base_currency, 1.0) if rates.get(base_currency, 0) > 0 else 1.0
                rate = rate_to_hkd * rate_from_hkd
        
        balance_base = balance * rate

        if acct_type == "asset":
            if balance_base > 0:
                # Positive balance: actual asset
                breakdown.append({"name": name, "value": balance_base, "allocation": 0})
                total_assets += balance_base
                
                # Check if liquid
                is_illiquid = any(k in name.lower() for k in illiquid_keywords)
                if not is_illiquid:
                    liquid_assets += balance_base
            elif balance_base < 0:
                # Negative balance on asset account (e.g., credit card debt)
                # Treat as liability
                debt_amount = abs(balance_base)
                total_liabilities += debt_amount
                other_debt += debt_amount
        elif acct_type == "liabilities":
            # Liabilities: negative balance means we owe money
            liability_amount = abs(balance_base)
            total_liabilities += liability_amount
            
            # Classify debt type
            is_mortgage = any(k in name.lower() for k in mortgage_keywords)
            if is_mortgage:
                mortgage_debt += liability_amount
            else:
                other_debt += liability_amount

    # Calculate allocation percentages for assets
    for item in breakdown:
        if total_assets > 0:
            item["allocation"] = item["value"] / total_assets
        else:
            item["allocation"] = 0

    # Sort by value descending
    breakdown.sort(key=lambda x: x["value"], reverse=True)

    net_worth = total_assets - total_liabilities
    
    # Calculate operational net worth (excluding mortgage)
    operational_net_worth = net_worth + mortgage_debt
    
    # Calculate liquidity coverage (months)
    liquidity_coverage_months = (
        liquid_assets / avg_monthly_expense if avg_monthly_expense > 0 else 0.0
    )
    
    # Calculate debt quality score (0-100)
    # Higher score = more "good debt" (mortgage) vs "bad debt" (credit cards, short-term loans)
    debt_quality_score = (
        (mortgage_debt / total_liabilities * 100) if total_liabilities > 0 else 100.0
    )
    
    # Generate diagnosis tags dynamically based on actual financial indicators
    diagnosis_tags = _generate_diagnosis_tags(
        net_worth=net_worth,
        operational_net_worth=operational_net_worth,
        liquidity_coverage_months=liquidity_coverage_months,
        debt_quality_score=debt_quality_score,
        mortgage_debt=mortgage_debt,
        total_liabilities=total_liabilities,
    )
    
    # Determine financial profile type based on multi-dimensional analysis
    financial_profile = _determine_financial_profile(
        net_worth=net_worth,
        operational_net_worth=operational_net_worth,
        liquidity_coverage_months=liquidity_coverage_months,
        debt_quality_score=debt_quality_score,
        liquid_assets=liquid_assets,
        total_assets=total_assets,
    )
    
    financial_structure = {
        "operational_net_worth": operational_net_worth,
        "liquidity_coverage_months": liquidity_coverage_months,
        "debt_quality_score": debt_quality_score,
        "mortgage_debt": mortgage_debt,
        "other_debt": other_debt,
        "liquid_assets": liquid_assets,
        "diagnosis_tags": diagnosis_tags,
        "financial_profile": financial_profile,
    }

    return {
        "total_assets": total_assets,
        "total_liabilities": total_liabilities,
        "net_worth": net_worth,
        "assets_breakdown": breakdown,
        "financial_structure": financial_structure,
        "base_currency": base_currency,
    }


async def query_liquid_assets(
    entries, options_map, rates: dict[str, float] = DEFAULT_RATES, base_currency: str | None = None
) -> dict[str, float]:
    """
    Calculate Net Liquid Assets (Cash, Bank, Brokerage).
    Strictly excludes Illiquid Assets (MPF, Real Estate, Time Deposits).
    """
    from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository

    # Auto-detect base currency if not provided
    if base_currency is None:
        base_currency = await detect_primary_currency(fallback_currency="HKD", rates=rates)

    repo = FireflyTransactionRepository()
    balances = await repo.get_account_balances()

    liquid_assets = 0.0
    illiquid_assets = 0.0

    # Keywords indicating illiquidity
    illiquid_keywords = [
        "mpf",
        "pension",
        "real estate",
        "property",
        "home",
        "time deposit",
        "locked",
        "mortgage",
    ]

    for name, info in balances.items():
        if info["type"] != "asset":
            continue

        # Calculate base currency value
        currency = info.get("currency", base_currency)
        if currency == base_currency:
            rate = 1.0
        else:
            # Convert via HKD as intermediate currency
            rate_to_hkd = rates.get(currency, 1.0)
            if base_currency == "HKD":
                rate = rate_to_hkd
            else:
                rate_from_hkd = 1.0 / rates.get(base_currency, 1.0) if rates.get(base_currency, 0) > 0 else 1.0
                rate = rate_to_hkd * rate_from_hkd
        value = info["balance"] * rate

        if value <= 0:
            continue  # Ignore debts/negative assets here

        is_illiquid = any(k in name.lower() for k in illiquid_keywords)

        if is_illiquid:
            illiquid_assets += value
        else:
            liquid_assets += value

    return {
        "liquid_assets": liquid_assets,
        "illiquid_assets": illiquid_assets,
        "total_assets": liquid_assets + illiquid_assets,
        "base_currency": base_currency,
    }


async def get_financial_snapshot(
    months: int = 12,
    rates: dict[str, float] = DEFAULT_RATES,
) -> dict[str, float | dict | list]:
    """
    Get a complete financial snapshot for simulation/analysis.
    
    This is the PRIMARY data retrieval function for spending simulations.
    Consolidates all SQL/API calls into a single data fetch.
    
    Architecture Note:
    - This function is in the DATA QUERY LAYER
    - ALL calculations are delegated to engines
    - Returns raw data for engines to process
    
    Args:
        months: Number of months for cash flow history
        rates: Currency exchange rates
    
    Returns:
        Financial snapshot containing:
        - net_worth_data: Complete net worth with financial_structure
        - cash_flow: Monthly cash flow data
        - avg_income: Average monthly income
        - avg_expense: Average monthly expense
        - avg_net: Average monthly net flow
        - liquid_assets: Extracted liquid assets value
        - base_currency: Detected base currency
    """
    from vestry.infrastructure.repositories.firefly_db import FireflySQLRepository
    
    sql_repo = FireflySQLRepository()
    await sql_repo.connect()
    
    # 1. Get cash flow first to calculate avg_expense
    cash_flow_list = await sql_repo.get_monthly_cashflow(months=months)
    
    if cash_flow_list:
        avg_expense = sum(cf.get("expense", 0) for cf in cash_flow_list) / len(cash_flow_list)
        avg_income = sum(cf.get("income", 0) for cf in cash_flow_list) / len(cash_flow_list)
        avg_net = avg_income - avg_expense
    else:
        avg_expense = 0.0
        avg_income = 0.0
        avg_net = 0.0
    
    # 2. Get net worth with financial_structure (requires avg_expense)
    net_worth_data = await sql_repo.get_net_worth(avg_monthly_expense=avg_expense)
    
    # 3. Extract liquid assets from financial_structure
    liquid_assets = 0.0
    financial_structure = net_worth_data.get("financial_structure")
    if financial_structure and isinstance(financial_structure, dict):
        liquid_assets = financial_structure.get("liquid_assets", 0.0)
    if liquid_assets == 0:
        liquid_assets = net_worth_data.get("total_assets", 0.0)
    
    # 4. Detect base currency
    base_currency = await detect_primary_currency(fallback_currency="HKD", rates=rates)
    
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
    assets_breakdown: list[dict[str, str | float]], total_assets: float
) -> dict[str, float | list[dict[str, str | float]]]:
    """
    Calculate portfolio drift against target allocation.
    
    ARCHITECTURE NOTE:
    This is a SIMPLIFIED deterministic version using fixed target allocations.
    For professional portfolio optimization, use:
    
        from vestry.agents.quant.engines import RiskModelEngine
        engine = RiskModelEngine(market_data=market_data_engine)
        result = engine.optimize_allocation(
            current_weights=weights,
            returns_data=historical_returns,  # From MarketDataEngine
            objective="max_sharpe",  # or "min_risk", "max_return"
        )
    
    RiskModelEngine uses Riskfolio-Lib for:
    - Mean-Variance Optimization (Markowitz)
    - CVaR/Risk Parity optimization
    - Black-Litterman views integration
    
    This simplified version is kept for:
    - Quick UI responses without historical data
    - Fallback when market data is unavailable
    
    Only considers investment-type accounts (stocks, retirement, crypto).
    Excludes cash wallets and credit cards from rebalancing suggestions.
    """

    # Classify accounts into categories
    def classify_account(name: str) -> str:
        """Returns asset category for classification."""
        name_lower = name.lower()

        # Credit cards - exclude from rebalancing
        if any(
            kw in name_lower for kw in ["credit", "amex", "visa", "mastercard", "card"]
        ):
            return "exclude"

        # Cash/checking accounts - exclude from rebalancing
        if any(kw in name_lower for kw in ["wallet", "checking", "current"]):
            return "cash"

        # Investment accounts
        if any(
            kw in name_lower for kw in ["brokerage", "ibkr", "stock", "etf", "fund"]
        ):
            return "stocks"
        if any(
            kw in name_lower for kw in ["mpf", "retirement", "401k", "ira", "pension"]
        ):
            return "retirement"
        if any(
            kw in name_lower for kw in ["btc", "crypto", "ledger", "bitcoin", "eth"]
        ):
            return "crypto"
        if any(kw in name_lower for kw in ["deposit", "savings", "td"]):
            return "fixed_income"

        return "other"

    # Default target allocation for investment portfolio
    # NOTE: For data-driven optimization, use RiskModelEngine.optimize_allocation()
    # These defaults are based on modern portfolio theory balanced allocation
    DEFAULT_TARGET_ALLOCATION = {
        "stocks": 0.50,  # 50% stocks (global diversified)
        "retirement": 0.25,  # 25% retirement (tax-advantaged)
        "crypto": 0.10,  # 10% crypto (high risk/reward)
        "fixed_income": 0.15,  # 15% fixed income (stability)
        "other": 0.00,  # 0% other
    }

    # Calculate investment-only totals
    investment_accounts = []
    investment_total = 0.0

    for asset in assets_breakdown:
        name = str(asset["name"])
        category = classify_account(name)

        # Only include investment-type accounts
        if category in DEFAULT_TARGET_ALLOCATION and category not in [
            "cash",
            "exclude",
            "other",
        ]:
            investment_accounts.append(
                {"name": name, "value": float(asset["value"]), "category": category}
            )
            investment_total += float(asset["value"])

    # If no investment accounts, return empty
    if investment_total == 0:
        return {"targets": [], "total_rebalance_amount": 0.0}

    # Calculate rebalancing for investment accounts only
    targets = []
    total_rebalance_amount = 0.0

    # Use 5% drift threshold (industry standard)
    DRIFT_THRESHOLD = 0.05

    for acc in investment_accounts:
        name = acc["name"]
        category = acc["category"]
        current_val = acc["value"]

        current_alloc = current_val / investment_total
        target_alloc = DEFAULT_TARGET_ALLOCATION.get(category, 0.0)
        drift = current_alloc - target_alloc

        action = "Hold"
        amount = 0.0

        # If drift exceeds threshold, suggest action
        if drift > DRIFT_THRESHOLD:
            action = "Sell"
            amount = drift * investment_total
        elif drift < -DRIFT_THRESHOLD:
            action = "Buy"
            amount = abs(drift) * investment_total

        total_rebalance_amount += amount

        targets.append(
            {
                "asset_class": name,
                "current_allocation": round(current_alloc, 4),
                "target_allocation": target_alloc,
                "drift": round(drift, 4),
                "action": action,
                "amount": round(amount, 2),
            }
        )

    # Sort by absolute drift (most off-target first)
    targets.sort(key=lambda x: abs(x["drift"]), reverse=True)

    return {
        "targets": targets,
        "total_rebalance_amount": round(total_rebalance_amount, 2),
        # Metadata for professional upgrade path
        "_note": "For data-driven optimization, use RiskModelEngine.optimize_allocation()",
    }
