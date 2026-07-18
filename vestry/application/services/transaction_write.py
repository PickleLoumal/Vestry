"""
Journal-backed transaction write service with TransactionModel compatibility projection.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from vestry.application.services.journal import (
    JournalCommand,
    Money,
    build_journal_spec,
)
from vestry.ledger.category_visibility import is_internal_category_name
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    AutomationEventOutboxModel,
    CategoryModel,
    FxExecutionContextModel,
    InstallmentModel,
    JournalEntryModel,
    LedgerModel,
    PostingModel,
    TransactionModel,
)
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService, MissingFxRatesError
from vestry.ledger.tag_query import normalize_transaction_tags_for_write
from vestry.logging import get_logger

logger = get_logger(__name__)


WRITABLE_SYSTEM_ACCOUNT_PURPOSES = {
    "reconciliation_contra",
    "installment_adjustment_contra",
    "goal_savings",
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
    "credit_card_payment",
    "goal",
    "installment",
    "installment_fee",
    "subscription",
}


def _source_identity_from_payload(payload: dict[str, Any]) -> tuple[str, str | None]:
    explicit_source_type = payload.get("source_type")
    explicit_source_id = payload.get("source_id")
    if explicit_source_type or explicit_source_id is not None:
        return (
            str(explicit_source_type or "transaction"),
            str(explicit_source_id) if explicit_source_id is not None else None,
        )

    external_ref = payload.get("external_ref")
    if isinstance(external_ref, str):
        parts = external_ref.split(":", 2)
        if len(parts) >= 2 and parts[0] in {"subscription", "installment"}:
            return parts[0], parts[1]

    return "transaction", None


class TransactionWriteService(LedgerRepositoryBase):
    """Create/update/delete transactions through the journal write model."""

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id, owner_user_id=owner_user_id)
        self._fx_service = LedgerFxService(ledger_id=ledger_id)

    async def create_transaction(
        self,
        payload: dict[str, Any],
        *,
        session=None,
        ledger_id=None,
    ) -> dict[str, Any]:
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

    async def _create_transaction_idempotently(
        self,
        *,
        session,
        ledger_id,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        idempotency_key = self._idempotency_key(payload)
        if idempotency_key is None:
            return await self._create_transaction_in_session(
                session=session,
                ledger_id=ledger_id,
                payload=payload,
            )

        fingerprint = self._request_fingerprint(payload)
        existing = await self._load_idempotent_transaction(
            session=session,
            ledger_id=ledger_id,
            idempotency_key=idempotency_key,
        )
        if existing is not None:
            self._assert_idempotent_payload(existing, fingerprint=fingerprint)
            response = await self._build_response(session, existing)
            response["idempotent_replay"] = True
            return response

        write_payload = dict(payload)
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
            existing = await self._load_idempotent_transaction(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=idempotency_key,
            )
            if existing is None:
                raise
            self._assert_idempotent_payload(existing, fingerprint=fingerprint)
            response = await self._build_response(session, existing)
            response["idempotent_replay"] = True
            return response

    async def _load_idempotent_transaction(
        self,
        *,
        session,
        ledger_id,
        idempotency_key: str,
    ):
        return await session.scalar(
            select(TransactionModel).where(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.idempotency_key == idempotency_key,
            )
        )

    def _idempotency_key(self, payload: dict[str, Any]) -> str | None:
        raw_key = payload.get("idempotency_key") or payload.get("external_ref")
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

    async def update_transaction(
        self,
        transaction_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        async with session_scope() as session:
            current_ledger_id = await self._resolve_ledger_id(session)
            tx_row = await session.get(
                TransactionModel,
                self._coerce_uuid(transaction_id),
                with_for_update=True,
            )
            if tx_row is None or tx_row.ledger_id != current_ledger_id:
                return {
                    "success": False,
                    "transaction": None,
                    "message": "Failed to update transaction",
                }

            ledger_id = tx_row.ledger_id
            await self._assert_not_installment_contract_source(
                session=session,
                ledger_id=ledger_id,
                transaction_id=tx_row.id,
            )
            previous_journal_row = None
            if tx_row.journal_entry_id is not None:
                previous_journal_row = await session.get(
                    JournalEntryModel,
                    tx_row.journal_entry_id,
                )
                if previous_journal_row is not None:
                    self._assert_transaction_user_mutable(previous_journal_row)
            base_payload = await self._payload_from_existing_row(session, tx_row)
            updates = dict(payload)
            merged_payload = {**base_payload, **updates}
            normalized = await self._normalize_payload(
                session=session,
                ledger_id=ledger_id,
                payload=merged_payload,
            )

            if previous_journal_row is not None:
                previous_journal_row.status = "superseded"
                previous_journal_row.status_changed_at = datetime.now(timezone.utc)
                previous_journal_row.status_change_reason = "transaction_updated"

            journal_row = JournalEntryModel(
                ledger_id=ledger_id,
                entry_kind=normalized["journal_spec"].entry_kind,
                occurred_at=normalized["journal_spec"].occurred_at,
                description=normalized["journal_spec"].description,
                primary_category_id=self._coerce_uuid(
                    normalized["journal_spec"].primary_category_id
                ),
                source_type=normalized["journal_spec"].source_type,
                source_id=normalized["journal_spec"].source_id
                or self._uuid_str(tx_row.id),
                external_ref=normalized["journal_spec"].external_ref,
                status=normalized["journal_spec"].status,
                supersedes_journal_entry_id=(
                    previous_journal_row.id
                    if previous_journal_row is not None
                    else None
                ),
            )
            session.add(journal_row)
            await session.flush()

            for posting in normalized["journal_spec"].postings:
                session.add(
                    PostingModel(
                        journal_entry_id=journal_row.id,
                        account_id=self._coerce_uuid(posting.account_id),
                        posting_role=posting.posting_role,
                        amount_signed=posting.amount_signed,
                        currency=posting.currency,
                        category_id=self._coerce_uuid(posting.category_id),
                    )
                )

            if normalized["journal_spec"].fx_execution is not None:
                fx = normalized["journal_spec"].fx_execution
                session.add(
                    FxExecutionContextModel(
                        journal_entry_id=journal_row.id,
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

            tx_row.account_id = self._coerce_uuid(normalized["account_id"])
            tx_row.counter_account_id = self._coerce_uuid(
                normalized["counter_account_id"]
            )
            tx_row.category_id = self._coerce_uuid(normalized["category_id"])
            tx_row.journal_entry_id = journal_row.id
            tx_row.amount = normalized["projection_amount"]
            tx_row.currency = normalized["projection_currency"]
            tx_row.type = normalized["transaction_type"]
            tx_row.date = normalized["transaction_date"]
            tx_row.description = normalized["description"]
            tx_row.tags = normalized["tags"]
            tx_row.external_ref = normalized["external_ref"]
            tx_row.source_type = normalized["journal_spec"].source_type
            tx_row.source_id = journal_row.source_id
            tx_row.exclude_from_budget = normalized["exclude_from_budget"]
            tx_row.exclude_from_ei = normalized["exclude_from_ei"]
            await session.flush()

            response = await self._build_response(session, tx_row)
            await self._record_automation_event(
                session,
                event_type="ledger.transaction.updated",
                transaction=response["transaction"],
            )
            return response

    async def delete_transaction(self, transaction_id: str) -> bool:
        async with session_scope() as session:
            current_ledger_id = await self._resolve_ledger_id(session)
            tx_row = await session.get(
                TransactionModel,
                self._coerce_uuid(transaction_id),
                with_for_update=True,
            )
            if tx_row is None or tx_row.ledger_id != current_ledger_id:
                return False
            await self._assert_not_installment_contract_source(
                session=session,
                ledger_id=tx_row.ledger_id,
                transaction_id=tx_row.id,
            )
            response = await self._build_response(session, tx_row)
            journal_entry_id = tx_row.journal_entry_id
            journal_row = None
            if journal_entry_id is not None:
                journal_row = await session.get(JournalEntryModel, journal_entry_id)
                if journal_row is not None:
                    self._assert_transaction_user_mutable(journal_row)
            await self._record_automation_event(
                session,
                event_type="ledger.transaction.deleted",
                transaction=response["transaction"],
            )
            await session.delete(tx_row)
            if journal_row is not None:
                journal_row.status = "voided"
                journal_row.status_changed_at = datetime.now(timezone.utc)
                journal_row.status_change_reason = "transaction_deleted"
            await session.flush()
            return True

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

        journal_row = JournalEntryModel(
            ledger_id=ledger_id,
            entry_kind=normalized["journal_spec"].entry_kind,
            occurred_at=normalized["journal_spec"].occurred_at,
            description=normalized["journal_spec"].description,
            primary_category_id=self._coerce_uuid(
                normalized["journal_spec"].primary_category_id
            ),
            source_type=normalized["journal_spec"].source_type,
            source_id=None,
            external_ref=normalized["journal_spec"].external_ref,
            status=normalized["journal_spec"].status,
        )
        session.add(journal_row)
        await session.flush()

        for posting in normalized["journal_spec"].postings:
            session.add(
                PostingModel(
                    journal_entry_id=journal_row.id,
                    account_id=self._coerce_uuid(posting.account_id),
                    posting_role=posting.posting_role,
                    amount_signed=posting.amount_signed,
                    currency=posting.currency,
                    category_id=self._coerce_uuid(posting.category_id),
                )
            )

        if normalized["journal_spec"].fx_execution is not None:
            fx = normalized["journal_spec"].fx_execution
            session.add(
                FxExecutionContextModel(
                    journal_entry_id=journal_row.id,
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

        transaction_row = TransactionModel(
            ledger_id=ledger_id,
            account_id=self._coerce_uuid(normalized["account_id"]),
            counter_account_id=self._coerce_uuid(normalized["counter_account_id"]),
            category_id=self._coerce_uuid(normalized["category_id"]),
            journal_entry_id=journal_row.id,
            amount=normalized["projection_amount"],
            currency=normalized["projection_currency"],
            type=normalized["transaction_type"],
            date=normalized["transaction_date"],
            description=normalized["description"],
            tags=normalized["tags"],
            external_ref=normalized["external_ref"],
            source_type=normalized["journal_spec"].source_type,
            source_id=normalized["journal_spec"].source_id,
            idempotency_key=payload.get("idempotency_key"),
            request_fingerprint=payload.get("request_fingerprint"),
            exclude_from_budget=normalized["exclude_from_budget"],
            exclude_from_ei=normalized["exclude_from_ei"],
        )
        session.add(transaction_row)
        await session.flush()

        resolved_source_id = normalized["journal_spec"].source_id or self._uuid_str(
            transaction_row.id
        )
        journal_row.source_id = resolved_source_id
        transaction_row.source_id = resolved_source_id
        await session.flush()

        response = await self._build_response(session, transaction_row)
        await self._record_automation_event(
            session,
            event_type="ledger.transaction.created",
            transaction=response["transaction"],
        )
        return response

    async def _record_automation_event(
        self,
        session,
        *,
        event_type: str,
        transaction: dict[str, Any],
    ) -> None:
        transaction_id = str(transaction.get("id") or "").strip()
        if not transaction_id:
            raise ValueError("transaction event requires an id")
        payload = {
            **transaction,
            "reporting_amount": transaction.get("amount_base"),
        }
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
                occurred_at=datetime.now(timezone.utc),
            )
        )
        await session.flush()

    async def _normalize_payload(
        self,
        *,
        session,
        ledger_id,
        payload: dict[str, Any],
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

        account_rows = await self._load_account_rows(
            session=session,
            ledger_id=ledger_id,
            transaction_type=transaction_type,
            account_ids=[
                value for value in (account_id, counter_account_id) if value is not None
            ],
        )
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
            and getattr(row, "system_purpose", None) == "goal_savings"
        ]
        if goal_accounts and str(payload.get("source_type") or "") != "goal":
            raise ValueError(
                "Goal savings accounts must be moved through the Goal funds API"
            )

        category_id = await self._resolve_category_id(
            session=session,
            ledger_id=ledger_id,
            transaction_type=transaction_type,
            category_id=payload.get("category_id"),
        )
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

        projection_money = command.settled_money or command.original_money
        if transaction_type == "transfer":
            projection_money = command.original_money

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
            "projection_amount": projection_money.amount,
            "projection_currency": projection_money.currency,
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
        compatibility_currency = payload.get("currency")
        source_currency = source_row.currency
        entry_kind = (
            (payload.get("entry_kind") or self._default_entry_kind(transaction_type))
            .strip()
            .lower()
        )

        original_money = self._resolve_original_money(
            payload=payload,
            amount=amount,
            fallback_currency=compatibility_currency or source_currency,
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
        source_type, source_id = _source_identity_from_payload(payload)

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
            source_type=source_type,
            source_id=source_id,
            external_ref=payload.get("external_ref"),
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
        normalized = (transaction_type or "expense").strip().lower()
        mapping = {
            "withdrawal": "expense",
            "deposit": "income",
            "transfer": "transfer",
            "expense": "expense",
            "income": "income",
        }
        return mapping.get(normalized, "expense")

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

    def _assert_transaction_user_mutable(self, journal_row) -> None:
        source_type = str(getattr(journal_row, "source_type", "") or "").lower()
        entry_kind = str(getattr(journal_row, "entry_kind", "") or "").lower()
        if (
            source_type in DOMAIN_MANAGED_SOURCE_TYPES
            or entry_kind == "reconciliation"
        ):
            raise ValueError(
                "This transaction is managed by a domain workflow and cannot be "
                "edited or deleted directly"
            )

    async def _assert_not_installment_contract_source(
        self,
        *,
        session,
        ledger_id,
        transaction_id,
    ) -> None:
        # Contract evidence remains immutable after completion or cancellation,
        # so intentionally do not filter by installment status here.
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
        rows = (
            (
                await session.execute(
                    select(AccountModel).where(
                        AccountModel.ledger_id == ledger_id,
                        AccountModel.id.in_(account_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        mapped = {row.id: row for row in rows}
        for row in rows:
            if (
                row.is_system
                and getattr(row, "system_purpose", None) == "goal_savings"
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

        Categories are modeled as 分类 → 子分类; postings use the category row the user
        selected at any depth. Subscription and manual writes share this via
        `create_transaction`.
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
    ) -> str | None:
        if not category_id:
            return None
        category_uuid = self._coerce_uuid(category_id)
        if category_uuid is None:
            raise ValueError("category_id must be a valid UUID")

        row = await session.get(CategoryModel, category_uuid)
        if row is None or row.ledger_id != ledger_id:
            raise ValueError("Category not found in ledger")

        category_type = "income" if transaction_type == "income" else "expense"
        if row.type != category_type:
            raise ValueError("Category type does not match transaction type")

        # Non-leaf categories are allowed: posting to a parent simply rolls up
        # with its children in analytics. Leaf assignment is preferred, not required.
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
        tx_row: TransactionModel,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": tx_row.type,
            "amount": float(tx_row.amount),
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

        if tx_row.journal_entry_id is not None:
            fx_row = await session.scalar(
                select(FxExecutionContextModel).where(
                    FxExecutionContextModel.journal_entry_id == tx_row.journal_entry_id
                )
            )
            journal_row = await session.get(JournalEntryModel, tx_row.journal_entry_id)
            if journal_row is not None:
                payload["entry_kind"] = journal_row.entry_kind
                payload["source_type"] = journal_row.source_type
                payload["source_id"] = journal_row.source_id
                if journal_row.external_ref:
                    payload["external_ref"] = journal_row.external_ref
            if fx_row is not None:
                payload["original_amount"] = float(fx_row.original_amount)
                payload["original_currency"] = fx_row.original_currency
                payload["settled_amount"] = float(fx_row.settled_amount)
                payload["settled_currency"] = fx_row.settled_currency
                payload["executed_fx_rate"] = float(fx_row.executed_rate)
                if fx_row.fee_amount is not None:
                    payload["fx_fee_amount"] = float(fx_row.fee_amount)
                    payload["fx_fee_currency"] = fx_row.fee_currency
                payload["fx_rate_source"] = fx_row.source
                if fx_row.reference_rate is not None:
                    payload["reference_fx_rate"] = float(fx_row.reference_rate)
                payload["reference_fx_rate_source"] = fx_row.reference_rate_source
                if fx_row.gain_loss_amount is not None:
                    payload["fx_gain_loss_amount"] = float(fx_row.gain_loss_amount)
                payload["fx_gain_loss_currency"] = fx_row.gain_loss_currency
        return payload

    async def _build_response(
        self,
        session,
        tx_row: TransactionModel,
    ) -> dict[str, Any]:
        source_account = await session.get(AccountModel, tx_row.account_id)
        destination_account = (
            await session.get(AccountModel, tx_row.counter_account_id)
            if tx_row.counter_account_id is not None
            else None
        )
        category = (
            await session.get(CategoryModel, tx_row.category_id)
            if tx_row.category_id is not None
            else None
        )
        journal_row = (
            await session.get(JournalEntryModel, tx_row.journal_entry_id)
            if tx_row.journal_entry_id is not None
            else None
        )
        fx_row = (
            await session.scalar(
                select(FxExecutionContextModel).where(
                    FxExecutionContextModel.journal_entry_id == tx_row.journal_entry_id
                )
            )
            if tx_row.journal_entry_id is not None
            else None
        )

        analytics = LedgerAnalyticsRepository(ledger_id=self._ledger_id)
        amounts_base = await analytics.convert_projection_amounts_to_base(
            [
                (
                    self._to_decimal(tx_row.amount),
                    str(tx_row.currency or "HKD"),
                    tx_row.date,
                )
            ],
            session=session,
            ledger_id=tx_row.ledger_id,
        )
        amount_base = float(amounts_base[0]) if amounts_base else float(tx_row.amount)
        reporting_currency = await analytics._reporting_currency(
            session,
            tx_row.ledger_id,
        )
        category_name = category.name if category is not None else None
        category_path = (
            await self._category_path(session, category)
            if category is not None
            else None
        )

        transaction_payload = {
            "id": self._uuid_str(tx_row.id),
            "ledger_id": self._uuid_str(tx_row.ledger_id),
            "journal_entry_id": self._uuid_str(tx_row.journal_entry_id),
            "type": tx_row.type,
            "amount": float(tx_row.amount),
            "currency": tx_row.currency,
            "amount_base": amount_base,
            "reporting_currency": reporting_currency,
            "entry_kind": journal_row.entry_kind
            if journal_row is not None
            else tx_row.type,
            "source_type": (
                journal_row.source_type
                if journal_row is not None
                else tx_row.source_type
            ),
            "source_id": (
                journal_row.source_id if journal_row is not None else tx_row.source_id
            ),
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

    async def _category_path(
        self,
        session,
        category: CategoryModel,
    ) -> str:
        names = [category.name]
        cursor = category.parent_id
        visited = {category.id}

        while cursor is not None and cursor not in visited:
            parent = await session.get(CategoryModel, cursor)
            if parent is None:
                break
            names.append(parent.name)
            visited.add(parent.id)
            cursor = parent.parent_id

        return " / ".join(reversed(names))
