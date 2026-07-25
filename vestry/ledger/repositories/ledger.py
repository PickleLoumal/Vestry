"""
Ledger repository for ledger CRUD operations.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, select

from vestry.ledger.currencies import normalize_currency_code
from vestry.ledger.db import session_scope
from vestry.ledger.models import LedgerModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


class LedgerRepository(LedgerRepositoryBase):
    """CRUD operations for ledgers."""

    async def ensure_primary_ledger(self) -> UUID:
        """Ensure the owner-scoped canonical ledger exists."""
        async with session_scope() as session:
            return await self._resolve_ledger_id(session)

    async def get_reporting_currency(self) -> str:
        """Return the owner-scoped currency persisted by the Settings page."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            currency = await session.scalar(
                select(LedgerModel.reporting_currency).where(
                    LedgerModel.id == ledger_id
                )
            )
            if not currency:
                raise RuntimeError("canonical ledger reporting currency is missing")
            return normalize_currency_code(currency)

    async def list_ledgers(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            query = select(LedgerModel).order_by(
                LedgerModel.created_at.desc(),
                LedgerModel.name.asc(),
            )
            if self._owner_user_id:
                query = query.where(LedgerModel.owner_user_id == self._owner_user_id)
            rows = (await session.execute(query)).scalars().all()
            return [self._to_dict(row) for row in rows]

    async def get_ledger(self, ledger_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            row = await session.get(LedgerModel, self._coerce_uuid(ledger_id))
            if row is None or (
                self._owner_user_id and row.owner_user_id != self._owner_user_id
            ):
                return None
            return self._to_dict(row)

    async def create_ledger(
        self,
        *,
        name: str,
        reporting_currency: str,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            row = LedgerModel(
                name=name,
                reporting_currency=normalize_currency_code(reporting_currency),
                owner_user_id=self._owner_user_id,
            )
            session.add(row)
            await session.flush()
            return self._to_dict(row)

    async def update_ledger(
        self,
        ledger_id: str,
        *,
        name: str | None = None,
        reporting_currency: str | None = None,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            row = await session.get(LedgerModel, self._coerce_uuid(ledger_id))
            if row is None or (
                self._owner_user_id and row.owner_user_id != self._owner_user_id
            ):
                return None
            if name is not None:
                row.name = name
            if reporting_currency is not None:
                row.reporting_currency = normalize_currency_code(reporting_currency)
            await session.flush()
            return self._to_dict(row)

    async def delete_ledger(self, ledger_id: str) -> bool:
        async with session_scope() as session:
            row = await session.get(LedgerModel, self._coerce_uuid(ledger_id))
            if row is None or (
                self._owner_user_id and row.owner_user_id != self._owner_user_id
            ):
                return False
            total_query = select(func.count(LedgerModel.id))
            if self._owner_user_id:
                total_query = total_query.where(
                    LedgerModel.owner_user_id == self._owner_user_id
                )
            total = await session.scalar(total_query)
            if int(total or 0) <= 1:
                return False
            await session.delete(row)
            return True

    def _to_dict(self, row: LedgerModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "reporting_currency": row.reporting_currency,
            "owner_user_id": row.owner_user_id,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
