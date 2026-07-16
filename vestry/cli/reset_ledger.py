"""
Clean ledger reset: nuke everything, reimport 2026 from Cookie CSV.

Fixes:
  - Accounts are GLOBAL (one copy, not per-ledger)
  - Runtime uses one canonical ledger
  - 账本标签 from CSV are preserved as transaction tags
  - Transfer dedup: match 转出↔转入/还款 pairs by (date, amount, currency)
  - Opening balance = target_today − net_2026_effect

Usage:
    python -m vestry.cli.main reset run <csv_path>          # dry-run
    python -m vestry.cli.main reset run <csv_path> --apply   # destructive
"""

from __future__ import annotations

import asyncio
import csv
import re
import uuid
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from vestry.cli._runner import echo_json, fail, require_confirmation
from vestry.config import settings
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    LedgerModel,
    TransactionModel,
)

app = typer.Typer(no_args_is_help=True, help="Reset ledger to clean 2026 state.")
console = Console()

# ── Target balances from Cookie screenshot (2026-02-13) ──────────────
TARGET_BALANCES: dict[str, tuple[Decimal, str, str]] = {
    # name: (current_balance, currency, account_type)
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

# Canonical account names (Cookie names → our names)
ACCOUNT_ALIASES: dict[str, str] = {
    "汇丰One": "汇丰One(3197)",
}

# ── Single-ledger runtime (Cookie 账本标签 -> transaction tags) ─────
PRIMARY_LEDGER_NAME = "Primary Ledger"
DEFAULT_SOURCE_LEDGER_TAG = "默认"


# ── CSV Parsing ──────────────────────────────────────────────────────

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


def _parse_date(s: str) -> date | None:
    try:
        return datetime.strptime(s.strip(), "%Y-%m-%d %H:%M").date()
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


def _parse_transfer_destination(memo: str, cat_1: str, account: str) -> str | None:
    """Extract the OTHER account from transfer memo."""
    # 从「汇丰One」还款 → other=汇丰One
    m = re.search(r"[从自]\s*[「『\"]([^」』\"]+)[」』\"]", memo)
    if m:
        return _canonical(m.group(1).strip())
    # 还款「汇财金卡」 or 转出到「工商银行」
    m = re.search(r"[「『\"]([^」』\"]+)[」』\"]", memo)
    if m:
        return _canonical(m.group(1).strip())
    return None


def _load_2026_from_csv(csv_path: Path) -> list[dict]:
    """Parse Cookie CSV, return only 2026 rows as dicts."""
    rows: list[dict] = []
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = None
        for r in reader:
            if r and "时间" in str(r[0]):
                header = r
                break
        if not header:
            return rows
        idx = {h.strip(): i for i, h in enumerate(header)}

        for r in reader:
            if len(r) < 8:
                continue
            dt = _parse_date(r[idx.get("时间", 0)])
            if not dt or dt.year != 2026:
                continue
            amt = _parse_amount(r[idx.get("金额", 4)])
            if amt is None or amt <= 0:
                continue

            flow = r[idx.get("收支", 1)].strip()
            cat_1 = r[idx.get("一级分类", 2)].strip()
            cat_2 = r[idx.get("二级分类", 3)].strip()
            ccy = _parse_currency(r[idx.get("币种", 5)])
            memo = r[idx.get("备注", 6)].strip() if idx.get("备注", 6) < len(r) else ""
            account = _canonical(r[idx.get("卡包", 7)].strip())
            ledger_tag = r[idx.get("账本标签", 8)].strip() if idx.get("账本标签", 8) < len(r) else ""
            if not ledger_tag:
                ledger_tag = DEFAULT_SOURCE_LEDGER_TAG

            is_transfer = cat_1 in ("转出", "转入", "还款")
            category = f"{cat_1} / {cat_2}" if cat_2 else (cat_1 or "未分类")

            rows.append({
                "date": dt,
                "flow": flow,       # 支出 | 收入
                "cat_1": cat_1,
                "cat_2": cat_2,
                "category": category,
                "amount": amt,
                "currency": ccy,
                "memo": memo,
                "account": account,
                "ledger_tag": ledger_tag,
                "is_transfer": is_transfer,
            })
    return rows


def _match_transfers(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Separate and match transfer pairs.

    Returns: (normal_txs, transfer_txs)
    Each transfer_tx has 'source' and 'destination' account names.
    """
    normal: list[dict] = []
    outgoing: list[dict] = []   # 支出,转出
    incoming: list[dict] = []   # 收入,转入/还款

    for row in rows:
        if not row["is_transfer"]:
            normal.append(row)
        elif row["flow"] == "支出" and row["cat_1"] == "转出":
            outgoing.append(row)
        elif row["flow"] == "收入" and row["cat_1"] in ("转入", "还款"):
            incoming.append(row)
        else:
            # Unexpected combo, treat as normal
            normal.append(row)

    # Match outgoing ↔ incoming by (date, amount, currency)
    transfers: list[dict] = []
    used_incoming: set[int] = set()

    for out_row in outgoing:
        # Try to find matching incoming
        matched = False
        for j, in_row in enumerate(incoming):
            if j in used_incoming:
                continue
            if (out_row["date"] == in_row["date"]
                    and out_row["amount"] == in_row["amount"]
                    and out_row["currency"] == in_row["currency"]):
                # Matched pair: source=out_row.account, dest=in_row.account
                used_incoming.add(j)
                transfers.append({
                    "date": out_row["date"],
                    "amount": out_row["amount"],
                    "currency": out_row["currency"],
                    "source": out_row["account"],
                    "destination": in_row["account"],
                    "memo": out_row["memo"] or in_row["memo"],
                    "ledger_tag": out_row["ledger_tag"] or in_row["ledger_tag"] or DEFAULT_SOURCE_LEDGER_TAG,
                    "type": "transfer",
                })
                matched = True
                break

        if not matched:
            # Try to parse destination from memo
            dest = _parse_transfer_destination(out_row["memo"], out_row["cat_1"], out_row["account"])
            if dest and dest in TARGET_BALANCES:
                transfers.append({
                    "date": out_row["date"],
                    "amount": out_row["amount"],
                    "currency": out_row["currency"],
                    "source": out_row["account"],
                    "destination": dest,
                    "memo": out_row["memo"],
                    "ledger_tag": out_row["ledger_tag"] or DEFAULT_SOURCE_LEDGER_TAG,
                    "type": "transfer",
                })
            else:
                # Can't pair, treat as expense
                normal.append(out_row)

    # Unmatched incoming: try to pair, else treat as income
    for j, in_row in enumerate(incoming):
        if j in used_incoming:
            continue
        src = _parse_transfer_destination(in_row["memo"], in_row["cat_1"], in_row["account"])
        if src and src in TARGET_BALANCES:
            transfers.append({
                "date": in_row["date"],
                "amount": in_row["amount"],
                "currency": in_row["currency"],
                "source": src,
                "destination": in_row["account"],
                "memo": in_row["memo"],
                "ledger_tag": in_row["ledger_tag"] or DEFAULT_SOURCE_LEDGER_TAG,
                "type": "transfer",
            })
        else:
            normal.append(in_row)

    return normal, transfers


def _compute_net(normal_txs: list[dict], transfer_txs: list[dict]) -> dict[str, Decimal]:
    """Compute net balance effect per account.

    balance = opening + income - expense + transfer_in - transfer_out
    """
    nets: dict[str, Decimal] = defaultdict(Decimal)

    for tx in normal_txs:
        acc = tx["account"]
        amt = tx["amount"]
        if tx["flow"] == "收入":
            nets[acc] += amt
        else:  # 支出
            nets[acc] -= amt

    for tx in transfer_txs:
        nets[tx["source"]] -= tx["amount"]
        nets[tx["destination"]] += tx["amount"]

    return dict(nets)


async def _nuke_all(session) -> dict[str, int]:
    del session
    raise RuntimeError(
        "Legacy global ledger nuke is disabled; use the tenant-scoped reset service"
    )


async def _run_reset(csv_path: Path, apply: bool) -> None:
    from vestry.ledger.db import initialize_ledger_engine
    await initialize_ledger_engine()

    # ── Phase 1: Parse CSV ──────────────────────────────────────────
    console.print("\n[bold cyan]Phase 1:[/] Parsing Cookie CSV…")
    all_rows = _load_2026_from_csv(csv_path)
    console.print(f"  Parsed [bold]{len(all_rows)}[/] rows for 2026")

    # Group by month for display
    by_month: dict[str, int] = defaultdict(int)
    for r in all_rows:
        by_month[r["date"].strftime("%Y-%m")] += 1
    for m, c in sorted(by_month.items()):
        console.print(f"    {m}: {c} rows")

    # ── Phase 2: Match transfer pairs ───────────────────────────────
    console.print("\n[bold cyan]Phase 2:[/] Matching transfer pairs…")
    normal_txs, transfer_txs = _match_transfers(all_rows)
    console.print(f"  Normal transactions: [bold]{len(normal_txs)}[/]")
    console.print(f"  Transfer transactions: [bold]{len(transfer_txs)}[/]")
    console.print(f"  Total DB rows to insert: [bold]{len(normal_txs) + len(transfer_txs)}[/]")

    # Show Jan stats
    jan_normal = [t for t in normal_txs if t["date"].month == 1]
    jan_transfers = [t for t in transfer_txs if t["date"].month == 1]
    console.print("\n  January 2026 breakdown:")
    console.print(f"    Expenses (non-transfer): [red]{len([t for t in jan_normal if t['flow'] == '支出'])}[/] rows")
    console.print(f"    Income (non-transfer):   [green]{len([t for t in jan_normal if t['flow'] == '收入'])}[/] rows")
    console.print(f"    Transfers:               [blue]{len(jan_transfers)}[/] rows")

    # Per-currency expense/income breakdown
    jan_exp_by_ccy: dict[str, Decimal] = defaultdict(Decimal)
    jan_inc_by_ccy: dict[str, Decimal] = defaultdict(Decimal)
    for t in jan_normal:
        if t["flow"] == "支出":
            jan_exp_by_ccy[t["currency"]] += t["amount"]
        else:
            jan_inc_by_ccy[t["currency"]] += t["amount"]
    console.print("    Expense by currency:")
    for ccy, amt in sorted(jan_exp_by_ccy.items()):
        console.print(f"      {ccy}: {amt:,.2f}")
    console.print("    Income by currency:")
    for ccy, amt in sorted(jan_inc_by_ccy.items()):
        console.print(f"      {ccy}: {amt:,.2f}")

    # ── Phase 3: Compute net effects & opening balances ─────────────
    console.print("\n[bold cyan]Phase 3:[/] Opening balance calculation")
    nets = _compute_net(normal_txs, transfer_txs)

    tbl = Table(title="Opening Balance = Target − Net₂₀₂₆")
    tbl.add_column("Account", style="bold")
    tbl.add_column("Target", justify="right")
    tbl.add_column("Net₂₀₂₆", justify="right")
    tbl.add_column("Opening", justify="right", style="green")
    tbl.add_column("Ccy")

    opening_balances: dict[str, Decimal] = {}
    for name, (target, ccy, _) in TARGET_BALANCES.items():
        net = nets.get(name, Decimal("0"))
        opening = target - net
        opening_balances[name] = opening
        tbl.add_row(name, f"{target:,.2f}", f"{net:,.2f}", f"{opening:,.2f}", ccy)
    console.print(tbl)

    # ── Collect unique categories ────────────────────────────────────
    cat_set: set[tuple[str, str]] = set()
    for tx in normal_txs:
        if not tx["is_transfer"]:
            cat_set.add((tx["category"], _category_type_for_flow(tx["flow"])))
    console.print(f"\n  Unique categories: [bold]{len(cat_set)}[/]")

    # ── Collect source ledger tags (for tag backfill) ───────────────
    ledger_tags_used: set[str] = set()
    for tx in normal_txs:
        ledger_tags_used.add(tx["ledger_tag"])
    for tx in transfer_txs:
        ledger_tags_used.add(tx["ledger_tag"])
    console.print(f"  Source ledger tags found: {sorted(ledger_tags_used)}")

    if not apply:
        console.print("\n[yellow]DRY RUN — no changes. Pass --apply to execute.[/]\n")
        return

    # ── Phase 4: NUKE ───────────────────────────────────────────────
    async with session_scope() as session:
        console.print("\n[bold red]Phase 4:[/] Deleting ALL existing data…")
        counts = await _nuke_all(session)
        for table, count in counts.items():
            if count:
                console.print(f"  Deleted {count} from [bold]{table}[/]")

        # ── Phase 5: Create canonical ledger ────────────────────────
        console.print("\n[bold cyan]Phase 5:[/] Creating canonical ledger…")
        ledger = LedgerModel(name=PRIMARY_LEDGER_NAME, reporting_currency="HKD")
        session.add(ledger)
        await session.flush()
        ledger_id = ledger.id
        console.print(f"  [bold]{PRIMARY_LEDGER_NAME}[/] → {ledger_id}")

        # ── Phase 6: Create accounts (GLOBAL, all under one ledger) ─
        console.print("\n[bold cyan]Phase 6:[/] Creating 10 global accounts…")
        account_map: dict[str, uuid.UUID] = {}
        for i, (name, (target, ccy, atype)) in enumerate(TARGET_BALANCES.items()):
            opening = opening_balances[name]
            account = AccountModel(
                ledger_id=ledger_id,
                name=name,
                type=atype,
                currency=ccy,
                opening_balance=opening,
                include_in_net_worth=True,
                display_order=i,
            )
            session.add(account)
            await session.flush()
            account_map[name] = account.id
            console.print(f"  {name}: opening={opening:,.2f} {ccy}")

        # ── Phase 7: Create categories ──────────────────────────────
        console.print("\n[bold cyan]Phase 7:[/] Creating categories…")
        category_map: dict[tuple[str, str], uuid.UUID] = {}
        for cname, ctype in sorted(cat_set):
            cat = CategoryModel(
                ledger_id=ledger_id,
                name=cname,
                type=ctype,
                is_budgetable=ctype == "expense",
            )
            session.add(cat)
            await session.flush()
            category_map[(cname, ctype)] = cat.id
        console.print(f"  Created [bold]{len(category_map)}[/] categories")

        # ── Phase 8: Insert normal transactions ─────────────────────
        console.print("\n[bold cyan]Phase 8:[/] Inserting transactions…")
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
                ledger_id=ledger_id,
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

        # ── Phase 9: Insert transfer transactions ────────────────────
        for tx in transfer_txs:
            src_id = account_map.get(tx["source"])
            dst_id = account_map.get(tx["destination"])
            if not src_id:
                skipped += 1
                continue

            txm = TransactionModel(
                ledger_id=ledger_id,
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
        console.print(f"  Inserted [bold]{inserted}[/], skipped {skipped}")

        # ── Summary ─────────────────────────────────────────────────
        console.print("\n[bold green]✓ Reset complete![/]")
        console.print(f"  Ledger: {PRIMARY_LEDGER_NAME}")
        console.print(f"  Accounts: {len(account_map)}")
        console.print(f"  Categories: {len(category_map)}")
        console.print(f"  Transactions: {inserted}")


async def _run_scoped_reset(
    csv_path: Path,
    *,
    apply: bool,
    owner_user_id: str,
    ledger_id: str,
) -> dict:
    from vestry.application.admin.reset_ledger import reset_from_cookie_csv

    return await reset_from_cookie_csv(
        csv_path,
        apply=apply,
        owner_user_id=owner_user_id,
        ledger_id=ledger_id,
    )


@app.command("run")
def run(
    csv_path: Path = typer.Argument(..., help="Path to Cookie CSV file"),
    owner_user_id: str = typer.Option(
        ...,
        "--owner-user-id",
        help="Owner user ID for the exact ledger being reset.",
    ),
    ledger_id: str = typer.Option(
        ...,
        "--ledger-id",
        help="Exact owned ledger ID to reset.",
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Actually execute (destructive!).",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="Skip the interactive confirmation when --apply is used.",
    ),
) -> None:
    """Reset one explicitly owned ledger from a Cookie CSV."""
    if not csv_path.exists():
        console.print(f"[red]File not found: {csv_path}[/]")
        raise typer.Exit(1)
    if not settings.admin_destructive_reset_enabled:
        fail(
            "Destructive ledger reset is disabled.",
            details=(
                "Set VESTRY_ADMIN_DESTRUCTIVE_RESET_ENABLED=true only for an "
                "explicitly supervised maintenance window."
            ),
        )
    if apply:
        require_confirmation(
            yes=yes,
            action=f"Reset ledger {ledger_id} owned by {owner_user_id}",
        )
    result = asyncio.run(
        _run_scoped_reset(
            csv_path,
            apply=apply,
            owner_user_id=owner_user_id,
            ledger_id=ledger_id,
        )
    )
    echo_json(result)
