from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.agents.quant.engines import market_data as market_data_module
from vestry.ledger.models import FxRateModel
from vestry.ledger.repositories.fx import (
    LedgerFxService,
    MissingFxRatesError,
    resolve_rate_from_snapshot,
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
async def test_fx_provider_calls_are_singleflight_across_engine_instances() -> None:
    calls = 0
    release = asyncio.Event()

    class _Scout:
        async def snapshot(self, pairs):
            nonlocal calls
            calls += 1
            await release.wait()
            return {pairs[0]: type("Quote", (), {"price": 7.8})()}

    first = market_data_module.MarketDataEngine(scout_sources=_Scout())
    second = market_data_module.MarketDataEngine(scout_sources=_Scout())
    task_one = asyncio.create_task(
        first.get_fx_pair_rate("USD", "HKD", allow_fallback=False)
    )
    task_two = asyncio.create_task(
        second.get_fx_pair_rate("USD", "HKD", allow_fallback=False)
    )
    await asyncio.sleep(0)
    release.set()

    assert await task_one == 7.8
    assert await task_two == 7.8
    assert calls == 1


@pytest.mark.asyncio
async def test_stalled_fx_provider_cannot_starve_database_capacity(monkeypatch) -> None:
    """Provider latency is bounded before callers can exhaust a six-slot pool."""

    calls = 0
    never_returns = asyncio.Event()
    database_slots = asyncio.Semaphore(6)
    leased_slots = 0
    pool_saturated = asyncio.Event()

    class _Scout:
        async def snapshot(self, _pairs):
            nonlocal calls
            calls += 1
            await never_returns.wait()
            return {}

    monkeypatch.setattr(market_data_module, "_FX_PROVIDER_TIMEOUT_SECONDS", 0.02)
    monkeypatch.setattr(market_data_module, "yf", None)

    async def request_holding_a_database_session() -> float | None:
        nonlocal leased_slots
        async with database_slots:
            leased_slots += 1
            if leased_slots == 6:
                pool_saturated.set()
            engine = market_data_module.MarketDataEngine(scout_sources=_Scout())
            try:
                return await engine.get_fx_pair_rate(
                    "USD", "HKD", allow_fallback=False
                )
            finally:
                leased_slots -= 1

    requests = [
        asyncio.create_task(request_holding_a_database_session())
        for _ in range(12)
    ]
    await asyncio.wait_for(pool_saturated.wait(), timeout=0.1)

    # A scheduler tick uses the same capacity. It must acquire a slot well
    # before the production pool's ten-second timeout even if FX is stalled.
    await asyncio.wait_for(database_slots.acquire(), timeout=0.25)
    database_slots.release()

    assert await asyncio.gather(*requests) == [None] * 12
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
        async def get_fx_pair_rate(
            self,
            base_currency,
            quote_currency,
            *,
            allow_fallback,
        ):
            assert (base_currency, quote_currency, allow_fallback) == (
                "USD",
                "HKD",
                False,
            )
            return 7.82

    service = LedgerFxService()
    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value={}))
    monkeypatch.setattr(
        "vestry.ledger.repositories.fx._new_market_data_engine",
        _MarketData,
    )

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
    service = LedgerFxService()
    load_snapshot = AsyncMock(return_value={})
    monkeypatch.setattr(service, "_load_snapshot", load_snapshot)
    monkeypatch.setattr(
        "vestry.ledger.repositories.fx._new_market_data_engine",
        lambda: market_data,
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

    assert load_snapshot.await_count == 2
    assert all(
        call.kwargs["max_age_days"] == 7
        for call in load_snapshot.await_args_list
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

    service = LedgerFxService()
    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value={}))
    monkeypatch.setattr(
        "vestry.ledger.repositories.fx._new_market_data_engine",
        _MarketData,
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
            return None

    service = LedgerFxService()
    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value={}))
    monkeypatch.setattr(
        "vestry.ledger.repositories.fx._new_market_data_engine",
        _MarketData,
    )

    with pytest.raises(MissingFxRatesError) as exc:
        await service._get_rate_with_session(
            session=_Session(),
            ledger_id=uuid4(),
            from_currency="THB",
            to_currency="HKD",
            as_of=None,
        )

    assert exc.value.missing_fx_rates == [{"from": "THB", "to": "HKD"}]
