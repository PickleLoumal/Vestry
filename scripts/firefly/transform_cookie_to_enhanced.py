"""
Transform Cookie CSV (Chinese format) to enhanced Firefly-friendly CSV schema.

Input: data/2025_jan-oct.csv
Output: data/2025_jan-oct_enhanced.csv

Output columns:
type,date,description,amount,currency_code,source_account,destination_account,category,tags,external_id,status,opposing_account
"""

from __future__ import annotations

import csv
import os
import uuid

INPUT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "2025_jan-oct.csv")
OUTPUT_PATH = os.path.join(
    os.path.dirname(__file__), "..", "data", "2025_jan-oct_enhanced.csv"
)

HEADER = [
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


def parse_amount(amt: str) -> tuple[float, str]:
    """Extract numeric amount and currency code from strings like 'HK$69', 'CN¥2,548.46'."""
    amt = amt.strip()
    cur = None
    if amt.startswith("HK$"):
        cur = "HKD"
        amt_num = amt.replace("HK$", "")
    elif amt.startswith("CN¥") or amt.startswith("CNY"):
        cur = "CNY"
        amt_num = amt.replace("CN¥", "").replace("CNY", "")
    elif amt.startswith("$"):
        cur = "USD"
        amt_num = amt.replace("$", "")
    else:
        amt_num = amt
    amt_num = amt_num.replace(",", "")
    try:
        value = float(amt_num)
    except ValueError:
        value = 0.0
    return value, cur or ""


def clean_text(text: str) -> str:
    return text.strip()


def main() -> None:
    with open(INPUT_PATH, newline="", encoding="utf-8") as f:
        raw = list(csv.reader(f))
    header = raw[1]
    rows_data = raw[2:]  # skip title line and header line
    rows = [dict(zip(header, row, strict=False)) for row in rows_data if row]

    out_rows = []
    for idx, r in enumerate(rows, 1):
        date = r["时间"].split(" ")[0]
        amount, cur = parse_amount(r["金额"])
        flow = r["收支"].strip()
        primary = clean_text(r["一级分类"])
        secondary = clean_text(r.get("二级分类", ""))
        category = primary if not secondary else f"{primary}:{secondary}"
        wallet = clean_text(r["卡包"])
        desc = clean_text(r.get("备注", "")) or category

        # destination as merchant/payee from desc first token
        destination = desc.split("，")[0].split(" ")[0]

        # Tags
        tags = ",".join(
            filter(
                None,
                [clean_text(r.get("账本标签", "")), clean_text(r.get("普通标签", ""))],
            )
        )

        # Type mapping
        if flow == "支出":
            if primary in ("转出", "还款"):
                tx_type = "transfer"
            else:
                tx_type = "withdrawal"
        elif flow == "收入":
            tx_type = "deposit"
        else:
            tx_type = "withdrawal"

        source_account = wallet
        destination_account = destination
        if tx_type == "deposit":
            source_account = "Income:" + (primary or "Transfer")
            destination_account = wallet
        if tx_type == "transfer" and primary in ("转出", "还款"):
            source_account = wallet
            destination_account = destination or "Transfer"

        out_rows.append(
            {
                "type": tx_type,
                "date": date,
                "description": desc,
                "amount": amount,
                "currency_code": cur or r["币种"].strip(),
                "source_account": source_account,
                "destination_account": destination_account,
                "category": category,
                "tags": tags,
                "external_id": f"cookie-{idx}-{uuid.uuid4().hex[:8]}",
                "status": "cleared",
                "opposing_account": destination_account,
            }
        )

    with open(OUTPUT_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=HEADER)
        writer.writeheader()
        writer.writerows(out_rows)
    print(f"Wrote {len(out_rows)} rows to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
