"""
Destructive ledger reset service driven by Cookie CSV.
"""

from __future__ import annotations

import csv
import re
import uuid
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select, update

from vestry.config import settings
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    Base,
    CategoryModel,
    CreditCardProfileModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
    LedgerModel,
    TransactionModel,
)

# Target balances from Cookie screenshot (2026-02-13)
TARGET_BALANCES: dict[str, tuple[Decimal, str, str]] = {
    "人民币现金": (Decimal("1600"), "CNY", "asset"),
    "港纸": (Decimal("370.38"), "HKD", "asset"),
    "招商银行": (Decimal("2161"), "CNY", "asset"),
    "汇丰One(3197)": (Decimal("53526.25"), "HKD", "asset"),
    "工商银行": (Decimal("108.82"), "CNY", "asset"),
    "花呗": (Decimal("49.83"), "CNY", "asset"),
    "京东白条": (Decimal("0"), "CNY", "asset"),
    "汇财金卡(7486)": (Decimal("-5006.69"), "HKD", "liability"),
    "香港滙豐投资账户": (Decimal("5532.66"), "HKD", "asset"),
    "香港滙豐定期存款": (Decimal("20000"), "HKD", "asset"),
}

ACCOUNT_ALIASES: dict[str, str] = {"汇丰One": "汇丰One(3197)"}
PRIMARY_LEDGER_NAME = "Primary Ledger"
DEFAULT_SOURCE_LEDGER_TAG = "默认"


def _parse_amount(raw: str) -> Decimal | None:
    s = raw.replace(",", "").strip()
    s = re.sub(r"^[HKCN¥$€£]+\s*", "", s, flags=re.I)
    try:
        return Decimal(s)
    except (InvalidOperation, ValueError):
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
    return ccy if (len(ccy) == 3 and ccy.isalpha()) else "HKD"


def _parse_date(value: str) -> date | None:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d %H:%M").date()
    except ValueError:
        return None


def _canonical(name: str) -> str:
    return ACCOUNT_ALIASES.get(name, name)


def _semantic_tag(source_ledger_tag: str) -> str | None:
    normalized = (source_ledger_tag or "").strip()
    return normalized or None


def _transaction_tags(source_ledger_tag: str) -> list[str]:
    tags: list[str] = []
    semantic = _semantic_tag(source_ledger_tag)
    if semantic:
        tags.append(semantic)
    return tags


def _category_type_for_flow(flow: str) -> str:
    return "income" if (flow or "").strip() == "收入" else "expense"


def _parse_transfer_destination(memo: str) -> str | None:
    m = re.search(r"[从自]\s*[「『\"]([^」』\"]+)[」』\"]", memo)
    if m:
        return _canonical(m.group(1).strip())
    m = re.search(r"[「『\"]([^」』\"]+)[」』\"]", memo)
    if m:
        return _canonical(m.group(1).strip())
    return None


