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

from vestry.domain.fx import FxRatePath, MissingFxRatesError, resolve_rate_from_snapshot
from vestry.ledger.db import session_scope
from vestry.ledger.models import FxRateModel
from vestry.ledger.reporting_context import load_reporting_currency
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.market.tools import MarketDataProvider
from vestry.query_session import read_source, writing_scope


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

        async with session_scope() as read_session:
            resolved_ledger_id = ledger_id or await self._resolve_ledger_id(
                read_session
            )
            reporting_currency = await load_reporting_currency(
                read_session, resolved_ledger_id
            )
            snapshot = await self._load_snapshot(
                session=read_session,
                ledger_id=resolved_ledger_id,
                as_of=as_of,
                max_age_days=7 if as_of is not None else None,
            )
            try:
                return resolve_rate_from_snapshot(
                    from_currency=from_currency,
                    to_currency=to_currency,
                    reporting_currency=reporting_currency,
                    rate_snapshot=snapshot,
                )
            except MissingFxRatesError:
                pass
        if as_of is not None:
            day = as_of.date() if isinstance(as_of, datetime) else as_of
            key = (from_currency.upper(), to_currency.upper(), day)
            rates = await self.ensure_historical_rates((key,), ledger_id=ledger_id)
            if key not in rates:
                raise MissingFxRatesError([{"from": key[0], "to": key[1]}])
            return rates[key]

        row = await self._fetch_current_rate(
            resolved_ledger_id,
            from_currency.upper(),
            to_currency.upper(),
        )
        await self._persist_rates([row])
        return row.rate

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
        # Borrow a caller-owned transaction, or release our connection before network IO.
        async with (
            nullcontext(session) if session is not None else session_scope()
        ) as reader:
            resolved_ledger_id = ledger_id or await self._resolve_ledger_id(reader)
            resolved, missing = await self._stored_historical_rates(
                requests,
                session=reader,
                ledger_id=resolved_ledger_id,
                known_at=known_at,
            )
        if known_at is not None:
            # A newly fetched close would not have been in the ledger at the cutoff.
            return resolved
        fetched = await self._fetch_historical_rates(missing)
        if fetched:
            closes = {}
            for (base, quote, requested_day), observation in fetched.items():
                pair = (quote, base) if observation.inverted else (base, quote)
                close = Decimal(str(observation.close)).quantize(
                    Decimal("0.0000000001"), rounding=ROUND_HALF_UP
                )
                closes[(*pair, observation.observed_on)] = close
                resolved[(base, quote, requested_day)] = FxRatePath(
                    pair=pair, inverse=observation.inverted
                ).evaluate({pair: close})
            await self._persist_rates(
                self._historical_rate_rows(resolved_ledger_id, closes), session=session
            )
        return resolved

    async def _stored_historical_rates(self, requests, *, session, ledger_id, known_at):
        resolved_ledger_id = ledger_id
        reporting_currency = await load_reporting_currency(session, resolved_ledger_id)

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
        dates = {day for base, quote, day in normalized_requests if base != quote}
        snapshots = await self._load_dated_snapshots(
            session, resolved_ledger_id, dates, known_at=known_at
        )
        for from_currency, to_currency, as_of in normalized_requests:
            key = (from_currency, to_currency, as_of)
            if from_currency == to_currency:
                resolved[key] = Decimal("1")
                continue
            snapshot = snapshots[as_of]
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

        return resolved, missing_by_pair

    async def _load_dated_snapshots(self, session, ledger_id, dates, *, known_at=None):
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
        rates = self._stored_rate_statement(
            ledger_id, cutoffs.c.cutoff, max_age_days=7, known_at=known_at
        ).lateral()
        statement = select(
            cutoffs.c.cutoff,
            rates.c.base_currency,
            rates.c.quote_currency,
            rates.c.rate,
        ).select_from(cutoffs.join(rates, true()))

        async def load():
            return tuple((await session.execute(statement)).tuples())

        rows, _ = await read_source(
            ("fx_dated_snapshots", ledger_id, tuple(sorted(dates)), known_at), load
        )
        snapshots = {day: {} for day in dates}
        for cutoff, base_currency, quote_currency, rate in rows:
            snapshots[cutoff.astimezone(UTC).date()][
                (base_currency.upper(), quote_currency.upper())
            ] = rate
        return snapshots

    async def _fetch_historical_rates(self, missing_by_pair):
        fetched_rates = {}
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
            for as_of, observation in fetched.items():
                if as_of in as_of_dates and observation.close > 0:
                    fetched_rates[(from_currency, to_currency, as_of)] = observation
        return fetched_rates

    async def _persist_rates(self, rows, *, session=None):
        """Settlement writes share their transaction; read caches own a commit."""
        with writing_scope():
            if session is not None and not session.info.get("ledger_read_snapshot"):
                session.add_all(rows)
                await session.flush()
            else:
                async with session_scope(independent=True) as cache_session:
                    cache_session.add_all(rows)

    @staticmethod
    def _historical_rate_rows(ledger_id, rates):
        return [
            FxRateModel(
                ledger_id=ledger_id,
                base_currency=base,
                quote_currency=quote,
                rate=rate,
                as_of=_coerce_as_of(as_of),
                source="market_data_historical_close",
            )
            for (base, quote, as_of), rate in rates.items()
        ]

    async def _get_rate_with_session(
        self,
        *,
        session: AsyncSession,
        ledger_id,
        from_currency: str,
        to_currency: str,
        as_of: date | datetime | None,
    ) -> Decimal:
        reporting_currency = await load_reporting_currency(session, ledger_id)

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
            row = await self._fetch_current_rate(
                ledger_id, normalized_from, normalized_to
            )
            await self._persist_rates([row], session=session)
            return row.rate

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
        async def load():
            rows = await self._stored_rate_rows(
                session=session,
                ledger_id=ledger_id,
                as_of=as_of,
                max_age_days=max_age_days,
            )
            return tuple(
                (
                    (row.base_currency.upper(), row.quote_currency.upper()),
                    Decimal(str(row.rate)),
                )
                for row in rows
            )

        rows, _ = await read_source(
            ("fx_snapshot", ledger_id, _coerce_as_of(as_of), max_age_days), load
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
            ledger_id, _coerce_as_of(as_of), max_age_days=7, known_at=known_at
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

    async def _stored_rate_rows(
        self,
        *,
        session,
        ledger_id,
        as_of,
        max_age_days=None,
    ):
        statement = self._stored_rate_statement(
            ledger_id, _coerce_as_of(as_of), max_age_days=max_age_days
        )
        return (await session.execute(statement)).scalars().all()

    @staticmethod
    def _stored_rate_statement(
        ledger_id, upper_bound, *, max_age_days=None, known_at=None
    ):
        """Latest observation per normalized pair, shared by point and batch reads."""
        # Legacy historical-cache rows stored the requested date, including
        # weekends carried forward from an unidentified earlier close.
        stmt = select(FxRateModel).where(
            FxRateModel.ledger_id == ledger_id,
            FxRateModel.source != "market_data_historical",
        )
        if known_at is not None:
            stmt = stmt.where(
                FxRateModel.created_at <= known_at, FxRateModel.as_of <= known_at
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


def _coerce_as_of(value: date | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value
    return datetime.combine(value, time.max).replace(tzinfo=UTC)
