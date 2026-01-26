#!/usr/bin/env python3
"""
Analyze Cookie App CSV exports (Chinese format) and print a summary.

Usage:
  python scripts/firefly/analyze_cookie_csv.py <path_to_csv>
"""
from __future__ import annotations

import csv
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


def parse_amount(amount_str: str) -> float:
    cleaned = re.sub(r"[^\d.\-]", "", amount_str.replace(",", ""))
    return float(cleaned) if cleaned else 0.0


def normalize_account_name(name: str) -> str:
    normalized = re.sub(r"\(\d{4}\)$", "", name)
    return normalized.strip()


def parse_rows(filepath: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    # Use utf-8-sig to handle BOM in CSV headers
    with filepath.open(encoding="utf-8-sig") as f:
        reader_raw = csv.reader(f)
        first_row = next(reader_raw, [])
        if first_row and "Cookie账单" in first_row[0]:
            header = next(reader_raw, [])
        else:
            header = first_row

        if not header:
            return rows

        reader = csv.DictReader(f, fieldnames=header)
        for row in reader:
            if not row.get("时间") or row.get("时间") == "时间":
                continue
            dt = datetime.strptime(row["时间"], "%Y-%m-%d %H:%M")
            rows.append(
                {
                    "datetime": dt,
                    "flow": row["收支"],
                    "category": row["一级分类"],
                    "sub_category": row.get("二级分类", ""),
                    "amount": parse_amount(row["金额"]),
                    "currency": row["币种"],
                    "description": row.get("备注", "") or row["一级分类"],
                    "wallet": normalize_account_name(row.get("卡包", "")),
                    "book_tag": row.get("账本标签", ""),
                    "tag": row.get("普通标签", ""),
                }
            )
    return rows


def analyze(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("[analysis] No rows found")
        return

    rows_sorted = sorted(rows, key=lambda r: r["datetime"])
    date_start = rows_sorted[0]["datetime"]
    date_end = rows_sorted[-1]["datetime"]

    flow_counts = Counter(r["flow"] for r in rows)
    currency_counts = Counter(r["currency"] for r in rows)
    category_counts = Counter(r["category"] for r in rows)
    wallet_counts = Counter(r["wallet"] for r in rows if r["wallet"])

    income_by_currency = defaultdict(float)
    expense_by_currency = defaultdict(float)
    net_by_currency = defaultdict(float)

    balance_adjustments = 0
    transfer_pairs = 0

    transfer_out = {}
    transfer_in = {}
    for r in rows:
        if r["category"] in ("转出", "还款") and r["flow"] == "支出":
            transfer_out[(r["datetime"], r["amount"], r["currency"])] = r
        elif r["category"] in ("转入", "还款") and r["flow"] == "收入":
            transfer_in[(r["datetime"], r["amount"], r["currency"])] = r

        if "更新余额" in r["description"]:
            balance_adjustments += 1

        if r["flow"] == "收入":
            income_by_currency[r["currency"]] += r["amount"]
            net_by_currency[r["currency"]] += r["amount"]
        else:
            expense_by_currency[r["currency"]] += r["amount"]
            net_by_currency[r["currency"]] -= r["amount"]

    for key, out_row in transfer_out.items():
        if key in transfer_in and out_row["wallet"] != transfer_in[key]["wallet"]:
            transfer_pairs += 1

    print("=== Cookie CSV Summary ===")
    print(f"Date range: {date_start:%Y-%m-%d} → {date_end:%Y-%m-%d}")
    print(f"Total rows: {len(rows)}")
    print(f"Flows: {dict(flow_counts)}")
    print(f"Currencies: {dict(currency_counts)}")
    print(f"Transfer pairs: {transfer_pairs}")
    print(f"Balance adjustments (更新余额): {balance_adjustments}")
    print("")

    print("=== Totals by Currency ===")
    for cur in sorted(currency_counts.keys()):
        income = income_by_currency[cur]
        expense = expense_by_currency[cur]
        net = net_by_currency[cur]
        print(f"{cur}: income={income:,.2f} | expense={expense:,.2f} | net={net:,.2f}")

    print("")
    print("=== Top Categories (count) ===")
    for name, count in category_counts.most_common(10):
        print(f"{name}: {count}")

    print("")
    print("=== Top Wallets (count) ===")
    for name, count in wallet_counts.most_common(10):
        print(f"{name}: {count}")


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python scripts/firefly/analyze_cookie_csv.py <path_to_csv>")
        sys.exit(1)

    filepath = Path(sys.argv[1]).expanduser().resolve()
    if not filepath.exists():
        print(f"[analysis] File not found: {filepath}")
        sys.exit(1)

    rows = parse_rows(filepath)
    analyze(rows)


if __name__ == "__main__":
    main()