def _load_2026_from_csv(csv_path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = None
        for row in reader:
            if row and "时间" in str(row[0]):
                header = row
                break
        if not header:
            return rows
        idx = {h.strip(): i for i, h in enumerate(header)}

        for row in reader:
            if len(row) < 8:
                continue
            dt = _parse_date(row[idx.get("时间", 0)])
            if not dt or dt.year != 2026:
                continue
            amt = _parse_amount(row[idx.get("金额", 4)])
            if amt is None or amt <= 0:
                continue

            flow = row[idx.get("收支", 1)].strip()
            cat_1 = row[idx.get("一级分类", 2)].strip()
            cat_2 = row[idx.get("二级分类", 3)].strip()
            ccy = _parse_currency(row[idx.get("币种", 5)])
            memo_index = idx.get("备注", 6)
            memo = row[memo_index].strip() if memo_index < len(row) else ""
            account = _canonical(row[idx.get("卡包", 7)].strip())
            ledger_index = idx.get("账本标签", 8)
            ledger_tag = row[ledger_index].strip() if ledger_index < len(row) else ""
            if not ledger_tag:
                ledger_tag = DEFAULT_SOURCE_LEDGER_TAG

            is_transfer = cat_1 in ("转出", "转入", "还款")
            category = f"{cat_1} / {cat_2}" if cat_2 else (cat_1 or "未分类")

            rows.append(
                {
                    "date": dt,
                    "flow": flow,
                    "cat_1": cat_1,
                    "cat_2": cat_2,
                    "category": category,
                    "amount": amt,
                    "currency": ccy,
                    "memo": memo,
                    "account": account,
                    "ledger_tag": ledger_tag,
                    "is_transfer": is_transfer,
                }
            )
    return rows


def _match_transfers(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    normal: list[dict[str, Any]] = []
    outgoing: list[dict[str, Any]] = []
    incoming: list[dict[str, Any]] = []

    for row in rows:
        if not row["is_transfer"]:
            normal.append(row)
        elif row["flow"] == "支出" and row["cat_1"] == "转出":
            outgoing.append(row)
        elif row["flow"] == "收入" and row["cat_1"] in ("转入", "还款"):
            incoming.append(row)
        else:
            normal.append(row)

    transfers: list[dict[str, Any]] = []
    used_incoming: set[int] = set()

    for out_row in outgoing:
        matched = False
        for idx, in_row in enumerate(incoming):
            if idx in used_incoming:
                continue
            if (
                out_row["date"] == in_row["date"]
                and out_row["amount"] == in_row["amount"]
                and out_row["currency"] == in_row["currency"]
            ):
                used_incoming.add(idx)
                transfers.append(
                    {
                        "date": out_row["date"],
                        "amount": out_row["amount"],
                        "currency": out_row["currency"],
                        "source": out_row["account"],
                        "destination": in_row["account"],
                        "memo": out_row["memo"] or in_row["memo"],
                        "ledger_tag": (
                            out_row["ledger_tag"]
                            or in_row["ledger_tag"]
                            or DEFAULT_SOURCE_LEDGER_TAG
                        ),
                        "type": "transfer",
                    }
                )
                matched = True
                break

        if not matched:
            dest = _parse_transfer_destination(out_row["memo"])
            if dest and dest in TARGET_BALANCES:
                transfers.append(
                    {
                        "date": out_row["date"],
                        "amount": out_row["amount"],
                        "currency": out_row["currency"],
                        "source": out_row["account"],
                        "destination": dest,
                        "memo": out_row["memo"],
                        "ledger_tag": out_row["ledger_tag"] or DEFAULT_SOURCE_LEDGER_TAG,
                        "type": "transfer",
                    }
                )
            else:
                normal.append(out_row)

    for idx, in_row in enumerate(incoming):
        if idx in used_incoming:
            continue
        src = _parse_transfer_destination(in_row["memo"])
        if src and src in TARGET_BALANCES:
            transfers.append(
                {
                    "date": in_row["date"],
                    "amount": in_row["amount"],
                    "currency": in_row["currency"],
                    "source": src,
                    "destination": in_row["account"],
                    "memo": in_row["memo"],
                    "ledger_tag": in_row["ledger_tag"] or DEFAULT_SOURCE_LEDGER_TAG,
                    "type": "transfer",
                }
            )
        else:
            normal.append(in_row)

    return normal, transfers


def _compute_net(
    normal_txs: list[dict[str, Any]],
    transfer_txs: list[dict[str, Any]],
) -> dict[str, Decimal]:
    nets: dict[str, Decimal] = defaultdict(Decimal)

    for tx in normal_txs:
        acc = tx["account"]
        amt = tx["amount"]
        if tx["flow"] == "收入":
            nets[acc] += amt
        else:
            nets[acc] -= amt

    for tx in transfer_txs:
        nets[tx["source"]] -= tx["amount"]
        nets[tx["destination"]] += tx["amount"]

    return dict(nets)


async def _delete_ledger_contents(
    session,
    *,
    ledger_id: uuid.UUID,
) -> dict[str, int]:
    """Delete one ledger's contents without deleting the ledger or another tenant."""
    counts: dict[str, int] = {}
    account_ids = select(AccountModel.id).where(
        AccountModel.ledger_id == ledger_id
    )
    statement_ids = select(CreditCardStatementModel.id).where(
        CreditCardStatementModel.ledger_id == ledger_id
    )
    indirect_children = (
        (
            CreditCardStatementPaymentModel.__table__,
            CreditCardStatementPaymentModel.statement_id.in_(statement_ids),
        ),
        (
            CreditCardProfileModel.__table__,
            CreditCardProfileModel.account_id.in_(account_ids),
        ),
    )
    for table, predicate in indirect_children:
        result = await session.execute(delete(table).where(predicate))
        counts[table.name] = int(result.rowcount or 0)

    await session.execute(
        update(AccountModel)
        .where(AccountModel.ledger_id == ledger_id)
        .values(linked_account_id=None)
    )
    await session.execute(
        update(CategoryModel)
        .where(CategoryModel.ledger_id == ledger_id)
        .values(parent_id=None)
    )

    for table in reversed(Base.metadata.sorted_tables):
        if "ledger_id" not in table.c:
            continue
        result = await session.execute(
            delete(table).where(table.c.ledger_id == ledger_id)
        )
        counts[table.name] = int(result.rowcount or 0)
    return counts


def _month_stats(rows: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for row in rows:
        out[row["date"].strftime("%Y-%m")] += 1
    return dict(sorted(out.items()))


async def reset_from_cookie_csv(
    csv_path: Path,
    *,
    apply: bool,
    owner_user_id: str,
    ledger_id: str,
) -> dict[str, Any]:
    """
    Reset ledger from Cookie CSV.

    If apply=False, returns dry-run summary.
    """
    if apply and not settings.admin_destructive_reset_enabled:
        raise PermissionError("Destructive ledger reset is disabled")

    owner = owner_user_id.strip()
    if not owner:
        raise ValueError("owner_user_id is required")
    try:
        ledger_uuid = uuid.UUID(str(ledger_id))
    except (TypeError, ValueError) as exc:
        raise ValueError("ledger_id must be a valid UUID") from exc

    await initialize_ledger_engine()

    all_rows = _load_2026_from_csv(csv_path)
    normal_txs, transfer_txs = _match_transfers(all_rows)

    nets = _compute_net(normal_txs, transfer_txs)
    opening_balances: dict[str, Decimal] = {}
    for name, (target, _ccy, _atype) in TARGET_BALANCES.items():
        net = nets.get(name, Decimal("0"))
        opening_balances[name] = target - net

    cat_set: set[tuple[str, str]] = set()
    for tx in normal_txs:
        if not tx["is_transfer"]:
            cat_set.add((tx["category"], _category_type_for_flow(tx["flow"])))

    dry_run_summary = {
        "dry_run": not apply,
        "owner_user_id": owner,
        "ledger_id": str(ledger_uuid),
        "rows_total": len(all_rows),
        "month_counts": _month_stats(all_rows),
        "normal_transactions": len(normal_txs),
        "transfer_transactions": len(transfer_txs),
        "total_insert_rows": len(normal_txs) + len(transfer_txs),
        "categories_count": len(cat_set),
        "source_ledger_tags": sorted(
            {tx["ledger_tag"] for tx in normal_txs + transfer_txs}
        ),
        "opening_balances": {
            name: {
                "target": float(target),
                "currency": ccy,
                "opening_balance": float(opening_balances[name]),
            }
            for name, (target, ccy, _atype) in TARGET_BALANCES.items()
        },
    }

    async with session_scope() as session:
        ledger = await session.scalar(
            select(LedgerModel)
            .where(
                LedgerModel.id == ledger_uuid,
                LedgerModel.owner_user_id == owner,
            )
            .with_for_update()
        )
        if ledger is None:
            raise ValueError("Ledger not found for owner")
        if not apply:
            return dry_run_summary

        deleted_counts = await _delete_ledger_contents(
            session,
            ledger_id=ledger_uuid,
        )

        account_map: dict[str, uuid.UUID] = {}
        for idx, (name, (_target, ccy, atype)) in enumerate(TARGET_BALANCES.items()):
            account = AccountModel(
                ledger_id=ledger_uuid,
                name=name,
                type=atype,
                currency=ccy,
                opening_balance=opening_balances[name],
                opening_balance_as_of=date(2026, 1, 1),
                include_in_net_worth=True,
                display_order=idx,
            )
            session.add(account)
            await session.flush()
            account_map[name] = account.id

        category_map: dict[tuple[str, str], uuid.UUID] = {}
        for cname, ctype in sorted(cat_set):
            cat = CategoryModel(
                ledger_id=ledger_uuid,
                name=cname,
                type=ctype,
                is_budgetable=ctype == "expense",
            )
            session.add(cat)
            await session.flush()
            category_map[(cname, ctype)] = cat.id

        inserted = 0
        skipped = 0

        for tx in normal_txs:
            acc_id = account_map.get(tx["account"])
            if not acc_id:
                skipped += 1
                continue
            tx_type = _category_type_for_flow(tx["flow"])
            cat_id = category_map.get((tx["category"], tx_type))

            txm = TransactionModel(
                ledger_id=ledger_uuid,
                account_id=acc_id,
                counter_account_id=None,
                category_id=cat_id,
                amount=tx["amount"],
                currency=tx["currency"],
                type=tx_type,
                date=tx["date"],
                description=tx["memo"] or tx["category"],
                tags=_transaction_tags(tx["ledger_tag"]),
            )
            session.add(txm)
            inserted += 1

        for tx in transfer_txs:
            src_id = account_map.get(tx["source"])
            dst_id = account_map.get(tx["destination"])
            if not src_id:
                skipped += 1
                continue

            txm = TransactionModel(
                ledger_id=ledger_uuid,
                account_id=src_id,
                counter_account_id=dst_id,
                amount=tx["amount"],
                currency=tx["currency"],
                type="transfer",
                date=tx["date"],
                description=tx["memo"] or "转账",
                tags=_transaction_tags(tx["ledger_tag"]),
            )
            session.add(txm)
            inserted += 1

        await session.flush()

    return {
        **dry_run_summary,
        "dry_run": False,
        "deleted_counts": deleted_counts,
        "ledger_created": None,
        "accounts_created": len(TARGET_BALANCES),
        "categories_created": len(cat_set),
        "transactions_inserted": inserted,
        "transactions_skipped": skipped,
    }
