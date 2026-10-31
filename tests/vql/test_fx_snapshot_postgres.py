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

        async def get_historical_fx_pair_rates(self, base, quote, *, as_of_dates):
            return {day: Decimal("0.96") for day in as_of_dates}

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
