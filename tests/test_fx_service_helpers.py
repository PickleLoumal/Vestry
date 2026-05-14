from __future__ import annotations

from datetime import UTC, datetime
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
        async def get_fx_pair_rate(self, base_currency, quote_currency, *, allow_fallback):
            assert (base_currency, quote_currency, allow_fallback) == ("USD", "HKD", False)
            return 7.82

    service = LedgerFxService()
    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value={}))
    monkeypatch.setattr("vestry.ledger.repositories.fx._new_market_data_engine", _MarketData)

    rate = await service._get_rate_with_session(
        session=_Session(),
        ledger_id=ledger_id,
        from_currency="USD",
        to_currency="HKD",
        as_of=datetime(2026, 5, 14, tzinfo=UTC),
    )

    assert rate == Decimal("7.8200000000")
    assert len(persisted) == 1
    assert persisted[0].ledger_id == ledger_id
    assert persisted[0].base_currency == "USD"
    assert persisted[0].quote_currency == "HKD"
    assert persisted[0].rate == Decimal("7.8200000000")
    assert persisted[0].source == "market_data"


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
    monkeypatch.setattr("vestry.ledger.repositories.fx._new_market_data_engine", _MarketData)

    with pytest.raises(MissingFxRatesError) as exc:
        await service._get_rate_with_session(
            session=_Session(),
            ledger_id=uuid4(),
            from_currency="THB",
            to_currency="HKD",
            as_of=None,
        )

    assert exc.value.missing_fx_rates == [{"from": "THB", "to": "HKD"}]
