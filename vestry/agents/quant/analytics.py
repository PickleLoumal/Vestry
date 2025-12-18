"""
Core analytics for QuantAgent: BQL queries and numeric stats.
Corrects multi-currency aggregation logic.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import numpy as np
from beancount.core.data import Transaction
from beancount.query import query as bq_query

if TYPE_CHECKING:
    from beancount.core.data import Directive
    from beancount.core.inventory import Inventory
    from beancount.core.position import Position

# Type alias for Beancount Amount-like values
AmountLike = "Inventory | Position | float | int"

# Default fallback rates (Base: HKD) - In production, these should come from Scout
DEFAULT_RATES = {
    "HKD": 1.0,
    "USD": 7.8,
    "CNY": 1.08,
    "JPY": 0.05,
    "EUR": 8.5,
    "GBP": 9.8,
}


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
    entries, options_map, rates: dict[str, float] = DEFAULT_RATES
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
        val_base = _amount_to_float_base(balance_inventory, rates)
        rows.append((account, f"{val_base:,.2f} HKD (Est.)"))

    # Sort by amount descending
    rows.sort(key=lambda x: float(x[1].split()[0].replace(",", "")), reverse=True)
    return rows


def query_income(
    entries, options_map, rates: dict[str, float] = DEFAULT_RATES
) -> list[tuple[str, str]]:
    """Run BQL income summary."""
    bql = "SELECT account, sum(position) WHERE account ~ '^Income' GROUP BY account"
    rtypes, rrows = bq_query.run_query(entries, options_map, bql)
    rows: list[tuple[str, str]] = []
    for row in rrows:
        account, balance = row
        val_base = _amount_to_float_base(balance, rates)
        rows.append((account, f"{val_base:,.2f} HKD (Est.)"))
    rows.sort(key=lambda x: float(x[1].split()[0].replace(",", "")), reverse=True)
    return rows


def monthly_cash_flow(
    entries, options_map, months: int = 12, rates: dict[str, float] = DEFAULT_RATES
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

        # KEY FIX: Normalize to HKD using provided rates
        amt = abs(_amount_to_float_base(balance, rates))

        if account.startswith("Income"):
            entry["income"] += amt
        else:
            entry["expense"] += amt

    # Finalize net
    for entry in monthly.values():
        entry["net"] = entry["income"] - entry["expense"]

    sorted_periods = sorted(monthly.keys())[-months:]
    return [monthly[p] for p in sorted_periods]


def sum_assets(entries, options_map, rates: dict[str, float] = DEFAULT_RATES) -> float:
    """Sum asset positions converted to Base Currency."""
    bql = "SELECT sum(position) WHERE account ~ '^Assets'"
    rtypes, rrows = bq_query.run_query(entries, options_map, bql)
    if not rrows:
        return 0.0
    # The result is a single Inventory containing all assets
    return _amount_to_float_base(rrows[0][0], rates)


def calculate_burn_stats(burn_series: list[float]) -> dict[str, float | str]:
    """Compute burn rate statistics."""
    if not burn_series:
        return {"mean": 0.0, "median": 0.0, "std": 0.0, "volatility": "Unknown"}

    arr = np.array(burn_series, dtype=float)
    mean = float(arr.mean())
    median = float(np.median(arr))
    std = float(arr.std())

    # Protect against zero mean division
    vol_ratio = (std / mean) if mean > 0 else 0.0
    volatility = "High" if vol_ratio > 0.2 else "Low"

    return {
        "mean": round(mean, 2),
        "median": round(median, 2),
        "std": round(std, 2),
        "volatility": volatility,
    }


def detect_monthly_anomalies(cash_flow: list[dict[str, float]]) -> list[dict[str, str | float]]:
    """
    Detect expense spikes with zero-division protection.
    Returns list of dicts with period, expense, zscore for frontend.
    """
    expenses = [cf["expense"] for cf in cash_flow if "expense" in cf]
    if len(expenses) < 2:
        return []

    arr = np.array(expenses, dtype=float)
    mean = arr.mean()
    std = arr.std()

    # Avoid division by zero if std is 0 (constant spending)
    if std < 1.0:
        return []

    anomalies = []
    for cf in cash_flow:
        exp = cf.get("expense", 0.0)
        z = (exp - mean) / std
        if z > 2.5:
            anomalies.append(
                {
                    "period": cf.get("period", ""),
                    "expense": round(exp, 2),
                    "zscore": round(z, 2),
                }
            )
    return anomalies


def detect_duplicate_transactions(
    entries: list["Directive"], rates: dict[str, float] = DEFAULT_RATES
) -> list[dict[str, str | float | None]]:
    """
    Detect potential duplicate transactions.
    Returns list of dicts with date, description, amount (in HKD) for frontend.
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
            # Convert first amount to HKD
            if amts:
                amt, curr = amts[0]
                rate = rates.get(curr, 1.0)
                amt_hkd = abs(amt) * rate
            else:
                amt_hkd = 0.0

            duplicates.append(
                {
                    "date": str(date),
                    "description": narr or "Unknown",
                    "amount": round(amt_hkd, 2),
                }
            )

    return duplicates


