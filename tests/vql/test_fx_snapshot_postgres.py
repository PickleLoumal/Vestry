"""Market-cache misses cannot write through a financial read snapshot."""

import os
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, text

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.ledger.db import ledger_read_snapshot_scope, session_scope
from vestry.ledger.models import FxRateModel
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.market.models import DatedFxRate

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize("explicit_session", [False, True])
@pytest.mark.parametrize("historical", [False, True])
async def test_fx_cache_has_its_own_commit_while_ledger_snapshot_is_unchanged(
    card_case, explicit_session, historical
):
    class Provider:
        async def get_fx_pair_rate(self, base, quote):
            return SimpleNamespace(
                base_currency=base,
                quote_currency=quote,
                rate=Decimal("0.96"),
                rate_as_of="2026-10-16",
            )

        async def get_historical_fx_pair_rates(
            self, base, quote, *, as_of_dates, max_lookback_days
        ):
            assert (base, quote, max_lookback_days) == ("EUR", "CHF", 7)
            return {day: DatedFxRate(day, 0.96) for day in as_of_dates}

    ledger = card_case["ledger"]
    fx = LedgerFxService(market_data_provider=Provider(), ledger_id=str(ledger))
    count = (
        select(func.count())
        .select_from(FxRateModel)
        .where(
            FxRateModel.ledger_id == ledger,
            FxRateModel.base_currency == "EUR",
            FxRateModel.quote_currency == "CHF",
        )
    )
    async with ledger_read_snapshot_scope() as snapshot:
        before = await snapshot.scalar(count)
        rate = await fx.get_rate(
            "EUR",
            "CHF",
            as_of=date(2026, 10, 16) if historical else None,
            session=snapshot if explicit_session else None,
            ledger_id=ledger,
        )
        assert rate == Decimal("0.96")
        assert await snapshot.scalar(text("SHOW transaction_read_only")) == "on"
        assert await snapshot.scalar(count) == before
    async with session_scope() as session:
        assert await session.scalar(count) == before + 1


async def test_market_close_preserves_day_and_orientation_across_valuation_dates(
    card_case,
):
    """An older direct quote and a newer inverse cannot shadow each other on reload."""
    from datetime import UTC, datetime

    from tests.support.vql_projection import scalar_datasets
    from vestry.application.services.vql import build_domain_engine

    monday, friday = date(2026, 7, 6), date(2026, 7, 10)
    first, second = date(2026, 7, 13), date(2026, 7, 14)

    class Provider:
        async def get_historical_fx_pair_rates(
            self, base, quote, *, as_of_dates, max_lookback_days
        ):
            assert (base, quote, max_lookback_days) == ("CHF", "SGD", 7)
            assert as_of_dates == (first, second)
            return {
                first: DatedFxRate(monday, 1.25),
                second: DatedFxRate(friday, 0.5, inverted=True),
            }

    provider = Provider()
    ledger_id = card_case["ledger"]
    async with session_scope() as session:
        session.add(
            FxRateModel(
                ledger_id=ledger_id,
                base_currency="CHF",
                quote_currency="SGD",
                rate=Decimal("9"),
                as_of=datetime(2026, 7, 13, tzinfo=UTC),
                source="market_data",
                date_basis="valuation_request",
            )
        )
    fx = LedgerFxService(market_data_provider=provider, ledger_id=str(ledger_id))
    requests = tuple(("CHF", "SGD", day) for day in (first, second))
    expected = {requests[0]: Decimal("1.25"), requests[1]: Decimal("2")}
    assert await fx.ensure_historical_rates(requests, ledger_id=ledger_id) == expected
    assert await fx.ensure_historical_rates(requests, ledger_id=ledger_id) == expected

    assert await fx.get_rate("CHF", "SGD", as_of=first) == Decimal("1.25")

    engine = build_domain_engine(provider)

    async def observations(day):
        result = await engine.execute(
            {
                "queries": [
                    {
                        "name": "rates",
                        "domain": "financial",
                        "view": "fx",
                        "parameters": {"as_of": day},
                    }
                ],
                "views": [
                    {
                        "name": "selection",
                        "source": "rates",
                        "where": [
                            {
                                "field": "base_currency",
                                "op": "in",
                                "value": ["CHF", "SGD"],
                            }
                        ],
                        "columns": [
                            "base_currency",
                            "quote_currency",
                            "rate",
                            "observed_at",
                        ],
                    }
                ],
            }
        )
        return {
            (row["base_currency"], row["quote_currency"]): row["observed_at"][:10]
            for row in scalar_datasets(result)["selection"]["rows"]
        }

    assert await observations(first.isoformat()) == {
        ("CHF", "SGD"): monday.isoformat(),
        ("SGD", "CHF"): friday.isoformat(),
    }
    assert await observations(second.isoformat()) == {
        ("SGD", "CHF"): friday.isoformat()
    }
    assert await observations("2026-07-18") == {}


async def test_historical_cutoff_never_fetches_unrecorded_quotes(card_case):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock

    provider = SimpleNamespace(get_historical_fx_pair_rates=AsyncMock(return_value={}))
    ledger = card_case["ledger"]
    fx = LedgerFxService(market_data_provider=provider, ledger_id=str(ledger))
    day = date(2026, 7, 1)
    async with session_scope() as session:
        session.add(
            FxRateModel(
                ledger_id=ledger,
                base_currency="CHF",
                quote_currency="SGD",
                rate=Decimal(2),
                as_of=datetime(2026, 7, 1, tzinfo=UTC),
                created_at=datetime(2026, 7, 3, tzinfo=UTC),
                source="delayed-close",
            )
        )
    request = ("CHF", "SGD", day)
    assert (
        await fx.ensure_historical_rates(
            [request], ledger_id=ledger, known_at=datetime(2026, 7, 2, tzinfo=UTC)
        )
        == {}
    )
    assert await fx.ensure_historical_rates(
        [request], ledger_id=ledger, known_at=datetime(2026, 7, 3, tzinfo=UTC)
    ) == {request: Decimal(2)}
    # The recorded-time cutoff cannot make an old price fresh at valuation.
    assert await fx.ensure_historical_rates(
        [("CHF", "SGD", date(2026, 7, 20))],
        ledger_id=ledger,
        known_at=datetime(2026, 7, 3, tzinfo=UTC),
    ) == {}
    provider.get_historical_fx_pair_rates.assert_not_awaited()
