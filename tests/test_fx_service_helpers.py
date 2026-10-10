from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import FxRateModel
from vestry.ledger.repositories.fx import (
    LedgerFxService,
    MissingFxRatesError,
    resolve_rate_from_snapshot,
)
from vestry.market import engine as market_data_module
from vestry.market.models import FxRateSnapshot


def _quote(rate: float | None = 7.8, base="USD", quote="HKD") -> FxRateSnapshot:
    return FxRateSnapshot(
        base_currency=base,
        quote_currency=quote,
        rate=rate,
        rate_as_of="2026-09-18" if rate is not None else None,
        availability="available" if rate is not None else "unavailable",
        source="yfinance",
        retrieved_at="2026-09-20T09:30:00+00:00",
        source_issues=[] if rate is not None else ["fx_pair_unavailable"],
    )


def test_resolve_rate_from_snapshot_supports_direct_inverse_and_via_base() -> None:
    snapshot = {
        ("USD", "HKD"): Decimal("7.8"),
        ("HKD", "JPY"): Decimal("19.6078431373"),
    }

    assert resolve_rate_from_snapshot(
        from_currency="USD",
        to_currency="HKD",
        reporting_currency="HKD",
        rate_snapshot=snapshot,
    ) == Decimal("7.8")

    assert resolve_rate_from_snapshot(
        from_currency="HKD",
        to_currency="USD",
        reporting_currency="HKD",
        rate_snapshot=snapshot,
    ) == Decimal("0.1282051282")

    assert resolve_rate_from_snapshot(
        from_currency="USD",
        to_currency="JPY",
        reporting_currency="HKD",
        rate_snapshot=snapshot,
    ) == Decimal("152.9411764709")

    assert resolve_rate_from_snapshot(
        from_currency="JPY",
        to_currency="USD",
        reporting_currency="USD",
        rate_snapshot=snapshot,
    ) == Decimal("0.0065384615")


@pytest.mark.asyncio
async def test_fx_provider_calls_are_singleflight_within_process_owned_engine() -> None:
    calls = 0
    release = asyncio.Event()

    async def fetch_rate(_self, base: str, quote: str) -> FxRateSnapshot:
        nonlocal calls
        assert (base, quote) == ("USD", "HKD")
        calls += 1
        await release.wait()
        return _quote()

    engine = market_data_module.MarketDataEngine()
    engine._get_fx_pair_rate_uncached = fetch_rate.__get__(engine)
    task_one = asyncio.create_task(engine.get_fx_pair_rate("USD", "HKD"))
    task_two = asyncio.create_task(engine.get_fx_pair_rate("USD", "HKD"))
    await asyncio.sleep(0)
    release.set()

    assert (await task_one).rate == 7.8
    assert (await task_two).rate == 7.8
    assert calls == 1


@pytest.mark.asyncio
async def test_stalled_fx_provider_cannot_starve_database_capacity(monkeypatch) -> None:
    """Provider latency is bounded before callers can exhaust a six-slot pool."""

    calls = 0
    never_returns = asyncio.Event()
    database_slots = asyncio.Semaphore(6)
    leased_slots = 0
    pool_saturated = asyncio.Event()

    async def fetch_rate(_self, _base: str, _quote: str) -> None:
        nonlocal calls
        calls += 1
        await never_returns.wait()

    monkeypatch.setattr(market_data_module, "_FX_PROVIDER_TIMEOUT_SECONDS", 0.02)
    monkeypatch.setattr(
        market_data_module.MarketDataEngine,
        "_get_fx_pair_rate_uncached",
        fetch_rate,
    )
    engine = market_data_module.MarketDataEngine()

    async def request_holding_a_database_session() -> FxRateSnapshot:
        nonlocal leased_slots
        async with database_slots:
            leased_slots += 1
            if leased_slots == 6:
                pool_saturated.set()
            try:
                return await engine.get_fx_pair_rate("USD", "HKD")
            finally:
                leased_slots -= 1

    requests = [
        asyncio.create_task(request_holding_a_database_session()) for _ in range(12)
    ]
    await asyncio.wait_for(pool_saturated.wait(), timeout=0.1)

    # A scheduler tick uses the same capacity. It must acquire a slot well
    # before the production pool's ten-second timeout even if FX is stalled.
    await asyncio.wait_for(database_slots.acquire(), timeout=0.25)
    database_slots.release()

    results = await asyncio.gather(*requests)
    assert all(result.rate is None for result in results)
    assert all(result.source_issues == ["fx_provider_timeout"] for result in results)
    assert calls <= 2


@pytest.mark.asyncio
async def test_get_rate_fetches_and_persists_missing_provider_rate(monkeypatch) -> None:
    ledger_id = uuid4()
    persisted: list[FxRateModel] = []

    class _Session:
        async def scalar(self, _stmt):
            return "HKD"

        def add(self, row):
            persisted.append(row)

        async def flush(self):
            return None

    class _MarketData:
        async def get_fx_pair_rate(self, base_currency, quote_currency):
            assert (base_currency, quote_currency) == ("USD", "HKD")
            return _quote(7.82)

    service = LedgerFxService(market_data_provider=_MarketData())
    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value={}))

    rate = await service._get_rate_with_session(
        session=_Session(),
        ledger_id=ledger_id,
        from_currency="USD",
        to_currency="HKD",
        as_of=None,
    )

    assert rate == Decimal("7.8200000000")
    assert len(persisted) == 1
    assert persisted[0].ledger_id == ledger_id
    assert persisted[0].base_currency == "USD"
    assert persisted[0].quote_currency == "HKD"
    assert persisted[0].rate == Decimal("7.8200000000")
    assert persisted[0].source == "market_data"
    assert persisted[0].as_of.date() == date(2026, 9, 18)


