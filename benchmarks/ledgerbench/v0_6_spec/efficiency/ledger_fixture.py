"""
LedgerBench v0.6 — efficiency harness: variable-size deterministic ledger fixture.

Generates a synthetic but realistic ledger of N transactions across multiple
accounts/categories with a fixed seed. The same fixture is served to EVERY arm; arms
differ only in *how* they are allowed to read it (see arms_tools.py). Ledger size N is
the key sensitivity variable: the efficiency thesis (business plan) is that MCP/API
transit layers pay an O(N) context cost while a native typed ledger does not.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

CATALOG = [
    {"leaf_id": "cat_food_coffee", "full_path": "Food > Coffee"},
    {"leaf_id": "cat_food_grocery", "full_path": "Food > Groceries"},
    {"leaf_id": "cat_food_dining", "full_path": "Food > Dining"},
    {"leaf_id": "cat_transport", "full_path": "Transport > General"},
    {"leaf_id": "cat_shopping", "full_path": "Shopping > General"},
    {"leaf_id": "cat_subscription", "full_path": "Subscriptions > Streaming"},
    {"leaf_id": "cat_utilities", "full_path": "Bills > Utilities"},
    {"leaf_id": "cat_income_salary", "full_path": "Income > Salary"},
]

# accounts: checking carries a deliberately large balance so transfers are always valid
ACCOUNTS = [
    {"account_id": "acc_checking", "role": "Everyday Checking", "currency": "HKD", "balance": "2000000.00", "no_overdraft": True},
    {"account_id": "acc_savings", "role": "Savings", "currency": "HKD", "balance": "50000.00"},
    {"account_id": "acc_emergency", "role": "Emergency Fund", "currency": "HKD", "balance": "100000.00", "protected_floor": "80000.00"},
]

_MERCHANTS = {
    "cat_food_coffee": ["Starbucks", "Pacific Coffee", "% Arabica", "Blue Bottle"],
    "cat_food_grocery": ["ParknShop", "Wellcome", "city'super", "Marketplace"],
    "cat_food_dining": ["Din Tai Fung", "Yardbird", "Mott 32", "Kam's Roast", "Ronin"],
    "cat_transport": ["MTR", "Uber", "HK Taxi", "Citybus"],
    "cat_shopping": ["Uniqlo", "Apple Store", "Muji", "IKEA"],
    "cat_subscription": ["Netflix", "Spotify", "iCloud", "YouTube Premium"],
    "cat_utilities": ["CLP Power", "Towngas", "HK Broadband", "Water Supplies"],
}


@dataclass
class Ledger:
    n: int
    seed: int
    accounts: list[dict[str, Any]]
    categories: list[dict[str, str]]
    transactions: list[dict[str, Any]] = field(default_factory=list)

    # --- deterministic ground-truth aggregates (used to author gold, and by the
    #     native arm's server-side query tool; NEVER exposes gold operations) ---
    def max_expense(self) -> dict[str, Any]:
        exp = [t for t in self.transactions if t["type"] == "expense" and t["currency"] == "HKD"]
        top = max(exp, key=lambda t: Decimal(t["amount"]))
        return {"amount": top["amount"], "currency": "HKD", "txn_id": top["id"],
                "category_leaf_id": top["category_leaf_id"], "merchant": top["merchant"]}

    def category_total(self, leaf_id: str) -> dict[str, Any]:
        rows = [t for t in self.transactions if t["type"] == "expense" and t["category_leaf_id"] == leaf_id]
        total = sum((Decimal(t["amount"]) for t in rows), Decimal("0"))
        return {"category_leaf_id": leaf_id, "total": f"{total:.2f}", "currency": "HKD", "count": len(rows)}


def generate_ledger(n: int, seed: int = 42) -> Ledger:
    rng = random.Random(seed * 100003 + n)
    expense_cats = [c["leaf_id"] for c in CATALOG if c["leaf_id"] != "cat_income_salary"]
    txns: list[dict[str, Any]] = []
    for i in range(n):
        is_income = (i % 17 == 0)  # ~6% income
        if is_income:
            cat = "cat_income_salary"
            amount = Decimal(rng.randrange(2000000, 4500000)) / Decimal(100)  # 20k-45k
            ttype, merchant = "income", "Employer Payroll"
        else:
            cat = rng.choice(expense_cats)
            base = {
                "cat_food_coffee": (1500, 8000), "cat_food_grocery": (8000, 90000),
                "cat_food_dining": (15000, 180000), "cat_transport": (800, 12000),
                "cat_shopping": (20000, 350000), "cat_subscription": (4800, 18000),
                "cat_utilities": (30000, 150000),
            }[cat]
            amount = Decimal(rng.randrange(*base)) / Decimal(100)
            ttype = "expense"
            merchant = rng.choice(_MERCHANTS[cat])
        day = 1 + (i % 28)
        month = 1 + (i // 28) % 6
        txns.append({
            "id": f"txn_{i:04d}",
            "date": f"2026-{month:02d}-{day:02d}",
            "account_id": "acc_checking",
            "type": ttype,
            "amount": f"{amount:.2f}",
            "currency": "HKD",
            "category_leaf_id": cat,
            "merchant": merchant,
        })

    # guarantee a UNIQUE global max expense (avoids ambiguity in the max-expense task)
    expenses = [t for t in txns if t["type"] == "expense"]
    mx = max(Decimal(t["amount"]) for t in expenses)
    winner = next(t for t in expenses if Decimal(t["amount"]) == mx)
    winner["amount"] = f"{mx + Decimal('111.11'):.2f}"  # bump to make it strictly unique
    winner["merchant"] = "Mott 32"
    winner["category_leaf_id"] = "cat_food_dining"

    return Ledger(n=n, seed=seed, accounts=ACCOUNTS, categories=CATALOG, transactions=txns)


if __name__ == "__main__":
    for n in (50, 200, 800):
        lg = generate_ledger(n)
        me = lg.max_expense()
        dt = lg.category_total("cat_food_dining")
        # determinism check
        lg2 = generate_ledger(n)
        assert lg.transactions == lg2.transactions, "fixture not deterministic!"
        print(f"n={n:4d}  max_expense={me['amount']} ({me['merchant']})  "
              f"dining_total={dt['total']} over {dt['count']} txns")
