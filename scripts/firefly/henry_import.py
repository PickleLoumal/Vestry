"""
Smart Importer for Vestry (Project AIFO)
----------------------------------------
Parses 'henry_12m_enhanced.csv' and intelligently maps:
1. Asset Accounts (Wallets, Deposits, Investments)
2. Credit Card Accounts
3. Liability Accounts (Mortgage, Loans)
4. Opening Balance transactions
5. Tags parsing ("tag1,tag2" -> JSON list)

Usage:
    cd scripts
    python henry_import.py
"""

import csv
import os
import sys
import time

import requests
from dotenv import load_dotenv

# --- Configuration ---
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)

load_dotenv(os.path.join(PROJECT_ROOT, "config", ".env.local"))

# Get API URL - replace Docker internal hostname with localhost for local execution
_api_url = os.getenv("FIREFLY_API_URL", "http://localhost:8080")
# Replace Docker hostnames with localhost
API_URL = (
    _api_url.replace("ledger_core", "localhost")
    .replace("firefly", "localhost")
    .rstrip("/")
)

TOKEN = os.getenv("FIREFLY_API_TOKEN")
CSV_FILE = os.path.join(PROJECT_ROOT, "data", "henry_12m_enhanced.csv")

if not TOKEN:
    print("❌ Error: FIREFLY_API_TOKEN not found in config/.env.local")
    sys.exit(1)

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
}

# Internal cache: "Account Name" -> "Firefly ID"
ACCOUNT_CACHE = {}

# Known account classifications (normalized names without prefixes)
ASSET_ACCOUNTS = {
    "hsbc hkd wallet",
    "icbc cny wallet",
    "chase usd wallet",
    "hsbc time deposit",
    "ibkr usd brokerage",
    "ledger btc",
    "mpf vested",
}
CREDIT_CARDS = {"amex platinum hkd", "cmb cny credit"}
LIABILITY_ACCOUNTS = {"mortgage loan", "student loan"}


def log(msg, level="info"):
    icons = {"info": "ℹ️", "success": "✅", "warn": "⚠️", "error": "❌", "process": "🔄"}
    print(f"{icons.get(level, '')} {msg}")


# --- 1. System Cleanup ---
def clear_firefly():
    log("Cleaning up old data...", "process")

    # Delete all transactions first
    deleted_tx = 0
    try:
        page = 1
        while True:
            resp = requests.get(
                f"{API_URL}/api/v1/transactions?page={page}&limit=50", headers=HEADERS
            )
            if not resp.ok:
                break
            data = resp.json().get("data", [])
            if not data:
                break
            for tx in data:
                requests.delete(
                    f"{API_URL}/api/v1/transactions/{tx['id']}", headers=HEADERS
                )
                deleted_tx += 1
            page += 1
        log(f"Deleted {deleted_tx} transactions", "info")
    except Exception as e:
        log(f"Error deleting transactions: {e}", "warn")

    # Delete accounts (Asset/Liability/Revenue/Expense)
    deleted_acc = 0
    for acct_type in ["asset", "expense", "revenue", "liabilities"]:
        try:
            resp = requests.get(
                f"{API_URL}/api/v1/accounts?type={acct_type}&limit=100", headers=HEADERS
            )
            if resp.ok:
                for acc in resp.json().get("data", []):
                    requests.delete(
                        f"{API_URL}/api/v1/accounts/{acc['id']}", headers=HEADERS
                    )
                    deleted_acc += 1
        except Exception as e:
            log(f"Error deleting {acct_type} accounts: {e}", "warn")

    log(f"Deleted {deleted_acc} accounts", "info")
    log("System wiped clean. Waiting 2s for DB sync...", "success")
    time.sleep(2)


# --- 2. Account Creation ---
def normalize_account_name(name):
    """Normalize account name by removing prefixes and underscores."""
    return (
        name.replace("Assets:", "")
        .replace("Liabilities:", "")
        .replace("Merchant:", "")
        .replace("Expenses:", "")
        .replace("Income:", "")
        .replace("_", " ")
        .strip()
    )


