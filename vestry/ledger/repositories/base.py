"""
Shared helpers for ledger repositories.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from vestry.config import settings
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.db import session_scope
from vestry.ledger.models import LedgerModel
from vestry.ledger.tenancy import get_ledger_owner_user_id, get_resolved_ledger


class AmbiguousLedgerStateError(RuntimeError):
    """Raised when an owner has more than one ledger in singleton runtime."""


class LedgerRepositoryBase:
    """Base class for the owner-scoped canonical Ledger runtime."""

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        owner_user_id: str | None = None,
    ) -> None:
        self._ledger_id = ledger_id
        self._owner_user_id = owner_user_id or get_ledger_owner_user_id()

    @staticmethod
    def _uuid_str(value: uuid.UUID | None) -> str | None:
        return str(value) if value else None

    @staticmethod
    def _to_decimal(value: Decimal | float | int | str | None) -> Decimal:
        if value is None:
            return Decimal("0")
        if isinstance(value, Decimal):
            return value
        return Decimal(str(value))

    @staticmethod
    def _to_date(value: date | str | None) -> date:
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            return date.fromisoformat(value)
        return ledger_business_date()

    def _coerce_uuid(self, value: str | uuid.UUID | None) -> uuid.UUID | None:
        if value is None:
            return None
        if isinstance(value, uuid.UUID):
            return value
        normalized = str(value).strip().lower()
        if not normalized:
            return None
        if normalized == "all":
            raise ValueError("'all' is not a ledger identity")
        return uuid.UUID(str(value))

    async def _existing_owner_ledgers(
        self,
        session: AsyncSession,
    ) -> list[LedgerModel]:
        """Return zero or one owner ledger and reject corrupt multiplicity."""

        query = (
            select(LedgerModel)
            .where(LedgerModel.owner_user_id == self._owner_user_id)
            .order_by(LedgerModel.created_at.asc(), LedgerModel.id.asc())
            .limit(2)
        )
        rows = list((await session.execute(query)).scalars().all())
        if len(rows) > 1:
            owner = self._owner_user_id or "<unowned>"
            raise AmbiguousLedgerStateError(
                f"Owner {owner!r} has multiple ledgers; canonical singleton "
                "resolution refused"
            )
        return rows

    async def _find_existing_ledger(
        self,
        session: AsyncSession,
        ledger_id: str | uuid.UUID | None = None,
    ) -> LedgerModel | None:
        """Resolve an existing exact canonical ledger without creating one."""

        explicit = self._coerce_uuid(ledger_id)
        if ledger_id is not None and explicit is None:
            raise ValueError("An explicit ledger identity must not be blank")
        rows = await self._existing_owner_ledgers(session)
        if not rows:
            return None
        row = rows[0]
        if explicit is not None and row.id != explicit:
            return None
        return row

    async def _resolve_ledger_id(self, session: AsyncSession) -> uuid.UUID:
        """
        Resolve the exact owner-scoped canonical ledger UUID.

        An explicit ID must match the owner's singleton. Without an explicit
        ID, zero ledgers creates the singleton and more than one fails closed.
        """
        explicit = self._coerce_uuid(self._ledger_id)
        if resolved := get_resolved_ledger(self._owner_user_id):
            if explicit is not None and explicit != resolved.ledger_id:
                raise ValueError("Ledger not found")
            return resolved.ledger_id
        existing = await self._find_existing_ledger(session, explicit)
        if existing is not None:
            return existing.id
        if explicit is not None:
            raise ValueError("Ledger not found")

        create_singleton = (
            pg_insert(LedgerModel)
            .values(
                name="Primary Ledger",
                reporting_currency=settings.default_reporting_currency,
                owner_user_id=self._owner_user_id,
            )
            .on_conflict_do_nothing(constraint="uq_ledgers_owner_user_id_singleton")
            .returning(LedgerModel.id)
        )
        created_id = await session.scalar(create_singleton)
        if created_id is not None:
            return created_id

        concurrent = await self._find_existing_ledger(session)
        if concurrent is None:
            raise RuntimeError("canonical ledger creation returned no ledger")
        return concurrent.id

    async def resolved_ledger_id(self) -> str:
        """Return the actor-scoped canonical ledger identity used by this adapter."""

        async with session_scope() as session:
            return str(await self._resolve_ledger_id(session))
