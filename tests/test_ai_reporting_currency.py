from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.presentation.routers import ai_usage as api


@pytest.mark.parametrize(
    "currency,rate", [("HKD", "7.8"), ("EUR", ".91"), ("USD", "1")]
)
async def test_conversion_uses_authenticated_owner_and_account_currency(
    monkeypatch, currency, rate
):
    calls = []

    class Repository:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        async def find_existing_reporting_context(self):
            return SimpleNamespace(ledger_id="ledger-1", reporting_currency=currency)

    get_rate = AsyncMock(return_value=Decimal(rate))

    def fx(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(get_rate=get_rate)

    monkeypatch.setattr(api, "LedgerRepository", Repository)
    monkeypatch.setattr(api, "LedgerFxService", fx)
    monkeypatch.setattr(api, "get_market_data_engine", lambda: "market")
    result = await api.get_ai_reporting_currency(SimpleNamespace(actor="owner-1"))
    assert result.currency == currency
    assert Decimal(result.usd_rate) == Decimal(rate)
    assert calls[0] == {"owner_user_id": "owner-1"}
    assert calls[1]["owner_user_id"] == "owner-1"
    assert calls[1]["ledger_id"] == "ledger-1"
    get_rate.assert_awaited_once_with("USD", currency, as_of=result.as_of)


async def test_missing_fx_is_not_one_to_one(monkeypatch):
    monkeypatch.setattr(
        api,
        "LedgerRepository",
        lambda **_: SimpleNamespace(
            find_existing_reporting_context=AsyncMock(
                return_value=SimpleNamespace(
                    ledger_id="ledger", reporting_currency="HKD"
                )
            )
        ),
    )
    monkeypatch.setattr(api, "get_market_data_engine", lambda: "market")
    monkeypatch.setattr(
        api,
        "LedgerFxService",
        lambda **_: SimpleNamespace(
            get_rate=AsyncMock(
                side_effect=MissingFxRatesError([{"from": "USD", "to": "HKD"}])
            )
        ),
    )
    result = await api.get_ai_reporting_currency(SimpleNamespace(actor="owner"))
    assert result.currency == "HKD"
    assert result.usd_rate is None


async def test_no_ledger_does_not_create_one_or_fetch_fx(monkeypatch):
    monkeypatch.setattr(
        api,
        "LedgerRepository",
        lambda **_: SimpleNamespace(
            find_existing_reporting_context=AsyncMock(return_value=None)
        ),
    )
    result = await api.get_ai_reporting_currency(SimpleNamespace(actor="owner"))
    assert result.currency is None
    assert result.usd_rate is None
