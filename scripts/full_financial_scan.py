"""
Comprehensive Financial Scan for Vestry (Project AIFO)
------------------------------------------------------
Fetches all account balances from Firefly III and calculates:
1. Total Assets (Liquid vs. Illiquid)
2. Total Liabilities (Short-term vs. Long-term)
3. Net Worth
4. Debt-to-Asset Ratio

Usage:
    python scripts/full_financial_scan.py
"""

import asyncio
import os
from typing import Any, Dict, List

import httpx
from dotenv import load_dotenv

# Load environment variables
config_dir = os.path.join(os.path.dirname(__file__), "..", "config")
env_local = os.path.join(config_dir, ".env.local")
env_headless = os.path.join(config_dir, "firefly-headless.env")

if os.path.exists(env_local):
    load_dotenv(env_local)
if os.path.exists(env_headless):
    load_dotenv(env_headless)

# Get API configuration
API_URL = (os.getenv("FIREFLY_API_URL", "")).rstrip("/")
API_TOKEN = os.getenv("FIREFLY_API_TOKEN", "")

if not API_URL or not API_TOKEN:
    print("❌ Error: FIREFLY_API_URL or FIREFLY_API_TOKEN not found.")
    exit(1)

# Exchange Rates (Simplified for this scan)
RATES = {
    "HKD": 1.0,
    "USD": 7.82,
    "CNY": 1.10,
    "EUR": 8.50,
    "GBP": 10.00,
}

# Categories for Liquidity Analysis
ILLIQUID_KEYWORDS = ["mpf", "pension", "real estate", "property", "home", "time deposit", "locked", "mortgage", "loan", "student"]

async def fetch_accounts(client: httpx.AsyncClient, headers: Dict[str, str], acc_type: str) -> List[Dict[str, Any]]:
    url = f"{API_URL}/api/v1/accounts?type={acc_type}&limit=100"
    resp = await client.get(url, headers=headers)
    if resp.status_code != 200:
        return []
    return resp.json().get("data", [])

async def run_scan():
    headers = {
        "Authorization": f"Bearer {API_TOKEN}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    print("=" * 70)
    print("🚀 VESTRY COMPREHENSIVE FINANCIAL SCAN")
    print("=" * 70)
    print()

    async with httpx.AsyncClient(timeout=20.0) as client:
        asset_accounts = await fetch_accounts(client, headers, "asset")
        liability_accounts = await fetch_accounts(client, headers, "liabilities")

    all_assets = []
    all_liabilities = []

    total_assets_hkd = 0.0
    liquid_assets_hkd = 0.0
    total_liabilities_hkd = 0.0

    # 1. Process Assets
    for acc in asset_accounts:
        attrs = acc.get("attributes", {})
        name = attrs.get("name", "Unknown")
        balance = float(attrs.get("current_balance", 0) or 0)
        currency = attrs.get("currency_code", "HKD")
        
        rate = RATES.get(currency, 1.0)
        val_hkd = balance * rate
        
        is_illiquid = any(k in name.lower() for k in ILLIQUID_KEYWORDS)
        
        # In Firefly, asset accounts with negative balance are effectively liabilities
        if val_hkd < 0:
            all_liabilities.append({
                "name": name,
                "amount": abs(balance),
                "currency": currency,
                "val_hkd": abs(val_hkd),
                "type": "Short-term/Credit"
            })
            total_liabilities_hkd += abs(val_hkd)
        else:
            all_assets.append({
                "name": name,
                "amount": balance,
                "currency": currency,
                "val_hkd": val_hkd,
                "liquid": not is_illiquid
            })
            total_assets_hkd += val_hkd
            if not is_illiquid:
                liquid_assets_hkd += val_hkd

    # 2. Process Liabilities
    for acc in liability_accounts:
        attrs = acc.get("attributes", {})
        name = attrs.get("name", "Unknown")
        balance = float(attrs.get("current_balance", 0) or 0)
        currency = attrs.get("currency_code", "HKD")
        
        rate = RATES.get(currency, 1.0)
        val_hkd = abs(balance) * rate
        
        all_liabilities.append({
            "name": name,
            "amount": abs(balance),
            "currency": currency,
            "val_hkd": val_hkd,
            "type": "Long-term/Fixed" if any(k in name.lower() for k in ["loan", "mortgage"]) else "Other"
        })
        total_liabilities_hkd += val_hkd

    # --- Display Results ---

    print("【1. 资产明细 (ASSETS)】")
    print("-" * 70)
    for a in sorted(all_assets, key=lambda x: x['val_hkd'], reverse=True):
        tag = "[流动]" if a['liquid'] else "[非流动]"
        print(f"  {tag:<6} {a['name']:<25} : {a['amount']:>12,.2f} {a['currency']} ({a['val_hkd']:>14,.2f} HKD)")
    print(f"\n  总资产: {total_assets_hkd:,.2f} HKD (其中流动资产: {liquid_assets_hkd:,.2f} HKD)")
    print()

    print("【2. 负债明细 (LIABILITIES)】")
    print("-" * 70)
    for l in sorted(all_liabilities, key=lambda x: x['val_hkd'], reverse=True):
        print(f"  {l['type']:<15} {l['name']:<20} : {l['amount']:>12,.2f} {l['currency']} ({l['val_hkd']:>14,.2f} HKD)")
    print(f"\n  总负债: {total_liabilities_hkd:,.2f} HKD")
    print()

    # --- Analysis ---
    net_worth = total_assets_hkd - total_liabilities_hkd
    # Exclude Mortgage from Net Worth to see "Operational Net Worth"
    mortgage_val = sum(l['val_hkd'] for l in all_liabilities if "mortgage" in l['name'].lower())
    operational_net_worth = net_worth + mortgage_val

    print("=" * 70)
    print("【3. 综合财务诊断 (DIAGNOSIS)】")
    print("=" * 70)
    print(f"  账面净资产 (Net Worth)      : {net_worth:,.2f} HKD")
    print(f"  运营净资产 (Excl. Mortgage) : {operational_net_worth:,.2f} HKD")
    print(f"  资产负债率 (L/A Ratio)      : {(total_liabilities_hkd/total_assets_hkd*100 if total_assets_hkd > 0 else 0):.1f}%")
    print("-" * 70)

    if net_worth < 0:
        print("  ⚠️ 注意: 你的账面净资产为负。这通常是因为 Firefly 中只记录了房贷，")
        print("  而没有记录房产的【当前市场价值】作为资产对照。")
    
    if liquid_assets_hkd > 0:
        months_covered = liquid_assets_hkd / 50000  # Assume 50k HKD monthly burn for analysis
        print(f"  ℹ️ 流动性预测: 你的流动资产可覆盖约 {months_covered:.1} 个月的支出 (按 50k/月 估算)")

    print()
    print("💡 建议: 如果你想获得更有意义的建议，建议在资产中添加一个 'Primary Residence' 账户，")
    print("   并填入其大致的市场估值。这样系统计算出的 Net Worth 才会回归正值。")
    print("=" * 70)

if __name__ == "__main__":
    asyncio.run(run_scan())

