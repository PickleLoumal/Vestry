"""
Convert Firefly transactions to Beancount entries (text).
Supports withdrawal, deposit, and transfer. Adds open directives for referenced
accounts to avoid validation errors.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
from datetime import datetime
from typing import Dict, List, Tuple


def _clean_account(name: str) -> str:
    """Sanitize account name to Beancount friendly format."""
    cleaned = re.sub(r"[^A-Za-z0-9:\- ]", "", name).strip()
    cleaned = re.sub(r"\s+", "-", cleaned)
    cleaned = cleaned.replace("_", "-")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"A{cleaned or 'Unknown'}"
    return cleaned


def _normalize_amount(raw: str) -> Decimal:
    try:
        return Decimal(str(raw))
    except (InvalidOperation, TypeError):
        return Decimal("0")


def _extract_accounts_and_amounts(tx: Dict) -> Tuple[str, str, Decimal, str, str, str, str, str]:
    attrs = tx.get("attributes", {})
    tx_type = attrs.get("type")
    legs = attrs.get("transactions") or []
    leg = legs[0] if legs else {}
    amount = _normalize_amount(leg.get("amount"))
    currency = leg.get("currency_code") or "USD"
    source_name = leg.get("source_name") or leg.get("source_iban") or leg.get("source_id") or ""
    dest_name = leg.get("destination_name") or leg.get("destination_iban") or leg.get("destination_id") or ""
    source_type = leg.get("source_type") or ""
    dest_type = leg.get("destination_type") or ""
    return tx_type, currency, amount, source_name, dest_name, source_type, dest_type, leg.get("date", "")


def firefly_to_beancount_lines(transactions: List[Dict]) -> List[str]:
    """
    Convert Firefly API transaction payloads to Beancount journal lines.

    - Adds open directives for all referenced accounts.
    - Balances unknown types to Expenses:Unknown vs Assets:Unknown.
    """
    lines: List[str] = []
    accounts: Dict[str, str] = {}  # account -> currency (for reference; open without currency)
    earliest_date = "9999-12-31"  # Will be replaced by actual minimum date

    for tx in transactions:
        attrs = tx.get("attributes", {})
        tx_type, currency, amount, source_name, dest_name, source_type, dest_type, dt = _extract_accounts_and_amounts(tx)
        
        # Extract date
        if not dt:
            dt = attrs.get("date") or "1970-01-01"
        try:
            date = datetime.fromisoformat(dt).date().isoformat()
        except Exception:
            date = dt[:10]
        if date != "1970-01-01":  # Only update if we have a valid date
            earliest_date = min(earliest_date, date)
        
        # Extract description
        legs = attrs.get("transactions") or []
        leg = legs[0] if legs else {}
        desc = leg.get("description") or attrs.get("description") or tx_type or "txn"
        
        if amount == 0:
            continue

        # Helper to determine account prefix based on Firefly account type
        def get_account_prefix(acc_type: str, acc_name: str, default: str) -> str:
            acc_type_lower = acc_type.lower()
            acc_name_lower = acc_name.lower() if acc_name else ""
            
            if "revenue" in acc_type_lower or "income" in acc_type_lower:
                return "Income"
            elif "expense" in acc_type_lower:
                return "Expenses"
            elif "asset" in acc_type_lower:
                return "Assets"
            elif "liabilit" in acc_type_lower or "loan" in acc_type_lower or "mortgage" in acc_type_lower:
                return "Liabilities"
            # Also check account name for liability indicators
            elif "loan" in acc_name_lower or "mortgage" in acc_name_lower or "credit" in acc_name_lower:
                return "Liabilities"
            return default

        if tx_type == "withdrawal":
            src_prefix = get_account_prefix(source_type, source_name, "Assets")
            dest_prefix = get_account_prefix(dest_type, dest_name, "Expenses")
            asset_acct = f"{src_prefix}:{_clean_account(source_name or 'Wallet')}"
            expense_acct = f"{dest_prefix}:{_clean_account(dest_name or 'Uncategorized')}"
            accounts.setdefault(asset_acct, currency)
            accounts.setdefault(expense_acct, currency)
            lines.append(f"{date} * \"{desc}\"")
            lines.append(f"  {asset_acct}  -{amount} {currency}")
            lines.append(f"  {expense_acct}")
        elif tx_type == "deposit":
            src_prefix = get_account_prefix(source_type, source_name, "Income")
            dest_prefix = get_account_prefix(dest_type, dest_name, "Assets")
            revenue_acct = f"{src_prefix}:{_clean_account(source_name or 'Unknown')}"
            asset_acct = f"{dest_prefix}:{_clean_account(dest_name or 'Wallet')}"
            accounts.setdefault(revenue_acct, currency)
            accounts.setdefault(asset_acct, currency)
            lines.append(f"{date} * \"{desc}\"")
            lines.append(f"  {revenue_acct}  -{amount} {currency}")
            lines.append(f"  {asset_acct}")
        elif tx_type == "transfer":
            src_prefix = get_account_prefix(source_type, source_name, "Assets")
            dest_prefix = get_account_prefix(dest_type, dest_name, "Assets")
            from_acct = f"{src_prefix}:{_clean_account(source_name or 'Wallet')}"
            to_acct = f"{dest_prefix}:{_clean_account(dest_name or 'Wallet')}"
            accounts.setdefault(from_acct, currency)
            accounts.setdefault(to_acct, currency)
            lines.append(f"{date} * \"{desc}\"")
            lines.append(f"  {from_acct}  -{amount} {currency}")
            lines.append(f"  {to_acct}")
        else:
            # Fallback: treat as expense from an asset wallet
            src_prefix = get_account_prefix(source_type, source_name, "Assets")
            dest_prefix = get_account_prefix(dest_type, dest_name, "Expenses")
            asset_acct = f"{src_prefix}:{_clean_account(source_name or 'Wallet')}"
            expense_acct = f"{dest_prefix}:{_clean_account(dest_name or 'Unknown')}"
            accounts.setdefault(asset_acct, currency)
            accounts.setdefault(expense_acct, currency)
            lines.append(f"{date} * \"{desc}\"")
            lines.append(f"  {asset_acct}  -{amount} {currency}")
            lines.append(f"  {expense_acct}")
        lines.append("")  # blank line between entries

    # prepend open directives
    open_lines: List[str] = []
    # Use a safe default if no valid dates found
    open_date = earliest_date if earliest_date != "9999-12-31" else "2020-01-01"
    for acct in sorted(accounts):
        open_lines.append(f"{open_date} open {acct}")
    if open_lines:
        open_lines.append("")
    return open_lines + lines


def firefly_to_beancount_text(transactions: List[Dict]) -> str:
    return "\n".join(firefly_to_beancount_lines(transactions))
