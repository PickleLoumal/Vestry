#!/usr/bin/env python3
"""
Balance Calibration Script for Vestry

This script:
1. Parses the Cookie CSV to calculate net flows per account
2. Uses target ending balances (from screenshot) to calculate required opening balances
3. Creates opening balance transactions in Firefly III

Formula: Opening Balance = Target Ending Balance - Net Flow from CSV

Usage:
  python scripts/firefly/calibrate_balances.py <path_to_csv>
  python scripts/firefly/calibrate_balances.py --apply <path_to_csv>  # Actually apply to Firefly
"""
from __future__ import annotations

import csv
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv


# =============================================================================
# TARGET BALANCES FROM SCREENSHOT (2026-01-26)
# Update these values based on your actual screenshot
# =============================================================================
TARGET_BALANCES = {
    # HKD Accounts
    "汇丰One": {"balance": 52832.72, "currency": "HKD", "type": "asset"},
    "香港滙豐定期存款": {"balance": 20000.00, "currency": "HKD", "type": "asset"},
    "香港滙豐投资账户": {"balance": 5532.66, "currency": "HKD", "type": "asset"},
    "港纸": {"balance": 470.38, "currency": "HKD", "type": "cash"},
    "汇财金卡": {"balance": -2151.38, "currency": "HKD", "type": "credit"},  # Negative = owed
    
    # CNY Accounts
    "招商银行": {"balance": 3161.00, "currency": "CNY", "type": "asset"},
    "人民币现金": {"balance": 1600.00, "currency": "CNY", "type": "cash"},
    "工商银行": {"balance": 470.50, "currency": "CNY", "type": "asset"},
    "花呗": {"balance": -49.83, "currency": "CNY", "type": "credit"},  # Negative = owed
    "京东白条": {"balance": 0.00, "currency": "CNY", "type": "credit"},
    
    # Other accounts
    "微信余额": {"balance": 0.00, "currency": "CNY", "type": "asset"},
    
    # Internal adjustment account (will be deleted, but include for completeness)
    # "[调整]": {"balance": 0.00, "currency": "HKD", "type": "asset"},
}

TARGET_DATE = "2026-01-26"  # The date of the screenshot


# =============================================================================
# CSV PARSING
# =============================================================================
def parse_amount(amount_str: str) -> float:
    cleaned = re.sub(r"[^\d.\-]", "", amount_str.replace(",", ""))
    return float(cleaned) if cleaned else 0.0


def normalize_account_name(name: str) -> str:
    """Remove card number suffix like (3197) or (7486)"""
    normalized = re.sub(r"\(\d{4}\)$", "", name)
    return normalized.strip()


def parse_csv_flows(filepath: Path) -> dict[str, dict[str, float]]:
    """
    Parse CSV and calculate net flows per account per currency.
    
    Returns: {account_name: {currency: net_flow}}
    """
    flows: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    
    with filepath.open(encoding="utf-8-sig") as f:
        reader_raw = csv.reader(f)
        first_row = next(reader_raw, [])
        
        if first_row and "Cookie账单" in first_row[0]:
            header = next(reader_raw, [])
        else:
            header = first_row
        
        if not header:
            return dict(flows)
        
        reader = csv.DictReader(f, fieldnames=header)
        
        for row in reader:
            if not row.get("时间") or row.get("时间") == "时间":
                continue
            
            try:
                flow = row["收支"]
                amount = parse_amount(row["金额"])
                currency = row["币种"]
                wallet = normalize_account_name(row.get("卡包", ""))
                category = row.get("一级分类", "")
                description = row.get("备注", "")
                
                if not wallet:
                    continue
                
                # Skip balance adjustments - they're already calibrating
                if "更新余额" in description:
                    continue
                
                # For transfers, we need to track both sides
                # But since Cookie records both sides, each wallet sees its own flow
                
                if flow == "收入":
                    flows[wallet][currency] += amount
                elif flow == "支出":
                    flows[wallet][currency] -= amount
                    
            except Exception as e:
                print(f"[calibrate] Error parsing row: {e}", file=sys.stderr)
    
    return dict(flows)


