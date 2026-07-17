from __future__ import annotations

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
