"""
Piggy bank repository for self-hosted ledger.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select

from vestry.domain.entities import PiggyBank, PiggyBankEvent
from vestry.application.services.journal import validate_piggy_bank_target_currency
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, PiggyBankEventModel, PiggyBankModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


class LedgerPiggyBankRepository(LedgerRepositoryBase):
    """Implements IPiggyBankRepository on PostgreSQL ledger."""

    async def get_all(self) -> list[PiggyBank]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                await session.execute(
                    select(PiggyBankModel)
                    .where(PiggyBankModel.ledger_id == ledger_id)
                    .order_by(PiggyBankModel.created_at.desc())
                )
            ).scalars().all()
            return [await self._map_piggy_bank(session, row) for row in rows]

    async def get_by_id(self, piggy_bank_id: str) -> PiggyBank | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            return await self._map_piggy_bank(session, row)

    async def get_by_account(self, account_id: str) -> list[PiggyBank]:
        account_uuid = self._coerce_uuid(account_id)
        if account_uuid is None:
            return []
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                await session.execute(
                    select(PiggyBankModel)
                    .where(
                        PiggyBankModel.ledger_id == ledger_id,
                        PiggyBankModel.account_id == account_uuid,
                    )
                    .order_by(PiggyBankModel.created_at.desc())
                )
            ).scalars().all()
            return [await self._map_piggy_bank(session, row) for row in rows]

    async def create(
        self,
        name: str,
        account_id: str,
        target_amount: Decimal | None = None,
        target_currency: str | None = None,
        current_amount: Decimal | None = None,
        start_date: date | None = None,
        target_date: date | None = None,
        notes: str | None = None,
        object_group_title: str | None = None,
    ) -> PiggyBank | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            account_uuid = self._coerce_uuid(account_id)
            if account_uuid is None:
                return None

            account = await session.get(AccountModel, account_uuid)
            if account is None or account.ledger_id != ledger_id:
                return None
            normalized_target_currency = (target_currency or account.currency).upper()
            validate_piggy_bank_target_currency(
                funding_account_currency=account.currency,
                target_currency=normalized_target_currency,
            )

            row = PiggyBankModel(
                ledger_id=ledger_id,
                account_id=account.id,
                name=name,
                target_amount=target_amount,
                current_amount=current_amount or Decimal("0"),
                currency=account.currency,
                target_currency=normalized_target_currency,
                start_date=start_date,
                target_date=target_date,
                notes=notes,
                active=True,
            )
            session.add(row)
            await session.flush()
            return await self._map_piggy_bank(session, row, object_group_title=object_group_title)

    async def update(
        self,
        piggy_bank_id: str,
        name: str | None = None,
        target_amount: Decimal | None = None,
        target_currency: str | None = None,
        current_amount: Decimal | None = None,
        start_date: date | None = None,
        target_date: date | None = None,
        notes: str | None = None,
        active: bool | None = None,
        object_group_title: str | None = None,
    ) -> PiggyBank | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return None

            account = await session.get(AccountModel, row.account_id)
            if account is None:
                return None
            if name is not None:
                row.name = name
            if target_amount is not None:
                row.target_amount = target_amount
            if target_currency is not None:
                normalized_target_currency = target_currency.upper()
                validate_piggy_bank_target_currency(
                    funding_account_currency=account.currency,
                    target_currency=normalized_target_currency,
                )
                row.target_currency = normalized_target_currency
            if current_amount is not None:
                row.current_amount = current_amount
            if start_date is not None:
                row.start_date = start_date
            if target_date is not None:
                row.target_date = target_date
            if notes is not None:
                row.notes = notes
            if active is not None:
                row.active = active

            await session.flush()
            return await self._map_piggy_bank(session, row, object_group_title=object_group_title)

    async def delete(self, piggy_bank_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return False
            await session.delete(row)
            return True

    async def add_money(
        self,
        piggy_bank_id: str,
        amount: Decimal,
    ) -> PiggyBank | None:
        if amount <= 0:
            return None
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            row.current_amount = (row.current_amount or Decimal("0")) + amount
            session.add(
                PiggyBankEventModel(
                    piggy_bank_id=row.id,
                    amount=amount,
                    currency=row.target_currency or row.currency,
                    event_date=date.today(),
                )
            )
            await session.flush()
            return await self._map_piggy_bank(session, row)

    async def remove_money(
        self,
        piggy_bank_id: str,
        amount: Decimal,
    ) -> PiggyBank | None:
        if amount <= 0:
            return None
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            row.current_amount = max(Decimal("0"), (row.current_amount or Decimal("0")) - amount)
            session.add(
                PiggyBankEventModel(
                    piggy_bank_id=row.id,
                    amount=-amount,
                    currency=row.target_currency or row.currency,
                    event_date=date.today(),
                )
            )
            await session.flush()
            return await self._map_piggy_bank(session, row)

    async def get_events(self, piggy_bank_id: str) -> list[PiggyBankEvent]:
        async with session_scope() as session:
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None:
                return []
            events = (
                await session.execute(
                    select(PiggyBankEventModel)
                    .where(PiggyBankEventModel.piggy_bank_id == row.id)
                    .order_by(PiggyBankEventModel.event_date.desc(), PiggyBankEventModel.created_at.desc())
                )
            ).scalars().all()
            return [
                PiggyBankEvent(
                    id=self._uuid_str(event.id) or "",
                    amount=event.amount,
                    currency=event.currency,
                    date=event.event_date,
                    piggy_bank_id=self._uuid_str(row.id) or "",
                    piggy_bank_name=row.name,
                    transaction_journal_id=event.transaction_journal_id,
                    created_at=event.created_at,
                )
                for event in events
            ]

    async def _map_piggy_bank(
        self,
        session,
        row: PiggyBankModel,
        *,
        object_group_title: str | None = None,
    ) -> PiggyBank:
        account = await session.get(AccountModel, row.account_id)
        account_name = account.name if account is not None else ""
        current_amount = row.current_amount or Decimal("0")
        target_amount = row.target_amount
        percentage = None
        left_to_save = None
        if target_amount and target_amount > 0:
            percentage = float((current_amount / target_amount) * Decimal("100"))
            left_to_save = max(Decimal("0"), target_amount - current_amount)
        return PiggyBank(
            id=self._uuid_str(row.id) or "",
            name=row.name,
            account_id=self._uuid_str(row.account_id) or "",
            account_name=account_name,
            currency_code=row.currency,
            target_currency=row.target_currency,
            current_amount=current_amount,
            target_amount=target_amount,
            percentage=percentage,
            left_to_save=left_to_save,
            save_per_month=None,
            start_date=row.start_date,
            target_date=row.target_date,
            notes=row.notes,
            active=row.active,
            order=0,
            object_group_id=None,
            object_group_title=object_group_title,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