def find_account_by_name(clean_name):
    """Search for an existing account by name across all types."""
    for acct_type in ["asset", "liabilities"]:
        try:
            resp = requests.get(
                f"{API_URL}/api/v1/accounts?type={acct_type}&limit=200", headers=HEADERS
            )
            if resp.ok:
                for acc in resp.json().get("data", []):
                    if acc["attributes"]["name"].lower() == clean_name.lower():
                        return acc["id"]
        except:
            pass
    return None


def get_or_create_account(
    name, currency, force_type=None, opening_balance=None, opening_date=None
):
    """Get account ID from cache or create if not exists."""

    # Normalize name
    clean_name = normalize_account_name(name)
    clean_name_lower = clean_name.lower()

    # Handle unsupported currencies (e.g., BTC -> treat as HKD equivalent)
    if currency.upper() == "BTC":
        currency = "HKD"  # Firefly doesn't support crypto currencies natively

    # Check cache first (try with and without currency)
    cache_key = f"{clean_name}:{currency}"
    if cache_key in ACCOUNT_CACHE:
        return ACCOUNT_CACHE[cache_key]

    # Also check without currency suffix
    for key, val in ACCOUNT_CACHE.items():
        if key.split(":")[0].lower() == clean_name_lower:
            ACCOUNT_CACHE[cache_key] = val
            return val

    # Determine account type, role, and extra fields
    credit_card_type = None
    monthly_payment_date = None
    liability_type = None

    if force_type:
        acct_type = force_type
        role = "defaultAsset" if force_type == "asset" else None
        if force_type == "liabilities":
            liability_type = "loan"
    elif clean_name_lower in ASSET_ACCOUNTS or name.startswith("Assets:"):
        acct_type = "asset"
        role = "defaultAsset"
    elif (
        clean_name_lower in CREDIT_CARDS
        or "credit" in clean_name_lower
        or "amex" in clean_name_lower
    ):
        acct_type = "asset"
        role = "ccAsset"
        credit_card_type = "monthlyFull"  # Required for credit cards
        monthly_payment_date = "2025-01-28"  # Required for credit cards
    elif (
        clean_name_lower in LIABILITY_ACCOUNTS
        or name.startswith("Liabilities:")
        or "loan" in clean_name_lower
        or "mortgage" in clean_name_lower
    ):
        acct_type = "liabilities"
        role = None
        # Determine liability type
        if "mortgage" in clean_name_lower:
            liability_type = "mortgage"
        else:
            liability_type = "loan"
    else:
        # Default: treat as asset
        acct_type = "asset"
        role = "defaultAsset"

    # Build payload
    payload = {
        "name": clean_name,
        "type": acct_type,
        "currency_code": currency,
        "active": True,
    }
    if role:
        payload["account_role"] = role
    if credit_card_type:
        payload["credit_card_type"] = credit_card_type
    if monthly_payment_date:
        payload["monthly_payment_date"] = monthly_payment_date
    if liability_type:
        payload["liability_type"] = liability_type
        payload["liability_direction"] = "debit"  # We owe money
        payload["interest"] = "0"
        payload["interest_period"] = "monthly"

    # Add opening balance if provided
    if opening_balance and opening_date:
        payload["opening_balance"] = str(opening_balance)
        payload["opening_balance_date"] = opening_date

    # Try to create
    try:
        resp = requests.post(
            f"{API_URL}/api/v1/accounts", json=payload, headers=HEADERS
        )

        if resp.status_code in [200, 201]:
            new_id = resp.json()["data"]["id"]
            ACCOUNT_CACHE[cache_key] = new_id
            ob_info = f", OB: {opening_balance}" if opening_balance else ""
            log(f"Created: {clean_name} ({acct_type}, {currency}{ob_info})", "success")
            return new_id
        elif resp.status_code == 422:
            # Account might exist - search for it
            existing_id = find_account_by_name(clean_name)
            if existing_id:
                ACCOUNT_CACHE[cache_key] = existing_id
                log(f"Found existing: {clean_name}", "info")
                return existing_id
            else:
                error_msg = resp.json().get("message", "")
                errors = resp.json().get("errors", {})
                log(f"Cannot create {clean_name}: {error_msg[:100]}", "warn")
                if errors:
                    log(f"  Details: {errors}", "warn")
                return None
        else:
            log(f"Failed to create {clean_name}: {resp.status_code}", "error")
            log(f"  Response: {resp.text[:300]}", "error")
            return None
    except Exception as e:
        log(f"API Error: {e}", "error")
        return None


