"""Stored ticks and provider daily closes honor the same UTC valuation instant."""

import os
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.domain.fx import MissingFxRatesError
from vestry.ledger.db import session_scope
from vestry.ledger.models import FxRateModel
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.market.models import DatedFxRate

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize("explicit_session", [False, True])
async def test_intraday_miss_cannot_use_a_future_tick(card_case, explicit_session):
    ledger_id = card_case["ledger"]
    market = AsyncMock()
    market.get_historical_fx_pair_rates.return_value = {}
    fx = LedgerFxService(market_data_provider=market, ledger_id=str(ledger_id))
    cutoff = datetime(2026, 9, 21, 12, tzinfo=UTC)
    async with session_scope() as writer:
        writer.add(
            FxRateModel(
                ledger_id=ledger_id,
                as_of=cutoff + timedelta(hours=5),
                base_currency="CHF",
                quote_currency="SGD",
                rate=Decimal("3"),
                source="test",
            )
        )

    async with session_scope() if explicit_session else nullcontext(None) as session:
        with pytest.raises(MissingFxRatesError):
            await fx.get_rate("CHF", "SGD", as_of=cutoff, session=session)
        market.get_historical_fx_pair_rates.assert_awaited_once_with(
            "CHF", "SGD", as_of_dates=(date(2026, 9, 20),), max_lookback_days=6
        )
        assert await fx.get_rate(
            "CHF", "SGD", as_of=cutoff.date(), session=session
        ) == Decimal("3")


@pytest.mark.parametrize("explicit_session", [False, True])
async def test_intraday_daily_close_matches_on_a_cold_and_warm_cache(
    card_case, explicit_session
):
    market = AsyncMock()
    # At 07:00 UTC on Sep 21, the Sep 20 close is available, the Sep 21
    # close is still in the future and Sep 13 is outside the seven-day window.
    prior_day = date(2026, 9, 20)
    market.get_historical_fx_pair_rates.return_value = {
        prior_day: DatedFxRate(prior_day, 2)
    }
    fx = LedgerFxService(
        market_data_provider=market, ledger_id=str(card_case["ledger"])
    )
    # Local time is still Sep 20 in UTC-10. Truncating before converting to UTC
    # would request the Sep 19 close.
    instant = datetime(2026, 9, 20, 21, tzinfo=timezone(timedelta(hours=-10)))
    async with session_scope() if explicit_session else nullcontext(None) as session:
        for _ in range(2):
            assert await fx.get_rate(
                "CHF", "SGD", as_of=instant, session=session
            ) == Decimal(2)
    market.get_historical_fx_pair_rates.assert_awaited_once_with(
        "CHF", "SGD", as_of_dates=(prior_day,), max_lookback_days=6
    )


async def test_intraday_window_excludes_expired_direct_before_choosing_inverse(
    card_case, monkeypatch
):
    import sys
    from types import SimpleNamespace

    import pandas as pd

    from vestry.market.engine import MarketDataEngine

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, **_kwargs):
            if self.symbol == "CHFSGD=X":
                return pd.DataFrame(
                    {"Close": [9, 10]},
                    index=pd.to_datetime(["2026-09-13", "2026-09-21"]),
                )
            assert self.symbol == "SGDCHF=X"
            return pd.DataFrame({"Close": [0.5]}, index=pd.to_datetime(["2026-09-14"]))

    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=Ticker))
    fx = LedgerFxService(
        market_data_provider=MarketDataEngine(), ledger_id=str(card_case["ledger"])
    )
    instant = datetime(2026, 9, 21, 12, tzinfo=UTC)
    for _ in range(2):
        assert await fx.get_rate("CHF", "SGD", as_of=instant) == Decimal(2)
