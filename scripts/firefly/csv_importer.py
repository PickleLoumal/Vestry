"""
CSV Importer for Vestry - imports Cookie App billing exports to Firefly III.

Uses EXACTLY the same logic as smart_import.py:
1. Parse metadata to get transferBillsId
2. Skip balance adjustments (更新余额 with non-round amounts)
3. Skip paired transfers (has transferBillsId)
4. Convert all amounts to HKD (single currency)
5. Only import real income/expense
"""

from __future__ import annotations

import base64
import csv
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

import requests
from dotenv import load_dotenv


# Exchange rates to HKD (same as smart_import.py)
EXCHANGE_RATES_TO_HKD = {
    "HKD": Decimal("1"),
    "CNY": Decimal("1.08"),
    "USD": Decimal("7.78"),
    "GBP": Decimal("9.85"),
    "EUR": Decimal("8.45"),
}

# Current balances from Cookie app (2026-01-26)
# All converted to HKD for single currency
CURRENT_BALANCES_HKD: dict[str, Decimal] = {
    "人民币现金": Decimal("1600") * Decimal("1.08"),      # CN¥1,600 → HKD 1,728
    "港纸": Decimal("470.38"),                            # HK$470.38
    "招商银行": Decimal("3161") * Decimal("1.08"),        # CN¥3,161 → HKD 3,413.88
    "汇丰One": Decimal("52832.72"),                       # HK$52,832.72
    "工商银行": Decimal("470.5") * Decimal("1.08"),       # CN¥470.5 → HKD 508.14
    "花呗": Decimal("49.83") * Decimal("1.08"),           # CN¥49.83 → HKD 53.82
    "京东白条": Decimal("0"),                              # CN¥0 → HKD 0
    "汇财金卡": Decimal("-2151.38"),                      # -HK$2,151.38 (liability)
    "香港滙豐投资账户": Decimal("5532.66"),                # HK$5,532.66
    "香港滙豐定期存款": Decimal("20000"),                  # HK$20,000
}

# Account name mapping (CSV account name -> standardized name)
ACCOUNT_NAME_MAP: dict[str, str] = {
    "汇丰One(3197)": "汇丰One",
    "汇财金卡(7486)": "汇财金卡",
    "微信余额": "微信",
    "微信": "微信",
}


def load_env() -> None:
    """Load environment variables from config/.env.local if present."""
    env_path = os.path.join(os.path.dirname(__file__), "..", "..", "config", ".env.local")
    load_dotenv(env_path)


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        print(f"[vestry:import] Missing required env var: {name}", file=sys.stderr)
        sys.exit(1)
    return value


def get_api_client() -> tuple[str, dict[str, str]]:
    """Get API URL and headers."""
    load_env()
    api_url = require_env("FIREFLY_API_URL").rstrip("/")
    token = require_env("FIREFLY_API_TOKEN")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    return api_url, headers


