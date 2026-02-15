"""
Transaction repository backed by self-hosted ledger tables.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import aliased

from vestry.domain.entities import Transaction
from vestry.domain.entities.transaction import TransactionType
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, CategoryModel, LedgerModel, TransactionModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.base import LedgerRepositoryBase


class LedgerTransactionRepository(LedgerRepositoryBase):
    """Transaction CRUD + list operations."""

    def _is_all_ledgers(self) -> bool:
        """True when ledger_id is 'all' (query across all ledgers)."""
        return self._ledger_id == "all"

    async def get_all(self, limit: int = 500, max_pages: int = 20) -> list[Transaction]:
        total_limit = max(1, limit) * max(1, max_pages)
        async with session_scope() as session:
            stmt = select(TransactionModel).order_by(
                TransactionModel.date.desc(), TransactionModel.created_at.desc()
            ).limit(total_limit)
            if not self._is_all_ledgers():
                ledger_id = await self._resolve_ledger_id(session)
                stmt = stmt.where(TransactionModel.ledger_id == ledger_id)
            rows = (await session.execute(stmt)).scalars().all()
            return await self._map_many(session, rows)

    async def get_by_date_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[Transaction]:
        async with session_scope() as session:
            conditions = [
                TransactionModel.date >= start_date,
                TransactionModel.date <= end_date,
            ]
            if not self._is_all_ledgers():
                ledger_id = await self._resolve_ledger_id(session)
                conditions.insert(0, TransactionModel.ledger_id == ledger_id)
            stmt = (
                select(TransactionModel)
                .where(and_(*conditions))
                .order_by(TransactionModel.date.desc(), TransactionModel.created_at.desc())
            )
            rows = (await session.execute(stmt)).scalars().all()
            return await self._map_many(session, rows)

    async def get_page(
        self,
        page: int,
        limit: int = 50,
    ) -> tuple[list[Transaction], int]:
        safe_page = max(1, page)
        safe_limit = max(1, limit)
        offset = (safe_page - 1) * safe_limit

        async with session_scope() as session:
            count_stmt = select(func.count(TransactionModel.id))
            list_stmt = (
                select(TransactionModel)
                .order_by(TransactionModel.date.desc(), TransactionModel.created_at.desc())
                .offset(offset)
                .limit(safe_limit)
            )
            if not self._is_all_ledgers():
                ledger_id = await self._resolve_ledger_id(session)
                count_stmt = count_stmt.where(TransactionModel.ledger_id == ledger_id)
                list_stmt = list_stmt.where(TransactionModel.ledger_id == ledger_id)

            total = await session.scalar(count_stmt)
            rows = (await session.execute(list_stmt)).scalars().all()
            return await self._map_many(session, rows), int(total or 0)

    async def get_raw_page(self, page: int = 1, limit: int = 50) -> dict[str, Any]:
        transactions, total = await self.get_page(page=page, limit=limit)
        data = []
        for tx in transactions:
            data.append(
                {
                    "id": tx.id,
                    "attributes": {
                        "type": tx.transaction_type.value,
                        "date": tx.date.isoformat(),
                        "description": tx.description,
                        "transactions": [
                            {
                                "amount": str(tx.amount),
                                "currency_code": tx.currency,
                                "source_name": tx.source_account,
                                "destination_name": tx.destination_account,
                                "category_name": tx.category,
                                "tags": tx.tags,
                                "type": tx.transaction_type.value,
                                "date": tx.date.isoformat(),
                            }
                        ],
                    },
                }
            )
        return {
            "data": data,
            "meta": {
                "pagination": {
                    "current_page": max(1, page),
                    "per_page": max(1, limit),
                    "total": total,
                }
            },
        }

    async def create_transaction(
        self,
        transaction_type: str,
        amount: Decimal,
        description: str,
        tx_date: date,
        source_id: str | int | None,
        destination_id: str | int | None,
        category_name: str | None = None,
        tags: list[str] | None = None,
        notes: str | None = None,
    ) -> Transaction | None:
        normalized_type = self._normalize_type(transaction_type)
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            account_id, counter_account_id = self._resolve_accounts_for_create(
                normalized_type=normalized_type,
                source_id=source_id,
                destination_id=destination_id,
            )
            if account_id is None:
                return None

            account_row = await session.get(AccountModel, account_id)
            if account_row is None:
                return None

            category_id = await self._resolve_category_id(
                session=session,
                ledger_id=ledger_id,
                normalized_type=normalized_type,
                category_name=category_name,
            )

            tx = TransactionModel(
                ledger_id=ledger_id,
                account_id=account_id,
                counter_account_id=counter_account_id,
                category_id=category_id,
                amount=self._to_decimal(amount),
                currency=account_row.currency,
                type=normalized_type,
                date=self._to_date(tx_date),
                description=description or notes or "",
                tags=tags or [],
                external_ref=None,
            )
            session.add(tx)
            await session.flush()
            mapped = await self._map_one(session, tx)
            return mapped

    async def update_transaction(
        self,
        transaction_id: str,
        transaction_type: str | None = None,
        amount: Decimal | None = None,
        description: str | None = None,
        tx_date: date | None = None,
        source_id: str | int | None = None,
        destination_id: str | int | None = None,
        category_name: str | None = None,
        tags: list[str] | None = None,
    ) -> Transaction | None:
        async with session_scope() as session:
            tx = await session.get(TransactionModel, self._coerce_uuid(transaction_id))
            if tx is None:
                return None
            # Use the transaction's own ledger_id for subsequent operations
            # (category resolution, etc.) — the tx ID is already a unique identifier
            ledger_id = tx.ledger_id

            normalized_type = tx.type
            if transaction_type is not None:
                normalized_type = self._normalize_type(transaction_type)
                tx.type = normalized_type

            if amount is not None:
                tx.amount = self._to_decimal(amount)
            if description is not None:
                tx.description = description
            if tx_date is not None:
                tx.date = self._to_date(tx_date)
            if tags is not None:
                tx.tags = tags

            if source_id is not None or destination_id is not None:
                account_id, counter_account_id = self._resolve_accounts_for_create(
                    normalized_type=normalized_type,
                    source_id=source_id if source_id is not None else tx.account_id,
                    destination_id=destination_id if destination_id is not None else tx.counter_account_id,
                )
                if account_id is None:
                    return None
                tx.account_id = account_id
                tx.counter_account_id = counter_account_id

            if category_name is not None:
                tx.category_id = await self._resolve_category_id(
                    session=session,
                    ledger_id=ledger_id,
                    normalized_type=normalized_type,
                    category_name=category_name,
                )

            await session.flush()
            mapped = await self._map_one(session, tx)
            return mapped

    async def delete_transaction(self, transaction_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            tx = await session.get(TransactionModel, self._coerce_uuid(transaction_id))
            if tx is None or tx.ledger_id != ledger_id:
                return False
            await session.delete(tx)
            return True

    async def get_accounts_for_type(self, transaction_type: str) -> dict[str, list[dict[str, Any]]]:
        repo = LedgerAccountRepository(ledger_id=self._ledger_id)
        return await repo.get_accounts_for_type(transaction_type)

    async def get_all_ledgers(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            rows = (
                await session.execute(
                    select(LedgerModel).order_by(LedgerModel.name.asc())
                )
            ).scalars().all()
            return [
                {"id": self._uuid_str(l.id), "name": l.name, "base_currency": l.base_currency}
                for l in rows
            ]

    async def get_all_accounts(self) -> list[dict[str, Any]]:
        repo = LedgerAccountRepository(ledger_id=self._ledger_id)
        return await repo.get_all_accounts()

    async def get_categories(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                await session.execute(
                    select(CategoryModel)
                    .where(CategoryModel.ledger_id == ledger_id)
                    .order_by(CategoryModel.name.asc())
                )
            ).scalars().all()
            return [{"id": self._uuid_str(c.id), "name": c.name, "notes": c.notes} for c in rows]

    def _normalize_type(self, transaction_type: str) -> str:
        t = (transaction_type or "expense").lower()
        mapping = {
            "withdrawal": "expense",
            "deposit": "income",
            "transfer": "transfer",
            "expense": "expense",
            "income": "income",
        }
        return mapping.get(t, "expense")

    def _resolve_accounts_for_create(
        self,
        *,
        normalized_type: str,
        source_id: str | int | Any,
        destination_id: str | int | Any,
    ):
        source_uuid = self._coerce_uuid(source_id)
        destination_uuid = self._coerce_uuid(destination_id)
        if normalized_type == "transfer" and destination_uuid is not None:
            return source_uuid, destination_uuid
        # expense/income: only source required, no counter account
        if normalized_type == "income":
            return destination_uuid or source_uuid, None
        return source_uuid or destination_uuid, None

    async def _resolve_category_id(
        self,
        *,
        session,
        ledger_id,
        normalized_type: str,
        category_name: str | None,
    ):
        if not category_name:
            return None
        desired_type = "income" if normalized_type == "income" else "expense"
        existing = await session.scalar(
            select(CategoryModel).where(
                CategoryModel.ledger_id == ledger_id,
                CategoryModel.name == category_name,
                CategoryModel.type == desired_type,
            )
        )
        if existing is not None:
            return existing.id
        new_category = CategoryModel(
            ledger_id=ledger_id,
            name=category_name,
            type=desired_type,
        )
        session.add(new_category)
        await session.flush()
        return new_category.id

    async def _map_many(self, session, rows: list[TransactionModel]) -> list[Transaction]:
        out: list[Transaction] = []
        for row in rows:
            mapped = await self._map_one(session, row)
            out.append(mapped)
        return out

    async def _map_one(self, session, row: TransactionModel) -> Transaction:
        source_account_name = None
        destination_account_name = None
        category_name = None

        source = await session.get(AccountModel, row.account_id)
        if source is not None:
            source_account_name = source.name
        if row.counter_account_id is not None:
            destination = await session.get(AccountModel, row.counter_account_id)
            if destination is not None:
                destination_account_name = destination.name
        if row.category_id is not None:
            category = await session.get(CategoryModel, row.category_id)
            if category is not None:
                category_name = category.name

        tx_type = {
            "income": TransactionType.INCOME,
            "expense": TransactionType.EXPENSE,
            "transfer": TransactionType.TRANSFER,
            "investment": TransactionType.INVESTMENT,
        }.get(row.type, TransactionType.EXPENSE)

        return Transaction(
            id=self._uuid_str(row.id) or "",
            amount=self._to_decimal(row.amount),
            currency=row.currency,
            transaction_type=tx_type,
            date=row.date,
            description=row.description,
            ledger_id=self._uuid_str(row.ledger_id),
            category=category_name,
            source_account=source_account_name,
            destination_account=destination_account_name,
            source_type=source.type if source is not None else None,
            destination_type=destination.type if row.counter_account_id and destination_account_name else None,
            tags=row.tags or [],
            external_id=row.external_ref,
            created_at=row.created_at,
        )
