"""Repository Interface for the owner-scoped canonical Ledger singleton."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from vestry.ledger.currencies import normalize_currency_code
from vestry.ledger.db import session_scope
from vestry.ledger.models import LedgerModel
from vestry.ledger.reporting_context import load_reporting_currency
from vestry.ledger.repositories.base import LedgerRepositoryBase


class LedgerContextMismatchError(LookupError):
    """Raised when an explicitly selected ledger is absent or inaccessible."""


@dataclass(frozen=True, slots=True)
class LedgerReportingContext:
    """Exact existing ledger identity used to type user-supplied money."""

    ledger_id: str
    reporting_currency: str


class LedgerRepository(LedgerRepositoryBase):
    """Interface to the owner-scoped canonical Ledger singleton."""

    async def ensure_primary_ledger(self) -> UUID:
        """Ensure the owner-scoped canonical ledger exists."""
        async with session_scope() as session:
            return await self._resolve_ledger_id(session)

    async def get_reporting_currency(self) -> str:
        """Return the owner-scoped currency persisted by the Settings page."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            return await load_reporting_currency(session, ledger_id)

    async def find_existing_reporting_context(
        self,
    ) -> LedgerReportingContext | None:
        """Read one exact reporting context without fallback creation.

        An explicit ledger identity is authoritative: a missing or inaccessible
        selection fails instead of silently switching ledgers. Without an
        explicit selection, the owner's existing canonical ledger may be used;
        no ledger is created when none exists.
        """

        async with session_scope() as session:
            raw_ledger_id = str(self._ledger_id or "").strip()
            try:
                explicit = self._coerce_uuid(raw_ledger_id)
            except ValueError as exc:
                raise LedgerContextMismatchError(
                    f"Selected ledger {raw_ledger_id!r} is invalid"
                ) from exc
            row = await self._find_existing_ledger(session, explicit)
            if row is None and explicit is not None:
                raise LedgerContextMismatchError(
                    f"Selected ledger {raw_ledger_id!r} is unavailable"
                )
            if row is None:
                return None
            if not row.reporting_currency:
                raise RuntimeError("ledger reporting currency is missing")
            return LedgerReportingContext(
                ledger_id=str(row.id),
                reporting_currency=normalize_currency_code(row.reporting_currency),
            )

    async def list_ledgers(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            rows = await self._existing_owner_ledgers(session)
            return [self._to_dict(row) for row in rows]

    async def get_ledger(self, ledger_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            try:
                row = await self._find_existing_ledger(session, ledger_id)
            except ValueError:
                return None
            if row is None:
                return None
            return self._to_dict(row)

    async def update_ledger(
        self,
        ledger_id: str,
        *,
        name: str | None = None,
        reporting_currency: str | None = None,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            try:
                row = await self._find_existing_ledger(session, ledger_id)
            except ValueError:
                return None
            if row is None:
                return None
            if reporting_currency is not None:
                # Plan and legacy budget writers acquire this same row lock.
                # Refresh after locking: the owner lookup may predate a writer.
                row = await session.get(
                    LedgerModel, row.id, with_for_update=True, populate_existing=True
                )
                target = normalize_currency_code(reporting_currency)
                row.reporting_currency = target
            if name is not None:
                row.name = name
            await session.flush()
            return self._to_dict(row)

    def _to_dict(self, row: LedgerModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "reporting_currency": row.reporting_currency,
            "owner_user_id": row.owner_user_id,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }


__all__ = [
    "LedgerContextMismatchError",
    "LedgerReportingContext",
    "LedgerRepository",
]