def is_internal_account(name):
    """Check if this is an internal account (asset/liability) we need to create."""
    if not name:
        return False
    # Skip these - they are external entities, not our accounts
    skip_prefixes = [
        "Opening Balances",
        "Income:",
        "Salary",
        "Bonus",
        "Merchant:",
        "Expenses:",
    ]
    for prefix in skip_prefixes:
        if name.startswith(prefix) or name == prefix:
            return False
    # These ARE our accounts
    if name.startswith("Assets:") or name.startswith("Liabilities:"):
        return True
    # Check if it's a known account name (without prefix)
    name_lower = name.lower().replace("_", " ")
    if (
        name_lower in ASSET_ACCOUNTS
        or name_lower in CREDIT_CARDS
        or name_lower in LIABILITY_ACCOUNTS
    ):
        return True
    # Check for common account patterns
    if any(
        keyword in name_lower
        for keyword in [
            "wallet",
            "deposit",
            "credit",
            "amex",
            "brokerage",
            "mpf",
            "loan",
            "mortgage",
            "ledger",
        ]
    ):
        return True
    return False


def create_accounts_from_csv(rows):
    """Pre-scan CSV and create all needed accounts, including opening balances."""
    log("Scanning CSV for accounts and opening balances...", "process")

    # Collect unique accounts with their currencies and opening balances
    # Structure: { "Account Name": { "currency": "HKD", "opening_balance": "1000", "opening_date": "2025-01-01" } }
    accounts_needed = {}

    for r in rows:
        src = r.get("source_account", "")
        dest = r.get("destination_account", "")
        currency = r.get("currency_code", "HKD")
        amount = r.get("amount", "0")
        date = r.get("date", "")

        # Check for opening balance transactions
        if src == "Opening Balances" and is_internal_account(dest):
            key = normalize_account_name(dest)
            if key not in accounts_needed:
                accounts_needed[key] = {
                    "currency": currency,
                    "opening_balance": amount,
                    "opening_date": date,
                }
            else:
                # Update opening balance if not set
                if not accounts_needed[key].get("opening_balance"):
                    accounts_needed[key]["opening_balance"] = amount
                    accounts_needed[key]["opening_date"] = date
        elif dest == "Opening Balances" and is_internal_account(src):
            # Liability opening balance (negative)
            key = normalize_account_name(src)
            if key not in accounts_needed:
                accounts_needed[key] = {
                    "currency": currency,
                    "opening_balance": f"-{amount}",
                    "opening_date": date,
                }
            else:
                if not accounts_needed[key].get("opening_balance"):
                    accounts_needed[key]["opening_balance"] = f"-{amount}"
                    accounts_needed[key]["opening_date"] = date
        else:
            # Regular transaction - just note the account exists
            if is_internal_account(src):
                key = normalize_account_name(src)
                if key not in accounts_needed:
                    accounts_needed[key] = {"currency": currency}
            if is_internal_account(dest):
                key = normalize_account_name(dest)
                if key not in accounts_needed:
                    accounts_needed[key] = {"currency": currency}

    log(f"Found {len(accounts_needed)} unique accounts to create", "info")

    # Create accounts with opening balances
    for name, info in accounts_needed.items():
        get_or_create_account(
            name,
            info["currency"],
            opening_balance=info.get("opening_balance"),
            opening_date=info.get("opening_date"),
        )

    log(f"Account creation complete. Cache size: {len(ACCOUNT_CACHE)}", "success")


