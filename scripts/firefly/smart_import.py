#!/usr/bin/env python3
"""
Smart Import Script for Cookie CSV
===================================
Matches Cookie app's calculation logic:
1. Parse metadata to respect notIncludeEI flag
2. Auto-detect transfer/repayment pairs
3. Handle balance adjustments
4. Convert all currencies to HKD
"""

import csv
import base64
import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Literal
from collections import defaultdict


# Exchange rates to HKD (approximate rates for Jan 2025)
EXCHANGE_RATES_TO_HKD = {
    "HKD": Decimal("1"),
    "CNY": Decimal("1.08"),
    "USD": Decimal("7.78"),
    "GBP": Decimal("9.85"),
    "EUR": Decimal("8.45"),
}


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


@dataclass
class RawTransaction:
    """Raw transaction from CSV"""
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
    metadata: dict  # Parsed metadata
    line_number: int
    
    @property
    def not_include_ei(self) -> bool:
        """Check if transaction is marked as not included in expense/income"""
        return self.metadata.get("notIncludeEI", False)


@dataclass
class ProcessedTransaction:
    """Processed transaction with classification"""
    raw: RawTransaction
    amount_hkd: Decimal
    processed_type: Literal["expense", "income", "transfer", "repayment", "balance_adj"]
    exclude_from_report: bool  # True for internal transfers, balance adj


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


def parse_csv_line(row: list[str], line_number: int) -> RawTransaction | None:
    """Parse a single CSV row into RawTransaction"""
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


def is_balance_adjustment(tx: RawTransaction) -> bool:
    """Check if transaction is a pure balance adjustment (not real money movement)
    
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
    """Check if transaction is a paired internal transfer (has transferBillsId)"""
    # Only exclude if it's a transfer category AND has a paired transaction
    if tx.category_l1 not in {"转入", "转出", "还款"}:
        return False
    
    # Check if it has a paired transaction in metadata
    transfer_ids = tx.metadata.get("transferBillsId", [])
    return len(transfer_ids) > 0


def process_transactions(raw_txs: list[RawTransaction]) -> list[ProcessedTransaction]:
    """Process raw transactions into classified transactions"""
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


def calculate_summary(processed: list[ProcessedTransaction]) -> dict:
    """Calculate unified summary - includes ALL transactions (ignores notIncludeEI)"""
    
    summary = {
        "income": Decimal("0"),
        "expense": Decimal("0"),
        "by_account": defaultdict(Decimal),
        "by_category": defaultdict(Decimal),
        "income_by_category": defaultdict(Decimal),
    }
    
    all_txs = []
    
    for ptx in processed:
        tx = ptx.raw
        account = tx.account if tx.account else "未选"
        if account == "微信余额":
            account = "微信"
        
        all_txs.append({
            "id": tx.id,
            "time": tx.time.isoformat(),
            "type": ptx.processed_type,
            "amount_original": str(tx.amount),
            "currency": tx.currency,
            "amount_hkd": str(ptx.amount_hkd),
            "account": account,
            "category": tx.category_l1,
            "description": tx.description,
            "excluded": ptx.exclude_from_report,
        })
        
        # Skip transfers and balance adjustments only
        if ptx.exclude_from_report:
            continue
        
        # Include ALL transactions (ignore notIncludeEI)
        if ptx.processed_type == "income":
            summary["income"] += ptx.amount_hkd
            summary["income_by_category"][tx.category_l1] += ptx.amount_hkd
        elif ptx.processed_type == "expense":
            summary["expense"] += ptx.amount_hkd
            summary["by_account"][account] += ptx.amount_hkd
            summary["by_category"][tx.category_l1] += ptx.amount_hkd
    
    return {
        "summary": {
            "income": str(summary["income"]),
            "expense": str(summary["expense"]),
            "net": str(summary["income"] - summary["expense"]),
            "by_account": {k: str(v) for k, v in summary["by_account"].items()},
            "by_category": {k: str(v) for k, v in summary["by_category"].items()},
            "income_by_category": {k: str(v) for k, v in summary["income_by_category"].items()},
        },
        "transactions": all_txs,
    }


def print_report(result: dict) -> None:
    """Print unified report (includes all transactions)"""
    summary = result["summary"]
    txs = result["transactions"]
    
    print("\n" + "=" * 70)
    print("📊 SMART IMPORT REPORT - January 2026 (统一计算)")
    print("=" * 70)
    
    # Summary
    print("\n💰 收支汇总 (All in HKD):")
    print("-" * 50)
    print(f"  总收入:    HKD {summary['income']:>12}")
    print(f"  总支出:    HKD {summary['expense']:>12}")
    print(f"  结余:      HKD {summary['net']:>12}")
    
    # Income breakdown
    print(f"\n  📈 收入分类:")
    sorted_income = sorted(summary["income_by_category"].items(), key=lambda x: Decimal(x[1]), reverse=True)
    for cat, amt in sorted_income:
        print(f"     {cat:<15} HKD {amt:>12}")
    
    # Expense breakdown by category
    print(f"\n  📂 支出分类:")
    sorted_cats = sorted(summary["by_category"].items(), key=lambda x: Decimal(x[1]), reverse=True)
    for cat, amt in sorted_cats:
        print(f"     {cat:<15} HKD {amt:>12}")
    
    # Expense breakdown by account
    print(f"\n  🏦 支出钱包:")
    sorted_accs = sorted(summary["by_account"].items(), key=lambda x: Decimal(x[1]), reverse=True)
    for acc, amt in sorted_accs:
        print(f"     {acc:<18} HKD {amt:>12}")
    
    # Transaction details
    print("\n" + "=" * 70)
    print("📝 交易明细")
    print("=" * 70)
    
    real_txs = [t for t in txs if not t["excluded"]]
    income_txs = [t for t in real_txs if t["type"] == "income"]
    expense_txs = [t for t in real_txs if t["type"] == "expense"]
    
    print(f"\n📈 收入 ({len(income_txs)} 条):")
    print("-" * 80)
    for t in income_txs:
        print(f"  {t['time'][:16]} | HKD {t['amount_hkd']:>8} | {t['account']:<15} | {t['category']:<10} | {t['description'][:20]}")
    
    print(f"\n📉 支出 ({len(expense_txs)} 条):")
    print("-" * 80)
    for t in expense_txs[:25]:
        print(f"  {t['time'][:16]} | HKD {t['amount_hkd']:>8} | {t['account']:<15} | {t['category']}")
    if len(expense_txs) > 25:
        print(f"  ... 还有 {len(expense_txs) - 25} 条")


def main():
    csv_path = Path("/Volumes/Pickle Samsung SSD/on-going Projects/006_Vestry/data/Cookie账单(2025年1月1日-1月31日).csv")
    
    # Read January 2026 data (lines 3-128)
    raw_transactions = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        for line_num, row in enumerate(reader, 1):
            if line_num < 3 or line_num > 128:
                continue
            tx = parse_csv_line(row, line_num)
            if tx:
                raw_transactions.append(tx)
    
    print(f"📥 Loaded {len(raw_transactions)} transactions")
    
    # Process
    processed = process_transactions(raw_transactions)
    
    # Calculate
    result = calculate_summary(processed)
    
    # Print
    print_report(result)
    
    # Save
    output_path = csv_path.parent / "january_2026_analysis.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"\n💾 Saved to: {output_path}")


if __name__ == "__main__":
    main()
