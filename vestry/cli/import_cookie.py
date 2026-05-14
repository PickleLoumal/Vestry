"""
Import Cookie 账单 CSV into Vestry ledger.

Mapping:
  - 一级分类 → category
  - 卡包 → account
  - 账本标签 → transaction tags (single-ledger runtime)
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import typer

from vestry.cli._runner import echo_json, fail, run
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository


@dataclass
class CookieRow:
    """Parsed Cookie CSV row."""

    time_str: str
    flow: str  # 支出 | 收入
    cat_1: str  # 一级分类
    cat_2: str  # 二级分类
    amount_raw: str
    currency: str
    memo: str
    account: str  # 卡包
    ledger_tag: str  # 账本标签
    tags: str

    @property
    def tx_date(self) -> date | None:
        try:
            dt = datetime.strptime(self.time_str.strip(), "%Y-%m-%d %H:%M")
            return dt.date()
        except ValueError:
            return None

    @property
    def amount(self) -> Decimal | None:
        s = self.amount_raw.replace(",", "").strip()
        s = re.sub(r"^[HKCN¥$€£]+\s*", "", s, flags=re.I)
        try:
            return Decimal(s)
        except (InvalidOperation, ValueError):
            return None

    @property
    def tx_type(self) -> str:
        if self.flow == "收入":
            return "income"
        return "withdrawal"

    @property
    def is_transfer(self) -> bool:
        return self.cat_1 in ("转入", "转出", "还款")

    def transfer_pair_from_memo(self) -> tuple[str, str] | None:
        """Parse memo for transfer: (source_account, dest_account). Returns (src,dst) or None."""
        # 从「招商银行」转入 -> 招商银行→卡包 | 转出到「工商银行」-> 卡包→工商银行 | 从「汇丰One」还款 -> 汇丰One→卡包
        m = re.search(r"[从自]\s*[「『\"]([^」』\"]+)[」』\"]", self.memo)
        if m:
            other = m.group(1).strip()
            if self.cat_1 == "转入":
                return (other, self.account)  # 从X转入Y: X→Y
            if self.cat_1 == "还款":
                return (other, self.account)  # 从X还款到Y: X→Y
            if self.cat_1 == "转出":
                return (self.account, other)  # 从卡包转出到X: 卡包→X
        m = re.search(r"[到至]\s*[「『\"]([^」』\"]+)[」』\"]", self.memo)
        if m:
            other = m.group(1).strip()
            if self.cat_1 == "转出":
                return (self.account, other)
        return None


def _parse_currency(raw: str) -> str:
    ccy = (raw or "HKD").upper().strip()
    if ccy in ("HK$", "HKD"):
        return "HKD"
    if ccy in ("CN¥", "CNY"):
        return "CNY"
    if ccy in ("$", "USD"):
        return "USD"
    if ccy in ("¥", "JPY"):
        return "JPY"
    if len(ccy) == 3 and ccy.isalpha():
        return ccy
    return "HKD"


def _load_csv(path: Path) -> list[CookieRow]:
    rows: list[CookieRow] = []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header_row = None
        for r in reader:
            if "时间" in str(r[0] if r else ""):
                header_row = r
                break
        if header_row is None:
            return rows
        idx = {h.strip(): i for i, h in enumerate(header_row)}
        time_i = idx.get("时间", 0)
        flow_i = idx.get("收支", 1)
        cat1_i = idx.get("一级分类", 2)
        cat2_i = idx.get("二级分类", 3)
        amt_i = idx.get("金额", 4)
        ccy_i = idx.get("币种", 5)
        memo_i = idx.get("备注", 6)
        acc_i = idx.get("卡包", 7)
        tag_i = idx.get("账本标签", 8)
        tags_i = idx.get("普通标签", 9)

        for r in reader:
            if len(r) < 8:
                continue
            rows.append(
                CookieRow(
                    time_str=r[time_i] if time_i < len(r) else "",
                    flow=(r[flow_i] if flow_i < len(r) else "").strip(),
                    cat_1=(r[cat1_i] if cat1_i < len(r) else "").strip(),
                    cat_2=(r[cat2_i] if cat2_i < len(r) else "").strip(),
                    amount_raw=(r[amt_i] if amt_i < len(r) else "").strip(),
                    currency=_parse_currency(r[ccy_i] if ccy_i < len(r) else ""),
                    memo=(r[memo_i] if memo_i < len(r) else "").strip(),
                    account=(r[acc_i] if acc_i < len(r) else "").strip(),
                    ledger_tag=(r[tag_i] if tag_i < len(r) else "").strip() or "默认",
                    tags=(r[tags_i] if tags_i < len(r) else "").strip(),
                )
            )
    return rows


async def _ensure_primary_ledger(ledger_repo: LedgerRepository) -> str:
    all_ledgers = await ledger_repo.list_ledgers()
    items = all_ledgers if isinstance(all_ledgers, list) else []
    if items:
        preferred = next((item for item in items if item.get("name") == "Primary Ledger"), None)
        chosen = preferred or items[-1]  # list_ledgers is newest-first; keep oldest canonical.
        return chosen["id"]
    created = await ledger_repo.create_ledger(name="Primary Ledger", reporting_currency="HKD")
    return created["id"]


def _semantic_tag(ledger_tag: str) -> str | None:
    normalized = (ledger_tag or "").strip()
    return normalized or None


def _merge_tags(raw_tags: str, ledger_tag: str) -> list[str] | None:
    out: list[str] = []
    seen: set[str] = set()

    if raw_tags:
        for part in re.split(r"[;,，、]", raw_tags):
            normalized = part.strip()
            if normalized and normalized not in seen:
                seen.add(normalized)
                out.append(normalized)

    semantic = _semantic_tag(ledger_tag)
    for tag in [semantic]:
        if tag and tag not in seen:
            seen.add(tag)
            out.append(tag)

    return out or None


async def _ensure_account(
    name: str,
    currency: str,
    acc_repo: LedgerAccountRepository,
) -> str:
    accts = await acc_repo.list_accounts()
    for a in accts:
        if a.get("name") == name:
            return a["id"]
    created = await acc_repo.create_account(
        name=name,
        account_type="asset",
        currency_code=currency,
        opening_balance=0.0,
    )
    return created["id"]


def _category_name(row: CookieRow) -> str:
    if row.cat_2:
        return f"{row.cat_1} / {row.cat_2}"
    return row.cat_1 or "未分类"


async def import_cookie_csv(csv_path: Path) -> dict:
    """Import Cookie CSV. Returns stats."""
    rows = _load_csv(csv_path)
    if not rows:
        return {"error": "No rows parsed", "path": str(csv_path)}

    ledger_repo = LedgerRepository()
    primary_ledger_id = await _ensure_primary_ledger(ledger_repo)
    account_map: dict[str, str] = {}

    accounts_needed: dict[str, None] = {}
    for row in rows:
        if row.account:
            accounts_needed[row.account] = None
        if row.is_transfer:
            pair = row.transfer_pair_from_memo()
            if pair:
                src_name, dst_name = pair
                accounts_needed[src_name] = None
                accounts_needed[dst_name] = None

    account_currency: dict[str, str] = {}
    for row in rows:
        if row.account:
            account_currency[row.account] = row.currency

    acc_repo = LedgerAccountRepository(ledger_id=primary_ledger_id)
    for acc_name in accounts_needed:
        if acc_name not in account_map:
            ccy = account_currency.get(acc_name, "HKD")
            aid = await _ensure_account(acc_name, ccy, acc_repo)
            account_map[acc_name] = aid

    tx_repo = LedgerTransactionRepository(ledger_id=primary_ledger_id)
    created = 0
    skipped = 0
    errors: list[str] = []
    seen_transfer: set[tuple[date, str, str, Decimal]] = set()  # (date, src, dst, amt) to dedup 转入/转出

    for row in rows:
        if not row.account or not row.tx_date or row.amount is None or row.amount <= 0:
            skipped += 1
            continue
        acc_id = account_map.get(row.account)
        if not acc_id:
            skipped += 1
            continue

        src_id: str | None = None
        dst_id: str | None = None
        tx_type = row.tx_type
        cat_name: str | None = None

        if row.is_transfer:
            pair = row.transfer_pair_from_memo()
            if pair:
                src_name, dst_name = pair
                transfer_key = (row.tx_date, src_name, dst_name, row.amount)
                if transfer_key in seen_transfer:
                    skipped += 1
                    continue  # Skip duplicate 转入 (we create from 转出)
                src_id = account_map.get(src_name)
                dst_id = account_map.get(dst_name)
                if src_id and dst_id:
                    tx_type = "transfer"
                    seen_transfer.add(transfer_key)
                else:
                    src_id = acc_id
                    dst_id = None
                    tx_type = "withdrawal" if row.flow == "支出" else "income"
            else:
                src_id = acc_id
                tx_type = "withdrawal" if row.flow == "支出" else "income"
        else:
            cat_name = _category_name(row)
            if tx_type == "income":
                src_id = None
                dst_id = acc_id
            else:
                src_id = acc_id
                dst_id = None

        try:
            result = await tx_repo.create_transaction(
                transaction_type=tx_type,
                amount=row.amount,
                description=row.memo or _category_name(row),
                tx_date=row.tx_date,
                source_id=src_id,
                destination_id=dst_id,
                category_name=cat_name,
                tags=_merge_tags(row.tags, row.ledger_tag),
            )
            if result:
                created += 1
            else:
                skipped += 1
        except Exception as e:
            errors.append(f"Row: {row.time_str} {row.memo[:30]}: {e}")
            skipped += 1

    return {
        "path": str(csv_path),
        "rows_total": len(rows),
        "transactions_created": created,
        "skipped": skipped,
        "ledgers": 1,
        "accounts": len(account_map),
        "errors": errors[:20],
    }


app = typer.Typer(help="Import data into Vestry ledger.")


@app.command("cookie")
def import_cookie_cmd(
    path: Path = typer.Argument(
        ...,
        path_type=Path,
        help="Path to Cookie 账单 CSV file.",
    ),
) -> None:
    """Import Cookie 账单 CSV. Mapping: 一级分类→category, 卡包→account, 账本标签→ledger."""
    if not path.exists():
        fail(f"File not found: {path}")
    try:
        result = run(import_cookie_csv(path))
        echo_json(result)
    except Exception as exc:
        fail("Import failed.", details=str(exc))