# --- 3. Transaction Import ---
def import_transactions(rows):
    log("Importing transactions...", "process")

    success_count = 0
    skip_count = 0
    error_count = 0

    # Filter out opening balance transactions (already handled in account creation)
    regular_transactions = []
    opening_count = 0

    for r in rows:
        src = r.get("source_account", "")
        dest = r.get("destination_account", "")
        if src == "Opening Balances" or dest == "Opening Balances":
            opening_count += 1
            continue  # Skip - already processed via account opening_balance field
        else:
            regular_transactions.append(r)

    log(
        f"Skipping {opening_count} opening balances (set via account field), importing {len(regular_transactions)} transactions",
        "info",
    )

    # Process regular transactions
    for idx, r in enumerate(regular_transactions):
        tx_type = r.get("type", "").lower()
        date = r.get("date", "")
        desc = r.get("description", "")
        amount = r.get("amount", "0")
        currency = r.get("currency_code", "HKD")
        src = r.get("source_account", "")
        dest = r.get("destination_account", "")
        category = r.get("category", "")
        tags_str = r.get("tags", "")
        external_id = r.get("external_id", "")

        # Skip invalid rows
        if not date or not amount or amount == "0":
            skip_count += 1
            continue

        # Build transaction payload
        tx_payload = {
            "date": date,
            "description": desc,
            "amount": str(abs(float(amount))),
            "currency_code": currency,
        }

        # Add external ID if present
        if external_id:
            tx_payload["external_id"] = external_id

        # Parse tags
        if tags_str:
            tx_payload["tags"] = [t.strip() for t in tags_str.split(",") if t.strip()]

        # Parse category
        if category:
            cat_clean = (
                category.replace("Expenses:", "").replace(":", " - ").replace("_", " ")
            )
            tx_payload["category_name"] = cat_clean

        # Determine transaction type and accounts
        firefly_type = None

        # --- Transfer (between own accounts) ---
        if tx_type == "transfer":
            if is_internal_account(src) and is_internal_account(dest):
                src_id = get_or_create_account(src, currency)
                dest_id = get_or_create_account(dest, currency)

                if src_id and dest_id:
                    firefly_type = "transfer"
                    tx_payload["source_id"] = src_id
                    tx_payload["destination_id"] = dest_id

                    # Detect cross-currency transfers by checking account names
                    # Source currency is in CSV, detect destination currency from account name
                    source_currency = currency
                    dest_currency = None

                    # Detect destination currency from account name
                    dest_name_lower = dest.lower()
                    if "hkd" in dest_name_lower:
                        dest_currency = "HKD"
                    elif "cny" in dest_name_lower:
                        dest_currency = "CNY"
                    elif "usd" in dest_name_lower:
                        dest_currency = "USD"

                    # If cross-currency transfer, add foreign_amount
                    if dest_currency and dest_currency != source_currency:
                        # Use approximate exchange rates
                        fx_rates = {
                            ("CNY", "HKD"): 1.1,  # 1 CNY ≈ 1.1 HKD
                            ("HKD", "CNY"): 0.9,  # 1 HKD ≈ 0.9 CNY
                            ("USD", "HKD"): 7.8,  # 1 USD ≈ 7.8 HKD
                            ("HKD", "USD"): 0.128,  # 1 HKD ≈ 0.128 USD
                            ("CNY", "USD"): 0.14,  # 1 CNY ≈ 0.14 USD
                            ("USD", "CNY"): 7.1,  # 1 USD ≈ 7.1 CNY
                        }

                        source_amount = float(amount)
                        rate = fx_rates.get((source_currency, dest_currency), 1.0)
                        dest_amount = source_amount * rate

                        # Firefly for transfers:
                        # - amount: in source account's currency
                        # - foreign_amount: in destination account's currency
                        tx_payload["amount"] = str(source_amount)
                        tx_payload["currency_code"] = source_currency
                        tx_payload["foreign_amount"] = str(round(dest_amount, 2))
                        tx_payload["foreign_currency_code"] = dest_currency
                else:
                    skip_count += 1
                    continue
            else:
                # One side is external
                if is_internal_account(src):
                    firefly_type = "withdrawal"
                    src_id = get_or_create_account(src, currency)
                    if src_id:
                        tx_payload["source_id"] = src_id
                        tx_payload["destination_name"] = normalize_account_name(dest)
                    else:
                        skip_count += 1
                        continue
                elif is_internal_account(dest):
                    firefly_type = "deposit"
                    dest_id = get_or_create_account(dest, currency)
                    if dest_id:
                        tx_payload["destination_id"] = dest_id
                        tx_payload["source_name"] = normalize_account_name(src)
                    else:
                        skip_count += 1
                        continue
                else:
                    skip_count += 1
                    continue

        # --- Withdrawal (expense) ---
        elif tx_type == "withdrawal":
            if is_internal_account(src):
                src_id = get_or_create_account(src, currency)
                if src_id:
                    firefly_type = "withdrawal"
                    tx_payload["source_id"] = src_id
                    dest_clean = normalize_account_name(dest).replace(":", " - ")
                    tx_payload["destination_name"] = dest_clean
                else:
                    skip_count += 1
                    continue
            else:
                skip_count += 1
                continue

        # --- Deposit (income) ---
        elif tx_type == "deposit":
            if is_internal_account(dest):
                dest_id = get_or_create_account(dest, currency)
                if dest_id:
                    firefly_type = "deposit"
                    tx_payload["destination_id"] = dest_id
                    src_clean = normalize_account_name(src)
                    tx_payload["source_name"] = src_clean
                else:
                    skip_count += 1
                    continue
            else:
                skip_count += 1
                continue

        else:
            skip_count += 1
            continue

        # Set the transaction type
        tx_payload["type"] = firefly_type

        # Build final payload
        payload = {
            "error_if_duplicate_hash": True,
            "apply_rules": False,
            "transactions": [tx_payload],
        }

        # Send to API
        try:
            resp = requests.post(
                f"{API_URL}/api/v1/transactions", json=payload, headers=HEADERS
            )

            if resp.status_code in [200, 201]:
                success_count += 1
            elif resp.status_code == 422:
                error_detail = resp.json().get("message", "")
                errors = resp.json().get("errors", {})
                if "duplicate" in error_detail.lower():
                    skip_count += 1
                else:
                    error_count += 1
                    if error_count <= 10:
                        log(f"TX Error: {desc[:40]} - {error_detail}", "warn")
                        if errors:
                            log(f"  Details: {errors}", "warn")
            else:
                error_count += 1
                if error_count <= 10:
                    log(f"TX Failed ({resp.status_code}): {desc[:40]}", "error")
                    log(f"  Response: {resp.text[:200]}", "error")

        except Exception as e:
            error_count += 1
            if error_count <= 10:
                log(f"TX Exception: {e}", "error")

        # Progress indicator
        if (idx + 1) % 50 == 0:
            sys.stdout.write(
                f"\rProgress: {idx + 1}/{len(regular_transactions)} (✅{success_count} ⏭️{skip_count} ❌{error_count})"
            )
            sys.stdout.flush()

    print()
    log(
        f"Import complete: ✅ {success_count} success, ⏭️ {skip_count} skipped, ❌ {error_count} errors",
        "success",
    )