async def query_net_worth(
    entries, options_map, rates: dict[str, float] = DEFAULT_RATES
) -> dict[str, float | list[dict[str, str | float]]]:
    """
    Calculate Total Assets, Liabilities, Net Worth and Breakdown.
    Uses Firefly API directly for accurate account balances (includes opening balances).
    All values normalized to Base Currency (HKD).

    Note: Credit cards with negative balance are treated as liabilities.
    """
    from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository

    # Fetch current balances directly from Firefly
    repo = FireflyTransactionRepository()
    balances = await repo.get_account_balances()

    breakdown = []
    total_assets = 0.0
    total_liabilities = 0.0

    for name, info in balances.items():
        balance = info["balance"]
        acct_type = info["type"]
        currency = info.get("currency", "HKD")

        # Convert to base currency
        rate = rates.get(currency, 1.0)
        balance_hkd = balance * rate

        if acct_type == "asset":
            if balance_hkd > 0:
                # Positive balance: actual asset
                breakdown.append({"name": name, "value": balance_hkd, "allocation": 0})
                total_assets += balance_hkd
            elif balance_hkd < 0:
                # Negative balance on asset account (e.g., credit card debt)
                # Treat as liability
                total_liabilities += abs(balance_hkd)
        elif acct_type == "liabilities":
            # Liabilities: negative balance means we owe money
            liability_amount = abs(balance_hkd)
            total_liabilities += liability_amount

    # Calculate allocation percentages for assets
    for item in breakdown:
        if total_assets > 0:
            item["allocation"] = item["value"] / total_assets
        else:
            item["allocation"] = 0

    # Sort by value descending
    breakdown.sort(key=lambda x: x["value"], reverse=True)

    net_worth = total_assets - total_liabilities

    return {
        "total_assets": total_assets,
        "total_liabilities": total_liabilities,
        "net_worth": net_worth,
        "assets_breakdown": breakdown,
    }


async def query_liquid_assets(
    entries, options_map, rates: dict[str, float] = DEFAULT_RATES
) -> dict[str, float]:
    """
    Calculate Net Liquid Assets (Cash, Bank, Brokerage).
    Strictly excludes Illiquid Assets (MPF, Real Estate, Time Deposits).
    """
    from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository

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

        # Calculate HKD value
        currency = info.get("currency", "HKD")
        rate = rates.get(currency, 1.0)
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
    }


def calculate_rebalancing(
    assets_breakdown: list[dict[str, str | float]], total_assets: float
) -> dict[str, float | list[dict[str, str | float]]]:
    """
    Calculate portfolio drift against target allocation.
    Only considers investment-type accounts (stocks, retirement, crypto).
    Excludes cash wallets and credit cards from rebalancing suggestions.
    """

    # Classify accounts into categories
    def classify_account(name: str) -> str:
        """Returns: 'investment', 'cash', 'credit', or 'exclude'"""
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

    # Target allocation for investment portfolio (excludes cash)
    TARGET_ALLOCATION = {
        "stocks": 0.50,  # 50% stocks
        "retirement": 0.25,  # 25% retirement (MPF)
        "crypto": 0.10,  # 10% crypto
        "fixed_income": 0.15,  # 15% fixed income (time deposits)
        "other": 0.00,  # 0% other
    }

    # Calculate investment-only totals
    investment_accounts = []
    investment_total = 0.0

    for asset in assets_breakdown:
        name = asset["name"]
        category = classify_account(name)

        # Only include investment-type accounts
        if category in TARGET_ALLOCATION and category not in [
            "cash",
            "exclude",
            "other",
        ]:
            investment_accounts.append(
                {"name": name, "value": asset["value"], "category": category}
            )
            investment_total += asset["value"]

    # If no investment accounts, return empty
    if investment_total == 0:
        return {"targets": [], "total_rebalance_amount": 0.0}

    # Calculate rebalancing for investment accounts only
    targets = []
    total_rebalance_amount = 0.0

    for acc in investment_accounts:
        name = acc["name"]
        category = acc["category"]
        current_val = acc["value"]

        current_alloc = current_val / investment_total
        target_alloc = TARGET_ALLOCATION.get(category, 0.0)
        drift = current_alloc - target_alloc

        action = "Hold"
        amount = 0.0

        # If drift > 5%, Sell
        if drift > 0.05:
            action = "Sell"
            amount = drift * investment_total
        # If drift < -5%, Buy
        elif drift < -0.05:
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
    }
