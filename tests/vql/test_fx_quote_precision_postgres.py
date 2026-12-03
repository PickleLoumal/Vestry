"""Point, batch and VQL reads must share the same unrounded source price."""

import os
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import session_scope
from vestry.ledger.models import FxRateModel
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.market.models import DatedFxRate

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize("historical", [False, True])
async def test_small_quote_survives_inversion_and_cache_reuse(card_case, historical):
    ledger_id = card_case["ledger"]
    day = date(2026, 9, 18)
    close = 0.0000384615384615
    price = Decimal(str(close))
    application_rate = Decimal("26000.0000000260")
    provider = AsyncMock()
    provider.get_historical_fx_pair_rates.return_value = {
        day: DatedFxRate(day, close, inverted=True)
    }
    provider.get_fx_pair_rate.return_value = SimpleNamespace(
        base_currency="VND",
        quote_currency="USD",
        rate=close,
        rate_as_of=day.isoformat(),
    )
    service = LedgerFxService(market_data_provider=provider, ledger_id=str(ledger_id))
    request = ("USD", "VND", day)
    if historical:
        assert await service.ensure_historical_rates([request]) == {
            request: application_rate
        }
    else:
        assert await service.get_rate("VND", "USD") == Decimal("0.0000384615")

    async with session_scope() as db:
        stored = await db.scalar(
            select(FxRateModel).where(
                FxRateModel.ledger_id == ledger_id,
                FxRateModel.base_currency == "VND",
                FxRateModel.quote_currency == "USD",
            )
        )
        assert stored.rate == price
    assert await service.ensure_historical_rates([request]) == {
        request: application_rate
    }
    assert await service.convert_amount(
        Decimal(100), "USD", "VND", as_of=day, precision="1"
    ) == Decimal(2600000)
    assert provider.get_historical_fx_pair_rates.await_count == int(historical)
    assert provider.get_fx_pair_rate.await_count == int(not historical)

    engine = build_domain_engine(provider)
    result = await engine.execute(
        {
            "queries": [
                {
                    "name": "source",
                    "domain": "financial",
                    "view": "fx",
                    "parameters": {"as_of": day.isoformat()},
                }
            ],
            "views": [
                {
                    "name": "prices",
                    "source": "source",
                    "where": [{"field": "base_currency", "op": "eq", "value": "VND"}],
                    "columns": ["rate"],
                }
            ],
        }
    )
    rows = scalar_datasets(result)["prices"]["rows"]
    assert [Decimal(str(row["rate"])) for row in rows] == [price]