@pytest.mark.asyncio
async def test_historical_rate_miss_never_uses_or_persists_a_live_quote(
    monkeypatch,
) -> None:
    class _Session:
        async def scalar(self, _stmt):
            return "HKD"

        def add(self, _row):
            raise AssertionError("a live quote must not be persisted as historical")

        async def flush(self):
            return None

    market_data = AsyncMock()
    market_data.get_historical_fx_pair_rates.return_value = {}
    service = LedgerFxService(market_data_provider=market_data)
    load_snapshot = AsyncMock(return_value={})
    monkeypatch.setattr(service, "_load_snapshot", load_snapshot)
    monkeypatch.setattr(
        service,
        "_load_dated_snapshots",
        AsyncMock(
            side_effect=lambda _session, _ledger, dates: {day: {} for day in dates}
        ),
    )

    ledger_id = uuid4()
    as_of = datetime(2025, 5, 14, tzinfo=UTC)
    session = _Session()
    with pytest.raises(MissingFxRatesError):
        await service._get_rate_with_session(
            session=session,
            ledger_id=ledger_id,
            from_currency="USD",
            to_currency="HKD",
            as_of=as_of,
        )

    assert load_snapshot.await_count == 1
    assert all(
        call.kwargs["max_age_days"] == 7 for call in load_snapshot.await_args_list
    )
    market_data.get_fx_pair_rate.assert_not_awaited()
    market_data.get_historical_fx_pair_rates.assert_awaited_once()


@pytest.mark.asyncio
async def test_historical_rate_fetch_persists_a_dated_close(monkeypatch) -> None:
    persisted = []
    ledger_id = uuid4()

    class _Session:
        async def scalar(self, _stmt):
            return "HKD"

        def add(self, row):
            persisted.append(row)

        async def flush(self):
            return None

    class _MarketData:
        async def get_historical_fx_pair_rates(
            self,
            base_currency,
            quote_currency,
            *,
            as_of_dates,
        ):
            assert (base_currency, quote_currency) == ("USD", "HKD")
            assert as_of_dates == (date(2025, 5, 14),)
            return {date(2025, 5, 14): 7.79}

    service = LedgerFxService(market_data_provider=_MarketData())
    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value={}))
    monkeypatch.setattr(
        service,
        "_load_dated_snapshots",
        AsyncMock(
            side_effect=lambda _session, _ledger, dates: {day: {} for day in dates}
        ),
    )

    rate = await service._get_rate_with_session(
        session=_Session(),
        ledger_id=ledger_id,
        from_currency="USD",
        to_currency="HKD",
        as_of=date(2025, 5, 14),
    )

    assert rate == Decimal("7.7900000000")
    assert len(persisted) == 1
    assert persisted[0].as_of.date() == date(2025, 5, 14)
    assert persisted[0].source == "market_data_historical"


@pytest.mark.asyncio
async def test_get_rate_raises_structured_missing_fx_when_provider_has_no_rate(
    monkeypatch,
) -> None:
    class _Session:
        async def scalar(self, _stmt):
            return "HKD"

    class _MarketData:
        async def get_fx_pair_rate(self, *_args, **_kwargs):
            return _quote(None, "THB", "HKD")

    service = LedgerFxService(market_data_provider=_MarketData())
    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value={}))

    with pytest.raises(MissingFxRatesError) as exc:
        await service._get_rate_with_session(
            session=_Session(),
            ledger_id=uuid4(),
            from_currency="THB",
            to_currency="HKD",
            as_of=None,
        )

    assert exc.value.missing_fx_rates == [{"from": "THB", "to": "HKD"}]


@pytest.mark.asyncio
async def test_dated_snapshots_batch_keeps_cutoff_and_seven_day_policy():
    from types import SimpleNamespace

    rows = [
        SimpleNamespace(
            base_currency="USD",
            quote_currency="HKD",
            as_of=datetime(2026, 9, 10, tzinfo=UTC),
            rate=Decimal("8.1"),
        ),
        SimpleNamespace(
            base_currency="USD",
            quote_currency="HKD",
            as_of=datetime(2026, 9, 2, tzinfo=UTC),
            rate=Decimal("7.8"),
        ),
    ]
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: rows)
            )
        )
    )
    service = LedgerFxService(market_data_provider=AsyncMock())
    snapshots = await service._load_dated_snapshots(
        session,
        uuid4(),
        {date(2026, 9, 1), date(2026, 9, 2), date(2026, 9, 9), date(2026, 9, 10)},
    )
    assert snapshots[date(2026, 9, 1)] == {}  # no future rate
    assert snapshots[date(2026, 9, 2)][("USD", "HKD")] == Decimal("7.8")
    assert (
        snapshots[date(2026, 9, 9)] == {}
    )  # midnight close is older than seven days at EOD
    assert snapshots[date(2026, 9, 10)][("USD", "HKD")] == Decimal("8.1")
    session.execute.assert_awaited_once()
