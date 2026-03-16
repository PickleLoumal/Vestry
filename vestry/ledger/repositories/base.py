"""
Shared helpers for ledger repositories.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vestry.config import settings
from vestry.ledger.models import LedgerModel


class LedgerRepositoryBase:
    """Base class with shared ledger resolution helpers."""

    def __init__(self, ledger_id: str | None = None) -> None:
        # Kept for backward compatibility in callers; most flows now use
        # canonical single-ledger resolution.
        self._ledger_id = ledger_id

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
        return date.today()

    def _coerce_uuid(self, value: str | uuid.UUID | None) -> uuid.UUID | None:
        if value is None:
            return None
        if isinstance(value, uuid.UUID):
            return value
        normalized = str(value).strip().lower()
        if normalized in {"", "all"}:
            return None
        return uuid.UUID(str(value))

    async def _resolve_ledger_id(self, session: AsyncSession) -> uuid.UUID:
        """
        Resolve canonical ledger UUID.

        - Uses explicitly configured repository ledger_id only when it exists.
        - Falls back to the first existing ledger (canonical singleton).
        - Auto-creates a default ledger when none exists.
        """
        explicit = self._coerce_uuid(self._ledger_id)
        if explicit is not None:
            explicit_exists = await session.scalar(
                select(LedgerModel.id).where(LedgerModel.id == explicit)
            )
            if explicit_exists is not None:
                return explicit

        existing = await session.scalar(
            select(LedgerModel).order_by(LedgerModel.created_at.asc()).limit(1)
        )
        if existing is not None:
            return existing.id

        default_ledger = LedgerModel(
            name="Primary Ledger",
            base_currency=settings.default_base_currency,
        )
        session.add(default_ledger)
        await session.flush()
        return default_ledger.id
