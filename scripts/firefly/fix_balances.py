#!/usr/bin/env python3
"""
Direct Balance Fix Script

This script directly sets opening balances based on the difference between
current Firefly balance and target balance.

Formula: Opening Balance = Target Balance - Current Balance

Usage:
  python scripts/firefly/fix_balances.py          # Preview
  python scripts/firefly/fix_balances.py --apply  # Apply fixes
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

import requests
from dotenv import load_dotenv


# Target balances from screenshot
TARGET_BALANCES = {
    # HKD Accounts
    "汇丰One": {"balance": 52832.72, "currency": "HKD"},
    "香港滙豐定期存款": {"balance": 20000.00, "currency": "HKD"},
    "香港滙豐投资账户": {"balance": 5532.66, "currency": "HKD"},
    "港纸": {"balance": 470.38, "currency": "HKD"},
    "汇财金卡": {"balance": -2151.38, "currency": "HKD"},
    
    # CNY Accounts
    "招商银行": {"balance": 3161.00, "currency": "CNY"},
    "人民币现金": {"balance": 1600.00, "currency": "CNY"},
    "工商银行": {"balance": 470.50, "currency": "CNY"},
    "花呗": {"balance": -49.83, "currency": "CNY"},
    "京东白条": {"balance": 0.00, "currency": "CNY"},
    "微信余额": {"balance": 0.00, "currency": "CNY"},
}

# Opening balance date (day before first transaction)
OPENING_DATE = "2024-12-31"


def load_env() -> None:
    env_path = os.path.join(os.path.dirname(__file__), "..", "..", "config", ".env.local")
    if os.path.exists(env_path):
        load_dotenv(env_path)


def get_api_client() -> tuple[str, dict[str, str]]:
    load_env()
    api_url = os.getenv("FIREFLY_API_URL", "").rstrip("/")
    token = os.getenv("FIREFLY_API_TOKEN", "")
    
    if not api_url or not token:
        print("[fix] Missing FIREFLY_API_URL or FIREFLY_API_TOKEN", file=sys.stderr)
        sys.exit(1)
    
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    return api_url, headers


def fetch_all_accounts(api_url: str, headers: dict[str, str]) -> dict[str, dict]:
    """Fetch all accounts from Firefly, return dict by base name."""
    accounts = {}
    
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
            for acc in data.get("data", []):
                attrs = acc["attributes"]
                name = attrs["name"]
                # Remove currency suffix for matching
                base_name = name.split(" [")[0] if " [" in name else name
                
                accounts[base_name] = {
                    "id": int(acc["id"]),
                    "name": name,
                    "balance": float(attrs.get("current_balance", 0)),
                    "currency": attrs.get("currency_code", "HKD"),
                    "opening_balance": float(attrs.get("opening_balance", 0) or 0),
                    "opening_balance_date": attrs.get("opening_balance_date"),
                }
            
            meta = data.get("meta", {}).get("pagination", {})
            if page >= meta.get("total_pages", 1):
                break
            page += 1
    
    return accounts


def set_opening_balance(
    api_url: str,
    headers: dict[str, str],
    account_id: int,
    opening_balance: float,
    date: str
) -> bool:
    """Set opening balance for an account."""
    # If opening balance is 0, clear it entirely
    if abs(opening_balance) < 0.01:
        payload = {
            "opening_balance": "",
            "opening_balance_date": "",
        }
    else:
        payload = {
            "opening_balance": str(opening_balance),
            "opening_balance_date": date,
        }
    
    resp = requests.put(
        f"{api_url}/api/v1/accounts/{account_id}",
        headers=headers,
        json=payload,
        timeout=10,
    )
    
    if resp.status_code != 200:
        print(f"[fix] API response: {resp.status_code} - {resp.text[:200]}")
    
    return resp.status_code == 200


def delete_account(api_url: str, headers: dict[str, str], account_id: int) -> bool:
    """Delete an account."""
    resp = requests.delete(
        f"{api_url}/api/v1/accounts/{account_id}",
        headers=headers,
        timeout=10,
    )
    return resp.status_code == 204


def main() -> None:
    apply_mode = "--apply" in sys.argv
    
    print(f"[fix] Balance Fix Script - {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"[fix] Mode: {'APPLY' if apply_mode else 'PREVIEW'}")
    print("")
    
    api_url, headers = get_api_client()
    accounts = fetch_all_accounts(api_url, headers)
    
    # Calculate required fixes
    fixes = []
    
    print("=" * 95)
    print("BALANCE FIXES REQUIRED")
    print("=" * 95)
    print(f"{'Account':<25} {'Current':>12} {'Target':>12} {'Curr Open':>12} {'New Open':>12}")
    print("-" * 95)
    
    for target_name, target_info in sorted(TARGET_BALANCES.items()):
        target_balance = target_info["balance"]
        
        if target_name not in accounts:
            print(f"? {target_name:<23} {'NOT FOUND':>12} {target_balance:>12,.2f}")
            continue
        
        acc = accounts[target_name]
        current_balance = acc["balance"]
        current_opening = acc["opening_balance"]
        diff = target_balance - current_balance
        
        if abs(diff) < 0.01:
            print(f"✓ {target_name:<23} {current_balance:>12,.2f} {target_balance:>12,.2f} {current_opening:>12,.2f} {'(no change)':>12}")
            continue
        
        # New opening balance = current opening + diff needed
        new_opening = current_opening + diff
        
        print(f"✗ {target_name:<23} {current_balance:>12,.2f} {target_balance:>12,.2f} {current_opening:>12,.2f} {new_opening:>12,.2f}")
        
        fixes.append({
            "name": target_name,
            "account_id": acc["id"],
            "new_opening": new_opening,
            "diff": diff,
        })
    
    print("-" * 95)
    
    # Check for [调整] accounts to delete
    adjustment_accounts = [
        (name, acc) for name, acc in accounts.items()
        if "[调整]" in name or name == "[调整]"
    ]
    
    if adjustment_accounts:
        print("")
        print("ACCOUNTS TO DELETE:")
        for name, acc in adjustment_accounts:
            print(f"  - {name}: {acc['currency']} {acc['balance']:,.2f} (ID: {acc['id']})")
    
    print("")
    print(f"Fixes needed: {len(fixes)}")
    print(f"Accounts to delete: {len(adjustment_accounts)}")
    
    if not apply_mode:
        print("")
        print("This is a preview. Run with --apply to make changes:")
        print("  python scripts/firefly/fix_balances.py --apply")
        return
    
    # Apply fixes
    print("")
    print("[fix] Applying fixes...")
    
    success = 0
    failed = 0
    
    for fix in fixes:
        if set_opening_balance(api_url, headers, fix["account_id"], fix["new_opening"], OPENING_DATE):
            print(f"[fix] ✓ {fix['name']}: opening balance set to {fix['new_opening']:,.2f}")
            success += 1
        else:
            print(f"[fix] ✗ {fix['name']}: failed to set opening balance")
            failed += 1
    
    # Delete adjustment accounts
    for name, acc in adjustment_accounts:
        if delete_account(api_url, headers, acc["id"]):
            print(f"[fix] ✓ Deleted: {name}")
        else:
            print(f"[fix] ✗ Failed to delete: {name}")
    
    print("")
    print(f"[fix] Done: {success} fixed, {failed} failed, {len(adjustment_accounts)} deleted")
    print("[fix] Run verify_balances.py to confirm")


if __name__ == "__main__":
    main()
