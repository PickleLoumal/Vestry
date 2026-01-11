"""
CSV Importer for Vestry - imports Cookie App billing exports to Firefly III.

Cookie CSV 格式:
- 时间: datetime (YYYY-MM-DD HH:MM)
- 收支: 支出/收入
- 一级分类: primary category
- 二级分类: secondary category
- 金额: amount with currency symbol (e.g., HK$72, CN¥500, $20)
- 币种: currency code (HKD, CNY, USD)
- 备注: description/notes
- 卡包: wallet/account name (资产账户)

Firefly III 交易逻辑:
- Withdrawal (支出): source=资产账户, destination=支出账户(分类)
- Deposit (收入): source=收入账户(分类), destination=资产账户
- Transfer (转账): source=资产账户A, destination=资产账户B
"""

from __future__ import annotations

import csv
import os
import re
import sys
from datetime import datetime
from typing import Any

import requests
from dotenv import load_dotenv


def load_env() -> None:
    """Load environment variables from config/.env.local if present."""
    env_path = os.path.join(os.path.dirname(__file__), "..", "config", ".env.local")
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


def parse_amount(amount_str: str) -> float:
    """Parse amount string like 'HK$72', 'CN¥1,000', '$20.38' to float."""
    cleaned = re.sub(r"[^\d.\-]", "", amount_str.replace(",", ""))
    return float(cleaned) if cleaned else 0.0


def normalize_account_name(name: str) -> str:
    """标准化账户名，移除卡号后缀等变体。

    例如:
    - 汇丰One(3197) -> 汇丰One
    - 汇财金卡(7486) -> 汇财金卡
    - 工商银行 -> 工商银行
    """
    # 移除括号中的卡号 (4位数字)
    normalized = re.sub(r"\(\d{4}\)$", "", name)
    return normalized.strip()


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
        self.expense_accounts: dict[str, int] = {}
        self.revenue_accounts: dict[str, int] = {}

    def get_or_create_asset_account(
        self, name: str, currency: str = "HKD"
    ) -> int | None:
        """Get or create an asset account (银行卡、钱包等).

        账户按货币区分，例如 "汇财金卡(7486)" 会根据货币创建:
        - 汇财金卡(7486) [HKD]
        - 汇财金卡(7486) [USD]
        """
        # Use currency-specific key for caching
        cache_key = f"{name}|{currency}"
        if cache_key in self.asset_accounts:
            return self.asset_accounts[cache_key]

        # Account name includes currency for clarity
        account_name = f"{name} [{currency}]" if currency != "HKD" else name

        # Search existing
        resp = requests.get(
            f"{self.api_url}/api/v1/accounts?type=asset",
            headers=self.headers,
            timeout=10,
        )
        if resp.status_code == 200:
            for acc in resp.json().get("data", []):
                if acc["attributes"]["name"] == account_name:
                    self.asset_accounts[cache_key] = int(acc["id"])
                    return self.asset_accounts[cache_key]

        # Determine account role and if it's a credit card
        account_role = "defaultAsset"
        is_credit = False
        is_adjustment = "[调整]" in name

        if is_adjustment:
            account_role = "defaultAsset"
        elif any(x in name for x in ["信用", "金卡", "白条", "花呗"]):
            account_role = "ccAsset"
            is_credit = True
        elif any(x in name for x in ["投资", "理财"]):
            account_role = "savingAsset"
        elif any(x in name for x in ["现金", "港纸", "cash"]):
            account_role = "cashWalletAsset"

        # Create account
        payload = {
            "name": account_name,
            "type": "asset",
            "account_role": account_role,
            "currency_code": currency,
        }
        if is_credit:
            payload["credit_card_type"] = "monthlyFull"
            payload["monthly_payment_date"] = "2025-01-15"
        if is_adjustment:
            payload["include_net_worth"] = False  # 调整账户不计入 Net Worth

        resp = requests.post(
            f"{self.api_url}/api/v1/accounts",
            headers=self.headers,
            json=payload,
            timeout=10,
        )
        if resp.status_code in (200, 201):
            acc_id = int(resp.json()["data"]["id"])
            self.asset_accounts[cache_key] = acc_id
            print(f"[vestry:import] Created asset account: {account_name} ({currency})")
            return acc_id

        print(
            f"[vestry:import] Failed to create asset account {account_name}: {resp.text}",
            file=sys.stderr,
        )
        return None

    def create_transaction(self, tx: dict[str, Any]) -> bool:
        """
        Create a transaction in Firefly III.

        tx_type:
        - withdrawal: 普通支出
        - deposit: 普通收入
        - transfer: 转账（有配对的 source_wallet 和 dest_wallet）
        - balance_adjustment_out: 余额调整（减少）
        - balance_adjustment_in: 余额调整（增加）
        - transfer_fallback: 未配对的转出
        - deposit_fallback: 未配对的转入
        """
        tx_type = tx.get("tx_type", "withdrawal")
        wallet = tx["wallet"]
        amount = tx["amount"]
        currency = tx["currency"]
        description = tx["description"]
        date = tx["date"]
        category = tx["category"]

        # Get or create the wallet (asset account)
        wallet_id = self.get_or_create_asset_account(wallet, currency)
        if not wallet_id:
            return False

        if tx_type == "transfer":
            # 配对的转账：使用 source_wallet 和 dest_wallet
            source_wallet = tx["source_wallet"]
            dest_wallet = tx["dest_wallet"]

            source_id = self.get_or_create_asset_account(source_wallet, currency)
            dest_id = self.get_or_create_asset_account(dest_wallet, currency)

            if not source_id or not dest_id:
                return False

            tx_data = {
                "type": "transfer",
                "date": date,
                "amount": str(amount),
                "description": description,
                "currency_code": currency,
                "source_id": source_id,
                "destination_id": dest_id,
            }

        elif tx_type == "balance_adjustment_out":
            # 余额减少调整 - 转账到 [调整] 账户，不计入收支
            adjust_account_id = self.get_or_create_asset_account("[调整]", currency)
            if not adjust_account_id:
                return False
            tx_data = {
                "type": "transfer",
                "date": date,
                "amount": str(amount),
                "description": f"余额调整: {description}",
                "currency_code": currency,
                "source_id": wallet_id,
                "destination_id": adjust_account_id,
            }

        elif tx_type == "balance_adjustment_in":
            # 余额增加调整 - 从 [调整] 账户转入，不计入收支
            adjust_account_id = self.get_or_create_asset_account("[调整]", currency)
            if not adjust_account_id:
                return False
            tx_data = {
                "type": "transfer",
                "date": date,
                "amount": str(amount),
                "description": f"余额调整: {description}",
                "currency_code": currency,
                "source_id": adjust_account_id,
                "destination_id": wallet_id,
            }

        elif tx_type == "transfer_fallback":
            # 未配对的转出（跨境汇款等）- 转账到 [调整] 账户，不计入收支
            adjust_account_id = self.get_or_create_asset_account("[调整]", currency)
            if not adjust_account_id:
                return False
            tx_data = {
                "type": "transfer",
                "date": date,
                "amount": str(amount),
                "description": f"跨境转出: {description}",
                "currency_code": currency,
                "source_id": wallet_id,
                "destination_id": adjust_account_id,
            }

        elif tx_type == "deposit_fallback":
            # 未配对的转入（跨境汇款等）- 从 [调整] 账户转入，不计入收支
            adjust_account_id = self.get_or_create_asset_account("[调整]", currency)
            if not adjust_account_id:
                return False
            tx_data = {
                "type": "transfer",
                "date": date,
                "amount": str(amount),
                "description": f"跨境转入: {description}",
                "currency_code": currency,
                "source_id": adjust_account_id,
                "destination_id": wallet_id,
            }

        elif tx_type == "deposit":
            # 普通收入
            tx_data = {
                "type": "deposit",
                "date": date,
                "amount": str(amount),
                "description": description,
                "currency_code": currency,
                "source_name": category,
                "destination_id": wallet_id,
            }

        else:  # withdrawal
            # 普通支出
            tx_data = {
                "type": "withdrawal",
                "date": date,
                "amount": str(amount),
                "description": description,
                "currency_code": currency,
                "source_id": wallet_id,
                "destination_name": category,
            }
            if tx.get("sub_category"):
                tx_data["category_name"] = tx["sub_category"]

        if tx.get("tags"):
            tx_data["tags"] = tx["tags"]

        # Create transaction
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

        print(
            f"[vestry:import] Failed: {description[:30]} - {resp.text}", file=sys.stderr
        )
        return False


