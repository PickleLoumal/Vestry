"""
Installment repository for bank installment plans.
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from vestry.ledger.db import session_scope
from vestry.ledger.models import InstallmentModel, TransactionModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


class LedgerInstallmentRepository(LedgerRepositoryBase):
    """CRUD operations for installment schedules."""

    async def list(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                (
                    await session.execute(
                        select(InstallmentModel)
                        .where(InstallmentModel.ledger_id == ledger_id)
                        .order_by(InstallmentModel.next_due_date.asc().nulls_last())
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
        installments_total: int,
        installment_amount: Decimal,
        start_date: date,
        next_due_date: date | None,
        account_id: str,
        category_id: str | None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = InstallmentModel(
                ledger_id=ledger_id,
                name=name,
                total_amount=total_amount,
                currency=currency.upper(),
                installments_total=installments_total,
                installments_paid=0,
                installment_amount=installment_amount,
                start_date=start_date,
                next_due_date=next_due_date,
                account_id=self._coerce_uuid(account_id),
                category_id=self._coerce_uuid(category_id),
            )
            session.add(row)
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
            if row.installments_paid >= row.installments_total:
                return None

            posted_on = payment_date or date.today()
            next_payment_number = row.installments_paid + 1
            transaction = TransactionModel(
                ledger_id=ledger_id,
                account_id=row.account_id,
                counter_account_id=None,
                category_id=row.category_id,
                amount=row.installment_amount,
                currency=row.currency,
                type="expense",
                date=posted_on,
                description=(
                    f"Installment Payment: {row.name} "
                    f"({next_payment_number}/{row.installments_total})"
                ),
                tags=["installment"],
                external_ref=f"installment:{self._uuid_str(row.id)}:{next_payment_number}",
            )
            session.add(transaction)
            await session.flush()

            row.installments_paid = min(
                row.installments_paid + 1, row.installments_total
            )
            if next_due_date is not None:
                row.next_due_date = next_due_date
            elif row.installments_paid >= row.installments_total:
                row.next_due_date = None
            elif row.next_due_date is not None:
                row.next_due_date = self._add_months(row.next_due_date, 1)
            else:
                row.next_due_date = self._add_months(posted_on, 1)
            await session.flush()
            payload = self._to_dict(row)
            payload["transaction_id"] = self._uuid_str(transaction.id)
            payload["payment_date"] = posted_on.isoformat()
            return payload

    async def delete(self, installment_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(InstallmentModel, self._coerce_uuid(installment_id))
            if row is None or row.ledger_id != ledger_id:
                return False
            await session.delete(row)
            return True

    def _to_dict(self, row: InstallmentModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(row.id),
            "ledger_id": self._uuid_str(row.ledger_id),
            "name": row.name,
            "total_amount": float(row.total_amount),
            "currency": row.currency,
            "installments_total": row.installments_total,
            "installments_paid": row.installments_paid,
            "installment_amount": float(row.installment_amount),
            "start_date": row.start_date.isoformat(),
            "next_due_date": row.next_due_date.isoformat()
            if row.next_due_date
            else None,
            "account_id": self._uuid_str(row.account_id),
            "category_id": self._uuid_str(row.category_id),
        }

    def _add_months(self, current: date, months: int) -> date:
        month_index = current.month - 1 + months
        year = current.year + month_index // 12
        month = month_index % 12 + 1
        day = min(current.day, calendar.monthrange(year, month)[1])
        return date(year, month, day)