def convert_to_hkd(amount: Decimal, currency: str) -> Decimal:
    """Convert amount to HKD"""
    rate = EXCHANGE_RATES_TO_HKD.get(currency, Decimal("1"))
    return (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_metadata(meta_b64: str) -> dict:
    """Parse base64-encoded metadata JSON"""
    if not meta_b64:
        return {}
    try:
        decoded = base64.b64decode(meta_b64).decode("utf-8")
        return json.loads(decoded)
    except Exception:
        return {}


def parse_amount(amount_str: str) -> tuple[Decimal, str]:
    """Parse amount string like 'HK$1,234.56' or 'CN¥100'"""
    clean = amount_str.replace(",", "").strip()
    
    if clean.startswith("HK$"):
        return Decimal(clean[3:]), "HKD"
    elif clean.startswith("CN¥"):
        return Decimal(clean[3:]), "CNY"
    elif clean.startswith("$"):
        return Decimal(clean[1:]), "USD"
    elif clean.startswith("£"):
        return Decimal(clean[1:]), "GBP"
    elif clean.startswith("€"):
        return Decimal(clean[1:]), "EUR"
    else:
        try:
            return Decimal(clean), "UNKNOWN"
        except Exception:
            return Decimal("0"), "UNKNOWN"


@dataclass
class RawTransaction:
    """Raw transaction from CSV (same as smart_import.py)"""
    id: str
    time: datetime
    type: Literal["收入", "支出"]
    category_l1: str
    category_l2: str
    amount: Decimal
    currency: str
    description: str
    account: str
    ledger_tag: str
    normal_tag: str
    metadata: dict
    line_number: int
    
    @property
    def not_include_ei(self) -> bool:
        """Check if transaction is marked as not included in expense/income"""
        return self.metadata.get("notIncludeEI", False)


@dataclass 
class ProcessedTransaction:
    """Processed transaction with classification (same as smart_import.py)"""
    raw: RawTransaction
    amount_hkd: Decimal
    processed_type: Literal["expense", "income", "transfer", "repayment", "balance_adj"]
    exclude_from_report: bool  # True for internal transfers, balance adj


def is_balance_adjustment(tx: RawTransaction) -> bool:
    """Check if transaction is a pure balance adjustment (not real money movement)
    
    EXACT SAME LOGIC as smart_import.py:
    Exclude if:
    1. Description contains "更新余额"
    2. AND amount is NOT a round number (divisible by 1000)
    
    Round number "更新余额" (like 20000 CNY) are likely real income/expense.
    Odd amounts (like 691.44 CNY) are likely just balance corrections.
    
    Special case: HSBC One with decimal amount > 10000 is real income (not adjustment)
    """
    if "更新余额" not in tx.description:
        return False
    
    # Special case: HSBC One with decimal amount > 10000 is real income
    account_normalized = tx.account if tx.account else "未选"
    if account_normalized == "汇丰One(3197)":
        # Check if amount has decimals and is > 10000
        if tx.amount > 10000 and tx.amount % 1 != 0:
            return False  # Not a balance adjustment, count it as real income
    
    # Check if amount is a round number (divisible by 1000)
    # If it's round, it's likely real income/expense, not a correction
    if tx.amount % 1000 == 0 and tx.amount >= 1000:
        return False  # Not a balance adjustment, count it
    
    return True  # Odd amount, likely a correction, exclude it


def is_paired_transfer(tx: RawTransaction) -> bool:
    """Check if transaction is a paired internal transfer (has transferBillsId)
    
    EXACT SAME LOGIC as smart_import.py
    """
    # Only exclude if it's a transfer category AND has a paired transaction
    if tx.category_l1 not in {"转入", "转出", "还款"}:
        return False
    
    # Check if it has a paired transaction in metadata
    transfer_ids = tx.metadata.get("transferBillsId", [])
    return len(transfer_ids) > 0


def normalize_account(account: str) -> str:
    """Normalize account name using the mapping."""
    if account in ACCOUNT_NAME_MAP:
        return ACCOUNT_NAME_MAP[account]
    # Remove card number suffix like (3197)
    normalized = re.sub(r"\(\d{4}\)$", "", account).strip()
    if normalized == "微信余额":
        return "微信"
    return normalized


def process_transactions(raw_txs: list[RawTransaction]) -> list[ProcessedTransaction]:
    """Process raw transactions into classified transactions
    
    EXACT SAME LOGIC as smart_import.py
    """
    processed = []
    
    for tx in raw_txs:
        amount_hkd = convert_to_hkd(tx.amount, tx.currency)
        
        # Determine type
        if is_balance_adjustment(tx):
            proc_type = "balance_adj"
            exclude = True
        elif is_paired_transfer(tx):
            # Only exclude paired transfers (has transferBillsId)
            proc_type = "repayment" if tx.category_l1 == "还款" else "transfer"
            exclude = True
        else:
            # Unpaired 转入/转出 are treated as real income/expense
            proc_type = "income" if tx.type == "收入" else "expense"
            exclude = False
        
        # Normalize account name
        account = tx.account
        if account == "微信余额":
            account = "微信"
        
        processed.append(ProcessedTransaction(
            raw=tx,
            amount_hkd=amount_hkd,
            processed_type=proc_type,
            exclude_from_report=exclude,
        ))
    
    return processed


def calculate_net_change_per_account(
    processed: list[ProcessedTransaction],
) -> dict[str, Decimal]:
    """Calculate net change per account from transactions.
    
    Net change = sum(income) - sum(expense)
    Only counts transactions that are NOT excluded (real income/expense)
    """
    net_change: dict[str, Decimal] = {}
    
    for ptx in processed:
        if ptx.exclude_from_report:
            continue  # Skip balance adjustments and paired transfers
        
        account = normalize_account(ptx.raw.account)
        
        if account not in net_change:
            net_change[account] = Decimal("0")
        
        if ptx.processed_type == "income":
            net_change[account] += ptx.amount_hkd
        elif ptx.processed_type == "expense":
            net_change[account] -= ptx.amount_hkd
    
    return net_change


def calculate_opening_balances(
    processed: list[ProcessedTransaction],
) -> dict[str, Decimal]:
    """Calculate opening balance for each account.
    
    Opening Balance = Current Balance - Net Change
    
    This allows us to backfill the opening balance so that after
    importing all transactions, the final balance matches the current balance.
    """
    net_change = calculate_net_change_per_account(processed)
    opening_balances: dict[str, Decimal] = {}
    
    print("\n[vestry:balance] Calculating opening balances...")
    print("-" * 60)
    
    for account, current_balance in CURRENT_BALANCES_HKD.items():
        change = net_change.get(account, Decimal("0"))
        opening = current_balance - change
        opening_balances[account] = opening.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        
        print(f"  {account:<20} Current: {current_balance:>12.2f} HKD")
        print(f"  {'':<20} Change:  {change:>+12.2f} HKD")
        print(f"  {'':<20} Opening: {opening:>12.2f} HKD")
        print()
    
    # Also handle accounts that appear in transactions but not in CURRENT_BALANCES
    for account in net_change:
        if account not in CURRENT_BALANCES_HKD:
            print(f"  [WARN] {account}: No current balance defined, assuming 0")
            opening_balances[account] = -net_change[account]
    
    return opening_balances


def get_earliest_transaction_date(processed: list[ProcessedTransaction]) -> datetime:
    """Get the earliest transaction date for opening balance date."""
    earliest = None
    for ptx in processed:
        if earliest is None or ptx.raw.time < earliest:
            earliest = ptx.raw.time
    
    # Set opening balance date to one day before the earliest transaction
    if earliest:
        from datetime import timedelta
        return earliest - timedelta(days=1)
    return datetime(2025, 1, 1)


def clear_database() -> None:
    """Delete all transactions and accounts from Firefly III."""
    api_url, headers = get_api_client()

    # Delete all transactions
    print("[vestry:clear] Deleting all transactions...")
    deleted_tx = 0
    while True:
        resp = requests.get(
            f"{api_url}/api/v1/transactions?limit=50", headers=headers, timeout=30
        )
        if resp.status_code != 200:
            break
        data = resp.json().get("data", [])
        if not data:
            break
        for tx in data:
            tx_id = tx["id"]
            del_resp = requests.delete(
                f"{api_url}/api/v1/transactions/{tx_id}", headers=headers, timeout=10
            )
            if del_resp.status_code == 204:
                deleted_tx += 1
        print(f"[vestry:clear] Deleted {deleted_tx} transactions so far...")
    print(f"[vestry:clear] Deleted {deleted_tx} transactions total")

    # Delete all accounts
    print("[vestry:clear] Deleting all accounts...")
    deleted_acc = 0
    for acc_type in ["asset", "expense", "revenue", "liabilities"]:
        while True:
            resp = requests.get(
                f"{api_url}/api/v1/accounts?type={acc_type}&limit=50",
                headers=headers,
                timeout=30,
            )
            if resp.status_code != 200:
                break
            data = resp.json().get("data", [])
            if not data:
                break
            for acc in data:
                acc_id = acc["id"]
                del_resp = requests.delete(
                    f"{api_url}/api/v1/accounts/{acc_id}", headers=headers, timeout=10
                )
                if del_resp.status_code == 204:
                    deleted_acc += 1
    print(f"[vestry:clear] Deleted {deleted_acc} accounts")
    print("[vestry:clear] Database cleared!")


class FireflyImporter:
    """Handles importing transactions to Firefly III."""

    def __init__(self):
        self.api_url, self.headers = get_api_client()
        self.asset_accounts: dict[str, int] = {}  # name -> id

    def get_or_create_asset_account(
        self, 
        name: str, 
        opening_balance: Decimal | None = None,
        opening_balance_date: datetime | None = None,
    ) -> int | None:
        """Get or create an asset account (银行卡、钱包等).
        
        All accounts use HKD as single currency.
        If opening_balance is provided, sets it when creating the account.
        """
        if name in self.asset_accounts:
            return self.asset_accounts[name]

        # Search existing
        resp = requests.get(
            f"{self.api_url}/api/v1/accounts?type=asset",
            headers=self.headers,
            timeout=10,
        )
        if resp.status_code == 200:
            for acc in resp.json().get("data", []):
                acc_name = acc["attributes"]["name"]
                if acc_name == name:
                    self.asset_accounts[name] = int(acc["id"])
                    return self.asset_accounts[name]

        # Determine account role
        account_role = "defaultAsset"
        is_credit = False
        is_liability = opening_balance is not None and opening_balance < 0

        if any(x in name for x in ["信用", "金卡", "白条", "花呗", "汇财"]):
            account_role = "ccAsset"
            is_credit = True
        elif any(x in name for x in ["投资", "理财", "定期"]):
            account_role = "savingAsset"
        elif any(x in name for x in ["现金", "港纸", "cash"]):
            account_role = "cashWalletAsset"

        # Create account with HKD as single currency
        payload: dict[str, Any] = {
            "name": name,
            "type": "asset",
            "account_role": account_role,
            "currency_code": "HKD",
        }
        
        # Set opening balance if provided
        if opening_balance is not None:
            # Firefly expects positive amounts, handle negative separately
            if opening_balance < 0:
                # For liabilities, we store the absolute value
                payload["opening_balance"] = str(abs(opening_balance))
                payload["liability_type"] = "debt"
                payload["liability_direction"] = "debit"
            else:
                payload["opening_balance"] = str(opening_balance)
            
            if opening_balance_date:
                payload["opening_balance_date"] = opening_balance_date.strftime("%Y-%m-%d")
        
        if is_credit:
            payload["credit_card_type"] = "monthlyFull"
            payload["monthly_payment_date"] = "2025-01-15"

        resp = requests.post(
            f"{self.api_url}/api/v1/accounts",
            headers=self.headers,
            json=payload,
            timeout=10,
        )
        if resp.status_code in (200, 201):
            acc_id = int(resp.json()["data"]["id"])
            self.asset_accounts[name] = acc_id
            ob_str = f" (opening: {opening_balance:,.2f} HKD)" if opening_balance else ""
            print(f"[vestry:import] Created asset account: {name}{ob_str}")
            return acc_id

        print(
            f"[vestry:import] Failed to create asset account {name}: {resp.text}",
            file=sys.stderr,
        )
        return None
    
    def create_all_accounts_with_opening_balances(
        self,
        opening_balances: dict[str, Decimal],
        opening_date: datetime,
    ) -> None:
        """Create all accounts with their opening balances upfront."""
        print("\n[vestry:import] Creating accounts with opening balances...")
        
        for name, balance in opening_balances.items():
            self.get_or_create_asset_account(name, balance, opening_date)

    def create_withdrawal(self, ptx: ProcessedTransaction) -> bool:
        """Create a withdrawal (expense) transaction in HKD."""
        tx = ptx.raw
        account = normalize_account(tx.account)
            
        wallet_id = self.get_or_create_asset_account(account)
        if not wallet_id:
            return False

        tx_data = {
            "type": "withdrawal",
            "date": tx.time.strftime("%Y-%m-%dT%H:%M:%S"),
            "amount": str(ptx.amount_hkd),  # Use HKD amount
            "description": tx.description or tx.category_l1,
            "currency_code": "HKD",  # Single currency
            "source_id": wallet_id,
            "destination_name": tx.category_l1,
        }
        if tx.category_l2:
            tx_data["category_name"] = tx.category_l2
        
        tags = [t for t in [tx.ledger_tag, tx.normal_tag] if t]
        if tags:
            tx_data["tags"] = tags

        return self._create_transaction(tx_data, tx.description)

    def create_deposit(self, ptx: ProcessedTransaction) -> bool:
        """Create a deposit (income) transaction in HKD."""
        tx = ptx.raw
        account = normalize_account(tx.account)
            
        wallet_id = self.get_or_create_asset_account(account)
        if not wallet_id:
            return False

        tx_data = {
            "type": "deposit",
            "date": tx.time.strftime("%Y-%m-%dT%H:%M:%S"),
            "amount": str(ptx.amount_hkd),  # Use HKD amount
            "description": tx.description or tx.category_l1,
            "currency_code": "HKD",  # Single currency
            "source_name": tx.category_l1,
            "destination_id": wallet_id,
        }
        
        tags = [t for t in [tx.ledger_tag, tx.normal_tag] if t]
        if tags:
            tx_data["tags"] = tags

        return self._create_transaction(tx_data, tx.description)

    def _create_transaction(self, tx_data: dict[str, Any], desc: str) -> bool:
        """Internal method to create a transaction."""
        payload = {
            "error_if_duplicate_hash": False,
            "apply_rules": True,
            "transactions": [tx_data],
        }

        resp = requests.post(
            f"{self.api_url}/api/v1/transactions",
            headers=self.headers,
            json=payload,
            timeout=10,
        )
        
        if resp.status_code in (200, 201):
            return True

        print(f"[vestry:import] Failed: {desc[:50]} - {resp.text[:100]}", file=sys.stderr)
        return False


def parse_csv_line(row: list[str], line_number: int) -> RawTransaction | None:
    """Parse a single CSV row into RawTransaction (same as smart_import.py)"""
    if len(row) < 11:
        return None
    
    time_str, tx_type, cat_l1, cat_l2, amount_str, currency, desc, account, ledger, tag, meta = row[:11]
    
    if time_str == "时间":
        return None
    
    try:
        time = datetime.strptime(time_str, "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    
    amount, detected_currency = parse_amount(amount_str)
    final_currency = detected_currency if detected_currency != "UNKNOWN" else currency
    
    # Parse metadata
    metadata = parse_metadata(meta)
    
    return RawTransaction(
        id=f"tx_{line_number}",
        time=time,
        type=tx_type,
        category_l1=cat_l1,
        category_l2=cat_l2,
        amount=amount,
        currency=final_currency,
        description=desc,
        account=account if account else "未选",
        ledger_tag=ledger,
        normal_tag=tag,
        metadata=metadata,
        line_number=line_number,
    )


def parse_csv_file(filepath: str) -> list[RawTransaction]:
    """Parse Cookie CSV file into RawTransaction list."""
    raw_transactions = []
    
    with open(filepath, encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        
        for line_num, row in enumerate(reader, start=1):
            # Skip title row
            if line_num == 1 and row and "Cookie账单" in row[0]:
                continue
            
            tx = parse_csv_line(row, line_num)
            if tx:
                raw_transactions.append(tx)
    
    print(f"[vestry:import] Parsed {len(raw_transactions)} transactions from CSV")
    return raw_transactions


def import_transactions(
    processed: list[ProcessedTransaction], 
    skip_confirm: bool = False
) -> None:
    """Import processed transactions to Firefly III.
    
    1. Calculate opening balances from current balances - net change
    2. Create accounts with opening balances
    3. Import transactions (only real income/expense)
    """
    # Filter to only real income/expense
    to_import = [ptx for ptx in processed if not ptx.exclude_from_report]
    
    # Stats
    skipped_balance_adj = sum(1 for ptx in processed if ptx.processed_type == "balance_adj")
    skipped_transfer = sum(1 for ptx in processed if ptx.processed_type in ("transfer", "repayment"))
    
    print(f"\n[vestry:import] Transaction summary:")
    print(f"  Total parsed: {len(processed)}")
    print(f"  To import (income/expense): {len(to_import)}")
    print(f"  Skipped (balance adjustments): {skipped_balance_adj}")
    print(f"  Skipped (paired transfers): {skipped_transfer}")
    
    if not to_import:
        print("[vestry:import] No transactions to import")
        return
    
    # Calculate opening balances
    opening_balances = calculate_opening_balances(processed)
    opening_date = get_earliest_transaction_date(processed)
    
    print(f"\n[vestry:import] Opening balance date: {opening_date.strftime('%Y-%m-%d')}")
    
    # Preview
    print("\n[vestry:import] Preview (first 5 transactions):")
    for ptx in to_import[:5]:
        tx = ptx.raw
        print(f"  {tx.time.strftime('%Y-%m-%d')} | {ptx.processed_type} | HKD {ptx.amount_hkd:>10} | {normalize_account(tx.account)} | {tx.category_l1}")
    
    # Count by type
    income_count = sum(1 for ptx in to_import if ptx.processed_type == "income")
    expense_count = sum(1 for ptx in to_import if ptx.processed_type == "expense")
    print(f"\n[vestry:import] Income: {income_count}, Expense: {expense_count}")
    
    if not skip_confirm:
        confirm = input("\n[vestry:import] Proceed with import? (y/N): ").strip().lower()
        if confirm != "y":
            print("[vestry:import] Cancelled")
            return
    
    # Create importer
    importer = FireflyImporter()
    
    # Step 1: Create all accounts with opening balances
    importer.create_all_accounts_with_opening_balances(opening_balances, opening_date)
    
    # Step 2: Import transactions
    print("\n[vestry:import] Importing transactions...")
    success = 0
    failed = 0
    
    for i, ptx in enumerate(to_import):
        if ptx.processed_type == "expense":
            result = importer.create_withdrawal(ptx)
        else:  # income
            result = importer.create_deposit(ptx)
        
        if result:
            success += 1
        else:
            failed += 1
        
        # Progress update
        if (i + 1) % 100 == 0:
            print(f"[vestry:import] Progress: {i + 1}/{len(to_import)} ({success} success, {failed} failed)")
    
    print(f"\n[vestry:import] Import complete!")
    print(f"  Successful: {success}")
    print(f"  Failed: {failed}")
    
    # Verify final balances
    print("\n[vestry:import] Expected final balances (should match Cookie app):")
    for account, balance in CURRENT_BALANCES_HKD.items():
        print(f"  {account:<20} {balance:>12.2f} HKD")


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python csv_importer.py <csv_file>           # Import CSV")
        print("  python csv_importer.py --clear              # Clear database")
        print("  python csv_importer.py --clear <csv>        # Clear then import")
        print("  python csv_importer.py --clear --yes <csv>  # Clear + import without confirm")
        sys.exit(1)

    args = sys.argv[1:]
    skip_confirm = "--yes" in args
    args = [a for a in args if a != "--yes"]

    if "--clear" in args:
        if not skip_confirm:
            confirm = input(
                "[vestry:clear] This will DELETE ALL data. Are you sure? (yes/N): "
            )
            if confirm.lower() != "yes":
                print("[vestry:clear] Cancelled")
                return
        clear_database()
        args = [a for a in args if a != "--clear"]

    if args:
        filepath = args[0]
        if not os.path.exists(filepath):
            print(f"[vestry:import] File not found: {filepath}", file=sys.stderr)
            sys.exit(1)
        
        # Parse CSV
        raw_transactions = parse_csv_file(filepath)
        
        # Process using smart_import logic
        processed = process_transactions(raw_transactions)
        
        # Import to Firefly
        import_transactions(processed, skip_confirm=skip_confirm)


if __name__ == "__main__":
    main()
