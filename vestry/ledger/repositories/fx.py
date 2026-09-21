"""
Unified FX lookup and conversion helpers backed by FxRateModel.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vestry.ledger.db import session_scope
from vestry.ledger.models import FxRateModel, LedgerModel
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.market.tools import MarketDataProvider


class MissingFxRatesError(ValueError):
    """Raised when exact aggregation cannot continue because FX rates are absent."""

    def __init__(self, missing_fx_rates: list[dict[str, str]]) -> None:
        self.missing_fx_rates = missing_fx_rates
        pairs = ", ".join(f"{item['from']}/{item['to']}" for item in missing_fx_rates)
        super().__init__(f"Missing FX rates: {pairs}")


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
            for pair in rate_snapshot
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
            return (left * right).quantize(
                Decimal("0.0000000001"),
                rounding=ROUND_HALF_UP,
            )
        except ValueError:
            continue

    raise MissingFxRatesError([{"from": normalized_from, "to": normalized_to}])


class LedgerFxService(LedgerRepositoryBase):
    """Resolve reporting and settlement FX rates from the shared fx_rates table."""

    def __init__(
        self,
        *,
        market_data_provider: MarketDataProvider,
        ledger_id: str | None = None,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider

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
            resolved_ledger_id = ledger_id or await self._resolve_ledger_id(
                owned_session
            )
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

    async def ensure_historical_rates(
        self,
        requests: tuple[tuple[str, str, date | datetime], ...],
        *,
        session: AsyncSession | None = None,
        ledger_id=None,
    ) -> dict[tuple[str, str, date], Decimal]:
        """Resolve and persist exact dated rates needed by an import preflight.

        Stored snapshots are preferred. Missing direct pairs are fetched in one
        bounded historical request per currency pair. A missing provider result
        stays missing; this method never falls back to a live quote.
        """

        if session is None:
            async with session_scope() as owned_session:
                resolved_ledger_id = ledger_id or await self._resolve_ledger_id(
                    owned_session
                )
                return await self.ensure_historical_rates(
                    requests,
                    session=owned_session,
                    ledger_id=resolved_ledger_id,
                )

        resolved_ledger_id = ledger_id or await self._resolve_ledger_id(session)
        reporting_currency = await session.scalar(
            select(LedgerModel.reporting_currency).where(
                LedgerModel.id == resolved_ledger_id
            )
        )
        if reporting_currency is None:
            raise ValueError("Ledger not found for FX lookup")

        normalized_requests = tuple(
            sorted(
                {
                    (
                        str(from_currency).upper(),
                        str(to_currency).upper(),
                        (as_of.date() if isinstance(as_of, datetime) else as_of),
                    )
                    for from_currency, to_currency, as_of in requests
                    if str(from_currency).strip() and str(to_currency).strip()
                },
                key=lambda item: (item[0], item[1], item[2]),
            )
        )
        resolved: dict[tuple[str, str, date], Decimal] = {}
        missing_by_pair: dict[tuple[str, str], set[date]] = {}
        snapshots: dict[date, dict[tuple[str, str], Decimal]] = {}
        for from_currency, to_currency, as_of in normalized_requests:
            key = (from_currency, to_currency, as_of)
            if from_currency == to_currency:
                resolved[key] = Decimal("1")
                continue
            snapshot = snapshots.get(as_of)
            if snapshot is None:
                snapshot = await self._load_snapshot(
                    session=session,
                    ledger_id=resolved_ledger_id,
                    as_of=as_of,
                    max_age_days=7,
                )
                snapshots[as_of] = snapshot
            try:
                resolved[key] = resolve_rate_from_snapshot(
                    from_currency=from_currency,
                    to_currency=to_currency,
                    reporting_currency=str(reporting_currency),
                    rate_snapshot=snapshot,
                )
            except MissingFxRatesError:
                missing_by_pair.setdefault((from_currency, to_currency), set()).add(
                    as_of
                )

        if not missing_by_pair:
            return resolved

        for (from_currency, to_currency), as_of_dates in sorted(
            missing_by_pair.items()
        ):
            try:
                fetched = await self._market_data_provider.get_historical_fx_pair_rates(
                    from_currency,
                    to_currency,
                    as_of_dates=tuple(sorted(as_of_dates)),
                )
            except Exception:
                fetched = {}
            for as_of, raw_rate in fetched.items():
                if as_of not in as_of_dates or raw_rate <= 0:
                    continue
                rate = Decimal(str(raw_rate)).quantize(
                    Decimal("0.0000000001"),
                    rounding=ROUND_HALF_UP,
                )
                session.add(
                    FxRateModel(
                        ledger_id=resolved_ledger_id,
                        base_currency=from_currency,
                        quote_currency=to_currency,
                        rate=rate,
                        as_of=_coerce_as_of(as_of),
                        source="market_data_historical",
                    )
                )
                resolved[(from_currency, to_currency, as_of)] = rate
        await session.flush()
        return resolved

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
            max_age_days=7 if as_of is not None else None,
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
            # Explicit dates use bounded historical closes only. A current
            # quote must never be backdated into historical settlement data.
            if as_of is not None:
                as_of_date = as_of.date() if isinstance(as_of, datetime) else as_of
                historical = await self.ensure_historical_rates(
                    ((normalized_from, normalized_to, as_of_date),),
                    session=session,
                    ledger_id=ledger_id,
                )
                resolved = historical.get((normalized_from, normalized_to, as_of_date))
                if resolved is not None:
                    return resolved
                raise MissingFxRatesError(
                    [{"from": normalized_from, "to": normalized_to}]
                ) from None
            observation = await self._market_data_provider.get_fx_pair_rate(
                normalized_from,
                normalized_to,
            )
            if (observation.base_currency, observation.quote_currency) != (
                normalized_from,
                normalized_to,
            ):
                raise ValueError(
                    "FX provider returned a different currency pair"
                ) from None
            fetched = observation.rate
            if fetched is None:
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
                    as_of=_coerce_as_of(date.fromisoformat(observation.rate_as_of)),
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
        max_age_days: int | None = None,
    ) -> dict[tuple[str, str], Decimal]:
        upper_bound = _coerce_as_of(as_of)
        stmt = select(FxRateModel).where(FxRateModel.ledger_id == ledger_id)
        if upper_bound is not None:
            stmt = stmt.where(FxRateModel.as_of <= upper_bound)
            if max_age_days is not None:
                stmt = stmt.where(
                    FxRateModel.as_of >= upper_bound - timedelta(days=max_age_days)
                )
        rows = (
            (
                await session.execute(
                    stmt.order_by(
                        FxRateModel.base_currency.asc(),
                        FxRateModel.quote_currency.asc(),
                        FxRateModel.as_of.desc(),
                    )
                )
            )
            .scalars()
            .all()
        )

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
            return value.replace(tzinfo=UTC)
        return value
    return datetime.combine(value, time.max).replace(tzinfo=UTC)
