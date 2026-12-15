"""The only write Interface for Ledger transaction aggregates."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import String, and_, bindparam, column, func, insert, select, update
from sqlalchemy.dialects.postgresql import ARRAY, UUID

from vestry.application.services.journal import (
    JournalCommand,
    Money,
    build_journal_spec,
)
from vestry.application.services.transaction_provenance import (
    normalize_transaction_provenance,
)
from vestry.application.services.transaction_semantics import (
    require_bookkeeping_classification,
)
from vestry.domain.fx import MissingFxRatesError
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
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.services.account_write_lock import lock_ledger_accounts_for_write
from vestry.ledger.services.historical_import import (
    apply_backfill_basis,
    capture_backfill_basis,
)
from vestry.ledger.tag_query import normalize_transaction_tags_for_write
from vestry.ledger.transaction_sources import is_external_source
from vestry.logging import get_logger
from vestry.market.tools import MarketDataProvider

logger = get_logger(__name__)


@dataclass
class TransactionBatchResult:
    rows: list[CurrentTransactionModel]
    sources: list[TransactionSourceIdentityModel]
    responses: dict
    fx_by_journal_entry: dict[uuid.UUID, FxExecutionContextModel]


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
    "notes",
    "category_id",
    "tags",
    "exclude_from_budget",
    "exclude_from_ei",
}


def _source_identities_from_payload(
    payload: dict[str, Any],
    *,
    source_account_id: uuid.UUID | None,
    fallback_external_id: str | None = None,
) -> list[dict[str, Any]]:
    """Normalize real source identity without overloading human references.

    ``entity_id`` identifies the owning source entity (for example a
    subscription or statement). ``external_id`` identifies this occurrence and
    is the only field used for source-level uniqueness.
    """

    if payload.get("sources"):
        return [
            {
                "provider": record["provider"],
                "source_account_id": uuid.UUID(record["account_id"])
                if record.get("account_id")
                else source_account_id,
                "entity_id": None,
                "external_id": record["external_id"],
                "record_kind": record.get("record_kind", "transaction"),
                "source_data_json": json.dumps(
                    record.get("data", {}), ensure_ascii=False
                ),
            }
            for record in payload["sources"]
        ]
    provider = str(payload.get("source_type") or "").strip().lower()
    entity_id = str(payload.get("source_id") or "").strip() or None
    if not provider or provider == "transaction":
        return []
    external_id = str(
        payload.get("source_occurrence_id")
        or payload.get("source_event_id")
        or payload.get("idempotency_key")
        or fallback_external_id
        or ""
    ).strip()
    if not external_id:
        return []
    return [
        {
            "provider": provider or "external",
            "source_account_id": source_account_id,
            "entity_id": entity_id,
            "external_id": external_id,
            "record_kind": str(payload.get("source_record_kind") or "transaction"),
            "source_data_json": "{}",
        }
    ]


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

    async def create(self, payload: dict[str, Any], *, session=None, ledger_id=None):
        if session is not None:
            resolved = ledger_id or await self._resolve_ledger_id(session)
            result = await self._write_batch(
                [payload], session=session, ledger_id=resolved
            )
            return result.responses[result.rows[0].id]
        async with session_scope() as owned_session:
            resolved = ledger_id or await self._resolve_ledger_id(owned_session)
            result = await self._write_batch(
                [payload], session=owned_session, ledger_id=resolved
            )
            return result.responses[result.rows[0].id]

    async def create_many(self, payloads: list[dict[str, Any]], *, session, ledger_id):
        """Commit a set of transactions with the same semantics as a single write."""
        return await self._write_batch(payloads, session=session, ledger_id=ledger_id)

    async def _write_batch(self, payloads, *, session, ledger_id):
        if not payloads:
            return TransactionBatchResult([], [], {}, {})
        payloads = [normalize_transaction_provenance(payload) for payload in payloads]
        account_ids = {
            account_id
            for payload in payloads
            for account_id in self._resolve_accounts_for_write(
                transaction_type=self._normalize_transaction_type(
                    payload.get("transaction_type") or payload.get("type")
                ),
                source_id=payload.get("source_account_id"),
                destination_id=payload.get("destination_account_id"),
            )
            if account_id is not None
        }
        # The existing balance-mutation lock is acquired once, in global order.
        # It also serializes repeated source writes before the set lookup.
        accounts = await lock_ledger_accounts_for_write(
            session, ledger_id=ledger_id, account_ids=account_ids
        )
        rate_requests = set()
        for payload in payloads:
            kind = self._normalize_transaction_type(
                payload.get("transaction_type") or payload.get("type")
            )
            source, destination = self._resolve_accounts_for_write(
                transaction_type=kind,
                source_id=payload.get("source_account_id"),
                destination_id=payload.get("destination_account_id"),
            )
            rate_requests.update(
                self._fx_requests(
                    payload, kind, accounts[source], accounts.get(destination)
                )
            )
        rates = await self._fx_service.ensure_historical_rates(
            tuple(rate_requests), session=session, ledger_id=ledger_id
        )
        category_ids = {
            self._coerce_uuid(payload["category_id"])
            for payload in payloads
            if payload.get("category_id")
        }
        categories = {}
        if category_ids:
            # One existing category-tree lock covers the complete assignment set.
            await session.get(LedgerModel, ledger_id, with_for_update={"read": True})
            categories = {
                row.id: row
                for row in await session.scalars(
                    select(CategoryModel).where(
                        CategoryModel.ledger_id == ledger_id,
                        CategoryModel.id.in_(category_ids),
                    )
                )
            }
        statement_ids = {
            self._coerce_uuid(payload.get("source_id"))
            for payload in payloads
            if payload.get("source_type") == "credit_card_payment"
        }
        statements = (
            {
                row.id: row
                for row in await session.scalars(
                    select(CreditCardStatementModel).where(
                        CreditCardStatementModel.ledger_id == ledger_id,
                        CreditCardStatementModel.id.in_(statement_ids),
                    )
                )
            }
            if statement_ids
            else {}
        )
        fee_category = (
            await self._ensure_named_category(
                session=session,
                ledger_id=ledger_id,
                name="fx_fee",
                category_type="expense",
            )
            if any(p.get("fx_fee_amount") is not None for p in payloads)
            else None
        )
        cache = {
            "account_rows": accounts,
            "fx_rates": rates,
            "category_rows": categories,
            "statement_rows": statements,
            "fx_fee_category_id": fee_category,
        }
        prepared = [
            await self._normalize_payload(
                session=session,
                ledger_id=ledger_id,
                payload=payload,
                _lookup_cache=cache,
            )
            for payload in payloads
        ]
        keys = [self._idempotency_key(payload) for payload in payloads]
        identities = [
            _source_identities_from_payload(
                payload, source_account_id=self._coerce_uuid(item["account_id"])
            )
            for payload, item in zip(payloads, prepared, strict=True)
        ]

        def source_key(identity):
            return (
                identity["provider"],
                identity["source_account_id"],
                identity["external_id"],
            )

        by_key = {}
        if any(keys):
            existing = await session.scalars(
                select(TransactionAggregateModel).where(
                    TransactionAggregateModel.ledger_id == ledger_id,
                    TransactionAggregateModel.idempotency_key.in_(
                        [key for key in keys if key]
                    ),
                )
            )
            by_key = {row.idempotency_key: row for row in existing}
        by_source = {}
        source_rows = []
        source_payloads = {}
        source_keys = {
            source_key(identity) for group in identities for identity in group
        }
        if source_keys:
            # Array parameters keep a set lookup constant-sized at the protocol
            # boundary; an expanded tuple IN reaches PostgreSQL's bind limit.
            source_keys = list(source_keys)
            incoming = (
                func.unnest(
                    bindparam("source_providers", type_=ARRAY(String)),
                    bindparam("source_accounts", type_=ARRAY(UUID(as_uuid=True))),
                    bindparam("source_ids", type_=ARRAY(String)),
                )
                .table_valued(
                    column("provider", String),
                    column("account_id", UUID(as_uuid=True)),
                    column("external_id", String),
                )
                .render_derived(name="incoming_sources")
            )
            existing = await session.scalars(
                select(TransactionSourceIdentityModel)
                .join(
                    incoming,
                    and_(
                        TransactionSourceIdentityModel.provider == incoming.c.provider,
                        TransactionSourceIdentityModel.source_account_id
                        == incoming.c.account_id,
                        TransactionSourceIdentityModel.external_id
                        == incoming.c.external_id,
                    ),
                )
                .where(TransactionSourceIdentityModel.ledger_id == ledger_id),
                {
                    "source_providers": [key[0] for key in source_keys],
                    "source_accounts": [key[1] for key in source_keys],
                    "source_ids": [key[2] for key in source_keys],
                },
            )
            existing = existing.all()
            source_rows.extend(existing)
            # Fetch each owning transaction once. Joining its request content
            # onto every source would expand a multi-source transaction quadratically.
            aggregates = (
                {
                    row.id: row
                    for row in await session.scalars(
                        select(TransactionAggregateModel).where(
                            TransactionAggregateModel.id
                            == func.any(
                                bindparam(
                                    "transaction_ids", type_=ARRAY(UUID(as_uuid=True))
                                )
                            )
                        ),
                        {
                            "transaction_ids": list(
                                {source.transaction_id for source in existing}
                            )
                        },
                    )
                }
                if existing
                else {}
            )
            source_payloads = {
                (
                    source.provider,
                    source.source_account_id,
                    source.external_id,
                ): json.loads(source.source_data_json)
                for source in existing
            }
            by_source = {
                source_key(
                    {
                        "provider": source.provider,
                        "source_account_id": source.source_account_id,
                        "external_id": source.external_id,
                    }
                ): aggregates[source.transaction_id]
                for source in existing
            }
        pending = []
        ids = []
        for payload, normalized, key, source_records in zip(
            payloads, prepared, keys, identities, strict=True
        ):
            request_payload = (
                self._request_payload(payload) if key or source_records else None
            )
            matches = {
                existing.id: existing
                for existing in [
                    by_key.get(key),
                    *(
                        by_source.get(source_key(identity))
                        for identity in source_records
                    ),
                ]
                if existing is not None
            }
            if len(matches) > 1:
                raise ValueError(
                    "Source records already belong to different transactions"
                )
            aggregate = next(iter(matches.values()), None)
            if aggregate is not None:
                self._assert_idempotent_payload(aggregate, request_payload)
                if any(
                    source_payloads[source_key(identity)]
                    != json.loads(identity["source_data_json"])
                    for identity in source_records
                ):
                    raise ValueError(
                        "Source identity was already used with different data"
                    )
            else:
                if payload.get("source_type") not in DOMAIN_MANAGED_SOURCE_TYPES:
                    require_bookkeeping_classification(payload)
                aggregate = TransactionAggregateModel(
                    id=uuid.uuid4(),
                    ledger_id=ledger_id,
                    idempotency_key=key,
                    request_payload=request_payload,
                )
                pending.append(
                    (
                        aggregate,
                        payload,
                        normalized,
                        source_records
                        or _source_identities_from_payload(
                            payload,
                            source_account_id=self._coerce_uuid(
                                normalized["account_id"]
                            ),
                            fallback_external_id=str(aggregate.id),
                        ),
                    )
                )
                if key:
                    by_key[key] = aggregate
                for identity in source_records:
                    by_source[source_key(identity)] = aggregate
                    source_payloads[source_key(identity)] = json.loads(
                        identity["source_data_json"]
                    )
            ids.append(aggregate.id)
        ids = list(dict.fromkeys(ids))
        backfill_items = [
            normalized
            for _, payload, normalized, _sources in pending
            if payload.get("balance_effect") == "backfill"
        ]
        if any(
            payload.get("balance_effect") == "backfill" and not payload.get("sources")
            for _, payload, _, _sources in pending
        ):
            raise ValueError("Backfill requires source records")
        backfill = (
            await capture_backfill_basis(
                session, ledger_id, backfill_items, accounts=accounts
            )
            if backfill_items
            else []
        )
        if pending:
            session.add_all([aggregate for aggregate, _, _, _sources in pending])
            await session.flush()
            for aggregate, _payload, _normalized, sources in pending:
                source_rows.extend(
                    self._add_source_identities(
                        session=session,
                        aggregate=aggregate,
                        records=sources,
                    )
                )
            await self._add_journal_revisions(
                session=session,
                revisions=[
                    (aggregate, normalized)
                    for aggregate, _payload, normalized, _sources in pending
                ],
            )
            await session.flush()
            await apply_backfill_basis(
                session,
                ledger_id,
                backfill,
                [
                    aggregate.id
                    for aggregate, payload, _, _sources in pending
                    if payload.get("balance_effect") == "backfill"
                ],
                ordinary_ids=[
                    aggregate.id
                    for aggregate, payload, _, _sources in pending
                    if payload.get("balance_effect") != "backfill"
                ],
            )
        rows = list(
            await session.scalars(
                select(CurrentTransactionModel).where(
                    CurrentTransactionModel.id.in_(ids)
                )
            )
        )
        by_id = {row.id: row for row in rows}
        if len(by_id) != len(ids):
            raise ValueError("A transaction source is no longer posted")
        fx_rows = (
            list(
                await session.scalars(
                    select(FxExecutionContextModel).where(
                        FxExecutionContextModel.journal_entry_id.in_(
                            [row.journal_entry_id for row in rows]
                        )
                    )
                )
            )
            if any(item["journal_spec"].fx_execution is not None for item in prepared)
            else []
        )
        basis = {
            "accounts": accounts,
            "fx": {row.journal_entry_id: row for row in fx_rows},
        }
        new_ids = {aggregate.id for aggregate, _, _, _sources in pending}
        responses = {}
        for row in rows:
            response = await self._build_response(session, row, _read_basis=basis)
            if row.id in new_ids:
                await self._record_automation_event(
                    session,
                    event_type="ledger.transaction.created",
                    transaction=response["transaction"],
                    flush=False,
                )
            else:
                response["idempotent_replay"] = True
            responses[row.id] = response
        if pending:
            await session.flush()
        return TransactionBatchResult(
            [by_id[identity] for identity in ids], source_rows, responses, basis["fx"]
        )

    def _idempotency_key(self, payload: dict[str, Any]) -> str | None:
        raw_key = payload.get("idempotency_key")
        if raw_key is None:
            return None
        key = str(raw_key).strip()
        if not 8 <= len(key) <= 255:
            raise ValueError("idempotency_key must contain 8 to 255 characters")
        return key

    def _request_payload(self, payload: dict[str, Any]) -> dict:
        # Source data already has an immutable owner in source identities.
        # Retain command semantics once, without duplicating that data or hashing it.
        content = {
            key: value for key, value in payload.items() if key != "idempotency_key"
        }
        if "sources" in content:
            content["sources"] = [
                {key: value for key, value in source.items() if key != "data"}
                for source in content["sources"]
            ]
        return json.loads(json.dumps(content, default=self._request_json_default))

    @staticmethod
    def _request_json_default(value: Any) -> str:
        if isinstance(value, Decimal):
            return format(value.normalize(), "f")
        if hasattr(value, "isoformat"):
            return str(value.isoformat())
        return str(value)

    @staticmethod
    def _assert_idempotent_payload(row, payload) -> None:
        if row.request_payload is None:
            raise ValueError(
                "Cannot replay this transaction: "
                "original request content is unavailable"
            )
        if row.request_payload != payload:
            raise ValueError(
                "idempotency_key was already used with a different payload"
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
            await self._assert_transaction_user_revisable(current, patch, session=session)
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
                and committed.mutation_payload == self._request_payload(payload)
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
        await self._assert_transaction_user_revisable(current, payload, session=session)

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
        await self._add_journal_revisions(
            session=session,
            revisions=[(aggregate, normalized)],
            supersedes_journal_entry_id=previous.id,
            recorded_at=previous.status_changed_at,
            mutation_payload=self._request_payload(payload),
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
        if session is None:
            async with session_scope() as owned_session:
                return await self.void(
                    transaction_id,
                    session=owned_session,
                    ledger_id=ledger_id,
                    expected_journal_entry_id=expected_journal_entry_id,
                )
        receipt = await self.void_receipt(
            transaction_id,
            session=session,
            ledger_id=ledger_id,
            expected_journal_entry_id=expected_journal_entry_id,
        )
        return receipt["voided"]

    async def void_receipt(
        self,
        transaction_id: str,
        *,
        session,
        ledger_id=None,
        expected_journal_entry_id=None,
    ) -> dict:
        resolved = ledger_id or await self._resolve_ledger_id(session)
        receipt = await self._void_in_session(
            session=session,
            ledger_id=resolved,
            transaction_id=transaction_id,
            expected_journal_entry_id=expected_journal_entry_id,
        )
        if receipt is None:
            return {"transaction_id": transaction_id, "voided": False}
        return receipt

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
    ) -> dict | None:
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
            return None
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
                    return {
                        "voided": True,
                        "transaction_id": transaction_id,
                        "journal_entry_id": str(previous.id),
                    }
            return None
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
        return {
            "transaction_id": transaction_id,
            "voided": True,
            "description": current.description,
            "amount": current.amount,
            "currency": current.currency,
            "journal_entry_id": str(current.journal_entry_id),
        }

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
            notes=previous.notes,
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
        aggregate = await session.scalar(
            select(TransactionAggregateModel).where(
                TransactionAggregateModel.ledger_id == resolved,
                TransactionAggregateModel.idempotency_key == key,
            )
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

    async def _posting_category_snapshots(
        self, session, revisions, *, supersedes_journal_entry_id
    ):
        saved = {}
        if supersedes_journal_entry_id is not None:
            for posting, primary in await session.execute(
                select(PostingModel, JournalEntryModel.primary_category_id)
                .join(
                    JournalEntryModel,
                    JournalEntryModel.id == PostingModel.journal_entry_id,
                )
                .where(PostingModel.journal_entry_id == supersedes_journal_entry_id)
            ):
                if posting.category_snapshot is not None:
                    saved[posting.posting_role, posting.category_id or primary] = (
                        posting.category_snapshot
                    )
        required = set()
        for aggregate, normalized in revisions:
            spec = normalized["journal_spec"]
            for posting in spec.postings:
                category = self._coerce_uuid(
                    posting.category_id or spec.primary_category_id
                )
                if (
                    category is not None
                    and (posting.posting_role, category) not in saved
                ):
                    required.add((aggregate.ledger_id, category))
        snapshots = {}
        if required:
            from sqlalchemy import tuple_

            snapshots = {
                (ledger, category): snapshot
                for ledger, category, snapshot in await session.execute(
                    select(
                        CategoryModel.ledger_id,
                        CategoryModel.id,
                        func.vestry_category_snapshot(
                            CategoryModel.ledger_id, CategoryModel.id
                        ),
                    ).where(
                        tuple_(CategoryModel.ledger_id, CategoryModel.id).in_(required)
                    )
                )
            }
        return saved, snapshots

    async def _add_journal_revisions(
        self,
        *,
        session,
        revisions,
        supersedes_journal_entry_id=None,
        recorded_at: datetime | None = None,
        mutation_payload: dict | None = None,
    ) -> None:
        saved_categories, category_snapshots = await self._posting_category_snapshots(
            session, revisions, supersedes_journal_entry_id=supersedes_journal_entry_id
        )
        recorded_at = recorded_at or datetime.now(UTC)
        rows = []
        for aggregate, normalized in revisions:
            spec = normalized["journal_spec"]
            rows.append(
                {
                    "id": uuid.uuid4(),
                    "ledger_id": aggregate.ledger_id,
                    "created_at": recorded_at,
                    "transaction_id": aggregate.id,
                    "entry_kind": spec.entry_kind,
                    "occurred_at": spec.occurred_at,
                    "description": spec.description,
                    "notes": spec.notes,
                    "primary_category_id": self._coerce_uuid(spec.primary_category_id),
                    "external_ref": spec.external_ref,
                    "tags": list(spec.tags),
                    "exclude_from_budget": spec.exclude_from_budget,
                    "exclude_from_ei": spec.exclude_from_ei,
                    "status": spec.status,
                    "mutation_payload": mutation_payload,
                    "supersedes_journal_entry_id": supersedes_journal_entry_id,
                }
            )
        # Explicit IDs and timestamps leave no ORM-generated defaults to fetch.
        # RETURNING selects SQLAlchemy's insertmanyvalues execution, avoiding
        # asyncpg executemany issuing one journal INSERT per row. Child records
        # use the allocated IDs, independent of database RETURNING order.
        await session.execute(
            insert(JournalEntryModel).returning(JournalEntryModel.id),
            rows,
            execution_options={"render_nulls": True},
        )
        for row, (_, normalized) in zip(rows, revisions, strict=True):
            spec = normalized["journal_spec"]
            for posting in spec.postings:
                category_id = self._coerce_uuid(
                    posting.category_id or spec.primary_category_id
                )
                snapshot = saved_categories.get((posting.posting_role, category_id))
                if snapshot is None and category_id is not None:
                    snapshot = category_snapshots[row["ledger_id"], category_id]
                session.add(
                    PostingModel(
                        ledger_id=row["ledger_id"],
                        journal_entry_id=row["id"],
                        account_id=self._coerce_uuid(posting.account_id),
                        posting_role=posting.posting_role,
                        amount_signed=posting.amount_signed,
                        currency=posting.currency,
                        category_id=self._coerce_uuid(posting.category_id),
                        category_snapshot=snapshot,
                    )
                )
            if spec.fx_execution is not None:
                fx = spec.fx_execution
                session.add(
                    FxExecutionContextModel(
                        ledger_id=row["ledger_id"],
                        journal_entry_id=row["id"],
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

    def _add_source_identities(
        self,
        *,
        session,
        aggregate: TransactionAggregateModel,
        records: list[dict[str, Any]],
    ) -> list[TransactionSourceIdentityModel]:
        rows = [
            TransactionSourceIdentityModel(
                ledger_id=aggregate.ledger_id,
                transaction_id=aggregate.id,
                is_primary=index == 0,
                **desired,
            )
            for index, desired in enumerate(records)
        ]
        session.add_all(rows)
        return rows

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
            statement = (
                _lookup_cache["statement_rows"].get(
                    self._coerce_uuid(payload.get("source_id"))
                )
                if _lookup_cache is not None
                else await session.get(
                    CreditCardStatementModel,
                    self._coerce_uuid(payload.get("source_id")),
                )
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
                account_rows=_lookup_cache.get("account_rows")
                if _lookup_cache is not None
                else None,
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
                category_rows=_lookup_cache["category_rows"]
                if _lookup_cache is not None
                else None,
            )
        category_id = category_cache[category_key]
        fx_fee_category_id = None
        if payload.get("fx_fee_amount") is not None:
            fx_fee_category_id = (
                _lookup_cache["fx_fee_category_id"]
                if _lookup_cache is not None
                else await self._ensure_named_category(
                    session=session,
                    ledger_id=ledger_id,
                    name="fx_fee",
                    category_type="expense",
                )
            )

        payload = await self._payload_with_automatic_fx(
            session=session,
            ledger_id=ledger_id,
            payload=payload,
            transaction_type=transaction_type,
            source_row=source_row,
            destination_row=destination_row,
            rates=_lookup_cache.get("fx_rates") if _lookup_cache is not None else None,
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

    def _fx_requests(self, payload, transaction_type, source_row, destination_row):
        original, settled = self._fx_currencies(
            payload, transaction_type, source_row, destination_row
        )
        day = self._to_date(payload.get("date") or payload.get("transaction_date"))
        requests = set()
        if transaction_type == "transfer" and original != source_row.currency.upper():
            requests.add((original, source_row.currency.upper(), day))
            original = source_row.currency.upper()
        if original != settled:
            requests.add((original, settled, day))
        return requests

    @staticmethod
    def _fx_currencies(payload, transaction_type, source_row, destination_row):
        original = str(
            payload.get("original_currency")
            or payload.get("currency")
            or source_row.currency
        ).upper()
        settled = str(
            payload.get("settled_currency")
            or (
                destination_row.currency
                if transaction_type == "transfer" and destination_row is not None
                else source_row.currency
            )
        ).upper()
        return original, settled

    async def _payload_with_automatic_fx(
        self,
        *,
        session,
        ledger_id,
        payload: dict[str, Any],
        transaction_type: str,
        source_row: AccountModel,
        destination_row: AccountModel | None,
        rates=None,
    ) -> dict[str, Any]:
        amount = self._to_decimal(
            payload.get("original_amount") or payload.get("amount")
        )
        original_currency, settlement_currency = self._fx_currencies(
            payload, transaction_type, source_row, destination_row
        )
        day = self._to_date(payload.get("date") or payload.get("transaction_date"))
        if rates is None:
            rates = await self._fx_service.ensure_historical_rates(
                tuple(
                    self._fx_requests(
                        payload, transaction_type, source_row, destination_row
                    )
                ),
                session=session,
                ledger_id=ledger_id,
            )

        def rate_for(base, quote):
            key = (base, quote, day)
            if key not in rates:
                raise MissingFxRatesError([{"from": base, "to": quote}])
            return rates[key]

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
            source_leg_rate = rate_for(original_currency, source_currency)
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
        try:
            rate = rate_for(original_currency, settlement_currency)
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
            description=str(payload.get("description") or ""),
            notes=payload.get("notes"),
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

    async def _assert_transaction_user_revisable(
        self,
        transaction: CurrentTransactionModel,
        payload: dict[str, Any],
        *,
        session,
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
        elif source_type in DOMAIN_MANAGED_SOURCE_TYPES:
            self._assert_transaction_user_deletable(transaction)
        classification_changed = bool({"type", "transaction_type", "category_id", "tags"}.intersection(payload))
        if is_external_source(source_type) and (
            classification_changed or {"exclude_from_budget", "exclude_from_ei"}.intersection(payload)
        ):
            record_kind = await session.scalar(
                select(TransactionSourceIdentityModel.record_kind).where(
                    TransactionSourceIdentityModel.transaction_id == transaction.id,
                    TransactionSourceIdentityModel.is_primary.is_(True),
                )
            )
            if record_kind == "balance_adjustment":
                if (
                    payload.get("category_id") is not None
                    or payload.get("exclude_from_budget") is False
                    or payload.get("exclude_from_ei") is False
                    or (payload.get("transaction_type") or payload.get("type")) == "transfer"
                ):
                    raise ValueError("Balance adjustments remain uncategorized and excluded from income, expense and budget")
                return
        if classification_changed:
            require_bookkeeping_classification({
                "type": transaction.type,
                "category_id": transaction.category_id,
                "tags": transaction.tags,
                **payload,
            })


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
        account_rows: dict | None = None,
    ) -> dict[uuid.UUID, AccountModel]:
        mapped = (
            await lock_ledger_accounts_for_write(
                session, ledger_id=ledger_id, account_ids=account_ids
            )
            if account_rows is None
            else {key: account_rows[key] for key in account_ids if key in account_rows}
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
        category_rows=None,
    ) -> str | None:
        if not category_id:
            return None
        category_uuid = self._coerce_uuid(category_id)
        if category_uuid is None:
            raise ValueError("category_id must be a valid UUID")

        # Serialize category assignment against tree edits and archival.
        if category_rows is None:
            await session.get(LedgerModel, ledger_id, with_for_update={"read": True})
            row = await session.get(CategoryModel, category_uuid)
        else:
            row = category_rows.get(category_uuid)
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
            "notes": tx_row.notes,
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
            "notes": tx_row.notes,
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