def read_csv_skip_comments(filepath):
    """Read CSV file, skipping comment lines starting with #."""
    rows = []
    with open(filepath, encoding="utf-8-sig") as f:
        # Read all lines, filter out comments
        lines = [line for line in f if not line.strip().startswith("#")]
        reader = csv.DictReader(lines)
        for row in reader:
            # Skip empty rows
            if row.get("date") and row.get("amount"):
                rows.append(row)
    return rows


# --- Main Execution ---
if __name__ == "__main__":
    log("Vestry Smart Importer", "info")
    log(f"API URL: {API_URL}", "info")
    log(f"CSV File: {CSV_FILE}", "info")

    # Check CSV existence
    if not os.path.exists(CSV_FILE):
        log(f"File not found: {CSV_FILE}", "error")
        sys.exit(1)

    # Confirm before wiping
    print("\n⚠️  This will DELETE all existing Firefly data!")
    confirm = input("Type 'yes' to continue: ").strip().lower()
    if confirm != "yes":
        log("Aborted by user.", "warn")
        sys.exit(0)

    # 1. Wipe existing data
    clear_firefly()

    # 2. Read CSV (skip comment lines)
    rows = read_csv_skip_comments(CSV_FILE)
    log(f"Loaded {len(rows)} transactions from CSV", "info")

    # 3. Create accounts
    create_accounts_from_csv(rows)

    # 4. Import transactions
    import_transactions(rows)

    log("All done! 🎉", "success")
