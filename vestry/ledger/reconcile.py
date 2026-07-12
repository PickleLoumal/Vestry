"""
Reconcile opening balances from current balances (e.g. from app screenshot).

Reverse-calculation: opening_balance = target_balance - net_transaction_effect
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select

from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, LedgerModel, TransactionModel

# Same real account, different display names in Cookie/export
ACCOUNT_CANONICAL: dict[str, str] = {
    "汇丰One": "汇丰One(3197)",
}

# Cookie app screenshot → Vestry account name mapping
COOKIE_LEDGER_TARGET_BALANCES: dict[str, tuple[Decimal, str]] = {
    "人民币现金": (Decimal("1600"), "CNY"),
    "港纸": (Decimal("370.38"), "HKD"),
    "招商银行": (Decimal("2161"), "CNY"),
    "汇丰One(3197)": (Decimal("53526.25"), "HKD"),
    "工商银行": (Decimal("108.82"), "CNY"),
    "花呗": (Decimal("49.83"), "CNY"),
    "京东白条": (Decimal("0"), "CNY"),
    "汇财金卡(7486)": (Decimal("-5006.69"), "HKD"),
    "香港滙豐投资账户": (Decimal("5532.66"), "HKD"),
    "香港滙豐定期存款": (Decimal("20000"), "HKD"),
}


def _match_account(
    target_names: dict[str, tuple[Decimal, str]],
    acc_name: str,
    used_targets: set[str],
) -> tuple[Decimal, str] | None:
    """Match account to target: exact first, then prefix. Skip if target already used."""
    if acc_name in target_names and acc_name not in used_targets:
        return target_names[acc_name]
    for key, val in target_names.items():
        if key in used_targets:
            continue
        if key in acc_name or acc_name in key:
            return val
    return None


async def _net_for_account(session, account_id: Any) -> Decimal:
    income = await session.scalar(
        select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
            and_(
                TransactionModel.account_id == account_id,
                TransactionModel.type == "income",
            )
        )
    )
    expense = await session.scalar(
        select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
            and_(
                TransactionModel.account_id == account_id,
                TransactionModel.type == "expense",
            )
        )
    )
    out = await session.scalar(
        select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
            and_(
                TransactionModel.account_id == account_id,
                TransactionModel.type == "transfer",
            )
        )
    )
    incoming = await session.scalar(
        select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
            and_(
                TransactionModel.counter_account_id == account_id,
                TransactionModel.type == "transfer",
            )
        )
    )
    return (
        Decimal(income or 0) + Decimal(incoming or 0)
        - Decimal(expense or 0) - Decimal(out or 0)
    )


async def reconcile_opening_balances(
    target_balances: dict[str, tuple[Decimal, str]] | None = None,
) -> dict[str, Any]:
    """Set opening_balance so current_balance matches target. Returns update report.

    target_balances: { account_name: (amount, currency) }. If None, uses COOKIE_LEDGER_TARGET_BALANCES.
    Same account name in multiple ledgers: total_net = sum(net per copy), opening set on 默认's copy.
    """
    targets = (
        COOKIE_LEDGER_TARGET_BALANCES
        if target_balances is None
        else target_balances
    )
    updates: list[dict[str, Any]] = []
    errors: list[str] = []
    if not targets:
        return {"updated": updates, "errors": errors}

    async with session_scope() as session:
        all_accounts = (
            await session.execute(
                select(AccountModel)
                .join(LedgerModel, AccountModel.ledger_id == LedgerModel.id)
                .order_by(LedgerModel.name.asc(), AccountModel.name.asc())
            )
        ).scalars().all()

        name_to_target = {k: v for k, v in targets.items()}
        grouped: dict[str, list[AccountModel]] = {}
        for acc in all_accounts:
            key = ACCOUNT_CANONICAL.get(acc.name, acc.name)
            grouped.setdefault(key, []).append(acc)

        used_targets: set[str] = set()
        for acc_name, copies in grouped.items():
            target_tuple = _match_account(name_to_target, acc_name, used_targets)
            if target_tuple is None:
                continue
            target_amt, target_ccy = target_tuple
            best_key = acc_name if acc_name in name_to_target else next(
                (k for k in name_to_target if k in acc_name or acc_name in k), acc_name
            )
            used_targets.add(best_key)
            total_net = Decimal("0")
            for c in copies:
                total_net += await _net_for_account(session, c.id)
            opening = Decimal(target_amt) - total_net
            default_copy = None
            for c in copies:
                ledger_row = await session.get(LedgerModel, c.ledger_id)
                if ledger_row and ledger_row.name == "默认":
                    default_copy = c
                    break
            if default_copy is None:
                default_copy = copies[0]
            ledger_row = await session.get(LedgerModel, default_copy.ledger_id)
            ledger_name = ledger_row.name if ledger_row else str(default_copy.ledger_id)
            default_copy.opening_balance = opening
            for c in copies:
                if c.id != default_copy.id:
                    c.opening_balance = Decimal("0")
            updates.append({
                "name": acc_name,
                "ledger": ledger_name,
                "target": float(target_amt),
                "currency": target_ccy,
                "total_net_from_tx": float(total_net),
                "opening_balance_set": float(opening),
            })
        await session.flush()

    return {"updated": updates, "errors": errors}
