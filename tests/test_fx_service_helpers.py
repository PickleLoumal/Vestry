from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.domain.fx import MissingFxRatesError, resolve_rate_from_snapshot
from vestry.ledger.models import FxRateModel
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.market import engine as market_data_module
from vestry.market.models import DatedFxRate, FxRateSnapshot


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
@pytest.mark.parametrize("historical", [False, True])
async def test_cold_provider_read_releases_session_capacity_at_deadline(
    monkeypatch, historical
):
    import yfinance
    from curl_cffi.requests import Session

    started, release = asyncio.Event(), asyncio.Event()
    requests = []
    original_request = Session.request

    async def provider(reader, writer):
        try:
            await reader.readuntil(b"\r\n\r\n")
            started.set()
            await release.wait()
            writer.write(
                b"HTTP/1.1 404 Not Found\r\nContent-Length: 2\r\n"
                b"Connection: close\r\n\r\n{}"
            )
            await writer.drain()
        finally:
            writer.close()

    server = await asyncio.start_server(provider, "127.0.0.1", 0)
    origin = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"

    def local_request(session, method, url, *args, **kwargs):
        requests.append((url, kwargs.get("timeout")))
        return original_request(session, method, origin, *args, **kwargs)

    # Force the real cold history path while bypassing only Yahoo authentication.
    yfinance.data.YfData.cache_get.cache_clear()
    monkeypatch.setattr(yfinance.cache.get_tz_cache(), "lookup", lambda *_: None)
    monkeypatch.setattr(
        yfinance.data.YfData, "_get_cookie_and_crumb", lambda *_: (None, "basic")
    )
    monkeypatch.setattr(Session, "request", local_request)
    budget = 0.15
    monkeypatch.setattr(market_data_module, "_FX_PROVIDER_TIMEOUT_SECONDS", budget)
    engine = market_data_module.MarketDataEngine()
    database_slots = asyncio.Semaphore(6)

    async def query():
        async with database_slots:
            if historical:
                return await engine.get_historical_fx_pair_rates(
                    "USD", "HKD", as_of_dates=(date(2026, 9, 18),)
                )
            return await engine.get_fx_pair_rate("USD", "HKD")

    async with server:
        callers = [asyncio.create_task(query()) for _ in range(12)]
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            await asyncio.wait_for(database_slots.acquire(), timeout=1)
            database_slots.release()
            results = await asyncio.wait_for(asyncio.gather(*callers), timeout=2)
            if historical:
                assert results == [{}] * 12
            else:
                assert all(
                    value.rate is None
                    and value.source_issues == ["fx_provider_timeout"]
                    for value in results
                )
            # The second wave must join the same still-running native request.
            assert len(requests) == 1
            url, native_timeout = requests[0]
            assert "/finance/chart/" in url
            assert native_timeout > budget
        finally:
            release.set()
            await asyncio.gather(*callers, return_exceptions=True)
            await asyncio.gather(*engine._fx_inflight.values(), return_exceptions=True)
            yfinance.data.YfData.cache_get.cache_clear()


class _Session:
    def __init__(self):
        self.info = {}
        self.persisted: list[FxRateModel] = []

    async def scalar(self, _stmt):
        return "HKD"

    def add_all(self, rows):
        self.persisted.extend(rows)

    async def flush(self):
        pass


@pytest.mark.asyncio
async def test_get_rate_fetches_and_persists_missing_provider_rate(monkeypatch) -> None:
    ledger_id = uuid4()
    session = _Session()

    class _MarketData:
        async def get_fx_pair_rate(self, base_currency, quote_currency):
            assert (base_currency, quote_currency) == ("USD", "HKD")
            return _quote(7.82)

    service = LedgerFxService(market_data_provider=_MarketData())
    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value={}))

    rate = await service.get_rate(
        session=session,
        ledger_id=ledger_id,
        from_currency="USD",
        to_currency="HKD",
        as_of=None,
    )

    assert rate == Decimal("7.8200000000")
    persisted = session.persisted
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
    market_data = AsyncMock()
    market_data.get_historical_fx_pair_rates.return_value = {}
    service = LedgerFxService(market_data_provider=market_data)
    load_snapshot = AsyncMock(return_value={})
    monkeypatch.setattr(service, "_load_snapshot", load_snapshot)

    ledger_id = uuid4()
    as_of = datetime(2025, 5, 14, tzinfo=UTC)
    session = _Session()
    with pytest.raises(MissingFxRatesError):
        await service.get_rate(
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
    assert session.persisted == []
    market_data.get_fx_pair_rate.assert_not_awaited()
    market_data.get_historical_fx_pair_rates.assert_awaited_once()


@pytest.mark.asyncio
async def test_historical_rate_fetch_persists_a_dated_close(monkeypatch) -> None:
    session = _Session()
    ledger_id = uuid4()

    class _MarketData:
        async def get_historical_fx_pair_rates(
            self,
            base_currency,
            quote_currency,
            *,
            as_of_dates,
            max_lookback_days,
        ):
            assert (base_currency, quote_currency) == ("USD", "HKD")
            assert as_of_dates == (date(2025, 5, 14),)
            assert max_lookback_days == 7
            return {day: DatedFxRate(day, 7.79) for day in as_of_dates}

    service = LedgerFxService(market_data_provider=_MarketData())
    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value={}))

    rate = await service.get_rate(
        session=session,
        ledger_id=ledger_id,
        from_currency="USD",
        to_currency="HKD",
        as_of=date(2025, 5, 14),
    )

    assert rate == Decimal("7.7900000000")
    persisted = session.persisted
    assert len(persisted) == 1
    assert persisted[0].as_of.date() == date(2025, 5, 14)
    assert persisted[0].source == "market_data"


@pytest.mark.asyncio
async def test_get_rate_raises_structured_missing_fx_when_provider_has_no_rate(
    monkeypatch,
) -> None:
    class _MarketData:
        async def get_fx_pair_rate(self, *_args, **_kwargs):
            return _quote(None, "THB", "HKD")

    service = LedgerFxService(market_data_provider=_MarketData())
    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value={}))

    with pytest.raises(MissingFxRatesError) as exc:
        await service.get_rate(
            session=_Session(),
            ledger_id=uuid4(),
            from_currency="THB",
            to_currency="HKD",
            as_of=None,
        )

    assert exc.value.missing_fx_rates == [{"from": "THB", "to": "HKD"}]
