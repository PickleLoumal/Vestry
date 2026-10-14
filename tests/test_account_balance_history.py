from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.ledger.services import account_balance_history as history


def test_history_sampling_is_bounded_and_keeps_endpoints():
    start, end = date(1990, 1, 1), date(2026, 10, 14)
    points = history.history_dates(start, end)
    assert len(points) == 367
    assert points[0] == start and points[-1] == end
    assert len(set(points)) == len(points)
    assert history.history_dates(end, start) == []


@pytest.mark.asyncio
async def test_history_clips_to_opening_and_preserves_missing_credit_history(
    monkeypatch,
):
    day = date(2026, 10, 14)
    account = SimpleNamespace(
        id="card",
        ledger_id="ledger",
        opening_balance_as_of=day,
        type="credit_card",
        currency="HKD",
    )
    monkeypatch.setattr(history, "account_history_starts", AsyncMock(return_value={}))
    balances = AsyncMock(return_value={day: {"card": Decimal("-100")}})
    monkeypatch.setattr(history, "compute_account_balance_series", balances)
    exposure = SimpleNamespace(history_available=False)
    monkeypatch.setattr(
        history,
        "load_installment_exposure_series",
        AsyncMock(return_value={day: [exposure]}),
    )
    result = await history.read_account_balance_history(
        session=object(),
        account=account,
        start=date(2026, 9, 14),
        end=day,
        fx=AsyncMock(),
    )
    assert balances.call_args.kwargs["as_of_dates"] == [day]
    assert result["points"] == [{"date": day, "balance": None}]


@pytest.mark.asyncio
async def test_credit_history_includes_native_currency_installment_exposure(
    monkeypatch,
):
    day = date(2026, 10, 14)
    account = SimpleNamespace(
        id="card",
        ledger_id="ledger",
        opening_balance_as_of=day,
        type="credit_card",
        currency="HKD",
    )
    monkeypatch.setattr(history, "account_history_starts", AsyncMock(return_value={}))
    monkeypatch.setattr(
        history,
        "compute_account_balance_series",
        AsyncMock(return_value={day: {"card": Decimal("-100")}}),
    )
    exposure = SimpleNamespace(
        history_available=True,
        contractual_remaining_amount=Decimal("10"),
        currency="USD",
    )
    monkeypatch.setattr(
        history,
        "load_installment_exposure_series",
        AsyncMock(return_value={day: [exposure]}),
    )
    fx = SimpleNamespace(get_rate=AsyncMock(return_value=Decimal("7.8")))
    result = await history.read_account_balance_history(
        session=object(), account=account, start=None, end=day, fx=fx
    )
    assert result["points"][0]["balance"] == Decimal("-178")
    assert fx.get_rate.call_args.kwargs["as_of"] == day


@pytest.mark.asyncio
async def test_history_route_passes_exact_dates():
    from vestry.presentation.routers.accounts import account_balance_history

    start, end = date(2026, 8, 1), date(2026, 8, 31)
    repo = SimpleNamespace(
        get_balance_history=AsyncMock(
            return_value={
                "account_id": "account",
                "currency": "HKD",
                "covered_from": start,
                "points": [],
            }
        )
    )
    await account_balance_history(repo, "account", start_date=start, end_date=end)
    repo.get_balance_history.assert_awaited_once_with(
        "account",
        months=1,
        start_date=start,
        end_date=end,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "start,end",
    [
        (date(2026, 8, 1), None),
        (None, date(2026, 8, 31)),
        (date(2026, 9, 1), date(2026, 8, 31)),
    ],
)
async def test_history_route_rejects_incomplete_or_reversed_dates(start, end):
    from fastapi import HTTPException

    from vestry.presentation.routers.accounts import account_balance_history

    repo = SimpleNamespace(get_balance_history=AsyncMock())
    with pytest.raises(HTTPException) as error:
        await account_balance_history(repo, "account", start_date=start, end_date=end)
    assert error.value.status_code == 422
    repo.get_balance_history.assert_not_called()
