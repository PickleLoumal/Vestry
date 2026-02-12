"""
Ledger repository for multi-ledger CRUD operations.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from vestry.ledger.db import session_scope
from vestry.ledger.models import LedgerModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


class LedgerRepository(LedgerRepositoryBase):
    """CRUD operations for ledgers."""

    async def list_ledgers(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(LedgerModel).order_by(
                            LedgerModel.created_at.desc(),
                            LedgerModel.name.asc(),
                        )
                    )
                )
                .scalars()
                .all()
            )
            return [self._to_dict(row) for row in rows]

    async def get_ledger(self, ledger_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            row = await session.get(LedgerModel, self._coerce_uuid(ledger_id))
            if row is None:
                return None
            return self._to_dict(row)

    async def create_ledger(
        self,
        *,
        name: str,
        base_currency: str = "HKD",
    ) -> dict[str, Any]:
        async with session_scope() as session:
            row = LedgerModel(
                name=name,
                base_currency=base_currency.upper(),
            )
            session.add(row)
            await session.flush()
            return self._to_dict(row)

    async def update_ledger(
        self,
        ledger_id: str,
        *,
        name: str | None = None,
        base_currency: str | None = None,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            row = await session.get(LedgerModel, self._coerce_uuid(ledger_id))
            if row is None:
                return None
            if name is not None:
                row.name = name
            if base_currency is not None:
                row.base_currency = base_currency.upper()
            await session.flush()
            return self._to_dict(row)

    async def delete_ledger(self, ledger_id: str) -> bool:
        async with session_scope() as session:
            row = await session.get(LedgerModel, self._coerce_uuid(ledger_id))
            if row is None:
                return False
            total = await session.scalar(select(func.count(LedgerModel.id)))
            if int(total or 0) <= 1:
                return False
            await session.delete(row)
            return True

    def _to_dict(self, row: LedgerModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "base_currency": row.base_currency,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
