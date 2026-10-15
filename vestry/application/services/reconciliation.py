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

from vestry.application.services.transaction_import_source import (
    TransactionImportSource,
)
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
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.services.account_balance_view import compute_account_balance_views
from vestry.ledger.services.account_write_lock import lock_ledger_accounts_for_write
from vestry.market.tools import MarketDataProvider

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
class _CanonicalReconciliationMetadata:
    account_id: UUID
    currency: str
    idempotency_key: str
    transaction_date: date
    notes: str | None
    trigger_source: str
    import_source: TransactionImportSource | None = None


@dataclass(frozen=True)
class _CanonicalTargetBalanceRequest:
    metadata: _CanonicalReconciliationMetadata
    target_balance: Decimal
    expected_current_balance: Decimal
    expected_source_revision: str | None


@dataclass(frozen=True)
class _CanonicalBalanceCorrectionRequest:
    metadata: _CanonicalReconciliationMetadata
    difference_amount: Decimal


@dataclass(frozen=True)
class _ResolvedReconciliation:
    metadata: _CanonicalReconciliationMetadata
    balance_before: Decimal
    target_balance: Decimal
    difference_amount: Decimal
    request_kind: str
    request_payload: dict[str, object]
    request_fingerprint: str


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
        "balance_before": format(row.balance_before, "f"),
        "target_balance": format(row.target_balance, "f"),
        "difference_amount": format(row.difference_amount, "f"),
        "balance_after": format(row.balance_after, "f"),
        "correction_transaction_id": str(row.correction_transaction_id)
        if row.correction_transaction_id
        else None,
        "status": row.status,
        "notes": row.notes,
        "trigger_source": row.trigger_source,
        "request_kind": row.request_kind,
        "transaction_date": row.transaction_date.isoformat(),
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
        liquidity_class="unclassified",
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
    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider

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
        account = await session.scalar(stmt)
        if account is None or not for_update:
            return account
        locked = await lock_ledger_accounts_for_write(
            session,
            ledger_id=account.ledger_id,
            account_ids=[account.id],
        )
        return locked.get(account.id)

    async def preview_target_balance(
        self, *, account_id: str, target_balance: str, as_of: date | None = None
    ) -> dict[str, str]:
        snapshot = await self.get_target_balance_snapshot(
            account_id=account_id, as_of=as_of
        )
        target = self._parse_currency_amount(
            target_balance, currency=snapshot.currency, field_name="target_balance"
        )
        difference = quantize_currency_amount(
            target - Decimal(snapshot.current_balance), snapshot.currency
        )
        return {
            "amount": format(abs(difference), "f"),
            "direction": "increase" if difference >= 0 else "decrease",
            "current_balance": snapshot.current_balance,
        }

    async def get_target_balance_snapshot(
        self,
        *,
        account_id: str,
        session=None,
        as_of: date | None = None,
    ) -> TargetBalanceSnapshot:
        if session is not None:
            return await self._get_target_balance_snapshot_in_session(
                session=session,
                account_id=account_id,
                as_of=as_of,
            )
        async with session_scope() as owned_session:
            return await self._get_target_balance_snapshot_in_session(
                session=owned_session,
                account_id=account_id,
                as_of=as_of,
            )

    async def _get_target_balance_snapshot_in_session(
        self,
        *,
        session,
        account_id: str,
        as_of: date | None = None,
    ) -> TargetBalanceSnapshot:
        account = await self._load_user_account(session, account_id)
        if account is None:
            raise ReconciliationError("Account not found")
        current_balance = await self._effective_current_balance(
            session=session,
            account=account,
            as_of=as_of,
        )
        currency = normalize_currency_code(str(account.currency))
        current_balance_text = format(current_balance, "f")
        source_revision = self._target_balance_source_revision(
            account=account,
            current_balance=current_balance_text,
            as_of=as_of,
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
        as_of: date | None = None,
    ) -> str:
        source_payload = {
            "ledger_id": str(account.ledger_id),
            "entity_scope": f"account:{account.id}",
            "account_id": str(account.id),
            "account_name": str(account.name),
            "account_type": str(account.type),
            "currency": normalize_currency_code(str(account.currency)),
            "current_balance": current_balance,
            "as_of": (as_of or ledger_business_date()).isoformat(),
        }
        return scope_fingerprint(source_payload)

    async def _effective_current_balance(
        self,
        *,
        session,
        account: AccountModel,
        as_of: date | None = None,
    ) -> Decimal:
        if (
            as_of is not None
            and account.opening_balance_as_of
            and as_of < account.opening_balance_as_of
        ):
            raise ReconciliationError(
                "Balance history unavailable at this date; reconstruct history first"
            )
        balance_views = await compute_account_balance_views(
            session=session,
            accounts=[account],
            as_of=as_of,
            fx_rate_resolver=LedgerFxService(
                market_data_provider=self._market_data_provider,
                ledger_id=str(account.ledger_id),
                owner_user_id=self._owner_user_id,
            ),
        )
        return balance_views[account.id].current_balance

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

    async def reconcile_target_balance(
        self,
        *,
        account_id: str,
        target_balance: str,
        currency: str,
        idempotency_key: str,
        transaction_date: date | str | None = None,
        notes: str | None = None,
        trigger_source: str = "coding_runtime",
        session=None,
    ) -> dict[str, Any]:
        """Apply a direct target command under the canonical account lock.

        No external preview is required. The balance is read once under the
        write lock, and retries retain the original request's snapshot identity.
        """
        if session is None:
            async with session_scope() as owned_session:
                return await self.reconcile_target_balance(
                    account_id=account_id,
                    target_balance=target_balance,
                    currency=currency,
                    idempotency_key=idempotency_key,
                    transaction_date=transaction_date,
                    notes=notes,
                    trigger_source=trigger_source,
                    session=owned_session,
                )
        account = await self._load_user_account(session, account_id, for_update=True)
        if account is None:
            raise ReconciliationError("Account not found")
        previous = await self._load_idempotent_reconciliation(
            session=session,
            ledger_id=account.ledger_id,
            idempotency_key=idempotency_key,
        )
        as_of = self._to_date(transaction_date)
        current = None
        if previous is not None:
            if previous.request_kind != "target_balance":
                raise ReconciliationIdempotencyConflictError(
                    "idempotency_key was already used with a different payload"
                )
            expected = previous.request_payload["expected_current_balance"]
            revision = previous.request_payload.get("expected_source_revision")
        else:
            current = await self._effective_current_balance(
                session=session,
                account=account,
                as_of=as_of,
            )
            expected = format(current, "f")
            revision = self._target_balance_source_revision(
                account=account,
                current_balance=expected,
                as_of=as_of,
            )
        canonical = self._canonicalize_target_balance_request(
            account=account,
            target_balance=target_balance,
            currency=currency,
            expected_current_balance=expected,
            expected_source_revision=revision,
            expected_ledger_id=self._ledger_id,
            idempotency_key=idempotency_key,
            transaction_date=as_of,
            notes=notes,
            trigger_source=trigger_source,
        )
        return await self._execute_reconciliation(
            session=session,
            account=account,
            canonical=canonical,
            current_effective=current,
        )

    async def apply_balance_correction(
        self,
        *,
        account_id: str,
        difference_amount: str,
        currency: str,
        idempotency_key: str,
        transaction_date: date | str | None = None,
        notes: str | None = None,
        trigger_source: str,
        session=None,
        import_source: dict | None = None,
    ) -> dict[str, Any]:
        """Post one fixed signed correction without exposing balance snapshots.

        ``difference_amount`` is the signed change the correction must make to the
        account. The current effective balance and derived target remain owned by
        this Module, so callers cannot accidentally mix Journal-only and
        installment-adjusted balance semantics.
        """

        kwargs = {
            "account_id": account_id,
            "difference_amount": difference_amount,
            "currency": currency,
            "idempotency_key": idempotency_key,
            "transaction_date": transaction_date,
            "notes": notes,
            "trigger_source": trigger_source,
            "import_source": import_source,
        }
        if session is not None:
            return await self._apply_balance_correction_in_session(
                session=session,
                **kwargs,
            )
        async with session_scope() as owned_session:
            return await self._apply_balance_correction_in_session(
                session=owned_session,
                **kwargs,
            )

    async def _apply_balance_correction_in_session(
        self,
        *,
        session,
        account_id: str,
        difference_amount: str,
        currency: str,
        idempotency_key: str,
        transaction_date: date | str | None,
        notes: str | None,
        trigger_source: str,
        import_source: dict | None = None,
    ) -> dict[str, Any]:
        account = await self._load_user_account(
            session,
            account_id,
            for_update=True,
        )
        if account is None:
            raise ReconciliationError("Account not found")

        canonical = self._canonicalize_balance_correction_request(
            account=account,
            difference_amount=difference_amount,
            currency=currency,
            idempotency_key=idempotency_key,
            transaction_date=transaction_date,
            notes=notes,
            trigger_source=trigger_source,
            import_source=import_source,
        )
        return await self._execute_reconciliation(
            session=session,
            account=account,
            canonical=canonical,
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

        canonical = self._canonicalize_target_balance_request(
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
        return await self._execute_reconciliation(
            session=session,
            account=account,
            canonical=canonical,
        )

    def _canonicalize_target_balance_request(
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
    ) -> _CanonicalTargetBalanceRequest:
        metadata = self._canonicalize_metadata(
            account=account,
            currency=currency,
            idempotency_key=idempotency_key,
            transaction_date=transaction_date,
            notes=notes,
            trigger_source=trigger_source,
        )
        cur = metadata.currency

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

        return _CanonicalTargetBalanceRequest(
            metadata=metadata,
            target_balance=self._parse_currency_amount(
                target_balance,
                currency=cur,
                field_name="target_balance",
            ),
            expected_current_balance=self._parse_currency_amount(
                expected_current_balance,
                currency=cur,
                field_name="expected_current_balance",
            ),
            expected_source_revision=(
                source_revision.lower() if source_revision is not None else None
            ),
        )

    def _canonicalize_metadata(
        self,
        *,
        account: AccountModel,
        currency: str,
        idempotency_key: str,
        transaction_date: date | str | None,
        notes: str | None,
        trigger_source: str,
    ) -> _CanonicalReconciliationMetadata:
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

        return _CanonicalReconciliationMetadata(
            account_id=account.id,
            currency=cur,
            idempotency_key=key,
            transaction_date=self._parse_transaction_date(transaction_date),
            notes=normalized_notes,
            trigger_source=normalized_trigger_source,
        )

    def _canonicalize_balance_correction_request(
        self,
        *,
        account: AccountModel,
        difference_amount: str,
        currency: str,
        idempotency_key: str,
        transaction_date: date | str | None,
        notes: str | None,
        trigger_source: str,
        import_source: dict | None = None,
    ) -> _CanonicalBalanceCorrectionRequest:
        metadata = self._canonicalize_metadata(
            account=account,
            currency=currency,
            idempotency_key=idempotency_key,
            transaction_date=transaction_date,
            notes=notes,
            trigger_source=trigger_source,
        )
        if import_source is not None:
            from dataclasses import replace

            source = TransactionImportSource.model_validate(import_source)
            if (
                source.record_kind != "balance_adjustment"
                or source.destination_external_id
            ):
                raise ReconciliationError(
                    "Correction source must be a balance adjustment"
                )
            if source.balance_effect != "movement":
                raise ReconciliationError(
                    "Balance corrections cannot preserve a backfill basis"
                )
            metadata = replace(metadata, import_source=source)

        return _CanonicalBalanceCorrectionRequest(
            metadata=metadata,
            difference_amount=self._parse_currency_amount(
                difference_amount,
                currency=metadata.currency,
                field_name="difference_amount",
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

    def _idempotent_replay(
        self,
        row: AccountReconciliationModel,
        *,
        canonical: _CanonicalTargetBalanceRequest | _CanonicalBalanceCorrectionRequest,
    ) -> dict[str, Any]:
        _payload, fingerprint = self._canonical_request_identity(canonical)
        if row.request_fingerprint != fingerprint:
            raise ReconciliationIdempotencyConflictError(
                "idempotency_key was already used with a different payload"
            )
        return {
            "reconciliation": reconciliation_row_to_dict(row),
            "idempotent_retry": True,
        }

    async def _execute_reconciliation(
        self,
        *,
        session,
        account: AccountModel,
        canonical: _CanonicalTargetBalanceRequest | _CanonicalBalanceCorrectionRequest,
        current_effective: Decimal | None = None,
    ) -> dict[str, Any]:
        metadata = canonical.metadata
        duplicate = await self._load_idempotent_reconciliation(
            session=session,
            ledger_id=account.ledger_id,
            idempotency_key=metadata.idempotency_key,
        )
        if duplicate is not None:
            return self._idempotent_replay(duplicate, canonical=canonical)
        if metadata.currency != str(account.currency).upper():
            raise ReconciliationError("currency must match the account currency")

        resolved = await self._resolve_reconciliation(
            session=session,
            account=account,
            canonical=canonical,
            current_effective=current_effective,
        )
        begin_nested = getattr(session, "begin_nested", None)
        if begin_nested is None:
            return await self._post_reconciliation(
                session=session,
                account=account,
                resolved=resolved,
            )

        try:
            async with begin_nested():
                return await self._post_reconciliation(
                    session=session,
                    account=account,
                    resolved=resolved,
                )
        except IntegrityError:
            # The ledger/key unique index is the concurrency boundary. Rolling
            # back only the savepoint keeps the caller's outer payment usable.
            winner = await self._load_idempotent_reconciliation(
                session=session,
                ledger_id=account.ledger_id,
                idempotency_key=metadata.idempotency_key,
            )
            if winner is None:
                raise
            return self._idempotent_replay(winner, canonical=canonical)

    async def _resolve_reconciliation(
        self,
        *,
        session,
        account: AccountModel,
        canonical: _CanonicalTargetBalanceRequest | _CanonicalBalanceCorrectionRequest,
        current_effective: Decimal | None = None,
    ) -> _ResolvedReconciliation:
        metadata = canonical.metadata
        if current_effective is None:
            current_effective = await self._effective_current_balance(
                session=session,
                account=account,
                as_of=metadata.transaction_date,
            )
        if isinstance(canonical, _CanonicalTargetBalanceRequest):
            if canonical.expected_source_revision is not None:
                current_source_revision = self._target_balance_source_revision(
                    account=account,
                    current_balance=format(current_effective, "f"),
                    as_of=metadata.transaction_date,
                )
                if current_source_revision != canonical.expected_source_revision:
                    raise ReconciliationError("Account reconciliation snapshot changed")
            if current_effective != canonical.expected_current_balance:
                raise ReconciliationStaleBalanceError(current_balance=current_effective)
            target_balance = canonical.target_balance
            difference_amount = quantize_currency_amount(
                target_balance - current_effective,
                metadata.currency,
            )
        else:
            difference_amount = canonical.difference_amount
            target_balance = quantize_currency_amount(
                current_effective + difference_amount,
                metadata.currency,
            )

        request_payload, request_fingerprint = self._canonical_request_identity(
            canonical
        )
        return _ResolvedReconciliation(
            metadata=metadata,
            balance_before=current_effective,
            target_balance=target_balance,
            difference_amount=difference_amount,
            request_kind=str(request_payload["request_kind"]),
            request_payload=request_payload,
            request_fingerprint=request_fingerprint,
        )

    @staticmethod
    def _canonical_request_identity(
        canonical: _CanonicalTargetBalanceRequest | _CanonicalBalanceCorrectionRequest,
    ) -> tuple[dict[str, object], str]:
        metadata = canonical.metadata
        payload: dict[str, object] = {
            "account_id": str(metadata.account_id),
            "currency": metadata.currency,
            "transaction_date": metadata.transaction_date.isoformat(),
            "notes": metadata.notes,
            "trigger_source": metadata.trigger_source,
        }
        if metadata.import_source is not None:
            payload["import_source"] = metadata.import_source.model_dump(
                mode="json", exclude_defaults=True
            )
        if isinstance(canonical, _CanonicalTargetBalanceRequest):
            payload.update(
                {
                    "request_kind": "target_balance",
                    "target_balance": format(canonical.target_balance, "f"),
                    "expected_current_balance": format(
                        canonical.expected_current_balance, "f"
                    ),
                    "expected_source_revision": canonical.expected_source_revision,
                }
            )
        else:
            payload.update(
                {
                    "request_kind": "balance_correction",
                    "difference_amount": format(canonical.difference_amount, "f"),
                }
            )
        return payload, scope_fingerprint(payload)

    async def _post_reconciliation(
        self,
        *,
        session,
        account: AccountModel,
        resolved: _ResolvedReconciliation,
    ) -> dict[str, Any]:
        metadata = resolved.metadata
        cur = metadata.currency
        key = metadata.idempotency_key
        current_effective = resolved.balance_before
        target_dec = resolved.target_balance
        delta = resolved.difference_amount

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
                request_kind=resolved.request_kind,
                transaction_date=metadata.transaction_date,
                request_fingerprint=resolved.request_fingerprint,
                request_payload=resolved.request_payload,
                status="posted",
                notes=metadata.notes,
                trigger_source=metadata.trigger_source,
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

        transactions = LedgerTransactionModule(
            ledger_id=str(account.ledger_id),
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        )
        transaction_date = metadata.transaction_date.isoformat()
        payload = {
            "type": "transfer",
            "entry_kind": "reconciliation",
            "source_account_id": source_id,
            "destination_account_id": dest_id,
            "amount": format(amount, "f"),
            "currency": cur,
            "date": transaction_date,
            "transaction_date": transaction_date,
            "description": metadata.notes or "Balance reconciliation",
            "exclude_from_budget": True,
            "exclude_from_ei": True,
            "tags": [],
            "idempotency_key": (
                "reconciliation:" + hashlib.sha256(key.encode("utf-8")).hexdigest()
            ),
        }
        if metadata.import_source is not None:
            source = metadata.import_source
            payload.update(
                source_type=source.storage_provider,
                source_occurrence_id=source.external_id,
                source_record_kind=source.record_kind,
                source_identity_account_id=str(account.id),
            )
        result = await transactions.create(
            payload,
            session=session,
            ledger_id=account.ledger_id,
        )
        if not result.get("success"):
            raise ReconciliationError(str(result.get("message") or "Correction failed"))

        tx_uuid = self._coerce_uuid(result["transaction"]["id"])
        after_effective = await self._effective_current_balance(
            session=session,
            account=account,
            as_of=metadata.transaction_date,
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
            request_kind=resolved.request_kind,
            transaction_date=metadata.transaction_date,
            request_fingerprint=resolved.request_fingerprint,
            request_payload=resolved.request_payload,
            status="posted",
            notes=metadata.notes,
            trigger_source=metadata.trigger_source,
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
