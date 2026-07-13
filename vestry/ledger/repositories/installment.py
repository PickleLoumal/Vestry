"""
Installment repository for bank installment plans (IPP / statement installments).
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from vestry.application.services.installment_policy import (
    derive_fee_inputs,
    normalize_frequency,
    validate_installment_tenor,
)
from vestry.application.services.recurring_journal import (
    build_installment_charge_payload,
    build_installment_creation_adjustment_payload,
)
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    InstallmentModel,
    TransactionModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.tag_query import (
    normalize_tags_for_api,
    normalize_transaction_tags_for_write,
)


class LedgerInstallmentRepository(LedgerRepositoryBase):
    """CRUD operations for installment schedules."""

    def _get_write_service(self) -> TransactionWriteService:
        return TransactionWriteService(
            self._ledger_id,
            owner_user_id=self._owner_user_id,
        )

    def _get_fx_service(self) -> LedgerFxService:
        return LedgerFxService(self._ledger_id)

    async def list(self, active_only: bool = False) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(InstallmentModel).where(
                InstallmentModel.ledger_id == ledger_id
            )
            if active_only:
                stmt = stmt.where(InstallmentModel.status == "active")
            rows = (
                (
                    await session.execute(
                        stmt.order_by(InstallmentModel.next_due_date.asc().nulls_last())
                    )
                )
                .scalars()
                .all()
            )
            return [self._to_dict(row) for row in rows]

    async def get_by_id(self, installment_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(InstallmentModel, self._coerce_uuid(installment_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            return self._to_dict(row)

    async def create(
        self,
        *,
        name: str,
        total_amount: Decimal,
        currency: str,
        frequency: str = "monthly",
        installments_total: int,
        installments_paid: int = 0,
        installment_amount: Decimal,
        start_date: date,
        next_due_date: date | None,
        account_id: str,
        category_id: str | None,
        original_amount: Decimal | None = None,
        fee_total: Decimal | None = None,
        fee_per_period: Decimal | None = None,
        source_transaction_id: str | None = None,
        tags: list[str] | None = None,
        auto_post: bool = False,
        exclude_from_budget: bool = False,
        exclude_from_ei: bool = False,
        notes: str | None = None,
        onboarding_idempotency_key: str | None = None,
        create_adjustment_transaction: bool = True,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            if onboarding_idempotency_key:
                existing = await session.scalar(
                    select(InstallmentModel).where(
                        InstallmentModel.ledger_id == ledger_id,
                        InstallmentModel.onboarding_idempotency_key
                        == onboarding_idempotency_key,
                    )
                )
                if existing is not None:
                    return self._to_dict(existing)
            validated_tenor = validate_installment_tenor(installments_total)
            validated_paid = int(installments_paid)
            if validated_paid < 0 or validated_paid >= validated_tenor:
                raise ValueError(
                    "installments_paid must be between 0 and installments_total - 1"
                )
            normalized_frequency = normalize_frequency(frequency)
            derived_fee_total, derived_fee_per_period = derive_fee_inputs(
                installments_total=validated_tenor,
                fee_total=fee_total,
                fee_per_period=fee_per_period,
            )
            account_uuid = await self._resolve_account_id_for_ledger(
                session=session,
                ledger_id=ledger_id,
                account_id=account_id,
            )
            category_uuid = await self._resolve_category_id_for_ledger(
                session=session,
                ledger_id=ledger_id,
                category_id=category_id,
            )
            source_uuid = await self._resolve_source_transaction_id_for_ledger(
                session=session,
                ledger_id=ledger_id,
                source_transaction_id=source_transaction_id,
            )
            row = InstallmentModel(
                ledger_id=ledger_id,
                name=name,
                total_amount=total_amount,
                original_amount=original_amount,
                currency=currency.upper(),
                frequency=normalized_frequency,
                installments_total=validated_tenor,
                installments_paid=validated_paid,
                installment_amount=installment_amount,
                fee_total=derived_fee_total,
                fee_per_period=derived_fee_per_period,
                start_date=start_date,
                next_due_date=next_due_date,
                account_id=account_uuid,
                category_id=category_uuid,
                source_transaction_id=source_uuid,
                tags=normalize_transaction_tags_for_write(tags or []),
                status="active",
                auto_post=auto_post,
                exclude_from_budget=exclude_from_budget,
                exclude_from_ei=exclude_from_ei,
                notes=notes,
                onboarding_idempotency_key=onboarding_idempotency_key,
            )
            session.add(row)
            await session.flush()
            account = await session.get(AccountModel, account_uuid)
            if account is None or account.ledger_id != ledger_id:
                raise ValueError("Account not found in ledger")

            payload = self._to_dict(row)
            if create_adjustment_transaction:
                adjustment_payload = build_installment_creation_adjustment_payload(
                    installment_id=self._uuid_str(row.id) or "",
                    name=row.name,
                    total_amount=row.total_amount,
                    currency=row.currency,
                    card_account_id=self._uuid_str(account.id) or account_id,
                    posted_date=row.start_date,
                )
                adjustment_result = await self._get_write_service().create_transaction(
                    adjustment_payload,
                    session=session,
                    ledger_id=ledger_id,
                )
                payload["adjustment_transaction_id"] = adjustment_result["transaction"][
                    "id"
                ]
            else:
                payload["adjustment_transaction_id"] = None
            return payload

    async def update(
        self,
        installment_id: str,
        **changes: Any,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(InstallmentModel, self._coerce_uuid(installment_id))
            if row is None or row.ledger_id != ledger_id:
                return None

            allowed_str = {"name", "currency", "frequency", "status", "notes"}
            allowed_decimal = {
                "total_amount", "original_amount", "installment_amount",
                "fee_total", "fee_per_period",
            }
            allowed_int = {"installments_total"}
            allowed_bool = {"auto_post", "exclude_from_budget", "exclude_from_ei"}
            allowed_date = {"start_date", "next_due_date"}
            allowed_uuid = {"account_id", "category_id", "source_transaction_id"}

            for key, value in changes.items():
                if value is None and key not in {"notes", "next_due_date", "category_id", "source_transaction_id"}:
                    continue
                if key in allowed_str:
                    if key == "currency":
                        setattr(row, key, str(value).upper())
                    elif key == "frequency":
                        setattr(row, key, normalize_frequency(value))
                    else:
                        setattr(row, key, value)
                elif key in allowed_decimal and value is not None:
                    setattr(row, key, Decimal(str(value)))
                elif key in allowed_int and value is not None:
                    setattr(row, key, validate_installment_tenor(int(value)))
                elif key in allowed_bool and value is not None:
                    setattr(row, key, bool(value))
                elif key in allowed_date:
                    setattr(row, key, value)
                elif key in allowed_uuid:
                    if key == "account_id":
                        value = await self._resolve_account_id_for_ledger(
                            session=session,
                            ledger_id=ledger_id,
                            account_id=value,
                        )
                    elif key == "category_id":
                        value = await self._resolve_category_id_for_ledger(
                            session=session,
                            ledger_id=ledger_id,
                            category_id=value,
                        )
                    elif key == "source_transaction_id":
                        value = await self._resolve_source_transaction_id_for_ledger(
                            session=session,
                            ledger_id=ledger_id,
                            source_transaction_id=value,
                        )
                    setattr(row, key, value)
                elif key == "tags":
                    raw_tags = value if isinstance(value, list) else []
                    setattr(row, key, normalize_transaction_tags_for_write(raw_tags))

            if "fee_total" in changes or "fee_per_period" in changes or "installments_total" in changes:
                derived_fee_total, derived_fee_per_period = derive_fee_inputs(
                    installments_total=row.installments_total,
                    fee_total=row.fee_total,
                    fee_per_period=(
                        None if "fee_total" in changes and changes.get("fee_total") is not None else row.fee_per_period
                    ),
                )
                row.fee_total = derived_fee_total
                row.fee_per_period = derived_fee_per_period

            await session.flush()
            return self._to_dict(row)

    async def pay(
        self,
        installment_id: str,
        payment_date: date | None = None,
        next_due_date: date | None = None,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(InstallmentModel, self._coerce_uuid(installment_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            if row.status != "active" or row.installments_paid >= row.installments_total:
                return None

            posted_on = payment_date or date.today()
            next_payment_number = row.installments_paid + 1
            write_service = self._get_write_service()
            fx_service = self._get_fx_service()
            account = await session.get(AccountModel, row.account_id)
            if account is None or account.ledger_id != ledger_id:
                return None
            settled_amount = None
            executed_fx_rate = None
            if row.currency.upper() != account.currency.upper():
                executed_fx_rate = await fx_service.get_rate(
                    row.currency,
                    account.currency,
                    as_of=posted_on,
                    session=session,
                    ledger_id=ledger_id,
                )
                settled_amount = await fx_service.convert_amount(
                    row.installment_amount,
                    row.currency,
                    account.currency,
                    as_of=posted_on,
                    session=session,
                    ledger_id=ledger_id,
                )

            payload = build_installment_charge_payload(
                installment_id=self._uuid_str(row.id) or "",
                name=row.name,
                payment_number=next_payment_number,
                installments_total=row.installments_total,
                installment_amount=row.installment_amount,
                contract_currency=row.currency,
                settlement_account_id=self._uuid_str(account.id) or "",
                settlement_currency=account.currency,
                posted_date=posted_on,
                category_id=self._uuid_str(row.category_id),
                settled_amount=settled_amount,
                executed_fx_rate=executed_fx_rate,
                fx_rate_source="fx_rates" if executed_fx_rate is not None else None,
                tags=normalize_tags_for_api(row.tags),
                exclude_from_budget=row.exclude_from_budget,
                exclude_from_ei=row.exclude_from_ei,
            )
            result = await write_service.create_transaction(
                payload,
                session=session,
                ledger_id=ledger_id,
            )

            row.installments_paid = min(
                row.installments_paid + 1, row.installments_total
            )

            if row.installments_paid >= row.installments_total:
                row.status = "completed"
                row.next_due_date = None
            elif next_due_date is not None:
                row.next_due_date = next_due_date
            elif row.next_due_date is not None:
                row.next_due_date = self._advance_due_date(row.next_due_date, row.frequency)
            else:
                row.next_due_date = self._advance_due_date(posted_on, row.frequency)

            await session.flush()
            payload = self._to_dict(row)
            payload["transaction_id"] = result["transaction"]["id"]
            payload["payment_date"] = posted_on.isoformat()
            return payload

    async def run_auto_post(self, as_of: date | None = None) -> dict[str, Any]:
        """Post due installment payments for all auto_post plans."""
        run_date = as_of or date.today()
        posted: list[dict[str, Any]] = []

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            write_service = self._get_write_service()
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
                            InstallmentModel.installments_paid < InstallmentModel.installments_total,
                        )
                        .order_by(InstallmentModel.next_due_date.asc())
                    )
                )
                .scalars()
                .all()
            )

            for row in due_rows:
                posted_on = row.next_due_date or run_date
                next_payment_number = row.installments_paid + 1
                account = await session.get(AccountModel, row.account_id)
                if account is None:
                    continue
                settled_amount = None
                executed_fx_rate = None
                if row.currency.upper() != account.currency.upper():
                    executed_fx_rate = await fx_service.get_rate(
                        row.currency,
                        account.currency,
                        as_of=posted_on,
                        session=session,
                        ledger_id=ledger_id,
                    )
                    settled_amount = await fx_service.convert_amount(
                        row.installment_amount,
                        row.currency,
                        account.currency,
                        as_of=posted_on,
                        session=session,
                        ledger_id=ledger_id,
                    )

                payload = build_installment_charge_payload(
                    installment_id=self._uuid_str(row.id) or "",
                    name=row.name,
                    payment_number=next_payment_number,
                    installments_total=row.installments_total,
                    installment_amount=row.installment_amount,
                    contract_currency=row.currency,
                    settlement_account_id=self._uuid_str(account.id) or "",
                    settlement_currency=account.currency,
                    posted_date=posted_on,
                    category_id=self._uuid_str(row.category_id),
                    settled_amount=settled_amount,
                    executed_fx_rate=executed_fx_rate,
                    fx_rate_source="fx_rates" if executed_fx_rate is not None else None,
                    tags=normalize_tags_for_api(row.tags),
                    exclude_from_budget=row.exclude_from_budget,
                    exclude_from_ei=row.exclude_from_ei,
                )
                result = await write_service.create_transaction(
                    payload,
                    session=session,
                    ledger_id=ledger_id,
                )

                row.installments_paid = next_payment_number
                if row.installments_paid >= row.installments_total:
                    row.status = "completed"
                    row.next_due_date = None
                else:
                    row.next_due_date = self._advance_due_date(posted_on, row.frequency)

                posted.append({
                    "installment_id": self._uuid_str(row.id),
                    "transaction_id": result["transaction"]["id"],
                    "name": row.name,
                    "amount": float(row.installment_amount),
                    "currency": row.currency,
                    "payment_number": next_payment_number,
                    "posted_date": posted_on.isoformat(),
                    "next_due_date": row.next_due_date.isoformat() if row.next_due_date else None,
                    "status": row.status,
                })

        return {
            "as_of": run_date.isoformat(),
            "posted_count": len(posted),
            "posted": posted,
        }

    async def delete(self, installment_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(InstallmentModel, self._coerce_uuid(installment_id))
            if row is None or row.ledger_id != ledger_id:
                return False
            await session.delete(row)
            return True

    async def _resolve_account_id_for_ledger(
        self,
        *,
        session,
        ledger_id,
        account_id: str,
    ):
        account_uuid = self._coerce_uuid(account_id)
        if account_uuid is None:
            raise ValueError("account_id is required")
        account = await session.get(AccountModel, account_uuid)
        if account is None or account.ledger_id != ledger_id:
            raise ValueError("Account not found in ledger")
        return account_uuid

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
        return category_uuid

    async def _resolve_source_transaction_id_for_ledger(
        self,
        *,
        session,
        ledger_id,
        source_transaction_id: str | None,
    ):
        transaction_uuid = self._coerce_uuid(source_transaction_id)
        if transaction_uuid is None:
            return None
        transaction = await session.get(TransactionModel, transaction_uuid)
        if transaction is None or transaction.ledger_id != ledger_id:
            raise ValueError("Source transaction not found in ledger")
        return transaction_uuid

    def _to_dict(self, row: InstallmentModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "total_amount": float(row.total_amount),
            "original_amount": float(row.original_amount) if row.original_amount is not None else None,
            "currency": row.currency,
            "frequency": row.frequency,
            "installments_total": row.installments_total,
            "installments_paid": row.installments_paid,
            "installment_amount": float(row.installment_amount),
            "fee_total": float(row.fee_total) if row.fee_total else 0.0,
            "fee_per_period": float(row.fee_per_period) if row.fee_per_period else 0.0,
            "start_date": row.start_date.isoformat(),
            "next_due_date": row.next_due_date.isoformat() if row.next_due_date else None,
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

    def _advance_due_date(self, current: date, frequency: str) -> date:
        normalized = self._normalize_frequency(frequency)
        if normalized == "weekly":
            return date.fromordinal(current.toordinal() + 7)
        if normalized == "yearly":
            return self._add_months(current, 12)
        return self._add_months(current, 1)

    def _normalize_frequency(self, frequency: str | None) -> str:
        return normalize_frequency(frequency)

    def _add_months(self, current: date, months: int) -> date:
        month_index = current.month - 1 + months
        year = current.year + month_index // 12
        month = month_index % 12 + 1
        day = min(current.day, calendar.monthrange(year, month)[1])
        return date(year, month, day)
