#!/usr/bin/env python3
"""
Balance Verification Script for Vestry

Fetches current balances from Firefly III and compares with target values.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

import requests
from dotenv import load_dotenv


# Target balances from screenshot (same as calibrate_balances.py)
TARGET_BALANCES = {
    "汇丰One": {"balance": 52832.72, "currency": "HKD"},
    "香港滙豐定期存款": {"balance": 20000.00, "currency": "HKD"},
    "香港滙豐投资账户": {"balance": 5532.66, "currency": "HKD"},
    "港纸": {"balance": 470.38, "currency": "HKD"},
    "汇财金卡": {"balance": -2151.38, "currency": "HKD"},
    "招商银行": {"balance": 3161.00, "currency": "CNY"},
    "人民币现金": {"balance": 1600.00, "currency": "CNY"},
    "工商银行": {"balance": 470.50, "currency": "CNY"},
    "花呗": {"balance": -49.83, "currency": "CNY"},
    "京东白条": {"balance": 0.00, "currency": "CNY"},
    "微信余额": {"balance": 0.00, "currency": "CNY"},
}


def load_env() -> None:
    env_path = os.path.join(os.path.dirname(__file__), "..", "..", "config", ".env.local")
    if os.path.exists(env_path):
        load_dotenv(env_path)


def get_api_client() -> tuple[str, dict[str, str]]:
    load_env()
    api_url = os.getenv("FIREFLY_API_URL", "").rstrip("/")
    token = os.getenv("FIREFLY_API_TOKEN", "")
    
    if not api_url or not token:
        print("[verify] Missing FIREFLY_API_URL or FIREFLY_API_TOKEN", file=sys.stderr)
        sys.exit(1)
    
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    return api_url, headers


def fetch_all_accounts(api_url: str, headers: dict[str, str]) -> list[dict]:
    """Fetch all accounts from Firefly"""
    accounts = []
    
    for acc_type in ["asset", "liabilities"]:
        page = 1
        while True:
            resp = requests.get(
                f"{api_url}/api/v1/accounts?type={acc_type}&page={page}",
                headers=headers,
                timeout=30,
            )
            if resp.status_code != 200:
                break
            
            data = resp.json()
            accounts.extend(data.get("data", []))
            
            # Check for more pages
            meta = data.get("meta", {}).get("pagination", {})
            if page >= meta.get("total_pages", 1):
                break
            page += 1
    
    return accounts


def main() -> None:
    print(f"[verify] Checking balances at {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("")
    
    api_url, headers = get_api_client()
    accounts = fetch_all_accounts(api_url, headers)
    
    # Build balance map
    current_balances: dict[str, dict] = {}
    for acc in accounts:
        attrs = acc["attributes"]
        name = attrs["name"]
        # Remove currency suffix like " [CNY]" for matching
        base_name = name.split(" [")[0] if " [" in name else name
        balance = float(attrs.get("current_balance", 0))
        currency = attrs.get("currency_code", "HKD")
        
        current_balances[base_name] = {
            "balance": balance,
            "currency": currency,
            "full_name": name,
        }
    
    # Print all accounts
    print("=" * 90)
    print("CURRENT FIREFLY BALANCES")
    print("=" * 90)
    print(f"{'Account':<30} {'Currency':<6} {'Current':>15} {'Target':>15} {'Diff':>15}")
    print("-" * 90)
    
    total_hkd = 0.0
    total_cny = 0.0
    matched = 0
    mismatched = 0
    
    # First show accounts we're tracking
    for target_name, target_info in sorted(TARGET_BALANCES.items()):
        target_balance = target_info["balance"]
        target_currency = target_info["currency"]
        
        if target_name in current_balances:
            current = current_balances[target_name]
            current_balance = current["balance"]
            diff = current_balance - target_balance
            
            status = "✓" if abs(diff) < 0.01 else "✗"
            if abs(diff) < 0.01:
                matched += 1
            else:
                mismatched += 1
            
            print(
                f"{status} {target_name:<28} "
                f"{target_currency:<6} "
                f"{current_balance:>15,.2f} "
                f"{target_balance:>15,.2f} "
                f"{diff:>+15,.2f}"
            )
            
            if target_currency == "HKD":
                total_hkd += current_balance
            elif target_currency == "CNY":
                total_cny += current_balance
        else:
            print(
                f"? {target_name:<28} "
                f"{target_currency:<6} "
                f"{'NOT FOUND':>15} "
                f"{target_balance:>15,.2f} "
                f"{'-':>15}"
            )
            mismatched += 1
    
    print("-" * 90)
    
    # Show other accounts not in target list
    other_accounts = [
        (name, info) for name, info in current_balances.items()
        if name not in TARGET_BALANCES
    ]
    
    if other_accounts:
        print("")
        print("OTHER ACCOUNTS (not in target list):")
        for name, info in sorted(other_accounts):
            print(f"  {name}: {info['currency']} {info['balance']:,.2f}")
            if info['currency'] == "HKD":
                total_hkd += info['balance']
            elif info['currency'] == "CNY":
                total_cny += info['balance']
    
    print("")
    print("=" * 90)
    print("SUMMARY")
    print("=" * 90)
    print(f"Total HKD: {total_hkd:,.2f}")
    print(f"Total CNY: {total_cny:,.2f}")
    print(f"Matched: {matched}, Mismatched: {mismatched}")
    
    if mismatched == 0:
        print("")
        print("✓ All balances match target!")
    else:
        print("")
        print("✗ Some balances don't match. Run calibrate_balances.py --apply to fix.")


if __name__ == "__main__":
    main()
