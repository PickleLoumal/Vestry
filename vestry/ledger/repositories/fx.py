"""
Unified FX lookup and conversion helpers backed by FxRateModel.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vestry.ledger.db import session_scope
from vestry.ledger.models import FxRateModel, LedgerModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


def resolve_rate_from_snapshot(
    *,
    from_currency: str,
    to_currency: str,
    ledger_base_currency: str,
    rate_snapshot: dict[tuple[str, str], Decimal],
) -> Decimal:
    return _resolve_rate(
        from_currency=from_currency.upper(),
        to_currency=to_currency.upper(),
        ledger_base_currency=ledger_base_currency.upper(),
        rate_snapshot=rate_snapshot,
        visited=set(),
        allow_alternatives=True,
    )


def _resolve_rate(
    *,
    from_currency: str,
    to_currency: str,
    ledger_base_currency: str,
    rate_snapshot: dict[tuple[str, str], Decimal],
    visited: set[str],
    allow_alternatives: bool,
) -> Decimal:
    normalized_from = from_currency.upper()
    normalized_to = to_currency.upper()
    normalized_base = ledger_base_currency.upper()
    if normalized_from == normalized_to:
        return Decimal("1")

    direct = rate_snapshot.get((normalized_from, normalized_to))
    if direct is not None:
        return direct.quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP)

    inverse = rate_snapshot.get((normalized_to, normalized_from))
    if inverse is not None:
        return (Decimal("1") / inverse).quantize(
            Decimal("0.0000000001"),
            rounding=ROUND_HALF_UP,
        )

    candidates: list[str] = []
    if normalized_base not in {normalized_from, normalized_to}:
        candidates.append(normalized_base)
    if allow_alternatives:
        all_currencies = {
            currency
            for pair in rate_snapshot.keys()
            for currency in pair
            if currency not in {normalized_from, normalized_to, normalized_base}
        }
        candidates.extend(sorted(all_currencies))

    next_visited = set(visited)
    next_visited.add(normalized_from)
    for intermediary in candidates:
        if intermediary in next_visited:
            continue
        try:
            left = _resolve_rate(
                from_currency=normalized_from,
                to_currency=intermediary,
                ledger_base_currency=normalized_base,
                rate_snapshot=rate_snapshot,
                visited=next_visited,
                allow_alternatives=False,
            )
            right = _resolve_rate(
                from_currency=intermediary,
                to_currency=normalized_to,
                ledger_base_currency=normalized_base,
                rate_snapshot=rate_snapshot,
                visited=next_visited | {intermediary},
                allow_alternatives=False,
            )
            return (left * right).quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP)
        except ValueError:
            continue

    raise ValueError(f"Missing FX rate for {normalized_from}/{normalized_to}")


class LedgerFxService(LedgerRepositoryBase):
    """Resolve reporting and settlement FX rates from the shared fx_rates table."""

    async def get_rate(
        self,
        from_currency: str,
        to_currency: str,
        *,
        as_of: date | datetime | None = None,
        session: AsyncSession | None = None,
        ledger_id=None,
    ) -> Decimal:
        if from_currency.upper() == to_currency.upper():
            return Decimal("1")

        if session is not None:
            resolved_ledger_id = ledger_id or await self._resolve_ledger_id(session)
            return await self._get_rate_with_session(
                session=session,
                ledger_id=resolved_ledger_id,
                from_currency=from_currency,
                to_currency=to_currency,
                as_of=as_of,
            )

        async with session_scope() as owned_session:
            resolved_ledger_id = ledger_id or await self._resolve_ledger_id(owned_session)
            return await self._get_rate_with_session(
                session=owned_session,
                ledger_id=resolved_ledger_id,
                from_currency=from_currency,
                to_currency=to_currency,
                as_of=as_of,
            )

    async def convert_amount(
        self,
        amount: Decimal,
        from_currency: str,
        to_currency: str,
        *,
        as_of: date | datetime | None = None,
        session: AsyncSession | None = None,
        ledger_id=None,
        precision: str = "0.01",
    ) -> Decimal:
        rate = await self.get_rate(
            from_currency,
            to_currency,
            as_of=as_of,
            session=session,
            ledger_id=ledger_id,
        )
        return (Decimal(str(amount)) * rate).quantize(
            Decimal(precision),
            rounding=ROUND_HALF_UP,
        )

    async def _get_rate_with_session(
        self,
        *,
        session: AsyncSession,
        ledger_id,
        from_currency: str,
        to_currency: str,
        as_of: date | datetime | None,
    ) -> Decimal:
        ledger_base_currency = await session.scalar(
            select(LedgerModel.base_currency).where(LedgerModel.id == ledger_id)
        )
        if ledger_base_currency is None:
            raise ValueError("Ledger not found for FX lookup")

        snapshot = await self._load_snapshot(
            session=session,
            ledger_id=ledger_id,
            as_of=as_of,
        )
        return resolve_rate_from_snapshot(
            from_currency=from_currency,
            to_currency=to_currency,
            ledger_base_currency=ledger_base_currency,
            rate_snapshot=snapshot,
        )

    async def _load_snapshot(
        self,
        *,
        session: AsyncSession,
        ledger_id,
        as_of: date | datetime | None,
    ) -> dict[tuple[str, str], Decimal]:
        upper_bound = _coerce_as_of(as_of)
        stmt = select(FxRateModel).where(FxRateModel.ledger_id == ledger_id)
        if upper_bound is not None:
            stmt = stmt.where(FxRateModel.as_of <= upper_bound)
        rows = (
            await session.execute(
                stmt.order_by(
                    FxRateModel.base_currency.asc(),
                    FxRateModel.quote_currency.asc(),
                    FxRateModel.as_of.desc(),
                )
            )
        ).scalars().all()

        snapshot: dict[tuple[str, str], Decimal] = {}
        for row in rows:
            key = (row.base_currency.upper(), row.quote_currency.upper())
            if key in snapshot:
                continue
            snapshot[key] = Decimal(str(row.rate))
        return snapshot


def _coerce_as_of(value: date | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    return datetime.combine(value, time.max).replace(tzinfo=timezone.utc)
