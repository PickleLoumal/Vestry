"""The only write Interface for Ledger transaction aggregates."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from vestry.application.services.journal import (
    JournalCommand,
    Money,
    build_journal_spec,
)
from vestry.application.services.transaction_import_source import import_write_payload
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.category_visibility import is_internal_category_name
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    AccountReconciliationModel,
    AutomationEventOutboxModel,
    CategoryModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
    CurrentTransactionModel,
    FxExecutionContextModel,
    InstallmentModel,
    JournalEntryModel,
    LedgerModel,
    PostingModel,
    TransactionAggregateModel,
    TransactionSourceIdentityModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService, MissingFxRatesError
from vestry.ledger.services.account_write_lock import lock_ledger_accounts_for_write
from vestry.ledger.services.historical_import import (
    apply_backfill_basis,
    capture_backfill_basis,
)
from vestry.ledger.tag_query import normalize_transaction_tags_for_write
from vestry.logging import get_logger
from vestry.market.tools import MarketDataProvider

logger = get_logger(__name__)


WRITABLE_SYSTEM_ACCOUNT_PURPOSES = {
    "reconciliation_contra",
    "installment_adjustment_contra",
    "goal_funding",
}

ENTRY_KINDS_BY_TRANSACTION_TYPE = {
    "expense": {
        "expense",
        "foreign_purchase",
        "subscription_charge",
        "installment_charge",
        "adjustment",
    },
    "income": {"income"},
    "transfer": {"transfer", "fx_exchange", "reconciliation"},
}

DOMAIN_MANAGED_SOURCE_TYPES = {
    "goal",
    "installment",
    "installment_fee",
    "subscription",
}

POSTED_SUBSCRIPTION_EDITABLE_METADATA_FIELDS = {
    "description",
    "category_id",
    "tags",
    "exclude_from_budget",
    "exclude_from_ei",
}


def _source_identity_from_payload(
    payload: dict[str, Any],
    *,
    source_account_id: uuid.UUID | None,
    fallback_external_id: str | None = None,
) -> dict[str, Any] | None:
    """Normalize real source identity without overloading human references.

    ``entity_id`` identifies the owning source entity (for example a
    subscription or statement). ``external_id`` identifies this occurrence and
    is the only field used for source-level uniqueness.
    """

    provider = str(payload.get("source_type") or "").strip().lower()
    entity_id = str(payload.get("source_id") or "").strip() or None
    if not provider or provider == "transaction":
        return None
    external_id = str(
        payload.get("source_occurrence_id")
        or payload.get("source_event_id")
        or payload.get("idempotency_key")
        or fallback_external_id
        or ""
    ).strip()
    if not external_id:
        return None
    return {
        "provider": provider or "external",
        "source_account_id": (
            uuid.UUID(payload["source_identity_account_id"])
            if payload.get("source_identity_account_id")
            else source_account_id
        ),
        "entity_id": entity_id,
        "external_id": external_id,
        "record_kind": str(payload.get("source_record_kind") or "transaction"),
    }


class LedgerTransactionModule(LedgerRepositoryBase):
    """Create, revise, and void every Ledger transaction atomically."""

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider
        self._fx_service = LedgerFxService(
            market_data_provider=market_data_provider,
            ledger_id=ledger_id,
            owner_user_id=owner_user_id,
        )

    async def create(
        self,
        payload: dict[str, Any],
        *,
        session=None,
        ledger_id=None,
    ) -> dict[str, Any]:
        payload = import_write_payload(payload)
        if session is not None:
            resolved_ledger_id = ledger_id or await self._resolve_ledger_id(session)
            return await self._create_transaction_idempotently(
                session=session,
                ledger_id=resolved_ledger_id,
                payload=payload,
            )

        async with session_scope() as owned_session:
            resolved_ledger_id = ledger_id or await self._resolve_ledger_id(
                owned_session
            )
            return await self._create_transaction_idempotently(
                session=owned_session,
                ledger_id=resolved_ledger_id,
                payload=payload,
            )

    async def create_many(self, payloads: list[dict[str, Any]], *, session, ledger_id):
        """Create a batch through the same Journal semantics in one unit of work.

        Resolve each distinct account/category basis once. Flush all journal rows
        before publishing their current projection; database triggers capture the
        category ancestry. No per-record refresh or evidence repair is needed.
        """
        payloads = [import_write_payload(payload) for payload in payloads]
        # These existing contracts own replay/backfill semantics. Keep them on
        # their canonical implementation, within the same caller-owned commit.
        if any(
            p.get("idempotency_key")
            or p.get("import_balance_effect")
            or p.get("source_type")
            for p in payloads
        ):
            ids = []
            for payload in payloads:
                response = await self.create(
                    payload, session=session, ledger_id=ledger_id
                )
                ids.append(self._coerce_uuid(response["transaction"]["id"]))
        else:
            cache: dict = {}
            prepared = [
                await self._normalize_payload(
                    session=session, ledger_id=ledger_id, payload=p, _lookup_cache=cache
                )
                for p in payloads
            ]
            aggregates = [
                TransactionAggregateModel(id=uuid.uuid4(), ledger_id=ledger_id)
                for _ in prepared
            ]
            session.add_all(aggregates)
            ids = [aggregate.id for aggregate in aggregates]
            await session.flush()
            journals = []
            for aggregate, normalized in zip(aggregates, prepared, strict=True):
                journals.append(
                    await self._add_journal_revision(
                        session=session,
                        aggregate=aggregate,
                        normalized=normalized,
                        supersedes_journal_entry_id=None,
                        flush=False,
                    )
                )
            # Keep the same FK/trigger visibility order as single creation,
            # with one flush per table layer rather than per transaction.
            await session.flush(journals)
            await session.flush()
        if not ids:
            return []
        rows = list(
            (
                await session.execute(
                    select(CurrentTransactionModel).where(
                        CurrentTransactionModel.id.in_(ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        by_id = {row.id: row for row in rows}
        if len(by_id) != len(ids):
            raise RuntimeError("created batch has missing current Journal revisions")
        if not any(
            p.get("idempotency_key")
            or p.get("import_balance_effect")
            or p.get("source_type")
            for p in payloads
        ):
            accounts = {
                key: value
                for group in cache.get("accounts", {}).values()
                for key, value in group.items()
            }
            fx_rows = (
                list(
                    (
                        await session.execute(
                            select(FxExecutionContextModel).where(
                                FxExecutionContextModel.journal_entry_id.in_(
                                    [r.journal_entry_id for r in rows]
                                )
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if any(p["journal_spec"].fx_execution is not None for p in prepared)
                else []
            )
            basis = {
                "accounts": accounts,
                "fx": {row.journal_entry_id: row for row in fx_rows},
            }
            for row in rows:
                response = await self._build_response(session, row, _read_basis=basis)
                await self._record_automation_event(
                    session,
                    event_type="ledger.transaction.created",
                    transaction=response["transaction"],
                    flush=False,
                )
            await session.flush()
        return [by_id[identity] for identity in ids]

    async def _create_transaction_idempotently(
        self,
        *,
        session,
        ledger_id,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        idempotency_key = self._idempotency_key(payload)
        fingerprint = self._request_fingerprint(payload)
        if idempotency_key is not None:
            existing = await self._load_idempotent_transaction(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=idempotency_key,
            )
            if existing is not None:
                return await self._idempotent_response(
                    session,
                    existing,
                    fingerprint=fingerprint,
                )

        write_payload = dict(payload)
        if idempotency_key is not None:
            write_payload["idempotency_key"] = idempotency_key
        write_payload["request_fingerprint"] = fingerprint

        # The unique ledger/key constraint is the concurrency boundary. A nested
        # transaction lets the losing concurrent request roll back its staged
        # journal rows and then replay the committed winner cleanly.
        begin_nested = getattr(session, "begin_nested", None)
        if begin_nested is None:
            return await self._create_transaction_in_session(
                session=session,
                ledger_id=ledger_id,
                payload=write_payload,
            )

        try:
            async with begin_nested():
                return await self._create_transaction_in_session(
                    session=session,
                    ledger_id=ledger_id,
                    payload=write_payload,
                )
        except IntegrityError:
            existing = None
            if idempotency_key is not None:
                existing = await self._load_idempotent_transaction(
                    session=session,
                    ledger_id=ledger_id,
                    idempotency_key=idempotency_key,
                )
            if existing is None:
                existing = await self._load_source_transaction_from_payload(
                    session=session,
                    ledger_id=ledger_id,
                    payload=write_payload,
                )
            if existing is None:
                raise
            return await self._idempotent_response(
                session,
                existing,
                fingerprint=fingerprint,
            )

    async def _load_idempotent_transaction(
        self,
        *,
        session,
        ledger_id,
        idempotency_key: str,
    ):
        return await session.scalar(
            select(TransactionAggregateModel).where(
                TransactionAggregateModel.ledger_id == ledger_id,
                TransactionAggregateModel.idempotency_key == idempotency_key,
            )
        )

    def _idempotency_key(self, payload: dict[str, Any]) -> str | None:
        raw_key = payload.get("idempotency_key")
        if raw_key is None:
            return None
        key = str(raw_key).strip()
        if not 8 <= len(key) <= 255:
            raise ValueError("idempotency_key must contain 8 to 255 characters")
        return key

    def _request_fingerprint(self, payload: dict[str, Any]) -> str:
        canonical_payload = {
            key: value
            for key, value in payload.items()
            if key not in {"idempotency_key", "request_fingerprint"}
        }
        encoded = json.dumps(
            canonical_payload,
            sort_keys=True,
            separators=(",", ":"),
            default=self._fingerprint_json_default,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _fingerprint_json_default(self, value: Any) -> str:
        if isinstance(value, Decimal):
            return format(value.normalize(), "f")
        if hasattr(value, "isoformat"):
            return str(value.isoformat())
        return str(value)

    def _assert_idempotent_payload(self, row, *, fingerprint: str) -> None:
        recorded = getattr(row, "request_fingerprint", None)
        if recorded is not None and recorded != fingerprint:
            raise ValueError(
                "idempotency_key was already used with a different payload"
            )

    async def _idempotent_response(
        self,
        session,
        aggregate: TransactionAggregateModel,
        *,
        fingerprint: str,
    ) -> dict[str, Any]:
        self._assert_idempotent_payload(aggregate, fingerprint=fingerprint)
        current = await self._load_current_transaction(session, aggregate.id)
        if current is None:
            raise ValueError("idempotent transaction is no longer posted")
        response = await self._build_response(session, current)
        response["idempotent_replay"] = True
        return response

    async def _load_source_transaction_from_payload(
        self,
        *,
        session,
        ledger_id,
        payload: dict[str, Any],
    ) -> TransactionAggregateModel | None:
        transaction_type = self._normalize_transaction_type(
            payload.get("transaction_type") or payload.get("type")
        )
        source_account_id, _ = self._resolve_accounts_for_write(
            transaction_type=transaction_type,
            source_id=payload.get("source_account_id"),
            destination_id=payload.get("destination_account_id"),
        )
        identity = _source_identity_from_payload(
            payload,
            source_account_id=source_account_id,
        )
        if identity is None:
            return None
        return await session.scalar(
            select(TransactionAggregateModel)
            .join(
                TransactionSourceIdentityModel,
                TransactionSourceIdentityModel.transaction_id
                == TransactionAggregateModel.id,
            )
            .where(
                TransactionSourceIdentityModel.ledger_id == ledger_id,
                TransactionSourceIdentityModel.provider == identity["provider"],
                TransactionSourceIdentityModel.source_account_id
                == identity["source_account_id"],
                TransactionSourceIdentityModel.external_id == identity["external_id"],
            )
        )

    async def revision_snapshot(
        self,
        transaction_id: str,
        expected_journal_entry_id: str,
        patch: dict[str, Any],
    ) -> dict[str, Any]:
        """Read an eligible, revision-bound baseline without writing ledger data."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            current = await self._load_current_transaction(
                session, self._coerce_uuid(transaction_id)
            )
            if current is None or current.ledger_id != ledger_id:
                raise ValueError(
                    "Transaction revision conflict; transaction is unavailable"
                )
            if str(current.journal_entry_id) != expected_journal_entry_id:
                raise ValueError(
                    "Transaction revision conflict; prepare a new proposal"
                )
            await self._assert_not_installment_contract_source(
                session=session,
                ledger_id=ledger_id,
                transaction_id=current.id,
            )
            self._assert_transaction_user_revisable(current, patch)
            return await self._payload_from_existing_row(session, current)

    async def revise(
        self,
        transaction_id: str,
        payload: dict[str, Any],
        *,
        session=None,
        ledger_id=None,
    ) -> dict[str, Any]:
        if session is not None:
            resolved = ledger_id or await self._resolve_ledger_id(session)
            return await self._revise_in_session(
                session=session,
                ledger_id=resolved,
                transaction_id=transaction_id,
                payload=payload,
            )
        async with session_scope() as owned_session:
            resolved = ledger_id or await self._resolve_ledger_id(owned_session)
            return await self._revise_in_session(
                session=owned_session,
                ledger_id=resolved,
                transaction_id=transaction_id,
                payload=payload,
            )

    async def _revise_in_session(
        self,
        *,
        session,
        ledger_id,
        transaction_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        aggregate = await session.get(
            TransactionAggregateModel,
            self._coerce_uuid(transaction_id),
            with_for_update=True,
        )
        if aggregate is None or aggregate.ledger_id != ledger_id:
            if payload.get("expected_journal_entry_id") is not None:
                raise ValueError(
                    "Transaction revision conflict; transaction is unavailable"
                )
            return {
                "success": False,
                "transaction": None,
                "message": "Failed to update transaction",
            }
        current = await self._load_current_transaction(session, aggregate.id)
        if current is None:
            if payload.get("expected_journal_entry_id") is not None:
                raise ValueError(
                    "Transaction revision conflict; transaction was deleted"
                )
            return {
                "success": False,
                "transaction": None,
                "message": "Failed to update transaction",
            }
        expected_revision = payload.get("expected_journal_entry_id")
        if expected_revision is not None and str(current.journal_entry_id) != str(
            expected_revision
        ):
            committed = await session.get(JournalEntryModel, current.journal_entry_id)
            if (
                committed is not None
                and str(committed.supersedes_journal_entry_id) == str(expected_revision)
                and committed.mutation_fingerprint == self._request_fingerprint(payload)
            ):
                return await self._build_response(session, current)
            raise ValueError(
                "Transaction revision conflict; "
                "review the computer version before overwriting"
            )
        await self._assert_not_installment_contract_source(
            session=session,
            ledger_id=ledger_id,
            transaction_id=aggregate.id,
        )
        previous = await session.get(JournalEntryModel, current.journal_entry_id)
        if previous is None:
            raise RuntimeError("current transaction journal is missing")
        self._assert_transaction_user_revisable(current, payload)

        merged_payload = {
            **(await self._payload_from_existing_row(session, current)),
            **dict(payload),
        }
        if "amount" in payload and "original_amount" not in payload:
            # The editable amount is the sent leg. A retained FX context must
            # not override it with the amount from the preceding revision.
            merged_payload["original_amount"] = payload["amount"]
        if (
            "original_amount" in merged_payload
            and {"amount", "original_amount", "settled_amount"}.intersection(payload)
            and "fx_rate_source" not in payload
        ):
            merged_payload["fx_rate_source"] = "actual_received_amount"
        next_type = self._normalize_transaction_type(
            merged_payload.get("transaction_type") or merged_payload.get("type")
        )
        next_account_id, next_counter_account_id = self._resolve_accounts_for_write(
            transaction_type=next_type,
            source_id=merged_payload.get("source_account_id"),
            destination_id=merged_payload.get("destination_account_id"),
        )
        await lock_ledger_accounts_for_write(
            session,
            ledger_id=ledger_id,
            account_ids=[
                account_id
                for account_id in (
                    current.account_id,
                    current.counter_account_id,
                    next_account_id,
                    next_counter_account_id,
                )
                if account_id is not None
            ],
        )
        normalized = await self._normalize_payload(
            session=session,
            ledger_id=ledger_id,
            payload=merged_payload,
            previous_category_id=self._uuid_str(current.category_id),
        )

        previous.status = "superseded"
        previous.status_changed_at = datetime.now(UTC)
        previous.status_change_reason = "transaction_updated"
        # A partial unique index owns the single-current invariant. Flush the
        # predecessor transition before inserting its successor.
        await session.flush()
        await self._add_journal_revision(
            session=session,
            aggregate=aggregate,
            normalized=normalized,
            supersedes_journal_entry_id=previous.id,
            mutation_fingerprint=self._request_fingerprint(payload),
        )
        await self._assert_primary_source_identity_unchanged(
            session=session,
            aggregate=aggregate,
            payload=merged_payload,
            source_account_id=self._coerce_uuid(normalized["account_id"]),
        )
        await session.flush()

        revised = await self._load_current_transaction(session, aggregate.id)
        if revised is None:
            raise RuntimeError("revised transaction has no current Journal revision")
        if current.source_type == "credit_card_payment":
            link = await session.scalar(
                select(CreditCardStatementPaymentModel).where(
                    CreditCardStatementPaymentModel.transaction_id == aggregate.id
                )
            )
            if link is not None:
                link.amount = await session.scalar(
                    select(PostingModel.amount_signed).where(
                        PostingModel.journal_entry_id == revised.journal_entry_id,
                        PostingModel.account_id == revised.counter_account_id,
                    )
                )

        response = await self._build_response(session, revised)
        await self._record_automation_event(
            session,
            event_type="ledger.transaction.updated",
            transaction=response["transaction"],
        )
        return response

    async def void(
        self,
        transaction_id: str,
        *,
        session=None,
        ledger_id=None,
        expected_journal_entry_id: str | None = None,
    ) -> bool:
        if session is not None:
            resolved = ledger_id or await self._resolve_ledger_id(session)
            return await self._void_in_session(
                session=session,
                ledger_id=resolved,
                transaction_id=transaction_id,
                expected_journal_entry_id=expected_journal_entry_id,
            )
        async with session_scope() as owned_session:
            resolved = ledger_id or await self._resolve_ledger_id(owned_session)
            return await self._void_in_session(
                session=owned_session,
                ledger_id=resolved,
                transaction_id=transaction_id,
                expected_journal_entry_id=expected_journal_entry_id,
            )

    async def void_many(
        self, *, expected_revisions: dict[str, str], session, ledger_id
    ) -> None:
        """Batch the ordinary void writer's reads, locks and final flush.

        The same per-transaction guards, status transitions and outbox events
        remain authoritative. This is an internal UoW API, not a new agent tool.
        """
        if not expected_revisions:
            return
        ids = [self._coerce_uuid(value) for value in expected_revisions]
        aggregates = list(
            (
                await session.scalars(
                    select(TransactionAggregateModel)
                    .where(
                        TransactionAggregateModel.ledger_id == ledger_id,
                        TransactionAggregateModel.id.in_(ids),
                    )
                    .order_by(TransactionAggregateModel.id)
                    .with_for_update()
                )
            ).all()
        )
        if len(aggregates) != len(ids):
            raise ValueError("A transaction in the void batch is missing")
        currents = list(
            (
                await session.scalars(
                    select(CurrentTransactionModel)
                    .where(
                        CurrentTransactionModel.ledger_id == ledger_id,
                        CurrentTransactionModel.id.in_(ids),
                    )
                    .execution_options(populate_existing=True)
                )
            ).all()
        )
        accounts = await lock_ledger_accounts_for_write(
            session,
            ledger_id=ledger_id,
            account_ids=[
                aid
                for c in currents
                for aid in (c.account_id, c.counter_account_id)
                if aid
            ],
        )
        journals = list(
            (
                await session.scalars(
                    select(JournalEntryModel).where(
                        JournalEntryModel.ledger_id == ledger_id,
                        JournalEntryModel.id.in_(
                            [c.journal_entry_id for c in currents]
                        ),
                    )
                )
            ).all()
        )
        fx = list(
            (
                await session.scalars(
                    select(FxExecutionContextModel).where(
                        FxExecutionContextModel.ledger_id == ledger_id,
                        FxExecutionContextModel.journal_entry_id.in_(
                            [j.id for j in journals]
                        ),
                    )
                )
            ).all()
        )
        protected = set(
            (
                await session.scalars(
                    select(InstallmentModel.source_transaction_id).where(
                        InstallmentModel.ledger_id == ledger_id,
                        InstallmentModel.source_transaction_id.in_(ids),
                    )
                )
            ).all()
        )
        batch = {
            "aggregates": {a.id: a for a in aggregates},
            "currents": {c.id: c for c in currents},
            "journals": {j.id: j for j in journals},
            "protected": protected,
            "accounts": accounts,
            "fx": {f.journal_entry_id: f for f in fx},
        }
        with session.no_autoflush:
            for tid, revision in sorted(expected_revisions.items()):
                if not await self._void_in_session(
                    session=session,
                    ledger_id=ledger_id,
                    transaction_id=tid,
                    expected_journal_entry_id=revision,
                    _batch=batch,
                ):
                    raise ValueError("Transaction changed; review the void batch again")
            await session.execute(
                update(AccountReconciliationModel)
                .where(
                    AccountReconciliationModel.ledger_id == ledger_id,
                    AccountReconciliationModel.correction_transaction_id.in_(
                        [c.id for c in currents if c.entry_kind == "reconciliation"]
                    ),
                )
                .values(status="voided")
            )
        await session.flush()

    async def void_installment_transactions(
        self,
        *,
        installment_id: str,
        expected_revisions: dict[str, str],
        session,
        ledger_id,
    ) -> None:
        """Void only generated entries of a locked, ledger-owned installment."""
        plan = await session.scalar(
            select(InstallmentModel)
            .where(
                InstallmentModel.id == self._coerce_uuid(installment_id),
                InstallmentModel.ledger_id == ledger_id,
            )
            .with_for_update()
        )
        if plan is None:
            raise ValueError("Installment not found")
        transaction_ids = [self._coerce_uuid(value) for value in expected_revisions]
        # Lock aggregates, then all affected accounts in global order before
        # any individual void takes a subset of those account locks.
        await session.execute(
            select(TransactionAggregateModel)
            .where(
                TransactionAggregateModel.ledger_id == ledger_id,
                TransactionAggregateModel.id.in_(transaction_ids),
            )
            .order_by(TransactionAggregateModel.id)
            .with_for_update()
        )
        currents = list(
            (
                await session.scalars(
                    select(CurrentTransactionModel).where(
                        CurrentTransactionModel.ledger_id == ledger_id,
                        CurrentTransactionModel.id.in_(transaction_ids),
                    )
                )
            ).all()
        )
        await lock_ledger_accounts_for_write(
            session,
            ledger_id=ledger_id,
            account_ids=[
                account_id
                for current in currents
                for account_id in (current.account_id, current.counter_account_id)
                if account_id is not None
            ],
        )
        for transaction_id, revision in sorted(expected_revisions.items()):
            if plan.source_transaction_id == self._coerce_uuid(transaction_id):
                raise ValueError("The original purchase must be preserved")
            if not await self._void_in_session(
                session=session,
                ledger_id=ledger_id,
                transaction_id=transaction_id,
                expected_journal_entry_id=revision,
                installment_id=installment_id,
            ):
                raise ValueError(
                    "Installment transactions changed. Review deletion again."
                )

    async def _void_in_session(
        self,
        *,
        session,
        ledger_id,
        transaction_id: str,
        expected_journal_entry_id: str | None = None,
        installment_id: str | None = None,
        _batch: dict | None = None,
    ) -> bool:
        aggregate = (
            _batch["aggregates"].get(self._coerce_uuid(transaction_id))
            if _batch is not None
            else await session.get(
                TransactionAggregateModel,
                self._coerce_uuid(transaction_id),
                with_for_update=True,
            )
        )
        if aggregate is None or aggregate.ledger_id != ledger_id:
            return False
        current = (
            _batch["currents"].get(aggregate.id)
            if _batch is not None
            else await self._load_current_transaction(session, aggregate.id)
        )
        if current is None:
            if expected_journal_entry_id is not None:
                previous = await session.get(
                    JournalEntryModel, self._coerce_uuid(expected_journal_entry_id)
                )
                if (
                    previous is not None
                    and previous.transaction_id == aggregate.id
                    and previous.status == "voided"
                    and previous.status_change_reason == "transaction_deleted"
                    and not await session.scalar(
                        select(JournalEntryModel.id).where(
                            JournalEntryModel.supersedes_journal_entry_id == previous.id
                        )
                    )
                ):
                    return True
            return False
        if (
            expected_journal_entry_id is not None
            and str(current.journal_entry_id) != expected_journal_entry_id
        ):
            raise ValueError(
                "Transaction revision conflict; "
                "review the computer version before deleting"
            )
        if _batch is None:
            await lock_ledger_accounts_for_write(
                session,
                ledger_id=ledger_id,
                account_ids=[
                    account_id
                    for account_id in (current.account_id, current.counter_account_id)
                    if account_id is not None
                ],
            )
        await self._assert_not_installment_contract_source(
            session=session,
            ledger_id=ledger_id,
            transaction_id=aggregate.id,
            protected_ids=_batch["protected"] if _batch is not None else None,
        )
        if installment_id is None:
            self._assert_transaction_user_deletable(current)
        else:
            source = await session.scalar(
                select(TransactionSourceIdentityModel.id)
                .where(
                    TransactionSourceIdentityModel.ledger_id == ledger_id,
                    TransactionSourceIdentityModel.transaction_id == aggregate.id,
                    TransactionSourceIdentityModel.provider.in_(
                        ("installment", "installment_fee")
                    ),
                    TransactionSourceIdentityModel.entity_id == installment_id,
                )
                .limit(1)
            )
            if source is None:
                raise ValueError("Transaction was not generated by this installment")
        journal = (
            _batch["journals"].get(current.journal_entry_id)
            if _batch is not None
            else await session.get(JournalEntryModel, current.journal_entry_id)
        )
        if journal is None:
            raise RuntimeError("current transaction journal is missing")
        response = await self._build_response(session, current, _read_basis=_batch)
        journal.status = "voided"
        journal.status_changed_at = datetime.now(UTC)
        journal.status_change_reason = "transaction_deleted"
        # Keep subscription occurrence bindings and source identities: deleting a
        # posted charge must not make the scheduler post that occurrence again.
        if current.entry_kind == "reconciliation" and _batch is None:
            await session.execute(
                update(AccountReconciliationModel)
                .where(
                    AccountReconciliationModel.ledger_id == ledger_id,
                    AccountReconciliationModel.correction_transaction_id
                    == aggregate.id,
                )
                .values(status="voided")
            )
        await self._record_automation_event(
            session,
            event_type="ledger.transaction.deleted",
            transaction=response["transaction"],
            flush=_batch is None,
        )
        if _batch is None:
            await session.flush()
        return True

    async def get(
        self,
        transaction_id: str,
        *,
        session=None,
        ledger_id=None,
    ) -> dict[str, Any] | None:
        if session is None:
            async with session_scope() as owned_session:
                return await self.get(
                    transaction_id,
                    session=owned_session,
                    ledger_id=ledger_id,
                )
        resolved = ledger_id or await self._resolve_ledger_id(session)
        current = await self._load_current_transaction(
            session,
            self._coerce_uuid(transaction_id),
        )
        if current is None or current.ledger_id != resolved:
            return None
        return await self._build_response(session, current)

    async def restore(
        self,
        transaction_id: str,
        *,
        expected_journal_entry_id: str,
        session=None,
        ledger_id=None,
    ) -> dict[str, Any]:
        """Undo a deletion by appending the frozen revision to the same aggregate."""
        if session is None:
            async with session_scope() as owned_session:
                return await self.restore(
                    transaction_id,
                    expected_journal_entry_id=expected_journal_entry_id,
                    session=owned_session,
                    ledger_id=ledger_id,
                )
        resolved = ledger_id or await self._resolve_ledger_id(session)
        aggregate = await session.get(
            TransactionAggregateModel,
            self._coerce_uuid(transaction_id),
            with_for_update=True,
        )
        if aggregate is None or aggregate.ledger_id != resolved:
            raise ValueError("Transaction not found")
        previous = await session.get(
            JournalEntryModel, self._coerce_uuid(expected_journal_entry_id)
        )
        if (
            previous is None
            or previous.transaction_id != aggregate.id
            or previous.ledger_id != resolved
            or previous.status != "voided"
            or previous.status_change_reason != "transaction_deleted"
        ):
            raise ValueError("Transaction revision conflict; deletion cannot be undone")
        successor = await session.scalar(
            select(JournalEntryModel).where(
                JournalEntryModel.supersedes_journal_entry_id == previous.id
            )
        )
        if successor is not None:
            if successor.status == "posted":
                # A network retry must not add a second set of postings.
                current = await self._load_current_transaction(session, aggregate.id)
                return await self._build_response(session, current)
            raise ValueError(
                "Transaction revision conflict; transaction changed after undo"
            )
        await self._assert_not_installment_contract_source(
            session=session, ledger_id=resolved, transaction_id=aggregate.id
        )
        provider = await session.scalar(
            select(TransactionSourceIdentityModel.provider).where(
                TransactionSourceIdentityModel.transaction_id == aggregate.id,
                TransactionSourceIdentityModel.is_primary.is_(True),
            )
        )
        if provider in DOMAIN_MANAGED_SOURCE_TYPES - {"subscription"}:
            raise ValueError("This transaction is managed by a domain workflow")
        postings = list(
            (
                await session.scalars(
                    select(PostingModel).where(
                        PostingModel.journal_entry_id == previous.id
                    )
                )
            ).all()
        )
        await lock_ledger_accounts_for_write(
            session,
            ledger_id=resolved,
            account_ids=[row.account_id for row in postings],
        )
        journal = JournalEntryModel(
            ledger_id=resolved,
            created_at=datetime.now(UTC),
            transaction_id=aggregate.id,
            entry_kind=previous.entry_kind,
            occurred_at=previous.occurred_at,
            description=previous.description,
            primary_category_id=previous.primary_category_id,
            external_ref=previous.external_ref,
            tags=list(previous.tags),
            exclude_from_budget=previous.exclude_from_budget,
            exclude_from_ei=previous.exclude_from_ei,
            status="posted",
            supersedes_journal_entry_id=previous.id,
        )
        session.add(journal)
        await session.flush()
        for posting in postings:
            session.add(
                PostingModel(
                    ledger_id=resolved,
                    journal_entry_id=journal.id,
                    account_id=posting.account_id,
                    posting_role=posting.posting_role,
                    amount_signed=posting.amount_signed,
                    currency=posting.currency,
                    category_id=posting.category_id,
                    category_snapshot=posting.category_snapshot,
                )
            )
        fx = await session.scalar(
            select(FxExecutionContextModel).where(
                FxExecutionContextModel.journal_entry_id == previous.id
            )
        )
        if fx is not None:
            session.add(
                FxExecutionContextModel(
                    ledger_id=resolved,
                    journal_entry_id=journal.id,
                    original_amount=fx.original_amount,
                    original_currency=fx.original_currency,
                    settled_amount=fx.settled_amount,
                    settled_currency=fx.settled_currency,
                    executed_rate=fx.executed_rate,
                    rate_direction=fx.rate_direction,
                    fee_amount=fx.fee_amount,
                    fee_currency=fx.fee_currency,
                    source=fx.source,
                    reference_rate=fx.reference_rate,
                    reference_rate_source=fx.reference_rate_source,
                    gain_loss_amount=fx.gain_loss_amount,
                    gain_loss_currency=fx.gain_loss_currency,
                )
            )
        if previous.entry_kind == "reconciliation":
            await session.execute(
                update(AccountReconciliationModel)
                .where(
                    AccountReconciliationModel.ledger_id == resolved,
                    AccountReconciliationModel.correction_transaction_id
                    == aggregate.id,
                )
                .values(status="posted")
            )
        await session.flush()
        current = await self._load_current_transaction(session, aggregate.id)
        if current is None:
            raise RuntimeError("restored transaction has no current Journal revision")
        response = await self._build_response(session, current)
        response["message"] = "Transaction restored successfully"
        await self._record_automation_event(
            session,
            event_type="ledger.transaction.updated",
            transaction=response["transaction"],
        )
        return response

    async def get_by_idempotency_key(
        self,
        idempotency_key: str,
        *,
        session=None,
        ledger_id=None,
    ) -> dict[str, Any] | None:
        """Return a canonical posted transaction for an idempotency replay."""

        key = self._idempotency_key({"idempotency_key": idempotency_key})
        if key is None:
            return None
        if session is None:
            async with session_scope() as owned_session:
                return await self.get_by_idempotency_key(
                    key,
                    session=owned_session,
                    ledger_id=ledger_id,
                )
        resolved = ledger_id or await self._resolve_ledger_id(session)
        aggregate = await self._load_idempotent_transaction(
            session=session,
            ledger_id=resolved,
            idempotency_key=key,
        )
        if aggregate is None:
            return None
        current = await self._load_current_transaction(session, aggregate.id)
        if current is None:
            raise ValueError("idempotent transaction is no longer posted")
        response = await self._build_response(session, current)
        response["idempotent_replay"] = True
        return response

    async def list(
        self,
        *,
        session=None,
        ledger_id=None,
        limit: int = 500,
    ) -> list[CurrentTransactionModel]:
        if session is None:
            async with session_scope() as owned_session:
                return await self.list(
                    session=owned_session,
                    ledger_id=ledger_id,
                    limit=limit,
                )
        resolved = ledger_id or await self._resolve_ledger_id(session)
        return list(
            (
                await session.execute(
                    select(CurrentTransactionModel)
                    .where(CurrentTransactionModel.ledger_id == resolved)
                    .order_by(
                        CurrentTransactionModel.date.desc(),
                        CurrentTransactionModel.created_at.desc(),
                    )
                    .limit(max(1, limit))
                )
            )
            .scalars()
            .all()
        )

    async def _create_transaction_in_session(
        self,
        *,
        session,
        ledger_id,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        normalized = await self._normalize_payload(
            session=session,
            ledger_id=ledger_id,
            payload=payload,
        )

        backfill = []
        if payload.get("import_balance_effect") == "backfill":
            if not str(payload.get("source_type", "")).startswith("csv:"):
                raise ValueError("Backfill requires an import source")
            backfill = await capture_backfill_basis(session, ledger_id, normalized)

        transaction_row = TransactionAggregateModel(
            ledger_id=ledger_id,
            idempotency_key=payload.get("idempotency_key"),
            request_fingerprint=payload.get("request_fingerprint"),
        )
        session.add(transaction_row)
        await session.flush()
        await self._create_primary_source_identity(
            session=session,
            aggregate=transaction_row,
            payload=payload,
            source_account_id=self._coerce_uuid(normalized["account_id"]),
        )
        await self._add_journal_revision(
            session=session,
            aggregate=transaction_row,
            normalized=normalized,
            supersedes_journal_entry_id=None,
        )
        await session.flush()

        await apply_backfill_basis(session, ledger_id, backfill, transaction_row.id)
        current = await self._load_current_transaction(session, transaction_row.id)
        if current is None:
            raise RuntimeError("created transaction has no current Journal revision")
        response = await self._build_response(session, current)
        await self._record_automation_event(
            session,
            event_type="ledger.transaction.created",
            transaction=response["transaction"],
        )
        return response

    async def _add_journal_revision(
        self,
        *,
        session,
        aggregate: TransactionAggregateModel,
        normalized: dict[str, Any],
        supersedes_journal_entry_id,
        mutation_fingerprint: str | None = None,
        flush: bool = True,
    ) -> JournalEntryModel:
        spec = normalized["journal_spec"]
        journal = JournalEntryModel(
            id=uuid.uuid4(),
            ledger_id=aggregate.ledger_id,
            # Match snapshot/status-change system time. PostgreSQL now() is
            # transaction-start time and can predate a snapshot in this UoW.
            created_at=datetime.now(UTC),
            transaction_id=aggregate.id,
            entry_kind=spec.entry_kind,
            occurred_at=spec.occurred_at,
            description=spec.description,
            primary_category_id=self._coerce_uuid(spec.primary_category_id),
            external_ref=spec.external_ref,
            tags=list(spec.tags),
            exclude_from_budget=spec.exclude_from_budget,
            exclude_from_ei=spec.exclude_from_ei,
            status=spec.status,
            mutation_fingerprint=mutation_fingerprint,
            supersedes_journal_entry_id=supersedes_journal_entry_id,
        )
        session.add(journal)
        if flush:
            await session.flush()
        for posting in spec.postings:
            session.add(
                PostingModel(
                    ledger_id=aggregate.ledger_id,
                    journal_entry_id=journal.id,
                    account_id=self._coerce_uuid(posting.account_id),
                    posting_role=posting.posting_role,
                    amount_signed=posting.amount_signed,
                    currency=posting.currency,
                    category_id=self._coerce_uuid(posting.category_id),
                )
            )
        if spec.fx_execution is not None:
            fx = spec.fx_execution
            session.add(
                FxExecutionContextModel(
                    ledger_id=aggregate.ledger_id,
                    journal_entry_id=journal.id,
                    original_amount=fx.original_amount,
                    original_currency=fx.original_currency,
                    settled_amount=fx.settled_amount,
                    settled_currency=fx.settled_currency,
                    executed_rate=fx.executed_rate,
                    rate_direction=fx.rate_direction,
                    fee_amount=fx.fee_amount,
                    fee_currency=fx.fee_currency,
                    source=fx.source,
                    reference_rate=fx.reference_rate,
                    reference_rate_source=fx.reference_rate_source,
                    gain_loss_amount=fx.gain_loss_amount,
                    gain_loss_currency=fx.gain_loss_currency,
                )
            )
        return journal

    async def _create_primary_source_identity(
        self,
        *,
        session,
        aggregate: TransactionAggregateModel,
        payload: dict[str, Any],
        source_account_id: uuid.UUID | None,
    ) -> None:
        desired = _source_identity_from_payload(
            payload,
            source_account_id=source_account_id,
            fallback_external_id=str(aggregate.id),
        )
        if desired is None:
            return
        if desired["source_account_id"] not in {
            source_account_id,
            self._coerce_uuid(payload.get("destination_account_id")),
        }:
            raise ValueError("Source identity account must belong to the transaction")
        session.add(
            TransactionSourceIdentityModel(
                ledger_id=aggregate.ledger_id,
                transaction_id=aggregate.id,
                is_primary=True,
                **desired,
            )
        )
        destination_external_id = payload.get("destination_source_occurrence_id")
        if destination_external_id is not None:
            destination_id = self._coerce_uuid(payload.get("destination_account_id"))
            if destination_id is None:
                raise ValueError("A destination source requires a transfer destination")
            session.add(
                TransactionSourceIdentityModel(
                    ledger_id=aggregate.ledger_id,
                    transaction_id=aggregate.id,
                    is_primary=False,
                    **{
                        **desired,
                        "source_account_id": destination_id,
                        "external_id": str(destination_external_id),
                    },
                )
            )

    async def _assert_primary_source_identity_unchanged(
        self,
        *,
        session,
        aggregate: TransactionAggregateModel,
        payload: dict[str, Any],
        source_account_id: uuid.UUID | None,
    ) -> None:
        del source_account_id  # economic accounts may change across revisions
        existing = await session.scalar(
            select(TransactionSourceIdentityModel).where(
                TransactionSourceIdentityModel.transaction_id == aggregate.id,
                TransactionSourceIdentityModel.is_primary.is_(True),
            )
        )
        requested_provider = str(payload.get("source_type") or "transaction").lower()
        requested_entity = str(payload.get("source_id") or "").strip() or None
        if existing is None:
            if requested_provider not in {"", "transaction"}:
                raise ValueError(
                    "Transaction source identity is immutable; "
                    "create a new source claim"
                )
            return
        if (
            requested_provider != existing.provider
            or requested_entity != existing.entity_id
        ):
            raise ValueError(
                "Transaction source identity is immutable; create a new source claim"
            )

    async def _load_current_transaction(
        self,
        session,
        transaction_id,
    ) -> CurrentTransactionModel | None:
        if transaction_id is None:
            return None
        return await session.scalar(
            select(CurrentTransactionModel)
            .where(CurrentTransactionModel.id == transaction_id)
            .execution_options(populate_existing=True)
        )

    async def _record_automation_event(
        self,
        session,
        *,
        event_type: str,
        transaction: dict[str, Any],
        flush: bool = True,
    ) -> None:
        transaction_id = str(transaction.get("id") or "").strip()
        if not transaction_id:
            raise ValueError("transaction event requires an id")
        payload = dict(transaction)
        ledger_id = self._coerce_uuid(transaction.get("ledger_id") or self._ledger_id)
        if ledger_id is None:
            raise ValueError("transaction event requires a ledger id")
        owner_user_id = self._owner_user_id
        if not owner_user_id:
            ledger = await session.get(LedgerModel, ledger_id)
            owner_user_id = getattr(ledger, "owner_user_id", None) or "default"
        session.add(
            AutomationEventOutboxModel(
                user_id=owner_user_id,
                ledger_id=ledger_id,
                event_type=event_type,
                source_ref=f"transaction:{transaction_id}",
                payload=payload,
                occurred_at=datetime.now(UTC),
            )
        )
        if flush:
            await session.flush()

    async def _normalize_payload(
        self,
        *,
        session,
        ledger_id,
        payload: dict[str, Any],
        previous_category_id: str | None = None,
        _lookup_cache: dict | None = None,
    ) -> dict[str, Any]:
        transaction_type = self._normalize_transaction_type(
            payload.get("transaction_type") or payload.get("type")
        )
        payload = self._payload_with_consistent_entry_kind(
            payload,
            transaction_type=transaction_type,
        )
        account_id, counter_account_id = self._resolve_accounts_for_write(
            transaction_type=transaction_type,
            source_id=payload.get("source_account_id"),
            destination_id=payload.get("destination_account_id"),
        )
        if account_id is None:
            raise ValueError("source_account_id is required")
        if transaction_type == "transfer" and account_id == counter_account_id:
            raise ValueError(
                "Transfer source and destination must be different accounts"
            )

        if payload.get("source_type") == "credit_card_payment":
            day = self._to_date(payload.get("date") or payload.get("transaction_date"))
            if day > ledger_business_date():
                raise ValueError("Actual payment date cannot be in the future")
            statement = await session.get(
                CreditCardStatementModel, self._coerce_uuid(payload.get("source_id"))
            )
            if (
                statement is None
                or statement.ledger_id != ledger_id
                or transaction_type != "transfer"
                or statement.account_id != counter_account_id
            ):
                raise ValueError(
                    "Credit-card payment destination must match its statement"
                )

        account_cache = (
            _lookup_cache.setdefault("accounts", {})
            if _lookup_cache is not None
            else {}
        )
        account_key = (transaction_type, account_id, counter_account_id)
        if account_key not in account_cache:
            account_cache[account_key] = await self._load_account_rows(
                session=session,
                ledger_id=ledger_id,
                transaction_type=transaction_type,
                account_ids=[
                    value
                    for value in (account_id, counter_account_id)
                    if value is not None
                ],
            )
        account_rows = account_cache[account_key]
        source_row = account_rows[account_id]
        destination_row = (
            account_rows.get(counter_account_id)
            if counter_account_id is not None
            else None
        )
        goal_accounts = [
            row
            for row in (source_row, destination_row)
            if row is not None
            and getattr(row, "system_purpose", None) == "goal_funding"
        ]
        if goal_accounts and str(payload.get("source_type") or "") != "goal":
            raise ValueError(
                "Goal savings accounts must be moved through the Goal funds API"
            )

        category_cache = (
            _lookup_cache.setdefault("categories", {})
            if _lookup_cache is not None
            else {}
        )
        category_key = (
            transaction_type,
            str(payload.get("category_id") or ""),
            previous_category_id,
        )
        if category_key not in category_cache:
            category_cache[category_key] = await self._resolve_category_id(
                session=session,
                ledger_id=ledger_id,
                transaction_type=transaction_type,
                category_id=payload.get("category_id"),
                allow_archived=bool(
                    previous_category_id
                    and str(payload.get("category_id")) == previous_category_id
                ),
            )
        category_id = category_cache[category_key]
        fx_fee_category_id = None
        if payload.get("fx_fee_amount") is not None:
            fx_fee_category_id = await self._ensure_named_category(
                session=session,
                ledger_id=ledger_id,
                name="fx_fee",
                category_type="expense",
            )

        payload = await self._payload_with_automatic_fx(
            session=session,
            ledger_id=ledger_id,
            payload=payload,
            transaction_type=transaction_type,
            source_row=source_row,
            destination_row=destination_row,
        )

        command = self._build_command(
            payload=payload,
            transaction_type=transaction_type,
            source_row=source_row,
            destination_row=destination_row,
            category_id=category_id,
            fx_fee_category_id=fx_fee_category_id,
        )
        account_currency_map = {
            self._uuid_str(row.id) or "": row.currency for row in account_rows.values()
        }
        journal_spec = build_journal_spec(
            command,
            account_currency_map=account_currency_map,
        )

        return {
            "transaction_type": transaction_type,
            "transaction_date": command.occurred_at,
            "account_id": self._uuid_str(source_row.id),
            "counter_account_id": self._uuid_str(destination_row.id)
            if destination_row is not None
            else None,
            "category_id": category_id,
            "description": command.description,
            "tags": normalize_transaction_tags_for_write(
                list(payload.get("tags") or [])
            ),
            "external_ref": payload.get("external_ref"),
            "exclude_from_budget": bool(payload.get("exclude_from_budget", False)),
            "exclude_from_ei": bool(payload.get("exclude_from_ei", False)),
            "journal_spec": journal_spec,
        }

    async def _payload_with_automatic_fx(
        self,
        *,
        session,
        ledger_id,
        payload: dict[str, Any],
        transaction_type: str,
        source_row: AccountModel,
        destination_row: AccountModel | None,
    ) -> dict[str, Any]:
        amount = self._to_decimal(
            payload.get("original_amount") or payload.get("amount")
        )
        original_currency = str(
            payload.get("original_currency")
            or payload.get("currency")
            or source_row.currency
        ).upper()
        settlement_currency = str(
            payload.get("settled_currency")
            or (
                destination_row.currency
                if transaction_type == "transfer" and destination_row is not None
                else source_row.currency
            )
        ).upper()

        source_currency = str(source_row.currency).upper()
        if transaction_type == "transfer" and original_currency != source_currency:
            # The sent leg must post in the source account's currency. When
            # the transfer was recorded in another currency (common in bank
            # CSVs), convert the sent amount with the ledger FX service
            # instead of letting the journal reject the posting outright.
            if (
                payload.get("settled_amount") is None
                and original_currency == settlement_currency
            ):
                # Recorded in the destination currency: the recorded amount
                # is what actually arrived — keep it as the settled leg.
                payload = {
                    **payload,
                    "settled_amount": quantize_currency_amount(
                        amount, settlement_currency
                    ),
                    "settled_currency": settlement_currency,
                }
            source_leg_rate = await self._fx_service.get_rate(
                original_currency,
                source_currency,
                as_of=self._to_date(
                    payload.get("date") or payload.get("transaction_date")
                ),
                session=session,
                ledger_id=ledger_id,
            )
            amount = quantize_currency_amount(
                amount * source_leg_rate,
                source_currency,
            )
            original_currency = source_currency
            payload = {
                **payload,
                "amount": amount,
                "original_amount": amount,
                "original_currency": original_currency,
            }

        if original_currency == settlement_currency:
            return payload

        if (
            transaction_type == "transfer"
            and destination_row is not None
            and source_row.currency.upper() != destination_row.currency.upper()
            and payload.get("settled_amount") is None
        ):
            raise ValueError(
                "Cross-currency transfer requires the actual received amount in "
                "the destination account"
            )

        explicit_settled_amount = payload.get("settled_amount")
        occurred_at = self._to_date(
            payload.get("date") or payload.get("transaction_date")
        )
        try:
            rate = await self._fx_service.get_rate(
                original_currency,
                settlement_currency,
                as_of=occurred_at,
                session=session,
                ledger_id=ledger_id,
            )
        except MissingFxRatesError:
            if explicit_settled_amount is None:
                raise
            rate = None

        if explicit_settled_amount is None:
            assert rate is not None
            executed_rate = (
                self._to_decimal(payload["executed_fx_rate"])
                if payload.get("executed_fx_rate") is not None
                else rate
            )
            settled_amount = quantize_currency_amount(
                amount * executed_rate,
                settlement_currency,
            )
            executed_rate_source = payload.get("fx_rate_source") or "fx_rates"
        else:
            settled_amount = self._to_decimal(explicit_settled_amount)
            if (
                payload.get("fx_rate_source") == "fx_rates"
                and payload.get("executed_fx_rate") is not None
            ):
                # Keep the reviewed quote, not a rate back-calculated from a
                # rounded settlement. The live reference rate is tracked below.
                executed_rate = self._to_decimal(payload["executed_fx_rate"])
                if (
                    executed_rate <= 0
                    or quantize_currency_amount(
                        amount * executed_rate, settlement_currency
                    )
                    != settled_amount
                ):
                    raise ValueError("Frozen FX quote does not match the settlement")
            else:
                executed_rate = (settled_amount / amount).quantize(
                    Decimal("0.0000000001"),
                    rounding=ROUND_HALF_UP,
                )
            executed_rate_source = (
                payload.get("fx_rate_source") or "actual_received_amount"
            )

        next_payload = dict(payload)
        next_payload.setdefault("original_amount", amount)
        next_payload.setdefault("original_currency", original_currency)
        next_payload["settled_amount"] = settled_amount
        next_payload["settled_currency"] = settlement_currency
        next_payload["executed_fx_rate"] = executed_rate
        next_payload["fx_rate_source"] = executed_rate_source
        if rate is not None:
            expected_settlement = quantize_currency_amount(
                amount * rate,
                settlement_currency,
            )
            gain_loss_amount = quantize_currency_amount(
                settled_amount - expected_settlement,
                settlement_currency,
            )
            next_payload["reference_fx_rate"] = rate
            next_payload["reference_fx_rate_source"] = "fx_rates"
            next_payload["fx_gain_loss_amount"] = gain_loss_amount
            next_payload["fx_gain_loss_currency"] = settlement_currency
        else:
            next_payload.pop("reference_fx_rate", None)
            next_payload.pop("reference_fx_rate_source", None)
            next_payload.pop("fx_gain_loss_amount", None)
            next_payload.pop("fx_gain_loss_currency", None)
        if transaction_type == "expense" and not next_payload.get("entry_kind"):
            next_payload["entry_kind"] = "foreign_purchase"
        elif transaction_type == "transfer" and not next_payload.get("entry_kind"):
            next_payload["entry_kind"] = "fx_exchange"

        return next_payload

    def _build_command(
        self,
        *,
        payload: dict[str, Any],
        transaction_type: str,
        source_row: AccountModel,
        destination_row: AccountModel | None,
        category_id: str | None,
        fx_fee_category_id: str | None,
    ) -> JournalCommand:
        amount = self._to_decimal(payload.get("amount"))
        requested_currency = payload.get("currency")
        source_currency = source_row.currency
        entry_kind = (
            (payload.get("entry_kind") or self._default_entry_kind(transaction_type))
            .strip()
            .lower()
        )

        original_money = self._resolve_original_money(
            payload=payload,
            amount=amount,
            fallback_currency=requested_currency or source_currency,
        )
        settled_money = self._resolve_settled_money(
            payload=payload,
            transaction_type=transaction_type,
            source_row=source_row,
            destination_row=destination_row,
            amount=amount,
            original_money=original_money,
            entry_kind=entry_kind,
        )
        executed_fx_rate = payload.get("executed_fx_rate")
        fx_fee_money = None
        if payload.get("fx_fee_amount") is not None:
            fx_fee_money = Money(
                amount=self._to_decimal(payload.get("fx_fee_amount")),
                currency=payload.get("fx_fee_currency") or source_currency,
            )
        fx_gain_loss_money = None
        if payload.get("fx_gain_loss_amount") is not None:
            fx_gain_loss_money = Money(
                amount=self._to_decimal(payload["fx_gain_loss_amount"]),
                currency=(
                    payload.get("fx_gain_loss_currency") or settled_money.currency
                ),
            )
        return JournalCommand(
            entry_kind=entry_kind,
            occurred_at=self._to_date(
                payload.get("date") or payload.get("transaction_date")
            ),
            description=str(payload.get("description") or payload.get("notes") or ""),
            primary_category_id=category_id,
            source_account_id=self._uuid_str(source_row.id),
            destination_account_id=self._uuid_str(destination_row.id)
            if destination_row is not None
            else None,
            original_money=original_money,
            settled_money=settled_money,
            executed_fx_rate=self._to_decimal(executed_fx_rate)
            if executed_fx_rate is not None
            else None,
            fx_rate_source=payload.get("fx_rate_source"),
            fx_fee_money=fx_fee_money,
            fx_fee_category_id=fx_fee_category_id,
            external_ref=payload.get("external_ref"),
            tags=tuple(
                normalize_transaction_tags_for_write(list(payload.get("tags") or []))
            ),
            exclude_from_budget=bool(payload.get("exclude_from_budget", False)),
            exclude_from_ei=bool(payload.get("exclude_from_ei", False)),
            status=str(payload.get("status") or "posted"),
            reference_fx_rate=(
                self._to_decimal(payload["reference_fx_rate"])
                if payload.get("reference_fx_rate") is not None
                else None
            ),
            reference_fx_rate_source=payload.get("reference_fx_rate_source"),
            fx_gain_loss_money=fx_gain_loss_money,
        )

    def _resolve_original_money(
        self,
        *,
        payload: dict[str, Any],
        amount: Decimal,
        fallback_currency: str,
    ) -> Money:
        if (
            payload.get("original_amount") is not None
            or payload.get("original_currency") is not None
        ):
            return Money(
                amount=self._to_decimal(payload.get("original_amount") or amount),
                currency=payload.get("original_currency") or fallback_currency,
            )
        return Money(amount=amount, currency=fallback_currency)

    def _resolve_settled_money(
        self,
        *,
        payload: dict[str, Any],
        transaction_type: str,
        source_row: AccountModel,
        destination_row: AccountModel | None,
        amount: Decimal,
        original_money: Money,
        entry_kind: str,
    ) -> Money | None:
        if (
            payload.get("settled_amount") is not None
            or payload.get("settled_currency") is not None
        ):
            fallback_currency = source_row.currency
            if transaction_type == "transfer" and destination_row is not None:
                fallback_currency = destination_row.currency
            settled = Money(
                amount=self._to_decimal(payload.get("settled_amount") or amount),
                currency=payload.get("settled_currency") or fallback_currency,
            )
            if (
                transaction_type == "transfer"
                and destination_row is not None
                and source_row.currency.upper() == destination_row.currency.upper()
                and settled.amount != original_money.amount
            ):
                raise ValueError(
                    "Received amount must equal the sent amount for a "
                    "same-currency transfer; record fees separately"
                )
            return settled

        if entry_kind in {"foreign_purchase", "fx_exchange"}:
            raise ValueError(
                "settled_amount and settled_currency are required for "
                "cross-currency writes"
            )

        if transaction_type == "transfer" and destination_row is not None:
            if source_row.currency != destination_row.currency:
                raise ValueError(
                    "Cross-currency transfer requires explicit settlement fields"
                )
            return Money(amount=amount, currency=source_row.currency)

        return Money(amount=amount, currency=source_row.currency)

    def _normalize_transaction_type(self, transaction_type: str | None) -> str:
        normalized = str(transaction_type or "").strip().lower()
        if normalized not in ENTRY_KINDS_BY_TRANSACTION_TYPE:
            raise ValueError("transaction type must be expense, income, or transfer")
        return normalized

    def _default_entry_kind(self, transaction_type: str) -> str:
        if transaction_type == "income":
            return "income"
        if transaction_type == "transfer":
            return "transfer"
        return "expense"

    def _payload_with_consistent_entry_kind(
        self,
        payload: dict[str, Any],
        *,
        transaction_type: str,
    ) -> dict[str, Any]:
        """Keep the projection type and journal semantics on the same contract.

        Update payloads are merged with the previous journal snapshot. A caller that
        changes only ``type`` must not accidentally retain an expense entry kind for
        an income or transfer projection. Domain-specific kinds remain intact when
        they are compatible with the requested transaction type.
        """
        requested = str(payload.get("entry_kind") or "").strip().lower()
        compatible = ENTRY_KINDS_BY_TRANSACTION_TYPE[transaction_type]
        if not requested or requested in compatible:
            return payload

        next_payload = dict(payload)
        next_payload["entry_kind"] = self._default_entry_kind(transaction_type)
        return next_payload

    def _assert_transaction_user_deletable(
        self,
        transaction: CurrentTransactionModel,
    ) -> None:
        source_type = str(transaction.source_type or "").lower()
        if source_type in DOMAIN_MANAGED_SOURCE_TYPES - {"subscription"}:
            raise ValueError(
                "This transaction is managed by a domain workflow and cannot be "
                "edited or deleted directly"
            )

    def _assert_transaction_user_revisable(
        self,
        transaction: CurrentTransactionModel,
        payload: dict[str, Any],
    ) -> None:
        source_type = str(transaction.source_type or "").lower()
        entry_kind = str(transaction.entry_kind or "").lower()
        if entry_kind == "reconciliation":
            raise ValueError(
                "This transaction is managed by a domain workflow and cannot be "
                "edited directly; delete it and reconcile the balance again"
            )
        if source_type == "subscription":
            accounting_fields = sorted(
                set(payload)
                - {"expected_journal_entry_id"}
                - POSTED_SUBSCRIPTION_EDITABLE_METADATA_FIELDS
            )
            if accounting_fields:
                raise ValueError(
                    "This transaction is managed by a domain workflow; posted "
                    "subscription accounting fields cannot be edited directly"
                )
            return
        if source_type in DOMAIN_MANAGED_SOURCE_TYPES:
            self._assert_transaction_user_deletable(transaction)

    async def _assert_not_installment_contract_source(
        self,
        *,
        session,
        ledger_id,
        transaction_id,
        protected_ids: set | None = None,
    ) -> None:
        # Contract evidence remains immutable after completion or cancellation,
        # so intentionally do not filter by installment status here.
        installment_id = (
            transaction_id
            if protected_ids is not None and transaction_id in protected_ids
            else None
        )
        if protected_ids is None:
            installment_id = await session.scalar(
                select(InstallmentModel.id)
                .where(
                    InstallmentModel.ledger_id == ledger_id,
                    InstallmentModel.source_transaction_id == transaction_id,
                )
                .limit(1)
            )
        if installment_id is not None:
            raise ValueError(
                "This transaction is immutable source evidence for an installment "
                "contract and cannot be edited or deleted directly"
            )

    def _resolve_accounts_for_write(
        self,
        *,
        transaction_type: str,
        source_id: str | uuid.UUID | None,
        destination_id: str | uuid.UUID | None,
    ) -> tuple[uuid.UUID | None, uuid.UUID | None]:
        source_uuid = self._coerce_uuid(source_id)
        destination_uuid = self._coerce_uuid(destination_id)
        if transaction_type == "transfer":
            return source_uuid, destination_uuid
        if transaction_type == "income":
            return destination_uuid or source_uuid, None
        return source_uuid or destination_uuid, None

    async def _load_account_rows(
        self,
        *,
        session,
        ledger_id,
        transaction_type: str,
        account_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, AccountModel]:
        mapped = await lock_ledger_accounts_for_write(
            session,
            ledger_id=ledger_id,
            account_ids=account_ids,
        )
        for row in mapped.values():
            if (
                row.is_system
                and getattr(row, "system_purpose", None) == "goal_funding"
                and transaction_type != "transfer"
            ):
                raise ValueError(
                    "Goal savings accounts only support transfers and FX exchanges"
                )
            if (
                row.is_system
                and getattr(row, "system_purpose", None)
                not in WRITABLE_SYSTEM_ACCOUNT_PURPOSES
            ):
                raise ValueError("System accounts cannot be used in user transactions")
        missing = [account_id for account_id in account_ids if account_id not in mapped]
        if missing:
            raise ValueError("Account not found")
        return mapped

    async def resolve_expense_category_id(
        self,
        *,
        session,
        ledger_id,
        category_id: str | None,
    ) -> str | None:
        """
        Validate and resolve an expense category for the ledger (type + ownership).

        Parent and child categories are both valid posting targets. Subscription
        and manual writes share this validation through the Ledger transaction
        Module.
        """
        if not category_id:
            return None
        return await self._resolve_category_id(
            session=session,
            ledger_id=ledger_id,
            transaction_type="expense",
            category_id=category_id,
        )

    async def _resolve_category_id(
        self,
        *,
        session,
        ledger_id,
        transaction_type: str,
        category_id: str | None,
        allow_archived: bool = False,
    ) -> str | None:
        if not category_id:
            return None
        category_uuid = self._coerce_uuid(category_id)
        if category_uuid is None:
            raise ValueError("category_id must be a valid UUID")

        # Serialize category assignment against tree edits and archival.
        await session.get(LedgerModel, ledger_id, with_for_update={"read": True})
        row = await session.get(CategoryModel, category_uuid)
        if row is None or row.ledger_id != ledger_id:
            raise ValueError("Category not found in ledger")

        if row.archived_at is not None and not allow_archived:
            raise ValueError("Archived categories cannot receive new transactions")

        category_type = "income" if transaction_type == "income" else "expense"
        if row.type != category_type:
            raise ValueError("Category type does not match transaction type")

        return self._uuid_str(row.id)

    async def _ensure_named_category(
        self,
        *,
        session,
        ledger_id,
        name: str,
        category_type: str,
    ) -> str:
        existing = await session.scalar(
            select(CategoryModel).where(
                CategoryModel.ledger_id == ledger_id,
                CategoryModel.name == name,
                CategoryModel.type == category_type,
                CategoryModel.archived_at.is_(None),
            )
        )
        if existing is not None:
            if is_internal_category_name(existing.name) and existing.is_budgetable:
                existing.is_budgetable = False
                await session.flush()
            return self._uuid_str(existing.id) or ""

        row = CategoryModel(
            ledger_id=ledger_id,
            name=name,
            type=category_type,
            is_budgetable=not is_internal_category_name(name),
        )
        session.add(row)
        await session.flush()
        return self._uuid_str(row.id) or ""

    async def _payload_from_existing_row(
        self,
        session,
        tx_row: CurrentTransactionModel,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": tx_row.type,
            "amount": tx_row.amount,
            "currency": tx_row.currency,
            "description": tx_row.description,
            "date": tx_row.date.isoformat(),
            "transaction_date": tx_row.date.isoformat(),
            "source_account_id": self._uuid_str(tx_row.account_id),
            "destination_account_id": self._uuid_str(tx_row.counter_account_id),
            "tags": list(tx_row.tags or []),
            "external_ref": tx_row.external_ref,
            "source_type": tx_row.source_type,
            "source_id": tx_row.source_id,
            "exclude_from_budget": bool(tx_row.exclude_from_budget),
            "exclude_from_ei": bool(tx_row.exclude_from_ei),
        }
        if tx_row.category_id is not None:
            payload["category_id"] = self._uuid_str(tx_row.category_id)

        payload["entry_kind"] = tx_row.entry_kind
        fx_row = await session.scalar(
            select(FxExecutionContextModel).where(
                FxExecutionContextModel.journal_entry_id == tx_row.journal_entry_id
            )
        )
        if fx_row is not None:
            payload["original_amount"] = fx_row.original_amount
            payload["original_currency"] = fx_row.original_currency
            payload["settled_amount"] = fx_row.settled_amount
            payload["settled_currency"] = fx_row.settled_currency
            payload["executed_fx_rate"] = fx_row.executed_rate
            if fx_row.fee_amount is not None:
                payload["fx_fee_amount"] = fx_row.fee_amount
                payload["fx_fee_currency"] = fx_row.fee_currency
            payload["fx_rate_source"] = fx_row.source
            if fx_row.reference_rate is not None:
                payload["reference_fx_rate"] = fx_row.reference_rate
            payload["reference_fx_rate_source"] = fx_row.reference_rate_source
            if fx_row.gain_loss_amount is not None:
                payload["fx_gain_loss_amount"] = fx_row.gain_loss_amount
            payload["fx_gain_loss_currency"] = fx_row.gain_loss_currency
        return payload

    async def _build_response(
        self,
        session,
        tx_row: CurrentTransactionModel,
        *,
        _read_basis: dict | None = None,
    ) -> dict[str, Any]:
        if _read_basis is not None:
            source_account = _read_basis["accounts"].get(tx_row.account_id)
            destination_account = _read_basis["accounts"].get(tx_row.counter_account_id)
            fx_row = _read_basis["fx"].get(tx_row.journal_entry_id)
        else:
            source_account = await session.get(AccountModel, tx_row.account_id)
            destination_account = (
                await session.get(AccountModel, tx_row.counter_account_id)
                if tx_row.counter_account_id is not None
                else None
            )
            fx_row = await session.scalar(
                select(FxExecutionContextModel).where(
                    FxExecutionContextModel.journal_entry_id == tx_row.journal_entry_id
                )
            )

        category_snapshot = tx_row.category_snapshot or {}
        category_name = category_snapshot.get("name")
        category_path = category_snapshot.get("path")

        transaction_payload = {
            "id": self._uuid_str(tx_row.id),
            "ledger_id": self._uuid_str(tx_row.ledger_id),
            "journal_entry_id": self._uuid_str(tx_row.journal_entry_id),
            "type": tx_row.type,
            "amount": float(tx_row.amount),
            "currency": tx_row.currency,
            "entry_kind": tx_row.entry_kind,
            "source_type": tx_row.source_type,
            "source_id": tx_row.source_id,
            "original_amount": float(fx_row.original_amount)
            if fx_row is not None
            else None,
            "original_currency": fx_row.original_currency
            if fx_row is not None
            else None,
            "settled_amount": float(fx_row.settled_amount)
            if fx_row is not None
            else float(tx_row.amount),
            "settled_currency": fx_row.settled_currency
            if fx_row is not None
            else tx_row.currency,
            "executed_fx_rate": float(fx_row.executed_rate)
            if fx_row is not None
            else None,
            "fx_fee_amount": float(fx_row.fee_amount)
            if fx_row is not None and fx_row.fee_amount is not None
            else None,
            "fx_fee_currency": fx_row.fee_currency if fx_row is not None else None,
            "fx_rate_source": fx_row.source if fx_row is not None else None,
            "reference_fx_rate": float(fx_row.reference_rate)
            if fx_row is not None and fx_row.reference_rate is not None
            else None,
            "reference_fx_rate_source": (
                fx_row.reference_rate_source if fx_row is not None else None
            ),
            "fx_gain_loss_amount": float(fx_row.gain_loss_amount)
            if fx_row is not None and fx_row.gain_loss_amount is not None
            else None,
            "fx_gain_loss_currency": (
                fx_row.gain_loss_currency if fx_row is not None else None
            ),
            "description": tx_row.description,
            "date": tx_row.date.isoformat(),
            "source_account": source_account.name if source_account is not None else "",
            "source_account_id": self._uuid_str(tx_row.account_id),
            "destination_account": destination_account.name
            if destination_account is not None
            else "",
            "destination_account_id": self._uuid_str(tx_row.counter_account_id),
            "category": category_path or category_name,
            "category_id": self._uuid_str(tx_row.category_id),
            "category_name": category_name,
            "category_path": category_path,
            "tags": list(tx_row.tags or []),
            "exclude_from_budget": bool(tx_row.exclude_from_budget),
            "exclude_from_ei": bool(tx_row.exclude_from_ei),
        }
        return {
            "success": True,
            "transaction": transaction_payload,
            "message": "Transaction created successfully",
        }
