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


class MissingFxRatesError(ValueError):
    """Raised when exact aggregation cannot continue because FX rates are absent."""

    def __init__(self, missing_fx_rates: list[dict[str, str]]) -> None:
        self.missing_fx_rates = missing_fx_rates
        pairs = ", ".join(
            f"{item['from']}/{item['to']}" for item in missing_fx_rates
        )
        super().__init__(f"Missing FX rates: {pairs}")


def _new_market_data_engine():
    from vestry.agents.quant.engines.market_data import MarketDataEngine

    return MarketDataEngine()


def resolve_rate_from_snapshot(
    *,
    from_currency: str,
    to_currency: str,
    reporting_currency: str,
    rate_snapshot: dict[tuple[str, str], Decimal],
) -> Decimal:
    return _resolve_rate(
        from_currency=from_currency.upper(),
        to_currency=to_currency.upper(),
        reporting_currency=reporting_currency.upper(),
        rate_snapshot=rate_snapshot,
        visited=set(),
        allow_alternatives=True,
    )


def _resolve_rate(
    *,
    from_currency: str,
    to_currency: str,
    reporting_currency: str,
    rate_snapshot: dict[tuple[str, str], Decimal],
    visited: set[str],
    allow_alternatives: bool,
) -> Decimal:
    normalized_from = from_currency.upper()
    normalized_to = to_currency.upper()
    normalized_reporting = reporting_currency.upper()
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
    if normalized_reporting not in {normalized_from, normalized_to}:
        candidates.append(normalized_reporting)
    if allow_alternatives:
        all_currencies = {
            currency
            for pair in rate_snapshot.keys()
            for currency in pair
            if currency not in {normalized_from, normalized_to, normalized_reporting}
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
                reporting_currency=normalized_reporting,
                rate_snapshot=rate_snapshot,
                visited=next_visited,
                allow_alternatives=False,
            )
            right = _resolve_rate(
                from_currency=intermediary,
                to_currency=normalized_to,
                reporting_currency=normalized_reporting,
                rate_snapshot=rate_snapshot,
                visited=next_visited | {intermediary},
                allow_alternatives=False,
            )
            return (left * right).quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP)
        except ValueError:
            continue

    raise MissingFxRatesError([{"from": normalized_from, "to": normalized_to}])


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
        reporting_currency = await session.scalar(
            select(LedgerModel.reporting_currency).where(LedgerModel.id == ledger_id)
        )
        if reporting_currency is None:
            raise ValueError("Ledger not found for FX lookup")

        snapshot = await self._load_snapshot(
            session=session,
            ledger_id=ledger_id,
            as_of=as_of,
        )
        normalized_from = from_currency.upper()
        normalized_to = to_currency.upper()
        try:
            return resolve_rate_from_snapshot(
                from_currency=normalized_from,
                to_currency=normalized_to,
                reporting_currency=reporting_currency,
                rate_snapshot=snapshot,
            )
        except MissingFxRatesError:
            fetched = await _new_market_data_engine().get_fx_pair_rate(
                normalized_from,
                normalized_to,
                allow_fallback=False,
            )
            if fetched is None or fetched <= 0:
                raise MissingFxRatesError(
                    [{"from": normalized_from, "to": normalized_to}]
                ) from None

            rate = Decimal(str(fetched)).quantize(
                Decimal("0.0000000001"),
                rounding=ROUND_HALF_UP,
            )
            session.add(
                FxRateModel(
                    ledger_id=ledger_id,
                    base_currency=normalized_from,
                    quote_currency=normalized_to,
                    rate=rate,
                    as_of=_coerce_as_of(as_of) or datetime.now(timezone.utc),
                    source="market_data",
                )
            )
            await session.flush()
            return rate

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