def get_earliest_date(filepath: Path) -> str:
    """Get the earliest transaction date from CSV"""
    earliest = None
    
    with filepath.open(encoding="utf-8-sig") as f:
        reader_raw = csv.reader(f)
        first_row = next(reader_raw, [])
        
        if first_row and "Cookie账单" in first_row[0]:
            header = next(reader_raw, [])
        else:
            header = first_row
        
        if not header:
            return "2025-01-01"
        
        reader = csv.DictReader(f, fieldnames=header)
        
        for row in reader:
            if not row.get("时间") or row.get("时间") == "时间":
                continue
            try:
                dt = datetime.strptime(row["时间"], "%Y-%m-%d %H:%M")
                if earliest is None or dt < earliest:
                    earliest = dt
            except:
                pass
    
    if earliest:
        # Return day before earliest transaction
        opening_date = earliest - timedelta(days=1)
        return opening_date.strftime("%Y-%m-%d")
    return "2025-01-01"


# =============================================================================
# BALANCE CALCULATION
# =============================================================================
def calculate_opening_balances(
    flows: dict[str, dict[str, float]],
    target_balances: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """
    Calculate opening balances needed to reach target ending balances.
    
    Opening Balance = Target Ending Balance - Net Flow
    """
    opening_balances = []
    
    for account_name, target_info in target_balances.items():
        target_balance = target_info["balance"]
        currency = target_info["currency"]
        account_type = target_info["type"]
        
        # Get net flow for this account/currency
        net_flow = flows.get(account_name, {}).get(currency, 0.0)
        
        # Calculate required opening balance
        opening_balance = target_balance - net_flow
        
        opening_balances.append({
            "account": account_name,
            "currency": currency,
            "type": account_type,
            "target_balance": target_balance,
            "net_flow": net_flow,
            "opening_balance": opening_balance,
        })
    
    return opening_balances


# =============================================================================
# FIREFLY API
# =============================================================================
def load_env() -> None:
    env_path = os.path.join(os.path.dirname(__file__), "..", "..", "config", ".env.local")
    if os.path.exists(env_path):
        load_dotenv(env_path)


def get_api_client() -> tuple[str, dict[str, str]]:
    load_env()
    api_url = os.getenv("FIREFLY_API_URL", "").rstrip("/")
    token = os.getenv("FIREFLY_API_TOKEN", "")
    
    if not api_url or not token:
        print("[calibrate] Missing FIREFLY_API_URL or FIREFLY_API_TOKEN", file=sys.stderr)
        return "", {}
    
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    return api_url, headers


def get_or_create_account(
    api_url: str,
    headers: dict[str, str],
    name: str,
    currency: str,
    account_type: str
) -> int | None:
    """Get or create an asset account in Firefly"""
    
    # Search existing
    resp = requests.get(
        f"{api_url}/api/v1/accounts?type=asset",
        headers=headers,
        timeout=10,
    )
    if resp.status_code == 200:
        for acc in resp.json().get("data", []):
            if acc["attributes"]["name"] == name:
                return int(acc["id"])
    
    # Also check liabilities for credit cards
    if account_type == "credit":
        resp = requests.get(
            f"{api_url}/api/v1/accounts?type=liabilities",
            headers=headers,
            timeout=10,
        )
        if resp.status_code == 200:
            for acc in resp.json().get("data", []):
                if acc["attributes"]["name"] == name:
                    return int(acc["id"])
    
    # Determine account role
    if account_type == "credit":
        payload = {
            "name": name,
            "type": "asset",
            "account_role": "ccAsset",
            "currency_code": currency,
            "credit_card_type": "monthlyFull",
            "monthly_payment_date": "2025-01-15",
        }
    elif account_type == "cash":
        payload = {
            "name": name,
            "type": "asset",
            "account_role": "cashWalletAsset",
            "currency_code": currency,
        }
    else:
        payload = {
            "name": name,
            "type": "asset",
            "account_role": "defaultAsset",
            "currency_code": currency,
        }
    
    resp = requests.post(
        f"{api_url}/api/v1/accounts",
        headers=headers,
        json=payload,
        timeout=10,
    )
    if resp.status_code in (200, 201):
        return int(resp.json()["data"]["id"])
    
    print(f"[calibrate] Failed to create account {name}: {resp.text}", file=sys.stderr)
    return None


def create_opening_balance_transaction(
    api_url: str,
    headers: dict[str, str],
    account_name: str,
    account_id: int,
    amount: float,
    currency: str,
    date: str
) -> bool:
    """Create an opening balance transaction in Firefly"""
    
    # For positive balance: deposit from "(opening balance)"
    # For negative balance: withdrawal to "(opening balance)"
    
    if amount >= 0:
        payload = {
            "transactions": [{
                "type": "opening-balance",
                "date": date,
                "amount": str(abs(amount)),
                "currency_code": currency,
                "description": f"Opening balance for {account_name}",
                "destination_id": str(account_id),
            }]
        }
    else:
        payload = {
            "transactions": [{
                "type": "opening-balance",
                "date": date,
                "amount": str(abs(amount)),
                "currency_code": currency,
                "description": f"Opening balance for {account_name}",
                "source_id": str(account_id),
            }]
        }
    
    resp = requests.post(
        f"{api_url}/api/v1/transactions",
        headers=headers,
        json=payload,
        timeout=10,
    )
    
    if resp.status_code in (200, 201):
        return True
    
    print(f"[calibrate] Failed to create opening balance for {account_name}: {resp.text}", file=sys.stderr)
    return False


def update_account_opening_balance(
    api_url: str,
    headers: dict[str, str],
    account_id: int,
    opening_balance: float,
    date: str
) -> bool:
    """Update account with opening balance via PATCH"""
    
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
    
    if resp.status_code in (200, 201):
        return True
    
    print(f"[calibrate] Failed to update account {account_id}: {resp.text}", file=sys.stderr)
    return False


# =============================================================================
# MAIN
# =============================================================================
def main() -> None:
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python scripts/firefly/calibrate_balances.py <path_to_csv>")
        print("  python scripts/firefly/calibrate_balances.py --apply <path_to_csv>")
        print("")
        print("First run without --apply to preview the calculations.")
        sys.exit(1)
    
    apply_mode = "--apply" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--apply"]
    
    if not args:
        print("[calibrate] No CSV file specified", file=sys.stderr)
        sys.exit(1)
    
    filepath = Path(args[0]).expanduser().resolve()
    if not filepath.exists():
        print(f"[calibrate] File not found: {filepath}", file=sys.stderr)
        sys.exit(1)
    
    print(f"[calibrate] Parsing CSV: {filepath}")
    
    # Parse CSV flows
    flows = parse_csv_flows(filepath)
    earliest_date = get_earliest_date(filepath)
    
    print(f"[calibrate] Opening balance date: {earliest_date}")
    print(f"[calibrate] Target balance date: {TARGET_DATE}")
    print("")
    
    # Calculate opening balances
    opening_balances = calculate_opening_balances(flows, TARGET_BALANCES)
    
    # Print summary
    print("=" * 80)
    print("BALANCE CALIBRATION SUMMARY")
    print("=" * 80)
    print(f"{'Account':<25} {'Currency':<6} {'Net Flow':>12} {'Target':>12} {'Opening':>12}")
    print("-" * 80)
    
    total_opening_hkd = 0.0
    total_opening_cny = 0.0
    
    for ob in sorted(opening_balances, key=lambda x: (x["currency"], x["account"])):
        print(
            f"{ob['account']:<25} "
            f"{ob['currency']:<6} "
            f"{ob['net_flow']:>12,.2f} "
            f"{ob['target_balance']:>12,.2f} "
            f"{ob['opening_balance']:>12,.2f}"
        )
        
        if ob["currency"] == "HKD":
            total_opening_hkd += ob["opening_balance"]
        elif ob["currency"] == "CNY":
            total_opening_cny += ob["opening_balance"]
    
    print("-" * 80)
    print(f"Total Opening Balance (HKD): {total_opening_hkd:,.2f}")
    print(f"Total Opening Balance (CNY): {total_opening_cny:,.2f}")
    print("=" * 80)
    
    if not apply_mode:
        print("")
        print("This is a preview. To apply these opening balances to Firefly, run:")
        print(f"  python scripts/firefly/calibrate_balances.py --apply \"{filepath}\"")
        return
    
    # Apply to Firefly
    print("")
    print("[calibrate] Applying opening balances to Firefly...")
    
    api_url, headers = get_api_client()
    if not api_url:
        print("[calibrate] Cannot connect to Firefly (missing config)", file=sys.stderr)
        sys.exit(1)
    
    success = 0
    failed = 0
    
    for ob in opening_balances:
        if abs(ob["opening_balance"]) < 0.01:
            print(f"[calibrate] Skipping {ob['account']} (opening balance ~0)")
            continue
        
        # Get or create account
        account_id = get_or_create_account(
            api_url, headers,
            ob["account"], ob["currency"], ob["type"]
        )
        
        if not account_id:
            failed += 1
            continue
        
        # Update account with opening balance
        if update_account_opening_balance(
            api_url, headers,
            account_id, ob["opening_balance"], earliest_date
        ):
            print(f"[calibrate] ✓ {ob['account']}: {ob['currency']} {ob['opening_balance']:,.2f}")
            success += 1
        else:
            failed += 1
    
    print("")
    print(f"[calibrate] Done: {success} succeeded, {failed} failed")


if __name__ == "__main__":
    main()
