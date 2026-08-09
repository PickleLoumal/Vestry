"""Target-balance reconciliation against hidden contra accounts."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.attribution.scope import scope_fingerprint
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    normalize_currency_code,
    quantize_currency_amount,
    validate_currency_amount_precision,
)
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


class ReconciliationIdempotencyConflictError(ReconciliationError, ValueError):
    """An idempotency key was reused for a different canonical request."""


@dataclass(frozen=True)
class _CanonicalReconciliationRequest:
    account_id: UUID
    target_balance: Decimal
    currency: str
    expected_current_balance: Decimal
    idempotency_key: str
    transaction_date: date
    notes: str | None
    trigger_source: str
    expected_ledger_id: UUID | None
    expected_source_revision: str | None


@dataclass(frozen=True, slots=True)
class TargetBalanceSnapshot:
    ledger_id: str
    account_id: str
    account_name: str
    account_type: str
    currency: str
    current_balance: str
    source_revision: str


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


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
    async def _load_user_account(
        self,
        session,
        account_id: str,
        *,
        for_update: bool = False,
    ) -> AccountModel | None:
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
        if for_update:
            stmt = stmt.with_for_update()
        return await session.scalar(stmt)

    async def get_target_balance_snapshot(
        self,
        *,
        account_id: str,
        session=None,
    ) -> TargetBalanceSnapshot:
        if session is not None:
            return await self._get_target_balance_snapshot_in_session(
                session=session,
                account_id=account_id,
            )
        async with session_scope() as owned_session:
            return await self._get_target_balance_snapshot_in_session(
                session=owned_session,
                account_id=account_id,
            )

    async def _get_target_balance_snapshot_in_session(
        self,
        *,
        session,
        account_id: str,
    ) -> TargetBalanceSnapshot:
        account = await self._load_user_account(session, account_id)
        if account is None:
            raise ReconciliationError("Account not found")
        current_balance = await self._effective_current_balance(
            session=session,
            account=account,
        )
        currency = normalize_currency_code(str(account.currency))
        current_balance_text = format(current_balance, "f")
        source_revision = self._target_balance_source_revision(
            account=account,
            current_balance=current_balance_text,
        )
        return TargetBalanceSnapshot(
            ledger_id=str(account.ledger_id),
            account_id=str(account.id),
            account_name=str(account.name),
            account_type=str(account.type),
            currency=currency,
            current_balance=current_balance_text,
            source_revision=source_revision,
        )

    @staticmethod
    def _target_balance_source_revision(
        *,
        account: AccountModel,
        current_balance: str,
    ) -> str:
        source_payload = {
            "ledger_id": str(account.ledger_id),
            "entity_scope": f"account:{account.id}",
            "account_id": str(account.id),
            "account_name": str(account.name),
            "account_type": str(account.type),
            "currency": normalize_currency_code(str(account.currency)),
            "current_balance": current_balance,
        }
        return scope_fingerprint(source_payload)

    async def _effective_current_balance(
        self,
        *,
        session,
        account: AccountModel,
    ) -> Decimal:
        current = await compute_single_account_balance(
            session=session,
            ledger_id=account.ledger_id,
            account=account,
        )
        if account.type == "credit_card":
            exposures = await load_active_installment_exposures(
                session=session,
                ledger_id=account.ledger_id,
                account_ids={account.id},
            )
            installment_outstanding = sum(
                exposure.contractual_remaining_amount for exposure in exposures
            )
            current = compute_credit_card_current_balance(
                ledger_balance=current,
                installment_outstanding_amount=installment_outstanding,
                currency=account.currency,
            )
        return quantize_currency_amount(current, str(account.currency))

    async def apply_target_balance(
        self,
        *,
        account_id: str,
        target_balance: str,
        currency: str,
        expected_current_balance: str,
        idempotency_key: str,
        expected_ledger_id: str | None = None,
        expected_source_revision: str | None = None,
        transaction_date: date | str | None = None,
        notes: str | None = None,
        trigger_source: str = "account_detail_inline_edit",
        session=None,
    ) -> dict[str, Any]:
        kwargs = {
            "account_id": account_id,
            "target_balance": target_balance,
            "currency": currency,
            "expected_current_balance": expected_current_balance,
            "idempotency_key": idempotency_key,
            "expected_ledger_id": expected_ledger_id,
            "expected_source_revision": expected_source_revision,
            "transaction_date": transaction_date,
            "notes": notes,
            "trigger_source": trigger_source,
        }
        if session is not None:
            return await self._apply_target_balance_in_session(
                session=session,
                **kwargs,
            )
        async with session_scope() as owned_session:
            return await self._apply_target_balance_in_session(
                session=owned_session,
                **kwargs,
            )

    async def _apply_target_balance_in_session(
        self,
        *,
        session,
        account_id: str,
        target_balance: str,
        currency: str,
        expected_current_balance: str,
        idempotency_key: str,
        notes: str | None,
        trigger_source: str,
        expected_ledger_id: str | None = None,
        expected_source_revision: str | None = None,
        transaction_date: date | str | None = None,
    ) -> dict[str, Any]:
        account = await self._load_user_account(
            session,
            account_id,
            for_update=True,
        )
        if account is None:
            raise ReconciliationError("Account not found")

        canonical = self._canonicalize_request(
            account=account,
            target_balance=target_balance,
            currency=currency,
            expected_current_balance=expected_current_balance,
            idempotency_key=idempotency_key,
            expected_ledger_id=expected_ledger_id,
            expected_source_revision=expected_source_revision,
            transaction_date=transaction_date,
            notes=notes,
            trigger_source=trigger_source,
        )
        dup = await self._load_idempotent_reconciliation(
            session=session,
            ledger_id=account.ledger_id,
            idempotency_key=canonical.idempotency_key,
        )
        if dup is not None:
            return self._idempotent_replay(dup, canonical=canonical)

        if canonical.currency != str(account.currency).upper():
            raise ReconciliationError("currency must match the account currency")

        begin_nested = getattr(session, "begin_nested", None)
        if begin_nested is None:
            return await self._create_reconciliation(
                session=session,
                account=account,
                canonical=canonical,
            )

        try:
            async with begin_nested():
                return await self._create_reconciliation(
                    session=session,
                    account=account,
                    canonical=canonical,
                )
        except IntegrityError:
            # The ledger/key unique index is the concurrency boundary. Rolling
            # back only the savepoint leaves the caller's outer transaction
            # usable, so the losing request can compare and replay the winner.
            winner = await self._load_idempotent_reconciliation(
                session=session,
                ledger_id=account.ledger_id,
                idempotency_key=canonical.idempotency_key,
            )
            if winner is None:
                raise
            return self._idempotent_replay(winner, canonical=canonical)

    def _canonicalize_request(
        self,
        *,
        account: AccountModel,
        target_balance: str,
        currency: str,
        expected_current_balance: str,
        idempotency_key: str,
        notes: str | None,
        trigger_source: str,
        expected_ledger_id: str | None = None,
        expected_source_revision: str | None = None,
        transaction_date: date | str | None = None,
    ) -> _CanonicalReconciliationRequest:
        try:
            cur = normalize_currency_code(currency)
        except ValueError as exc:
            raise ReconciliationError(str(exc)) from exc

        key = str(idempotency_key or "").strip()
        if not 8 <= len(key) <= 255:
            raise ReconciliationError(
                "idempotency_key must contain 8 to 255 characters"
            )

        normalized_notes = _normalize_optional_text(notes)
        if normalized_notes is not None and len(normalized_notes) > 2048:
            raise ReconciliationError("notes must not exceed 2048 characters")
        normalized_trigger_source = _normalize_optional_text(trigger_source)
        if normalized_trigger_source is None:
            raise ReconciliationError("trigger_source is required")
        if len(normalized_trigger_source) > 64:
            raise ReconciliationError("trigger_source must not exceed 64 characters")

        ledger_id = None
        if expected_ledger_id is not None:
            ledger_id = self._coerce_uuid(expected_ledger_id)
            if ledger_id is None or ledger_id != account.ledger_id:
                raise ReconciliationError("Account reconciliation snapshot changed")
        source_revision = _normalize_optional_text(expected_source_revision)
        if source_revision is not None and (
            len(source_revision) != 64
            or any(char not in "0123456789abcdef" for char in source_revision.lower())
        ):
            raise ReconciliationError(
                "expected_source_revision must be a SHA-256 hex digest"
            )

        return _CanonicalReconciliationRequest(
            account_id=account.id,
            target_balance=self._parse_currency_amount(
                target_balance,
                currency=cur,
                field_name="target_balance",
            ),
            currency=cur,
            expected_current_balance=self._parse_currency_amount(
                expected_current_balance,
                currency=cur,
                field_name="expected_current_balance",
            ),
            idempotency_key=key,
            transaction_date=self._parse_transaction_date(transaction_date),
            notes=normalized_notes,
            trigger_source=normalized_trigger_source,
            expected_ledger_id=ledger_id,
            expected_source_revision=(
                source_revision.lower() if source_revision is not None else None
            ),
        )

    @staticmethod
    def _parse_currency_amount(
        value: str,
        *,
        currency: str,
        field_name: str,
    ) -> Decimal:
        try:
            amount = Decimal(str(value).strip())
            amount = validate_currency_amount_precision(amount, currency)
            return quantize_currency_amount(amount, currency)
        except (InvalidOperation, ValueError) as exc:
            raise ReconciliationError(f"{field_name}: {exc}") from exc

    @staticmethod
    def _parse_transaction_date(value: date | str | None) -> date:
        if value is None:
            return ledger_business_date()
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(str(value).strip())
        except ValueError as exc:
            raise ReconciliationError("transaction_date must be an ISO date") from exc

    async def _load_idempotent_reconciliation(
        self,
        *,
        session,
        ledger_id: UUID,
        idempotency_key: str,
    ) -> AccountReconciliationModel | None:
        return await session.scalar(
            select(AccountReconciliationModel).where(
                AccountReconciliationModel.ledger_id == ledger_id,
                AccountReconciliationModel.idempotency_key == idempotency_key,
            )
        )

    @staticmethod
    def _assert_idempotent_request(
        row: AccountReconciliationModel,
        *,
        canonical: _CanonicalReconciliationRequest,
    ) -> None:
        recorded_notes = _normalize_optional_text(row.notes)
        recorded_trigger_source = _normalize_optional_text(row.trigger_source)
        is_same_request = (
            row.account_id == canonical.account_id
            and str(row.currency).upper() == canonical.currency
            and Decimal(row.target_balance) == canonical.target_balance
            and Decimal(row.balance_before) == canonical.expected_current_balance
            and recorded_notes == canonical.notes
            and recorded_trigger_source == canonical.trigger_source
        )
        if not is_same_request:
            raise ReconciliationIdempotencyConflictError(
                "idempotency_key was already used with a different payload"
            )

    def _idempotent_replay(
        self,
        row: AccountReconciliationModel,
        *,
        canonical: _CanonicalReconciliationRequest,
    ) -> dict[str, Any]:
        self._assert_idempotent_request(row, canonical=canonical)
        return {
            "reconciliation": reconciliation_row_to_dict(row),
            "idempotent_retry": True,
        }

    async def _create_reconciliation(
        self,
        *,
        session,
        account: AccountModel,
        canonical: _CanonicalReconciliationRequest,
    ) -> dict[str, Any]:
        cur = canonical.currency
        key = canonical.idempotency_key

        current_effective = await self._effective_current_balance(
            session=session,
            account=account,
        )
        if canonical.expected_source_revision is not None:
            current_source_revision = self._target_balance_source_revision(
                account=account,
                current_balance=format(current_effective, "f"),
            )
            if current_source_revision != canonical.expected_source_revision:
                raise ReconciliationError("Account reconciliation snapshot changed")
        if current_effective != canonical.expected_current_balance:
            raise ReconciliationStaleBalanceError(current_balance=current_effective)

        target_dec = canonical.target_balance
        delta = quantize_currency_amount(target_dec - current_effective, cur)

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
                notes=canonical.notes,
                trigger_source=canonical.trigger_source,
            )
            session.add(row)
            await session.flush()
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

        transactions = LedgerTransactionModule(ledger_id=str(account.ledger_id))
        transaction_date = canonical.transaction_date.isoformat()
        payload = {
            "type": "transfer",
            "entry_kind": "reconciliation",
            "source_account_id": source_id,
            "destination_account_id": dest_id,
            "amount": format(amount, "f"),
            "currency": cur,
            "date": transaction_date,
            "transaction_date": transaction_date,
            "description": canonical.notes or "Balance reconciliation",
            "exclude_from_budget": True,
            "exclude_from_ei": True,
            "tags": [],
            "idempotency_key": (
                "reconciliation:"
                + hashlib.sha256(key.encode("utf-8")).hexdigest()
            ),
        }
        result = await transactions.create(
            payload,
            session=session,
            ledger_id=account.ledger_id,
        )
        if not result.get("success"):
            raise ReconciliationError(
                str(result.get("message") or "Correction failed")
            )

        tx_uuid = self._coerce_uuid(result["transaction"]["id"])
        after_effective = await self._effective_current_balance(
            session=session,
            account=account,
        )
        if after_effective != target_dec:
            raise ReconciliationError(
                "Reconciliation correction did not reach the target balance"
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
            notes=canonical.notes,
            trigger_source=canonical.trigger_source,
        )
        session.add(row)
        await session.flush()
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
