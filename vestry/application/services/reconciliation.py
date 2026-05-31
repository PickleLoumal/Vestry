"""Target-balance reconciliation against hidden contra accounts."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, AccountReconciliationModel, LedgerModel
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.services.account_balance import compute_single_account_balance
from vestry.ledger.services.installment_exposure import (
    compute_credit_card_current_balance,
    load_active_installment_exposures,
)

RECONCILIATION_CONTRA = "reconciliation_contra"
INSTALLMENT_ADJUSTMENT_CONTRA = "installment_adjustment_contra"


class ReconciliationError(Exception):
    """User-visible reconciliation failure (bad input, missing account)."""


class ReconciliationStaleBalanceError(ReconciliationError):
    def __init__(self, *, current_balance: Decimal) -> None:
        self.current_balance = current_balance
        super().__init__("Balance changed since load; refresh and retry")


def _q2(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"))


def reconciliation_row_to_dict(row: AccountReconciliationModel) -> dict[str, Any]:
    created = row.created_at
    created_s = created.isoformat() if isinstance(created, datetime) else ""
    return {
        "id": str(row.id),
        "account_id": str(row.account_id),
        "currency": row.currency,
        "balance_before": float(row.balance_before),
        "target_balance": float(row.target_balance),
        "difference_amount": float(row.difference_amount),
        "balance_after": float(row.balance_after),
        "correction_transaction_id": str(row.correction_transaction_id)
        if row.correction_transaction_id
        else None,
        "status": row.status,
        "notes": row.notes,
        "trigger_source": row.trigger_source,
        "created_at": created_s,
    }


async def ensure_linked_system_account(
    session,
    *,
    user_account: AccountModel,
    system_purpose: str,
    label_prefix: str,
) -> AccountModel:
    result = await session.execute(
        select(AccountModel).where(
            AccountModel.linked_account_id == user_account.id,
            AccountModel.is_system.is_(True),
            AccountModel.system_purpose == system_purpose,
        )
    )
    existing = result.scalars().first()
    if existing is not None:
        return existing
    label = f"{label_prefix} · {user_account.name}"[:250]
    row = AccountModel(
        ledger_id=user_account.ledger_id,
        name=label,
        type="asset",
        currency=user_account.currency,
        opening_balance=Decimal("0"),
        include_in_net_worth=False,
        display_order=9_999_999,
        is_system=True,
        system_purpose=system_purpose,
        linked_account_id=user_account.id,
    )
    session.add(row)
    await session.flush()
    return row


async def ensure_reconciliation_contra_account(
    session,
    *,
    user_account: AccountModel,
) -> AccountModel:
    return await ensure_linked_system_account(
        session,
        user_account=user_account,
        system_purpose=RECONCILIATION_CONTRA,
        label_prefix="Reconciliation",
    )


async def ensure_installment_adjustment_contra_account(
    session,
    *,
    user_account: AccountModel,
) -> AccountModel:
    return await ensure_linked_system_account(
        session,
        user_account=user_account,
        system_purpose=INSTALLMENT_ADJUSTMENT_CONTRA,
        label_prefix="Installment Adjustment",
    )


class AccountReconciliationService(LedgerRepositoryBase):
    async def _load_user_account(self, session, account_id: str) -> AccountModel | None:
        uid = self._coerce_uuid(account_id)
        if uid is None:
            return None
        stmt = (
            select(AccountModel)
            .join(LedgerModel, LedgerModel.id == AccountModel.ledger_id)
            .where(
                AccountModel.id == uid,
                AccountModel.is_system.is_(False),
            )
        )
        if self._owner_user_id:
            stmt = stmt.where(LedgerModel.owner_user_id == self._owner_user_id)
        return await session.scalar(stmt)

    async def apply_target_balance(
        self,
        *,
        account_id: str,
        target_balance: str,
        currency: str,
        expected_current_balance: str,
        idempotency_key: str,
        notes: str | None = None,
        trigger_source: str = "account_detail_inline_edit",
    ) -> dict[str, Any]:
        async with session_scope() as session:
            account = await self._load_user_account(session, account_id)
            if account is None:
                raise ReconciliationError("Account not found")

            cur = (currency or "").strip().upper()
            if len(cur) != 3 or cur != account.currency.upper():
                raise ReconciliationError("currency must match the account currency")

            key = (idempotency_key or "").strip()
            if not key:
                raise ReconciliationError("idempotency_key is required")

            dup_result = await session.execute(
                select(AccountReconciliationModel).where(
                    AccountReconciliationModel.ledger_id == account.ledger_id,
                    AccountReconciliationModel.idempotency_key == key,
                )
            )
            dup = dup_result.scalars().first()
            if dup is not None:
                return {
                    "reconciliation": reconciliation_row_to_dict(dup),
                    "idempotent_retry": True,
                }

            current = await compute_single_account_balance(
                session=session,
                ledger_id=account.ledger_id,
                account=account,
            )
            current_effective = current
            if account.subtype == "credit_card":
                exposures = await load_active_installment_exposures(
                    session=session,
                    ledger_id=account.ledger_id,
                    account_ids={account.id},
                )
                installment_outstanding = sum(
                    exposure.contractual_remaining_amount for exposure in exposures
                )
                current_effective = compute_credit_card_current_balance(
                    ledger_balance=current,
                    installment_outstanding_amount=installment_outstanding,
                )
            expected_dec = _q2(Decimal(expected_current_balance))
            if _q2(current_effective) != expected_dec:
                raise ReconciliationStaleBalanceError(current_balance=current_effective)

            target_dec = _q2(Decimal(target_balance))
            delta = _q2(target_dec - current_effective)

            if delta == Decimal("0"):
                row = AccountReconciliationModel(
                    ledger_id=account.ledger_id,
                    account_id=account.id,
                    currency=cur,
                    balance_before=current_effective,
                    target_balance=target_dec,
                    difference_amount=Decimal("0"),
                    balance_after=target_dec,
                    correction_transaction_id=None,
                    idempotency_key=key,
                    status="posted",
                    notes=notes,
                    trigger_source=trigger_source,
                )
                session.add(row)
                return {
                    "reconciliation": reconciliation_row_to_dict(row),
                    "idempotent_retry": False,
                }

            contra = await ensure_reconciliation_contra_account(
                session, user_account=account
            )
            amount = abs(delta)
            if delta > Decimal("0"):
                source_id, dest_id = str(contra.id), str(account.id)
            else:
                source_id, dest_id = str(account.id), str(contra.id)

            writer = TransactionWriteService(ledger_id=str(account.ledger_id))
            payload = {
                "type": "transfer",
                "entry_kind": "reconciliation",
                "source_account_id": source_id,
                "destination_account_id": dest_id,
                "amount": float(amount),
                "currency": cur,
                "date": date.today().isoformat(),
                "transaction_date": date.today().isoformat(),
                "description": (notes or "Balance reconciliation").strip()
                or "Balance reconciliation",
                "exclude_from_budget": True,
                "exclude_from_ei": True,
                "tags": [],
            }
            result = await writer.create_transaction(
                payload,
                session=session,
                ledger_id=account.ledger_id,
            )
            if not result.get("success"):
                raise ReconciliationError(
                    str(result.get("message") or "Correction failed")
                )

            tx_uuid = self._coerce_uuid(result["transaction"]["id"])
            after = await compute_single_account_balance(
                session=session,
                ledger_id=account.ledger_id,
                account=account,
            )
            after_effective = after
            if account.subtype == "credit_card":
                exposures = await load_active_installment_exposures(
                    session=session,
                    ledger_id=account.ledger_id,
                    account_ids={account.id},
                )
                installment_outstanding = sum(
                    exposure.contractual_remaining_amount for exposure in exposures
                )
                after_effective = compute_credit_card_current_balance(
                    ledger_balance=after,
                    installment_outstanding_amount=installment_outstanding,
                )
            row = AccountReconciliationModel(
                ledger_id=account.ledger_id,
                account_id=account.id,
                currency=cur,
                balance_before=current_effective,
                target_balance=target_dec,
                difference_amount=delta,
                balance_after=after_effective,
                correction_transaction_id=tx_uuid,
                idempotency_key=key,
                status="posted",
                notes=notes,
                trigger_source=trigger_source,
            )
            session.add(row)
            return {
                "reconciliation": reconciliation_row_to_dict(row),
                "idempotent_retry": False,
            }

    async def list_reconciliations(self, *, account_id: str) -> list[dict[str, Any]]:
        async with session_scope() as session:
            account = await self._load_user_account(session, account_id)
            if account is None:
                return []

            result = await session.execute(
                select(AccountReconciliationModel)
                .where(AccountReconciliationModel.account_id == account.id)
                .order_by(AccountReconciliationModel.created_at.desc())
            )
            rows = result.scalars().all()
            return [reconciliation_row_to_dict(r) for r in rows]

    async def get_reconciliation(
        self,
        *,
        account_id: str,
        reconciliation_id: str,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            rec_uuid = self._coerce_uuid(reconciliation_id)
            if rec_uuid is None:
                return None
            account = await self._load_user_account(session, account_id)
            if account is None:
                return None
            row = await session.get(AccountReconciliationModel, rec_uuid)
            if row is None or row.account_id != account.id:
                return None
            return reconciliation_row_to_dict(row)
