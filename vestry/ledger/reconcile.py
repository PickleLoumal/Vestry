"""
Reconcile opening balances from current balances (e.g. from app screenshot).

Reverse-calculation: opening_balance = target_balance - net_transaction_effect
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, select

from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, LedgerModel, TransactionModel


async def _net_for_account(
    session,
    *,
    ledger_id: UUID,
    account_id: Any,
) -> Decimal:
    income = await session.scalar(
        select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
            and_(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.account_id == account_id,
                TransactionModel.type == "income",
            )
        )
    )
    expense = await session.scalar(
        select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
            and_(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.account_id == account_id,
                TransactionModel.type == "expense",
            )
        )
    )
    out = await session.scalar(
        select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
            and_(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.account_id == account_id,
                TransactionModel.type == "transfer",
            )
        )
    )
    incoming = await session.scalar(
        select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
            and_(
                TransactionModel.ledger_id == ledger_id,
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
    *,
    owner_user_id: str,
    ledger_id: str,
) -> dict[str, Any]:
    """Set opening balances for explicitly targeted accounts in one owned ledger."""
    if target_balances is None:
        raise ValueError("target_balances is required")
    owner = owner_user_id.strip()
    if not owner:
        raise ValueError("owner_user_id is required")
    if not str(ledger_id).strip():
        raise ValueError("ledger_id is required")

    targets = target_balances
    updates: list[dict[str, Any]] = []
    errors: list[str] = []
    if not targets:
        return {"updated": updates, "errors": errors}

    try:
        ledger_uuid = UUID(str(ledger_id))
        normalized_targets = {
            UUID(str(account_id)): (Decimal(amount), str(currency).strip().upper())
            for account_id, (amount, currency) in targets.items()
        }
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "ledger_id and target account IDs must be valid UUIDs"
        ) from exc

    async with session_scope() as session:
        ledger = await session.scalar(
            select(LedgerModel).where(
                LedgerModel.id == ledger_uuid,
                LedgerModel.owner_user_id == owner,
            )
        )
        if ledger is None:
            raise ValueError("Ledger not found for owner")

        accounts = (
            await session.execute(
                select(AccountModel)
                .where(
                    AccountModel.ledger_id == ledger_uuid,
                    AccountModel.id.in_(normalized_targets),
                )
                .with_for_update()
            )
        ).scalars().all()
        accounts_by_id = {account.id: account for account in accounts}

        for account_id, (target_amt, target_ccy) in normalized_targets.items():
            account = accounts_by_id.get(account_id)
            if account is None:
                errors.append(f"Account not found in owned ledger: {account_id}")
                continue
            if account.currency.upper() != target_ccy:
                errors.append(
                    f"Currency mismatch for account {account_id}: "
                    f"expected {account.currency.upper()}, received {target_ccy}"
                )
                continue

            total_net = await _net_for_account(
                session,
                ledger_id=ledger_uuid,
                account_id=account.id,
            )
            opening = target_amt - total_net
            account.opening_balance = opening
            updates.append(
                {
                    "account_id": str(account.id),
                    "name": account.name,
                    "ledger_id": str(ledger.id),
                    "ledger": ledger.name,
                    "target": float(target_amt),
                    "currency": target_ccy,
                    "total_net_from_tx": float(total_net),
                    "opening_balance_set": float(opening),
                }
            )
        if updates:
            await session.flush()

    return {"updated": updates, "errors": errors}
