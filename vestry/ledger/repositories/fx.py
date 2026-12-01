"""
Unified FX lookup and conversion helpers backed by FxRateModel.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import DateTime, String, bindparam, cast, column, func, select, true
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from vestry.domain.fx import MissingFxRatesError, resolve_rate_from_snapshot
from vestry.ledger.db import session_scope
from vestry.ledger.fx_publication import published_revision
from vestry.ledger.models import FxRateModel
from vestry.ledger.reporting_context import load_reporting_currency
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.market.tools import MarketDataProvider
from vestry.query_session import read_source, writing_scope

_HISTORICAL_LOOKBACK_DAYS = 7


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
        base, quote = from_currency.upper(), to_currency.upper()
        if base == quote:
            return Decimal("1")

        async with (
            nullcontext(session) if session is not None else session_scope()
        ) as reader:
            resolved_ledger_id = ledger_id or await self._resolve_ledger_id(reader)
            reporting_currency = await load_reporting_currency(
                reader, resolved_ledger_id
            )
            snapshot = await self._load_snapshot(
                session=reader,
                ledger_id=resolved_ledger_id,
                as_of=as_of,
                max_age_days=_HISTORICAL_LOOKBACK_DAYS if as_of is not None else None,
            )
            try:
                return resolve_rate_from_snapshot(
                    from_currency=base,
                    to_currency=quote,
                    reporting_currency=reporting_currency,
                    rate_snapshot=snapshot,
                )
            except MissingFxRatesError:
                pass

        if as_of is None:
            row = await self._fetch_current_rate(resolved_ledger_id, base, quote)
            await self._persist_rates([row], session=session)
            return row.rate

        cutoff = _coerce_as_of(as_of).astimezone(UTC)
        close_day = cutoff.date()
        if cutoff.time() < time.max:
            close_day -= timedelta(days=1)
        # The provider counts whole days from the latest eligible daily close.
        earliest_day = cutoff.date() - timedelta(days=_HISTORICAL_LOOKBACK_DAYS)
        observations = await self._fetch_historical_rates(
            {(base, quote): {close_day}},
            ledger_id=resolved_ledger_id,
            session=session,
            max_lookback_days=(close_day - earliest_day).days,
        )
        return resolve_rate_from_snapshot(
            from_currency=base,
            to_currency=quote,
            reporting_currency=reporting_currency,
            rate_snapshot={
                (r.base_currency, r.quote_currency): r.rate for r in observations
            },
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
        known_at: datetime | None = None,
    ) -> dict[tuple[str, str, date], Decimal]:
        """Resolve and persist the set of exact dated rates needed by an operation.

        Stored snapshots are preferred. Missing direct pairs are fetched in one
        bounded historical request per currency pair. A missing provider result
        stays missing; this method never falls back to a live quote.
        """

        if not requests:
            return {}
        coordinates = {
            (
                str(base).upper(),
                str(quote).upper(),
                day.date() if isinstance(day, datetime) else day,
            )
            for base, quote, day in requests
            if str(base).strip() and str(quote).strip()
        }
        dates = {day for base, quote, day in coordinates if base != quote}
        async with (
            nullcontext(session) if session is not None else session_scope()
        ) as reader:
            resolved_ledger_id = ledger_id or await self._resolve_ledger_id(reader)
            reporting_currency = await load_reporting_currency(
                reader, resolved_ledger_id
            )
            snapshots = await self._load_dated_observations(
                reader, resolved_ledger_id, dates, known_at=known_at
            )
        resolved, missing = _resolve_dated(coordinates, snapshots, reporting_currency)
        if not missing or known_at is not None:
            return resolved
        observations = await self._fetch_historical_rates(
            missing, ledger_id=resolved_ledger_id, session=session
        )
        if not observations:
            return resolved
        # The ledger read snapshot cannot see separately committed provider fills.
        # Merge only this request's native observations, under the same per-day
        # cutoff, lookback and ordering as the persisted snapshot.
        for row in observations:
            start = row.as_of.astimezone(UTC).date()
            pair = (row.base_currency, row.quote_currency)
            for offset in range(_HISTORICAL_LOOKBACK_DAYS + 1):
                day = start + timedelta(days=offset)
                if day in snapshots:
                    old = snapshots[day].get(pair)
                    if old is None or (row.as_of, row.created_at, row.id) > (
                        old.as_of,
                        old.created_at,
                        old.id,
                    ):
                        snapshots[day][pair] = row
        resolved, _ = _resolve_dated(coordinates, snapshots, reporting_currency)
        return resolved

    async def _load_dated_observations(
        self, session, ledger_id, dates, *, known_at=None
    ):
        if not dates:
            return {}
        cutoffs = (
            func.unnest(
                bindparam(
                    "fx_cutoffs",
                    [_coerce_as_of(day) for day in sorted(dates)],
                    type_=ARRAY(DateTime(timezone=True)),
                )
            )
            .table_valued(column("cutoff", DateTime(timezone=True)))
            .render_derived()
        )
        through_revision = await published_revision(ledger_id, known_at)
        rates = self._stored_rate_statement(
            ledger_id,
            cutoffs.c.cutoff,
            max_age_days=_HISTORICAL_LOOKBACK_DAYS,
            known_at=known_at,
            through_revision=through_revision,
        ).lateral()
        statement = select(
            cutoffs.c.cutoff,
            rates.c.base_currency,
            rates.c.quote_currency,
            rates.c.rate,
            rates.c.as_of,
            rates.c.created_at,
            rates.c.id,
        ).select_from(cutoffs.join(rates, true()))

        async def load():
            return tuple((await session.execute(statement)).tuples())

        rows, _ = await read_source(
            (
                "fx_dated_snapshots",
                ledger_id,
                tuple(sorted(dates)),
                known_at,
                through_revision,
            ),
            load,
        )
        snapshots = {day: {} for day in dates}
        for row in rows:
            snapshots[row.cutoff.astimezone(UTC).date()][
                (row.base_currency.upper(), row.quote_currency.upper())
            ] = row
        return snapshots

    async def _fetch_historical_rates(
        self,
        missing_by_pair,
        *,
        ledger_id,
        session,
        max_lookback_days=_HISTORICAL_LOOKBACK_DAYS,
    ):
        closes = {}
        for (base, quote), dates in sorted(missing_by_pair.items()):
            try:
                fetched = await self._market_data_provider.get_historical_fx_pair_rates(
                    base,
                    quote,
                    as_of_dates=tuple(sorted(dates)),
                    max_lookback_days=max_lookback_days,
                )
            except Exception:
                continue
            for day, observation in fetched.items():
                if day not in dates or observation.close <= 0:
                    continue
                pair = (quote, base) if observation.inverted else (base, quote)
                close = Decimal(str(observation.close)).quantize(
                    Decimal("0.0000000001"), rounding=ROUND_HALF_UP
                )
                closes[(*pair, observation.observed_on)] = FxRateModel(
                    ledger_id=ledger_id,
                    base_currency=pair[0],
                    quote_currency=pair[1],
                    rate=close,
                    as_of=_coerce_as_of(observation.observed_on),
                    source="market_data",
                )
        observations = list(closes.values())
        if observations:
            await self._persist_rates(observations, session=session)
        return observations

    async def _persist_rates(self, rows, *, session=None):
        """Settlement writes share their transaction; read caches own a commit."""
        with writing_scope():
            if session is not None and not session.info.get("ledger_read_snapshot"):
                session.add_all(rows)
                await session.flush()
            else:
                async with session_scope(independent=True) as cache_session:
                    cache_session.add_all(rows)

    async def _fetch_current_rate(self, ledger_id, base, quote):
        observation = await self._market_data_provider.get_fx_pair_rate(base, quote)
        if (observation.base_currency, observation.quote_currency) != (base, quote):
            raise ValueError("FX provider returned a different currency pair")
        if observation.rate is None:
            raise MissingFxRatesError([{"from": base, "to": quote}])
        return FxRateModel(
            ledger_id=ledger_id,
            base_currency=base,
            quote_currency=quote,
            rate=Decimal(str(observation.rate)).quantize(
                Decimal("0.0000000001"),
                rounding=ROUND_HALF_UP,
            ),
            as_of=_coerce_as_of(date.fromisoformat(observation.rate_as_of)),
            source="market_data",
        )

    async def _load_snapshot(
        self,
        *,
        session: AsyncSession,
        ledger_id,
        as_of: date | datetime | None,
        max_age_days: int | None = None,
    ) -> dict[tuple[str, str], Decimal]:
        cutoff = _coerce_as_of(as_of)

        async def load():
            statement = self._stored_rate_statement(
                ledger_id, cutoff, max_age_days=max_age_days
            )
            rows = (await session.scalars(statement)).all()
            return tuple(
                (
                    (row.base_currency.upper(), row.quote_currency.upper()),
                    Decimal(str(row.rate)),
                )
                for row in rows
            )

        rows, _ = await read_source(
            ("fx_snapshot", ledger_id, cutoff, max_age_days), load
        )
        return dict(rows)

    async def rate_observation_relation(
        self, *, as_of: date, known_at: datetime | None = None
    ):
        """Compose the dated snapshot before consumers select source legs."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            context = {
                "ledger_id": str(ledger_id),
                "reporting_currency": await load_reporting_currency(session, ledger_id),
            }
        snapshot = self._stored_rate_statement(
            ledger_id,
            _coerce_as_of(as_of),
            max_age_days=_HISTORICAL_LOOKBACK_DAYS,
            known_at=known_at,
            through_revision=await published_revision(ledger_id, known_at),
        ).subquery()
        return (
            select(
                cast(snapshot.c.id, String).label("id"),
                snapshot.c.base_currency,
                snapshot.c.quote_currency,
                snapshot.c.rate,
                snapshot.c.as_of.label("observed_at"),
                snapshot.c.source,
            ),
            context,
        )

    @staticmethod
    def _stored_rate_statement(
        ledger_id,
        upper_bound,
        *,
        max_age_days=None,
        known_at=None,
        through_revision=None,
    ):
        """Latest observation per normalized pair, shared by point and batch reads."""
        stmt = select(FxRateModel).where(
            FxRateModel.ledger_id == ledger_id,
            FxRateModel.date_basis == "observation",
        )
        if known_at is not None:
            stmt = stmt.where(
                FxRateModel.recorded_revision <= through_revision,
                FxRateModel.created_at <= known_at,
                FxRateModel.as_of <= known_at,
            )
        if upper_bound is not None:
            stmt = stmt.where(FxRateModel.as_of <= upper_bound)
            if max_age_days is not None:
                stmt = stmt.where(
                    FxRateModel.as_of >= upper_bound - timedelta(days=max_age_days)
                )
        pair = (
            func.upper(FxRateModel.base_currency),
            func.upper(FxRateModel.quote_currency),
        )
        return stmt.distinct(*pair).order_by(
            *pair,
            FxRateModel.as_of.desc(),
            FxRateModel.created_at.desc(),
            FxRateModel.id.desc(),
        )


def _resolve_dated(coordinates, snapshots, reporting_currency):
    rates_by_day = {
        day: {pair: observation.rate for pair, observation in observations.items()}
        for day, observations in snapshots.items()
    }
    resolved = {}
    missing = {}
    for base, quote, day in coordinates:
        try:
            resolved[(base, quote, day)] = resolve_rate_from_snapshot(
                from_currency=base,
                to_currency=quote,
                reporting_currency=reporting_currency,
                rate_snapshot=rates_by_day.get(day, {}),
            )
        except MissingFxRatesError:
            missing.setdefault((base, quote), set()).add(day)
    return resolved, missing


def _coerce_as_of(value: date | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value
    return datetime.combine(value, time.max).replace(tzinfo=UTC)
