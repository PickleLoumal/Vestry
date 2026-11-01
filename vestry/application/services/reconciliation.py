"""Target-balance reconciliation against hidden contra accounts."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import String, and_, bindparam, column, func, select, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm.attributes import set_committed_value

from vestry.application.services.reconciliation_contract import ReconciliationRecord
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
    idempotency_key: str | None
    transaction_date: date
    notes: str | None
    trigger_source: str


@dataclass(frozen=True)
class _CanonicalTargetBalanceRequest:
    metadata: _CanonicalReconciliationMetadata
    target_balance: Decimal
    expected_current_balance: Decimal | None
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


def reconciliation_row_to_dict(row: AccountReconciliationModel) -> ReconciliationRecord:
    created = row.created_at
    created_s = created.isoformat() if isinstance(created, datetime) else ""
    return {
        "id": str(row.id),
        "account_id": str(row.account_id),
        "currency": row.currency,
        "balance_before": row.balance_before,
        "target_balance": row.target_balance,
        "difference_amount": row.difference_amount,
        "balance_after": row.balance_after,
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
        is_liquid=True,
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
        return await session.scalar(stmt)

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
        currency: str | None = None,
        expected_current_balance: str | None = None,
        idempotency_key: str | None = None,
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
        return (await self.apply_target_balances([kwargs], session=session))[0]

    async def apply_target_balances(self, requests, *, session=None):
        """Resolve and post the complete target set in one ledger unit of work."""
        if session is not None:
            return await self._apply_requests(session, requests, kind="target_balance")
        async with session_scope() as owned_session:
            return await self._apply_requests(
                owned_session, requests, kind="target_balance"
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
        idempotency_key: str | None = None,
        transaction_date: date | str | None = None,
        notes: str | None = None,
        trigger_source: str,
        session=None,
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
        }
        if session is not None:
            return (
                await self._apply_requests(session, [kwargs], kind="balance_correction")
            )[0]
        async with session_scope() as owned_session:
            return (
                await self._apply_requests(
                    owned_session, [kwargs], kind="balance_correction"
                )
            )[0]

    async def _load_write_accounts(self, session, account_ids):
        statement = (
            select(AccountModel.id, AccountModel.ledger_id)
            .join(LedgerModel, LedgerModel.id == AccountModel.ledger_id)
            .where(AccountModel.id.in_(account_ids), AccountModel.is_system.is_(False))
        )
        if self._owner_user_id:
            statement = statement.where(
                LedgerModel.owner_user_id == self._owner_user_id
            )
        by_ledger = defaultdict(list)
        for account_id, ledger_id in await session.execute(statement):
            by_ledger[ledger_id].append(account_id)
        accounts = {}
        for ledger_id in sorted(by_ledger, key=str):
            accounts.update(
                await lock_ledger_accounts_for_write(
                    session, ledger_id=ledger_id, account_ids=by_ledger[ledger_id]
                )
            )
        if accounts.keys() != account_ids:
            raise ReconciliationError("Account not found")
        return accounts

    async def _load_replays(self, session, keys):
        if not keys:
            return {}
        keys = list(keys)
        incoming = (
            func.unnest(
                bindparam("ledger_ids", type_=ARRAY(PGUUID)),
                bindparam("request_keys", type_=ARRAY(String)),
            )
            .table_valued(column("ledger_id", PGUUID), column("request_key", String))
            .render_derived(name="incoming")
        )
        rows = await session.scalars(
            select(AccountReconciliationModel).join(
                incoming,
                and_(
                    AccountReconciliationModel.ledger_id == incoming.c.ledger_id,
                    AccountReconciliationModel.idempotency_key
                    == incoming.c.request_key,
                ),
            ),
            {
                "ledger_ids": [key[0] for key in keys],
                "request_keys": [key[1] for key in keys],
            },
        )
        return {(row.ledger_id, row.idempotency_key): row for row in rows}

    async def _apply_requests(self, session, requests, *, kind):
        account_ids = {self._coerce_uuid(item["account_id"]) for item in requests}
        accounts = await self._load_write_accounts(session, account_ids)
        canonicalize = (
            self._canonicalize_target_balance_request
            if kind == "target_balance"
            else self._canonicalize_balance_correction_request
        )
        canonical = [
            canonicalize(
                account=accounts[self._coerce_uuid(item["account_id"])],
                **{key: value for key, value in item.items() if key != "account_id"},
            )
            for item in requests
        ]
        keys = {
            (
                accounts[item.metadata.account_id].ledger_id,
                item.metadata.idempotency_key,
            )
            for item in canonical
            if item.metadata.idempotency_key is not None
        }
        replays = await self._load_replays(session, keys)
        pending, deliveries, by_key = [], [], {}
        for item in canonical:
            account = accounts[item.metadata.account_id]
            key = (account.ledger_id, item.metadata.idempotency_key)
            if key in replays:
                deliveries.append(self._idempotent_replay(replays[key], canonical=item))
                continue
            if item.metadata.currency != str(account.currency).upper():
                raise ReconciliationError("currency must match the account currency")
            payload = self._canonical_request_payload(item)
            previous = by_key.get(key) if item.metadata.idempotency_key else None
            if previous is not None:
                if self._canonical_request_payload(pending[previous]) != payload:
                    raise ReconciliationIdempotencyConflictError(
                        "idempotency_key was already used with a different payload"
                    )
                deliveries.append((previous, True))
            else:
                index = len(pending)
                by_key[key] = index
                pending.append(item)
                deliveries.append((index, False))
        balances = defaultdict(dict)
        by_date = defaultdict(dict)
        for item in pending:
            account = accounts[item.metadata.account_id]
            as_of = item.metadata.transaction_date
            if account.opening_balance_as_of and as_of < account.opening_balance_as_of:
                raise ReconciliationError(
                    "Balance history unavailable at this date; "
                    "reconstruct history first"
                )
            by_date[as_of][account.id] = account
        for as_of, dated_accounts in by_date.items():
            views = await compute_account_balance_views(
                session=session,
                accounts=list(dated_accounts.values()),
                as_of=as_of,
                fx_rate_resolver=LedgerFxService(
                    market_data_provider=self._market_data_provider,
                    owner_user_id=self._owner_user_id,
                ),
            )
            for identity, view in views.items():
                balances[identity][as_of] = view.current_balance
        resolved = []
        for item in pending:
            account = accounts[item.metadata.account_id]
            as_of = item.metadata.transaction_date
            current = balances[account.id][as_of]
            change = self._resolve_reconciliation(
                account=account, canonical=item, current_effective=current
            )
            if (
                change.difference_amount
                and account.opening_balance_as_of == as_of
                and account.opening_balance_recorded_at is None
            ):
                raise ReconciliationError(
                    "A correction must follow an opening snapshot's business date "
                    "when its recording time is unavailable"
                )
            resolved.append(change)
            # Requests are ordered. A correction affects later dates for this account.
            for balance_date in balances[account.id]:
                if balance_date >= as_of:
                    balances[account.id][balance_date] += change.difference_amount
        posted = await self._post_reconciliations(session, accounts, pending, resolved)
        return [
            delivery
            if isinstance(delivery, dict)
            else {
                **posted[delivery[0]],
                "idempotent_retry": delivery[1]
                or posted[delivery[0]]["idempotent_retry"],
            }
            for delivery in deliveries
        ]

    def _canonicalize_target_balance_request(
        self,
        *,
        account: AccountModel,
        target_balance: str,
        currency: str | None = None,
        expected_current_balance: str | None = None,
        idempotency_key: str | None = None,
        notes: str | None = None,
        trigger_source: str = "account_detail_inline_edit",
        expected_ledger_id: str | None = None,
        expected_source_revision: str | None = None,
        transaction_date: date | str | None = None,
    ) -> _CanonicalTargetBalanceRequest:
        metadata = self._canonicalize_metadata(
            account=account,
            currency=currency or account.currency,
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
            expected_current_balance=(
                self._parse_currency_amount(
                    expected_current_balance,
                    currency=cur,
                    field_name="expected_current_balance",
                )
                if expected_current_balance is not None
                else None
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
        idempotency_key: str | None = None,
        transaction_date: date | str | None,
        notes: str | None = None,
        trigger_source: str = "account_detail_inline_edit",
    ) -> _CanonicalReconciliationMetadata:
        try:
            cur = normalize_currency_code(currency)
        except ValueError as exc:
            raise ReconciliationError(str(exc)) from exc
        key = _normalize_optional_text(idempotency_key)
        if idempotency_key is not None and (key is None or not 8 <= len(key) <= 255):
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
        idempotency_key: str | None = None,
        transaction_date: date | str | None,
        notes: str | None = None,
        trigger_source: str = "account_detail_inline_edit",
    ) -> _CanonicalBalanceCorrectionRequest:
        metadata = self._canonicalize_metadata(
            account=account,
            currency=currency,
            idempotency_key=idempotency_key,
            transaction_date=transaction_date,
            notes=notes,
            trigger_source=trigger_source,
        )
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

    def _idempotent_replay(self, row, *, canonical):
        if row.request_payload != self._canonical_request_payload(canonical):
            raise ReconciliationIdempotencyConflictError(
                "idempotency_key was already used with a different payload"
            )
        return {
            "reconciliation": reconciliation_row_to_dict(row),
            "idempotent_retry": True,
        }

    def _resolve_reconciliation(
        self,
        *,
        account,
        canonical,
        current_effective,
    ) -> _ResolvedReconciliation:
        metadata = canonical.metadata
        if isinstance(canonical, _CanonicalTargetBalanceRequest):
            if canonical.expected_source_revision is not None:
                current_source_revision = self._target_balance_source_revision(
                    account=account,
                    current_balance=format(current_effective, "f"),
                    as_of=metadata.transaction_date,
                )
                if current_source_revision != canonical.expected_source_revision:
                    raise ReconciliationError("Account reconciliation snapshot changed")
            if (
                canonical.expected_current_balance is not None
                and current_effective != canonical.expected_current_balance
            ):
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

        request_payload = self._canonical_request_payload(canonical)
        return _ResolvedReconciliation(
            metadata=metadata,
            balance_before=current_effective,
            target_balance=target_balance,
            difference_amount=difference_amount,
            request_kind=str(request_payload["request_kind"]),
            request_payload=request_payload,
        )

    @staticmethod
    def _canonical_request_payload(
        canonical: _CanonicalTargetBalanceRequest | _CanonicalBalanceCorrectionRequest,
    ) -> dict[str, object]:
        metadata = canonical.metadata
        payload: dict[str, object] = {
            "account_id": str(metadata.account_id),
            "currency": metadata.currency,
            "transaction_date": metadata.transaction_date.isoformat(),
            "notes": metadata.notes,
            "trigger_source": metadata.trigger_source,
        }
        if isinstance(canonical, _CanonicalTargetBalanceRequest):
            payload.update(
                {
                    "request_kind": "target_balance",
                    "target_balance": format(canonical.target_balance, "f"),
                    "expected_current_balance": (
                        format(canonical.expected_current_balance, "f")
                        if canonical.expected_current_balance is not None
                        else None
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
        return payload

    async def _post_reconciliations(self, session, accounts, canonical, resolved):
        if not resolved:
            return []
        identities = [uuid4() for _ in resolved]
        records = [
            {
                "id": identity,
                "ledger_id": accounts[item.metadata.account_id].ledger_id,
                "account_id": item.metadata.account_id,
                "currency": item.metadata.currency,
                "balance_before": item.balance_before,
                "target_balance": item.target_balance,
                "difference_amount": item.difference_amount,
                "balance_after": item.target_balance,
                "idempotency_key": item.metadata.idempotency_key,
                "request_kind": item.request_kind,
                "transaction_date": item.metadata.transaction_date,
                "request_payload": item.request_payload,
                "status": "posted",
                "notes": item.metadata.notes,
                "trigger_source": item.metadata.trigger_source,
            }
            for identity, item in zip(identities, resolved, strict=True)
        ]
        # The existing unique index resolves concurrent replay identities as a set.
        inserted = {
            row.id: row
            for row in await session.scalars(
                insert(AccountReconciliationModel)
                .on_conflict_do_nothing(index_elements=["ledger_id", "idempotency_key"])
                .returning(AccountReconciliationModel),
                records,
                execution_options={"render_nulls": True},
            )
        }
        lost_keys = {
            (record["ledger_id"], record["idempotency_key"])
            for record in records
            if record["id"] not in inserted
        }
        winners = await self._load_replays(session, lost_keys)
        results = {}
        for identity, item in zip(identities, canonical, strict=True):
            if identity not in inserted:
                account = accounts[item.metadata.account_id]
                results[identity] = self._idempotent_replay(
                    winners[account.ledger_id, item.metadata.idempotency_key],
                    canonical=item,
                )
        changed_accounts = {
            item.metadata.account_id
            for identity, item in zip(identities, resolved, strict=True)
            if identity in inserted and item.difference_amount
        }
        contras = (
            {
                row.linked_account_id: row
                for row in await session.scalars(
                    select(AccountModel).where(
                        AccountModel.linked_account_id.in_(changed_accounts),
                        AccountModel.is_system.is_(True),
                        AccountModel.system_purpose == RECONCILIATION_CONTRA,
                    )
                )
            }
            if changed_accounts
            else {}
        )
        missing = []
        for account_id in changed_accounts - contras.keys():
            account = accounts[account_id]
            row = AccountModel(
                id=uuid4(),
                ledger_id=account.ledger_id,
                name=f"Reconciliation · {account.name}"[:250],
                type="asset",
                is_liquid=True,
                currency=account.currency,
                opening_balance=Decimal("0"),
                include_in_net_worth=False,
                display_order=9_999_999,
                is_system=True,
                system_purpose=RECONCILIATION_CONTRA,
                linked_account_id=account_id,
            )
            contras[account_id] = row
            missing.append(row)
        if missing:
            session.add_all(missing)
            await session.flush()
        by_ledger = defaultdict(list)
        for identity, item in zip(identities, resolved, strict=True):
            if identity not in inserted or not item.difference_amount:
                continue
            account = accounts[item.metadata.account_id]
            contra = contras[account.id]
            source, destination = (
                (contra.id, account.id)
                if item.difference_amount > 0
                else (account.id, contra.id)
            )
            by_ledger[account.ledger_id].append(
                (
                    identity,
                    {
                        "type": "transfer",
                        "entry_kind": "reconciliation",
                        "source_account_id": str(source),
                        "destination_account_id": str(destination),
                        "amount": format(abs(item.difference_amount), "f"),
                        "currency": item.metadata.currency,
                        "date": item.metadata.transaction_date.isoformat(),
                        "description": item.metadata.notes or "Balance reconciliation",
                        "exclude_from_budget": True,
                        "exclude_from_ei": True,
                        "tags": [],
                    },
                )
            )
        for ledger_id, corrections in by_ledger.items():
            batch = await LedgerTransactionModule(
                ledger_id=str(ledger_id),
                owner_user_id=self._owner_user_id,
                market_data_provider=self._market_data_provider,
            ).create_many(
                [payload for _, payload in corrections],
                session=session,
                ledger_id=ledger_id,
            )
            links = [
                (identity, row.id)
                for (identity, _), row in zip(corrections, batch.rows, strict=True)
            ]
            link_set = (
                func.unnest(
                    bindparam("reconciliation_ids", type_=ARRAY(PGUUID)),
                    bindparam("transaction_ids", type_=ARRAY(PGUUID)),
                )
                .table_valued(column("id", PGUUID), column("transaction_id", PGUUID))
                .render_derived(name="corrections")
            )
            await session.execute(
                update(AccountReconciliationModel)
                .where(AccountReconciliationModel.id == link_set.c.id)
                .values(correction_transaction_id=link_set.c.transaction_id),
                {
                    "reconciliation_ids": [link[0] for link in links],
                    "transaction_ids": [link[1] for link in links],
                },
                execution_options={"synchronize_session": False},
            )
            for identity, transaction_id in links:
                set_committed_value(
                    inserted[identity], "correction_transaction_id", transaction_id
                )
        results.update(
            {
                identity: {
                    "reconciliation": reconciliation_row_to_dict(row),
                    "idempotent_retry": False,
                }
                for identity, row in inserted.items()
            }
        )
        return [results[identity] for identity in identities]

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