def parse_csv_file(filepath: str) -> list[dict[str, Any]]:
    """Parse Cookie CSV file into transaction list.

    Cookie 记账特点：
    - 每笔转账记录两条（转出+转入），通过配对获取源/目标账户
    - "更新余额" 是余额调整记录，作为调整交易处理
    - 账户名需要标准化（移除卡号后缀）
    """
    raw_rows = []

    with open(filepath, encoding="utf-8") as f:
        # Skip title row if present
        first_line = f.readline()
        if "Cookie账单" not in first_line:
            f.seek(0)

        reader = csv.DictReader(f)
        for row in reader:
            if not row.get("时间") or row.get("时间") == "时间":
                continue
            try:
                dt = datetime.strptime(row["时间"], "%Y-%m-%d %H:%M")
                raw_rows.append(
                    {
                        "datetime": dt,
                        "date": dt.strftime("%Y-%m-%dT%H:%M:%S"),
                        "flow": row["收支"],
                        "category": row["一级分类"],
                        "sub_category": row.get("二级分类", ""),
                        "amount": parse_amount(row["金额"]),
                        "currency": row["币种"],
                        "description": row.get("备注", "") or row["一级分类"],
                        "wallet": normalize_account_name(row["卡包"]),
                        "tags": [
                            t for t in [row.get("账本标签"), row.get("普通标签")] if t
                        ],
                    }
                )
            except Exception as e:
                print(f"[vestry:import] Error parsing row: {e}", file=sys.stderr)

    # 配对转账记录：找到 转出+转入 的配对
    # 用 (时间, 金额, 货币) 作为配对键
    transfer_out = {}  # key -> row (转出记录)
    transfer_in = {}  # key -> row (转入记录)

    for row in raw_rows:
        if row["category"] in ("转出", "还款") and row["flow"] == "支出":
            # 这是转出方
            key = (row["datetime"], row["amount"], row["currency"])
            transfer_out[key] = row
        elif row["category"] in ("转入", "还款") and row["flow"] == "收入":
            # 这是转入方
            key = (row["datetime"], row["amount"], row["currency"])
            transfer_in[key] = row

    # 先确定哪些转账已配对成功
    # 配对成功的转入方不需要再处理
    paired_transfer_keys = set()
    for key, out_row in transfer_out.items():
        if key in transfer_in:
            in_row = transfer_in[key]
            # 确认是不同账户
            if out_row["wallet"] != in_row["wallet"]:
                paired_transfer_keys.add(key)

    # 构建最终交易列表
    transactions = []

    for row in raw_rows:
        category = row["category"]
        flow = row["flow"]
        description = row["description"]

        # 处理转账配对
        if category in ("转出", "还款") and flow == "支出":
            key = (row["datetime"], row["amount"], row["currency"])

            # 检查是否是"更新余额"（单边调整，不是真正的转账）
            if "更新余额" in description:
                transactions.append(
                    {
                        **row,
                        "tx_type": "balance_adjustment_out",
                    }
                )
                continue

            # 查找配对的转入记录
            if key in paired_transfer_keys:
                paired = transfer_in[key]
                transactions.append(
                    {
                        **row,
                        "tx_type": "transfer",
                        "source_wallet": row["wallet"],  # 转出方的卡包
                        "dest_wallet": paired["wallet"],  # 转入方的卡包
                    }
                )
                continue

            # 没找到配对，作为普通支出处理
            transactions.append(
                {
                    **row,
                    "tx_type": "transfer_fallback",
                }
            )

        elif category in ("转入", "还款") and flow == "收入":
            key = (row["datetime"], row["amount"], row["currency"])

            # 检查是否是"更新余额"
            if "更新余额" in description:
                transactions.append(
                    {
                        **row,
                        "tx_type": "balance_adjustment_in",
                    }
                )
                continue

            # 如果已配对成功，跳过（转出方会创建 transfer）
            if key in paired_transfer_keys:
                continue

            # 没有配对的转出，作为收入处理
            transactions.append(
                {
                    **row,
                    "tx_type": "deposit_fallback",
                }
            )

        else:
            # 普通收入/支出
            if flow == "支出":
                transactions.append({**row, "tx_type": "withdrawal"})
            else:
                transactions.append({**row, "tx_type": "deposit"})

    return transactions


