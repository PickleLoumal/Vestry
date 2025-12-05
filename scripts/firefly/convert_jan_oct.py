import csv
import re
import uuid
from datetime import datetime

# Configuration
SOURCE_FILE = "../data/2025_jan-oct.csv"
TARGET_FILE = "../data/2025_jan-oct_enhanced.csv"

# Account Mappings (Map Chinese CSV names to Vestry Standard Names)
ACCOUNT_MAP = {
    "汇丰One(3197)": "HSBC HKD Wallet",
    "工商银行": "ICBC CNY Wallet",
    "汇财金卡(7486)": "Amex Platinum HKD",  # Assuming this maps to a credit card
    "京东白条": "JD Baitiao Credit",
    "现金": "Cash Wallet",
    "微信钱包": "WeChat Wallet",
    "支付宝": "Alipay Wallet",
}

# Category to Tags Mapping (Auto-tagging)
TAG_MAP = {
    "餐饮": "dining,food",
    "购物": "shopping,discretionary",
    "游戏": "entertainment,game,discretionary",
    "交通": "transport,commuting",
    "日用": "groceries,essentials",
    "转入": "transfer,income",
    "转出": "transfer,expense",
    "工资": "income,salary,recurring",
    "理财": "investment",
}


def clean_amount(amount_str):
    """Removes currency symbols and commas."""
    # Remove CN¥, HK$, commas, whitespace
    cleaned = re.sub(r"[^\d.-]", "", amount_str)
    return cleaned


def get_account_name(raw_name):
    """Returns mapped name or original if not found."""
    return ACCOUNT_MAP.get(raw_name, raw_name)


def generate_id():
    return f"txn-{uuid.uuid4().hex[:8]}"


def transform_row(row):
    """Transforms a row from Cookie format to Henry Enhanced format."""
    # Source Columns: 时间,收支,一级分类,二级分类,金额,币种,备注,卡包,账本标签,普通标签,其他

    # 1. Parse Date
    raw_time = row["时间"]
    try:
        dt = datetime.strptime(raw_time, "%Y-%m-%d %H:%M")
        date_str = dt.strftime("%Y-%m-%d")
    except:
        date_str = raw_time.split(" ")[0]  # Fallback

    # 2. Basic Info
    direction = row["收支"]  # 收入 / 支出
    category_l1 = row["一级分类"]
    category_l2 = row["二级分类"]
    amount_str = row["金额"]
    currency = row["币种"]
    note = row["备注"]
    account_raw = row["卡包"]

    # 3. Amount
    amount = clean_amount(amount_str)

    # 4. Logic for Source/Destination/Type

    std_account = get_account_name(account_raw)
    description = (
        note if note else f"{category_l1}-{category_l2}" if category_l2 else category_l1
    )

    # Handle "更新余额" (Update Balance)
    is_balance_update = "更新余额" in note or "更新余额" in category_l1

    if direction == "支出":
        txn_type = "withdrawal"
        source_acc = std_account
        # User Rule: "如果是支付，把一级分类当作destination即可"
        # User Rule: "所有的更新余额计算为纯支出"
        if is_balance_update:
            dest_acc = "Opening Balances"  # Equity account
            category = "Balance Adjustment"
        else:
            dest_acc = category_l1  # Merchant/Destination is the Category name
            category = category_l1

    elif direction == "收入":
        txn_type = "deposit"
        dest_acc = std_account
        # User Rule: "所有的更新余额计算为纯收入"
        if is_balance_update:
            source_acc = "Opening Balances"
            category = "Balance Adjustment"
        elif "工资" in category_l1:
            source_acc = "Employer"
            category = "Salary"
        else:
            source_acc = "Income"  # Generic income source
            category = category_l1

    else:
        # Fallback for transfers if marked differently (Cookie usually uses 收/支 for transfers too)
        txn_type = "transfer"
        source_acc = std_account
        dest_acc = "Unknown"
        category = "Uncategorized"

    # 5. Auto-Tagging
    base_tags = TAG_MAP.get(category_l1, "uncategorized")
    if is_balance_update:
        base_tags = "balance,adjustment"

    # 6. Construct Result
    return {
        "type": txn_type,
        "date": date_str,
        "description": description.strip(),
        "amount": amount,
        "currency_code": currency,
        "source_account": source_acc,
        "destination_account": dest_acc,
        "category": category,
        "tags": base_tags,
        "external_id": generate_id(),
        "status": "cleared",
        "opposing_account": dest_acc if txn_type == "withdrawal" else source_acc,
    }


def main():
    print(f"Converting {SOURCE_FILE} to {TARGET_FILE}...")

    with open(SOURCE_FILE, encoding="utf-8") as f_in:
        # Skip first line (Title)
        next(f_in)

        reader = csv.DictReader(f_in)

        with open(TARGET_FILE, "w", encoding="utf-8", newline="") as f_out:
            fieldnames = [
                "type",
                "date",
                "description",
                "amount",
                "currency_code",
                "source_account",
                "destination_account",
                "category",
                "tags",
                "external_id",
                "status",
                "opposing_account",
            ]
            writer = csv.DictWriter(f_out, fieldnames=fieldnames)
            writer.writeheader()

            count = 0
            for row in reader:
                enhanced_row = transform_row(row)
                writer.writerow(enhanced_row)
                count += 1

    print(f"Done! Processed {count} transactions.")


if __name__ == "__main__":
    main()
