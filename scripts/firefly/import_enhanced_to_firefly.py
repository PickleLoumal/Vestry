"""
Import enhanced multi-currency CSV into Firefly III with full account setup.

- Clears existing transactions and accounts.
- Creates accounts with correct roles/currencies (assets, credit cards, merchants, income).
- Imports transactions with external_id/tags/category/status.
- Handles FX transfers by setting foreign_amount/foreign_currency_code.
"""

from __future__ import annotations

import csv
import os
import sys
from collections import defaultdict

import requests
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(__file__))
CSV_PATH = os.path.join(ROOT, "data", "henry_12m_enhanced.csv")

load_dotenv(os.path.join(ROOT, "config", ".env.local"))
API_URL = os.getenv("FIREFLY_API_URL", "").rstrip("/")
TOKEN = os.getenv("FIREFLY_API_TOKEN")

if not API_URL or not TOKEN:
    print("Missing FIREFLY_API_URL or FIREFLY_API_TOKEN", file=sys.stderr)
    sys.exit(1)

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
}

# Simple FX rates for foreign_amount; adjust if needed.
FX_RATES: dict[tuple[str, str], float] = {
    ("CNY", "HKD"): 1.1,
    ("USD", "HKD"): 7.8,
    ("HKD", "USD"): 1 / 7.8,
    ("HKD", "CNY"): 1 / 1.1,
}


def clear_firefly() -> None:
    print("[firefly] Clearing transactions...")
    while True:
        resp = requests.get(
            f"{API_URL}/api/v1/transactions?limit=50", headers=HEADERS, timeout=30
        )
        if resp.status_code != 200:
            break
        data = resp.json().get("data", [])
        if not data:
            break
        for tx in data:
            requests.delete(
                f"{API_URL}/api/v1/transactions/{tx['id']}", headers=HEADERS, timeout=10
            )

    print("[firefly] Clearing accounts...")
    for acc_type in ["asset", "expense", "revenue", "liabilities"]:
        while True:
            resp = requests.get(
                f"{API_URL}/api/v1/accounts?type={acc_type}&limit=50",
                headers=HEADERS,
                timeout=30,
            )
            if resp.status_code != 200:
                break
            data = resp.json().get("data", [])
            if not data:
                break
            for acc in data:
                requests.delete(
                    f"{API_URL}/api/v1/accounts/{acc['id']}",
                    headers=HEADERS,
                    timeout=10,
                )
    print("[firefly] Clear done.")


def determine_account_type(name: str) -> str:
    merchant_names = {
        "MTR",
        "Netflix",
        "ParknShop",
        "Pharmacy",
        "Soho Cafe",
        "Spotify",
        "Taobao",
        "Uber",
        "Zara",
        "CitySuper",
        "DimSum Garden",
        "Clinic",
        "Landlord",
        "Employer",
    }
    if name.startswith("Merchant:") or name in merchant_names:
        return "expense"
    if name in {"Salary", "Bonus", "Opening Balances"}:
        return "revenue"
    if "Credit" in name or "Amex" in name:
        return "liabilities"
    return "asset"


def pick_currency(name: str, acc_cur: dict[str, set]) -> str | None:
    if name in acc_cur and len(acc_cur[name]) == 1:
        return list(acc_cur[name])[0]
    if "HKD" in name:
        return "HKD"
    if "CNY" in name:
        return "CNY"
    if "USD" in name:
        return "USD"
    return None


def ensure_accounts(rows: list[dict]) -> dict[str, str]:
    acc_currency = defaultdict(set)
    for r in rows:
        acc_currency[r["source_account"]].add(r["currency_code"])
        acc_currency[r["destination_account"]].add(r["currency_code"])

    created: dict[str, str] = {}
    for name in sorted(acc_currency.keys()):
        acc_type = determine_account_type(name)
        payload: dict[str, str] = {"name": name, "type": acc_type}
        cur = pick_currency(name, acc_currency)
        if cur:
            payload["currency_code"] = cur

        if acc_type == "asset":
            payload["account_role"] = "defaultAsset"
        elif acc_type == "liabilities":
            # Firefly III: Credit cards are 'asset' accounts with role 'ccAsset'
            payload["type"] = "asset"
            payload["account_role"] = "ccAsset"
            payload["credit_card_type"] = "monthlyFull"
            payload["monthly_payment_date"] = "2025-01-15"

        resp = requests.post(
            f"{API_URL}/api/v1/accounts", headers=HEADERS, json=payload, timeout=15
        )
        if resp.status_code not in (200, 201):
            print(f"[firefly] account create failed {name}: {resp.text}")
            print(f"   Payload was: {payload}")
        else:
            created[name] = resp.json()["data"]["id"]
    print(f"[firefly] accounts created: {len(created)}")
    return created


def import_csv() -> None:
    with open(CSV_PATH, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    ensure_accounts(rows)

    ok = fail = 0
    for r in rows:
        tx = {
            "type": r["type"],
            "date": r["date"],
            "description": r["description"],
            "amount": str(r["amount"]),
            "currency_code": r["currency_code"],
            "external_id": r.get("external_id"),
            "tags": r.get("tags"),
        }
        tx["source_name"] = r["source_account"]
        tx["destination_name"] = r["destination_account"]
        if r.get("category"):
            tx["category_name"] = r["category"]
        if r.get("status"):
            tx["status"] = r["status"]

        # Special handling: Opening Balances (Revenue) must use 'deposit' not 'transfer'
        if r["source_account"] == "Opening Balances" and tx["type"] == "transfer":
            tx["type"] = "deposit"

        # FX handling: if source/destination currency differ, set foreign_amount
        if r["type"] == "transfer":
            src_cur = r["currency_code"]
            # best-effort destination currency lookup
            dest_cur = None
            if "HKD" in r["destination_account"]:
                dest_cur = "HKD"
            elif "USD" in r["destination_account"]:
                dest_cur = "USD"
            elif "CNY" in r["destination_account"]:
                dest_cur = "CNY"
            if dest_cur and dest_cur != src_cur:
                rate = FX_RATES.get((src_cur, dest_cur), 1.0)
                try:
                    amt = float(r["amount"])
                except ValueError:
                    amt = 0.0
                tx["foreign_amount"] = round(amt * rate, 2)
                tx["foreign_currency_code"] = dest_cur

        payload = {"transactions": [tx], "error_if_duplicate_hash": False}
        resp = requests.post(
            f"{API_URL}/api/v1/transactions", headers=HEADERS, json=payload, timeout=20
        )
        if resp.status_code not in (200, 201):
            fail += 1
            print(f"[firefly] failed {r['date']} {r['description']}: {resp.text}")
        else:
            ok += 1

    print(f"[firefly] import done: {ok} ok, {fail} failed")


if __name__ == "__main__":
    clear_firefly()
    import_csv()