def import_csv(filepath: str, skip_confirm: bool = False) -> None:
    """Main import function."""
    print(f"[vestry:import] Reading: {filepath}")
    transactions = parse_csv_file(filepath)
    print(f"[vestry:import] Found {len(transactions)} transactions")

    if not transactions:
        print("[vestry:import] No transactions to import")
        return

    # Show currency summary
    currencies = {}
    for tx in transactions:
        c = tx["currency"]
        currencies[c] = currencies.get(c, 0) + 1
    print(f"[vestry:import] Currencies: {currencies}")

    # Preview
    print("\n[vestry:import] Preview:")
    for tx in transactions[:3]:
        print(
            f"  {tx['date'][:10]} | {tx['flow']} | {tx['amount']:>10} {tx['currency']} | {tx['wallet'][:12]} -> {tx['category']}"
        )

    if not skip_confirm:
        confirm = input("\n[vestry:import] Proceed? (y/N): ").strip().lower()
        if confirm != "y":
            print("[vestry:import] Cancelled")
            return

    # Import
    importer = FireflyImporter()
    success = failed = 0

    for i, tx in enumerate(transactions):
        if importer.create_transaction(tx):
            success += 1
        else:
            failed += 1

        if (i + 1) % 20 == 0:
            print(f"[vestry:import] Progress: {i + 1}/{len(transactions)}")

    print(f"\n[vestry:import] Done: {success} succeeded, {failed} failed")


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python -m vestry.csv_importer <csv_file>       # Import CSV")
        print("  python -m vestry.csv_importer --clear          # Clear database")
        print("  python -m vestry.csv_importer --clear <csv>    # Clear then import")
        sys.exit(1)

    args = sys.argv[1:]

    if "--clear" in args:
        confirm = input(
            "[vestry:clear] This will DELETE ALL data. Are you sure? (yes/N): "
        )
        if confirm.lower() == "yes":
            clear_database()
        else:
            print("[vestry:clear] Cancelled")
            return
        args = [a for a in args if a != "--clear"]

    if args:
        filepath = args[0]
        if not os.path.exists(filepath):
            print(f"[vestry:import] File not found: {filepath}", file=sys.stderr)
            sys.exit(1)
        import_csv(filepath)


if __name__ == "__main__":
    main()
