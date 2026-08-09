"""Canonical reporting-currency read for an exact Ledger identity."""

from __future__ import annotations

from sqlalchemy import select

from vestry.ledger.currencies import normalize_currency_code
from vestry.ledger.models import LedgerModel


async def load_reporting_currency(session, ledger_id) -> str:
    """Return the persisted ISO currency for ``ledger_id`` or fail closed."""

    currency = await session.scalar(
        select(LedgerModel.reporting_currency).where(LedgerModel.id == ledger_id)
    )
    if not currency:
        raise RuntimeError("canonical ledger reporting currency is missing")
    return normalize_currency_code(str(currency))


__all__ = ["load_reporting_currency"]
