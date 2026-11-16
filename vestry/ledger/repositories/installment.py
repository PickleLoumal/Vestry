"""
Installment repository for bank installment plans (IPP / statement installments).
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, or_, select

from vestry.application.services.installment_policy import (
    InstallmentPaymentAllocation,
    amend_installment_schedule,
    persisted_installment_schedule,
    scheduled_due_date,
    validate_installment_contract,
)
from vestry.application.services.reconciliation import (
    ensure_installment_adjustment_contra_account,
)
from vestry.application.services.recurring_journal import (
    build_installment_adjustment_payload,
    build_installment_charge_payload,
    build_installment_fee_payload,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import currency_quantum
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CurrentTransactionModel,
    InstallmentModel,
    InstallmentPaymentRequestModel,
    JournalEntryModel,
    TransactionAggregateModel,
    TransactionSourceIdentityModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.tag_query import (
    normalize_tags_for_api,
    normalize_transaction_tags_for_write,
)
from vestry.market.tools import MarketDataProvider

if TYPE_CHECKING:
    from vestry.application.services.installments import InstallmentCommand

logger = logging.getLogger(__name__)


class LedgerInstallmentRepository(LedgerRepositoryBase):
    """CRUD operations for installment schedules."""

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider

    def _get_transaction_module(self) -> LedgerTransactionModule:
        return LedgerTransactionModule(
            self._ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        )

    def _get_fx_service(self) -> LedgerFxService:
        return LedgerFxService(
            market_data_provider=self._market_data_provider,
            ledger_id=self._ledger_id,
            owner_user_id=self._owner_user_id,
        )

    async def list(
        self, active_only: bool = False, *, selection=None
    ) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(InstallmentModel).where(
                InstallmentModel.ledger_id == ledger_id
            )
            if active_only:
                stmt = stmt.where(InstallmentModel.status == "active")
            stmt = stmt.order_by(InstallmentModel.next_due_date.asc().nulls_last())
            if selection is not None:
                stmt = selection.apply(stmt, InstallmentModel)
            rows = (await session.execute(stmt)).scalars().all()
            return await self._project(session, ledger_id, rows)

    async def get_by_id(self, installment_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(InstallmentModel, self._coerce_uuid(installment_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            return (await self._project(session, ledger_id, [row]))[0]

    async def preview_delete(self, installment_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.scalar(
                select(InstallmentModel)
                .where(
                    InstallmentModel.id == self._coerce_uuid(installment_id),
                    InstallmentModel.ledger_id == ledger_id,
                )
                .with_for_update()
            )
            if row is None:
                return None
            return await self._delete_snapshot(session, ledger_id, row)

    async def delete(
        self,
        installment_id: str,
        *,
        expected_snapshot: str,
        delete_generated_transactions: bool = False,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            # Same lock as pay/update/auto-post: no occurrence can appear after
            # the reviewed transaction set has been checked.
            row = await session.scalar(
                select(InstallmentModel)
                .where(
                    InstallmentModel.id == self._coerce_uuid(installment_id),
                    InstallmentModel.ledger_id == ledger_id,
                )
                .with_for_update()
            )
            if row is None:
                return None
            snapshot = await self._delete_snapshot(session, ledger_id, row)
            if snapshot["snapshot"] != expected_snapshot:
                raise ValueError(
                    "Installment or transactions changed. Review deletion again."
                )
            transactions = snapshot["transactions"]
            if delete_generated_transactions:
                await self._get_transaction_module().void_installment_transactions(
                    installment_id=str(row.id),
                    expected_revisions={
                        item["id"]: item["journal_entry_id"] for item in transactions
                    },
                    session=session,
                    ledger_id=ledger_id,
                )
            await session.delete(row)
            await session.flush()
            return {
                "success": True,
                "deleted_transaction_count": len(transactions)
                if delete_generated_transactions
                else 0,
            }

    async def _delete_snapshot(self, session, ledger_id, row) -> dict[str, Any]:
        # Source identities survive journal revisions and voids. Never match by
        # description, amount, or mutable transaction metadata.
        generated_ids = select(TransactionSourceIdentityModel.transaction_id).where(
            TransactionSourceIdentityModel.ledger_id == ledger_id,
            TransactionSourceIdentityModel.provider.in_(
                ("installment", "installment_fee")
            ),
            TransactionSourceIdentityModel.entity_id == str(row.id),
        )
        entries = (
            await session.execute(
                select(
                    CurrentTransactionModel,
                    JournalEntryModel.supersedes_journal_entry_id,
                )
                .join(
                    JournalEntryModel,
                    JournalEntryModel.id == CurrentTransactionModel.journal_entry_id,
                )
                .where(
                    CurrentTransactionModel.ledger_id == ledger_id,
                    CurrentTransactionModel.id.in_(generated_ids),
                    CurrentTransactionModel.id != row.source_transaction_id
                    if row.source_transaction_id is not None
                    else True,
                )
                .order_by(CurrentTransactionModel.date, CurrentTransactionModel.id)
            )
        ).all()
        transactions = [
            {
                "id": str(transaction.id),
                "journal_entry_id": str(transaction.journal_entry_id),
                "description": transaction.description,
                "date": transaction.date.isoformat(),
                "amount": str(transaction.amount),
                "currency": transaction.currency,
                "kind": (
                    "fee"
                    if transaction.source_type == "installment_fee"
                    else "adjustment"
                    if (transaction.external_ref or "").startswith(
                        "installment_adjustment:"
                    )
                    else "payment"
                ),
                "modified": predecessor is not None,
            }
            for transaction, predecessor in entries
        ]
        # Versions identify exactly the reviewed plan and posted revisions;
        # no schedule reconstruction or duplicate transaction contents needed.
        state = [
            str(ledger_id),
            str(row.id),
            row.edit_revision,
            row.installments_paid,
            row.status,
            [(item["id"], item["journal_entry_id"]) for item in transactions],
        ]
        fingerprint = hashlib.sha256(json.dumps(state).encode()).hexdigest()
        return {"snapshot": fingerprint, "transactions": transactions}

    async def create(self, command: InstallmentCommand) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            source_uuid = self._coerce_uuid(command.source_transaction_id)
            if source_uuid is not None:
                # All conversions of one purchase share its canonical aggregate lock.
                # Transaction revisions acquire this same lock before account locks.
                source = await session.scalar(
                    select(TransactionAggregateModel)
                    .where(
                        TransactionAggregateModel.ledger_id == ledger_id,
                        TransactionAggregateModel.id == source_uuid,
                    )
                    .with_for_update()
                )
                if source is None:
                    raise ValueError("Source transaction not found in ledger")
            existing = await session.scalar(
                select(InstallmentModel).where(
                    InstallmentModel.ledger_id == ledger_id,
                    InstallmentModel.idempotency_key == command.idempotency_key,
                )
            )
            if existing is not None:
                return (await self._project(session, ledger_id, [existing]))[0]
            if source_uuid is not None:
                converted = await session.scalar(
                    select(InstallmentModel.id).where(
                        InstallmentModel.ledger_id == ledger_id,
                        InstallmentModel.source_transaction_id == source_uuid,
                    )
                )
                if converted is not None:
                    raise ValueError(
                        "Source transaction already has an installment plan"
                    )
            account = await self._resolve_account_for_ledger(
                session=session,
                ledger_id=ledger_id,
                account_id=command.account_id,
                currency=command.currency,
            )
            category_uuid = await self._resolve_category_id_for_ledger(
                session=session,
                ledger_id=ledger_id,
                category_id=command.category_id,
            )
            source_uuid = await self._resolve_source_transaction_id_for_ledger(
                session=session,
                ledger_id=ledger_id,
                source_transaction_id=command.source_transaction_id,
                account_id=account.id,
                currency=command.currency,
                original_amount=command.contract.original_amount,
            )
            row = InstallmentModel(
                ledger_id=ledger_id,
                name=command.name,
                total_amount=command.contract.total_amount,
                original_amount=command.contract.original_amount,
                currency=command.currency,
                frequency=command.frequency,
                installments_total=command.installments_total,
                installments_paid=command.installments_paid,
                installment_amount=command.contract.installment_amount,
                fee_total=command.contract.fee_total,
                fee_per_period=command.contract.fee_per_period,
                amount_basis=command.amount_basis.value,
                input_amount=command.amount,
                fee_basis=command.fee_basis.value,
                fee_amount=command.fee_amount,
                contract_version=2,
                repair_reason=None,
                progress_basis=(
                    "historical_reported"
                    if command.installments_paid
                    else "posted_transactions"
                ),
                start_date=command.start_date,
                next_due_date=command.next_due_date,
                account_id=account.id,
                category_id=category_uuid,
                source_transaction_id=source_uuid,
                tags=normalize_transaction_tags_for_write(command.tags or []),
                status="active",
                auto_post=command.auto_post,
                exclude_from_budget=command.exclude_from_budget,
                exclude_from_ei=command.exclude_from_ei,
                notes=command.notes,
                idempotency_key=command.idempotency_key,
            )
            session.add(row)
            await session.flush()

            if command.create_adjustment_transaction:
                contra_account = await ensure_installment_adjustment_contra_account(
                    session,
                    user_account=account,
                )
                adjustment_payload = build_installment_adjustment_payload(
                    installment_id=str(row.id),
                    name=row.name,
                    total_amount=row.original_amount,
                    currency=row.currency,
                    card_account_id=str(account.id),
                    contra_account_id=str(contra_account.id),
                    posted_date=command.adjustment_date,
                )
                await self._get_transaction_module().create(
                    adjustment_payload,
                    session=session,
                    ledger_id=ledger_id,
                )

            first_payment_transaction_id = None
            first_payment_amount = None
            if command.first_payment_date is not None:
                result, allocation = await self._post_payment(
                    session=session,
                    ledger_id=ledger_id,
                    row=row,
                    account=account,
                    payment_number=1,
                    posted_on=command.first_payment_date,
                    transaction_module=self._get_transaction_module(),
                    fx_service=self._get_fx_service(),
                )
                first_payment_transaction_id = result["transaction"]["id"]
                first_payment_amount = allocation.total
                session.add(
                    InstallmentPaymentRequestModel(
                        ledger_id=ledger_id,
                        installment_id=row.id,
                        idempotency_key=f"{command.idempotency_key}:payment:1",
                        payment_number=1,
                        payment_date=command.first_payment_date,
                        transaction_id=self._coerce_uuid(first_payment_transaction_id),
                    )
                )
                row.installments_paid = 1
                if row.installments_total == 1:
                    row.status = "completed"
                    row.next_due_date = None
                else:
                    row.next_due_date = scheduled_due_date(
                        anchor_date=row.start_date,
                        frequency=row.frequency,
                        payment_number=2,
                    )
                await session.flush()

            payload = (await self._project(session, ledger_id, [row]))[0]
            if first_payment_transaction_id is not None:
                payload["transaction_id"] = first_payment_transaction_id
                payload["payment_date"] = command.first_payment_date.isoformat()
                payload["payment_amount"] = first_payment_amount
            return payload

    async def update(
        self,
        installment_id: str,
        preview: bool = False,
        **changes: Any,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(
                InstallmentModel,
                self._coerce_uuid(installment_id),
                with_for_update=not preview,
            )
            if row is None or row.ledger_id != ledger_id:
                return None

            editable_fields = {
                "name",
                "notes",
                "auto_post",
                "terms",
                "expected_revision",
                "expected_installments_paid",
            }
            immutable_changes = set(changes) - editable_fields
            if immutable_changes:
                raise ValueError(
                    "Financial installment terms are immutable after contract creation"
                )

            if (
                "expected_revision" in changes or changes.get("terms") is not None
            ) and (
                changes.get("expected_revision")
                != (getattr(row, "edit_revision", 0) or 0)
                or changes.get("expected_installments_paid") != row.installments_paid
            ):
                raise ValueError(
                    "This installment changed. Reload it and preview your changes again"
                )
            if changes.get("terms") is not None:
                proposed = await self._amend(session, ledger_id, row, changes)
                if preview:
                    return (
                        await self._project(
                            session,
                            ledger_id,
                            [SimpleNamespace(**{**vars(row), **proposed})],
                        )
                    )[0]
                for key, value in proposed.items():
                    setattr(row, key, value)
            elif preview:
                metadata = {
                    key: value
                    for key, value in changes.items()
                    if key in {"name", "notes", "auto_post"}
                }
                return (
                    await self._project(
                        session,
                        ledger_id,
                        [SimpleNamespace(**{**vars(row), **metadata})],
                    )
                )[0]

            if "name" in changes:
                name = str(changes["name"] or "").strip()
                if not name:
                    raise ValueError("name is required")
                row.name = name
            if "notes" in changes:
                row.notes = (
                    str(changes["notes"]).strip()
                    if changes["notes"] is not None
                    else None
                )
            if "auto_post" in changes:
                row.auto_post = bool(changes["auto_post"])

            row.edit_revision = (getattr(row, "edit_revision", 0) or 0) + 1
            await session.flush()
            return (await self._project(session, ledger_id, [row]))[0]

    async def _amend(self, session, ledger_id, row, changes: dict) -> dict:
        from vestry.application.services.installments import InstallmentCommand

        if row.status != "active":
            raise ValueError("Only active installment contracts can be revised")
        terms = dict(changes["terms"])
        if (
            terms.get("first_payment_date")
            or terms.get("installments_paid", 0) != row.installments_paid
        ):
            raise ValueError("Editing cannot create payments or change billed progress")
        if terms.get("source_transaction_id") != self._uuid_str(
            row.source_transaction_id
        ):
            raise ValueError("The original source transaction cannot be changed")
        command = InstallmentCommand.from_mapping(
            {
                **terms,
                "idempotency_key": "amendment-preview",
            }
        )
        if row.installments_paid and command.currency != row.currency:
            raise ValueError("Currency cannot change after a period has been billed")
        account = await self._resolve_account_for_ledger(
            session=session,
            ledger_id=ledger_id,
            account_id=command.account_id,
            currency=command.currency,
        )
        account_id = account.id
        category_id = await self._resolve_category_id_for_ledger(
            session=session, ledger_id=ledger_id, category_id=command.category_id
        )
        tags = normalize_transaction_tags_for_write(list(command.tags))
        schedule = amend_installment_schedule(
            previous=persisted_installment_schedule(vars(row)),
            paid=row.installments_paid,
            contract=command.contract,
            installments_total=command.installments_total,
            first_due_date=command.start_date,
            frequency=command.frequency,
            currency=command.currency,
            account_id=str(account_id),
            category_id=str(category_id) if category_id else None,
            tags=tags,
        )
        next_entry = schedule[row.installments_paid]
        return {
            "name": command.name,
            "total_amount": command.contract.total_amount,
            "original_amount": command.contract.original_amount,
            "currency": command.currency,
            "frequency": command.frequency,
            "installments_total": command.installments_total,
            "installment_amount": Decimal(next_entry["total"]),
            "fee_total": command.contract.fee_total,
            "fee_per_period": Decimal(next_entry["fee"]),
            "amount_basis": command.amount_basis.value,
            "input_amount": command.amount,
            "fee_basis": command.fee_basis.value,
            "fee_amount": command.fee_amount,
            "start_date": command.start_date,
            "next_due_date": date.fromisoformat(next_entry["due_date"]),
            "account_id": account_id,
            "category_id": category_id,
            "tags": tags,
            "auto_post": command.auto_post,
            "exclude_from_budget": command.exclude_from_budget,
            "exclude_from_ei": command.exclude_from_ei,
            "notes": command.notes,
            "schedule_snapshot": schedule,
            "contract_version": 3,
        }

    async def pay(
        self,
        installment_id: str,
        *,
        expected_payment_number: int,
        idempotency_key: str,
        payment_date: date | None = None,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            normalized_idempotency_key = idempotency_key.strip()
            if not 8 <= len(normalized_idempotency_key) <= 255:
                raise ValueError("idempotency_key must contain 8 to 255 characters")
            existing_request = await session.scalar(
                select(InstallmentPaymentRequestModel).where(
                    InstallmentPaymentRequestModel.ledger_id == ledger_id,
                    InstallmentPaymentRequestModel.idempotency_key
                    == normalized_idempotency_key,
                )
            )
            if existing_request is not None:
                if (
                    self._uuid_str(existing_request.installment_id) != installment_id
                    or existing_request.payment_number != expected_payment_number
                ):
                    raise ValueError(
                        "idempotency_key was already used for another "
                        "installment payment"
                    )
                row = await session.get(
                    InstallmentModel,
                    existing_request.installment_id,
                )
                if row is None or row.ledger_id != ledger_id:
                    return None
                allocation = self._payment_allocation(
                    row, existing_request.payment_number
                )
                payload = (await self._project(session, ledger_id, [row]))[0]
                payload["transaction_id"] = self._uuid_str(
                    existing_request.transaction_id
                )
                payload["payment_date"] = existing_request.payment_date.isoformat()
                payload["payment_amount"] = allocation.total
                payload["idempotent_replay"] = True
                return payload
            locked_rows = (
                (
                    await session.execute(
                        select(InstallmentModel)
                        .where(
                            InstallmentModel.id == self._coerce_uuid(installment_id),
                            InstallmentModel.ledger_id == ledger_id,
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            row = locked_rows[0] if locked_rows else None
            if row is None or row.ledger_id != ledger_id:
                return None
            if (
                row.status != "active"
                or row.installments_paid >= row.installments_total
            ):
                return None

            posted_on = payment_date or ledger_business_date()
            next_payment_number = row.installments_paid + 1
            if expected_payment_number != next_payment_number:
                raise ValueError(
                    "expected_payment_number does not match the next unpaid installment"
                )
            transaction_module = self._get_transaction_module()
            fx_service = self._get_fx_service()
            account = await session.get(AccountModel, row.account_id)
            if account is None or account.ledger_id != ledger_id:
                return None
            result, allocation = await self._post_payment(
                session=session,
                ledger_id=ledger_id,
                row=row,
                account=account,
                payment_number=next_payment_number,
                posted_on=posted_on,
                transaction_module=transaction_module,
                fx_service=fx_service,
            )
            session.add(
                InstallmentPaymentRequestModel(
                    ledger_id=ledger_id,
                    installment_id=row.id,
                    idempotency_key=normalized_idempotency_key,
                    payment_number=next_payment_number,
                    payment_date=posted_on,
                    transaction_id=self._coerce_uuid(result["transaction"]["id"]),
                )
            )

            row.installments_paid = min(
                row.installments_paid + 1, row.installments_total
            )

            if row.installments_paid >= row.installments_total:
                row.status = "completed"
                row.next_due_date = None
            else:
                scheduled_next_due = scheduled_due_date(
                    anchor_date=row.start_date,
                    frequency=row.frequency,
                    payment_number=row.installments_paid + 1,
                )
                row.next_due_date = scheduled_next_due

            await session.flush()
            payload = (await self._project(session, ledger_id, [row]))[0]
            payload["transaction_id"] = result["transaction"]["id"]
            payload["payment_date"] = posted_on.isoformat()
            payload["payment_amount"] = allocation.total
            payload["idempotent_replay"] = False
            return payload

    async def run_auto_post(self, as_of: date | None = None) -> dict[str, Any]:
        """Post due installment payments for all auto_post plans."""
        run_date = as_of or ledger_business_date()
        posted: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            transaction_module = self._get_transaction_module()
            fx_service = self._get_fx_service()
            due_rows = (
                (
                    await session.execute(
                        select(InstallmentModel)
                        .where(
                            InstallmentModel.ledger_id == ledger_id,
                            InstallmentModel.status == "active",
                            InstallmentModel.auto_post.is_(True),
                            InstallmentModel.next_due_date <= run_date,
                            InstallmentModel.installments_paid
                            < InstallmentModel.installments_total,
                        )
                        .order_by(InstallmentModel.next_due_date.asc())
                        .with_for_update(skip_locked=True)
                    )
                )
                .scalars()
                .all()
            )
            account_ids = {row.account_id for row in due_rows}
            accounts = (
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
                if account_ids
                else []
            )
            accounts_by_id = {account.id: account for account in accounts}

            for row in due_rows:
                row_posted: list[dict[str, Any]] = []
                try:
                    async with session.begin_nested():
                        if getattr(row, "schedule_snapshot", None) is not None:
                            persisted_installment_schedule(vars(row))
                        else:
                            validate_installment_contract(
                                installments_total=row.installments_total,
                                total_amount=row.total_amount,
                                original_amount=row.original_amount,
                                installment_amount=row.installment_amount,
                                fee_total=row.fee_total,
                                fee_per_period=row.fee_per_period,
                                currency=row.currency,
                            )
                        account = accounts_by_id.get(row.account_id)
                        if account is None:
                            raise ValueError("Installment account is unavailable")
                        while (
                            row.status == "active"
                            and row.next_due_date is not None
                            and row.next_due_date <= run_date
                            and row.installments_paid < row.installments_total
                        ):
                            posted_on = row.next_due_date
                            next_payment_number = row.installments_paid + 1
                            result, allocation = await self._post_payment(
                                session=session,
                                ledger_id=ledger_id,
                                row=row,
                                account=account,
                                payment_number=next_payment_number,
                                posted_on=posted_on,
                                transaction_module=transaction_module,
                                fx_service=fx_service,
                            )
                            session.add(
                                InstallmentPaymentRequestModel(
                                    ledger_id=ledger_id,
                                    installment_id=row.id,
                                    idempotency_key=(
                                        f"auto:installment:{self._uuid_str(row.id)}:"
                                        f"{next_payment_number}"
                                    ),
                                    payment_number=next_payment_number,
                                    payment_date=posted_on,
                                    transaction_id=self._coerce_uuid(
                                        result["transaction"]["id"]
                                    ),
                                )
                            )

                            row.installments_paid = next_payment_number
                            if row.installments_paid >= row.installments_total:
                                row.status = "completed"
                                row.next_due_date = None
                            else:
                                row.next_due_date = scheduled_due_date(
                                    anchor_date=row.start_date,
                                    frequency=row.frequency,
                                    payment_number=row.installments_paid + 1,
                                )

                            row_posted.append(
                                {
                                    "installment_id": self._uuid_str(row.id),
                                    "transaction_id": result["transaction"]["id"],
                                    "name": row.name,
                                    "amount": allocation.total,
                                    "currency": row.currency,
                                    "payment_number": next_payment_number,
                                    "posted_date": posted_on.isoformat(),
                                    "next_due_date": row.next_due_date.isoformat()
                                    if row.next_due_date
                                    else None,
                                    "status": row.status,
                                }
                            )
                            from vestry.notifications.outbox import (
                                enqueue_recurring_post,
                            )

                            enqueue_recurring_post(
                                session,
                                user_id=self._owner_user_id,
                                ledger_id=ledger_id,
                                category="installment",
                                item=row_posted[-1],
                            )
                except ValueError as exc:
                    failures.append(
                        {
                            "installment_id": self._uuid_str(row.id),
                            "name": row.name,
                            "code": "contract_invalid",
                            "message": str(exc),
                        }
                    )
                except Exception:
                    logger.exception(
                        "installment_auto_post_failed",
                        extra={"installment_id": self._uuid_str(row.id)},
                    )
                    failures.append(
                        {
                            "installment_id": self._uuid_str(row.id),
                            "name": row.name,
                            "code": "posting_failed",
                            "message": (
                                "Posting failed and no changes were committed "
                                "for this plan"
                            ),
                        }
                    )
                else:
                    posted.extend(row_posted)

            await session.flush()

        status = "available" if not failures else "partial" if posted else "unavailable"
        return {
            "as_of": run_date.isoformat(),
            "status": status,
            "posted_count": len(posted),
            "posted": posted,
            "failure_count": len(failures),
            "failures": failures,
        }

    async def _post_payment(
        self,
        *,
        session,
        ledger_id,
        row: InstallmentModel,
        account: AccountModel,
        payment_number: int,
        posted_on: date,
        transaction_module: LedgerTransactionModule,
        fx_service: LedgerFxService,
    ):
        allocation = self._payment_allocation(row, payment_number)
        settled_principal = None
        settled_fee = None
        executed_fx_rate = None
        if row.currency.upper() != account.currency.upper():
            executed_fx_rate = await fx_service.get_rate(
                row.currency,
                account.currency,
                as_of=posted_on,
                session=session,
                ledger_id=ledger_id,
            )
            settled_principal = await fx_service.convert_amount(
                allocation.principal,
                row.currency,
                account.currency,
                as_of=posted_on,
                session=session,
                ledger_id=ledger_id,
            )
            if allocation.fee > 0:
                settled_fee = await fx_service.convert_amount(
                    allocation.fee,
                    row.currency,
                    account.currency,
                    as_of=posted_on,
                    session=session,
                    ledger_id=ledger_id,
                )

        payload = build_installment_charge_payload(
            installment_id=str(row.id),
            name=row.name,
            payment_number=payment_number,
            installment_amount=allocation.principal,
            contract_currency=row.currency,
            settlement_account_id=self._uuid_str(account.id) or "",
            settlement_currency=account.currency,
            posted_date=posted_on,
            category_id=self._uuid_str(row.category_id),
            settled_amount=settled_principal,
            executed_fx_rate=executed_fx_rate,
            fx_rate_source="fx_rates" if executed_fx_rate is not None else None,
            tags=normalize_tags_for_api(row.tags),
            exclude_from_budget=row.exclude_from_budget,
            exclude_from_ei=row.exclude_from_ei,
        )
        result = await transaction_module.create(
            payload,
            session=session,
            ledger_id=ledger_id,
        )
        if allocation.fee > 0:
            fee_payload = build_installment_fee_payload(
                installment_id=str(row.id),
                name=row.name,
                payment_number=payment_number,
                fee_amount=allocation.fee,
                contract_currency=row.currency,
                settlement_account_id=self._uuid_str(account.id) or "",
                settlement_currency=account.currency,
                posted_date=posted_on,
                settled_amount=settled_fee,
                executed_fx_rate=executed_fx_rate,
                fx_rate_source="fx_rates" if executed_fx_rate is not None else None,
            )
            await transaction_module.create(
                fee_payload,
                session=session,
                ledger_id=ledger_id,
            )
        return result, allocation

    @staticmethod
    def _payment_allocation(row, payment_number: int) -> InstallmentPaymentAllocation:
        schedule = persisted_installment_schedule(vars(row))
        if not 1 <= payment_number <= len(schedule):
            raise ValueError("payment_number must be within the installment tenor")
        entry = schedule[payment_number - 1]
        return InstallmentPaymentAllocation(
            total=Decimal(entry["total"]),
            principal=Decimal(entry["principal"]),
            fee=Decimal(entry["fee"]),
        )

    async def _resolve_account_for_ledger(
        self,
        *,
        session,
        ledger_id,
        account_id: str,
        currency: str,
    ):
        account_uuid = self._coerce_uuid(account_id)
        if account_uuid is None:
            raise ValueError("account_id is required")
        account = await session.get(AccountModel, account_uuid)
        if account is None or account.ledger_id != ledger_id:
            raise ValueError("Account not found in ledger")
        if account.type not in {"liability", "credit_card"}:
            raise ValueError(
                "Installment account must be a liability or credit card account"
            )
        if account.currency.upper() != currency:
            raise ValueError(
                "Installment currency must match the settlement account currency"
            )
        return account

    async def _resolve_category_id_for_ledger(
        self,
        *,
        session,
        ledger_id,
        category_id: str | None,
    ):
        category_uuid = self._coerce_uuid(category_id)
        if category_uuid is None:
            return None
        category = await session.get(CategoryModel, category_uuid)
        if category is None or category.ledger_id != ledger_id:
            raise ValueError("Category not found in ledger")
        if category.type != "expense":
            raise ValueError("Installment category must be an expense category")
        return category_uuid

    async def _resolve_source_transaction_id_for_ledger(
        self,
        *,
        session,
        ledger_id,
        source_transaction_id: str | None,
        account_id,
        currency: str,
        original_amount: Decimal | None,
    ):
        transaction_uuid = self._coerce_uuid(source_transaction_id)
        if transaction_uuid is None:
            return None
        transaction = await session.get(CurrentTransactionModel, transaction_uuid)
        if transaction is None or transaction.ledger_id != ledger_id:
            raise ValueError("Source transaction not found in ledger")
        if transaction.account_id != account_id:
            raise ValueError(
                "Source transaction must belong to the installment account"
            )
        if transaction.type != "expense":
            raise ValueError("Source transaction must be an expense")
        if transaction.currency.upper() != currency.upper():
            raise ValueError(
                "Source transaction currency must match the installment currency"
            )
        if original_amount is not None and abs(
            Decimal(str(transaction.amount)) - original_amount
        ) > currency_quantum(currency):
            raise ValueError(
                "Source transaction amount must equal the installment principal"
            )
        return transaction_uuid

    async def _project(self, session, ledger_id, rows) -> list[dict[str, Any]]:
        """Read generated transaction links from the canonical journal in one batch."""
        payloads = {str(row.id): self._to_dict(row) for row in rows}
        if not payloads:
            return []
        for payload in payloads.values():
            payload.update(
                adjustment_transaction_id=None,
                first_payment_transaction_id=None,
                adjustment_date=None,
            )
        links = (
            await session.execute(
                select(
                    TransactionSourceIdentityModel.entity_id,
                    TransactionSourceIdentityModel.external_id,
                    CurrentTransactionModel.id,
                    CurrentTransactionModel.date,
                )
                .join(
                    CurrentTransactionModel,
                    CurrentTransactionModel.id
                    == TransactionSourceIdentityModel.transaction_id,
                )
                .where(
                    TransactionSourceIdentityModel.ledger_id == ledger_id,
                    CurrentTransactionModel.ledger_id == ledger_id,
                    TransactionSourceIdentityModel.provider == "installment",
                    TransactionSourceIdentityModel.entity_id.in_(payloads),
                    or_(
                        TransactionSourceIdentityModel.external_id.startswith(
                            "installment_adjustment:"
                        ),
                        TransactionSourceIdentityModel.external_id
                        == func.concat(
                            "installment:",
                            TransactionSourceIdentityModel.entity_id,
                            ":1",
                        ),
                    ),
                )
            )
        ).all()
        for plan_id, occurrence, transaction_id, posted_on in links:
            payload = payloads[plan_id]
            if occurrence.startswith(f"installment_adjustment:{plan_id}:"):
                payload["adjustment_transaction_id"] = str(transaction_id)
                payload["adjustment_date"] = posted_on.isoformat()
            elif occurrence == f"installment:{plan_id}:1":
                payload["first_payment_transaction_id"] = str(transaction_id)
        return list(payloads.values())

    def _to_dict(self, row: InstallmentModel) -> dict[str, Any]:
        schedule = (
            persisted_installment_schedule(vars(row))
            if row.status != "needs_repair"
            else []
        )
        final_payment_amount = (
            None if row.status == "needs_repair" else Decimal(schedule[-1]["total"])
        )
        paid_regular_periods = min(
            row.installments_paid,
            max(row.installments_total - 1, 0),
        )
        paid_amount = row.installment_amount * Decimal(paid_regular_periods)
        if (
            row.installments_paid >= row.installments_total
            and final_payment_amount is not None
        ):
            paid_amount += final_payment_amount
        if schedule:
            paid_amount = sum(
                (
                    Decimal(entry["total"])
                    for entry in schedule[: row.installments_paid]
                ),
                Decimal(0),
            )
        remaining_amount = max(row.total_amount - paid_amount, Decimal("0"))
        remaining_schedule = schedule[row.installments_paid :]
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "total_amount": row.total_amount,
            "original_amount": row.original_amount
            if row.original_amount is not None
            else None,
            "currency": row.currency,
            "frequency": row.frequency,
            "installments_total": row.installments_total,
            "installments_paid": row.installments_paid,
            "installment_amount": row.installment_amount,
            "fee_total": row.fee_total if row.fee_total else Decimal(0),
            "fee_per_period": row.fee_per_period if row.fee_per_period else Decimal(0),
            "amount_basis": row.amount_basis,
            "amount": row.input_amount,
            "input_amount": row.input_amount,
            "fee_basis": row.fee_basis,
            "fee_amount": row.fee_amount if row.fee_amount is not None else None,
            "contract_version": row.contract_version,
            "edit_revision": getattr(row, "edit_revision", 0) or 0,
            "schedule_snapshot": getattr(row, "schedule_snapshot", None),
            "schedule": [
                {
                    **entry,
                    "total": entry["total"],
                    "principal": entry["principal"],
                    "fee": entry["fee"],
                    "progress": "historical_reported"
                    if entry["sequence"] <= row.installments_paid
                    else "scheduled",
                }
                for entry in schedule
            ],
            "repair_reason": row.repair_reason,
            "progress_basis": getattr(
                row,
                "progress_basis",
                "historical_reported"
                if row.installments_paid > 0
                else "posted_transactions",
            ),
            "repayment_total": row.total_amount,
            "principal_total": row.original_amount
            if row.original_amount is not None
            else None,
            "regular_payment_amount": row.installment_amount,
            "final_payment_amount": (
                final_payment_amount if final_payment_amount is not None else None
            ),
            "paid_amount": paid_amount,
            "remaining_amount": remaining_amount,
            "installments_remaining": len(remaining_schedule) if schedule else None,
            "remaining_principal": (
                sum(
                    (Decimal(entry["principal"]) for entry in remaining_schedule),
                    Decimal(0),
                )
                if schedule
                else None
            ),
            "remaining_fee": (
                sum(
                    (Decimal(entry["fee"]) for entry in remaining_schedule),
                    Decimal(0),
                )
                if schedule
                else None
            ),
            "start_date": row.start_date.isoformat(),
            "next_due_date": row.next_due_date.isoformat()
            if row.next_due_date
            else None,
            "account_id": self._uuid_str(row.account_id),
            "category_id": self._uuid_str(row.category_id),
            "source_transaction_id": self._uuid_str(row.source_transaction_id),
            "tags": normalize_tags_for_api(row.tags),
            "status": row.status,
            "auto_post": row.auto_post,
            "exclude_from_budget": row.exclude_from_budget,
            "exclude_from_ei": row.exclude_from_ei,
            "notes": row.notes,
        }
