from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import inspect

from vestry.ledger.models import SubscriptionModel
from vestry.ledger.repositories.subscription import (
    InvalidSubscriptionMoneyError,
    LedgerSubscriptionRepository,
    normalize_subscription_money,
)


class _Rows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def scalars(self) -> _Rows:
        return self

    def all(self) -> list[object]:
        return self._rows


class _AutoPostSession:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    async def execute(self, _statement: object) -> _Rows:
        return _Rows(self._rows)

    async def get(self, _model: object, _key: object) -> None:
        return None

    @asynccontextmanager
    async def begin_nested(self):
        raise AssertionError("invalid money must fail before posting")
        yield


@pytest.mark.asyncio
async def test_subscription_serializer_refreshes_server_updated_timestamp() -> None:
    updated_at = datetime(2026, 8, 10, tzinfo=timezone.utc)
    row = SubscriptionModel(
        name="Linear",
        amount=Decimal("36"),
        currency="USD",
        account_id=uuid4(),
        tags=[],
        updated_at=updated_at,
    )
    state = inspect(row)
    state.expired_attributes.add("updated_at")
    row.__dict__.pop("updated_at", None)
    session = SimpleNamespace(refresh=AsyncMock())

    await LedgerSubscriptionRepository._refresh_server_managed_fields(
        session=session,
        row=row,
    )

    session.refresh.assert_awaited_once_with(
        row,
        attribute_names=["updated_at"],
    )


@pytest.mark.parametrize(
    ("amount", "currency", "message"),
    [
        (Decimal("100.1"), "JPY", "JPY supports 0 minor units"),
        (Decimal("1.0001"), "KWD", "KWD supports 3 minor units"),
    ],
)
def test_subscription_money_boundary_rejects_non_iso_precision(
    amount: Decimal,
    currency: str,
    message: str,
) -> None:
    with pytest.raises(InvalidSubscriptionMoneyError, match=message):
        normalize_subscription_money(amount, currency)


@pytest.mark.asyncio
async def test_auto_post_reports_invalid_money_on_every_retry(monkeypatch) -> None:
    ledger_id = uuid4()
    rows = [
        SimpleNamespace(
            id=uuid4(),
            name="Invalid JPY",
            amount=Decimal("100.1"),
            currency="JPY",
        ),
        SimpleNamespace(
            id=uuid4(),
            name="Invalid KWD",
            amount=Decimal("1.0001"),
            currency="KWD",
        ),
    ]
    session = _AutoPostSession(rows)

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerSubscriptionRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.subscription.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_transaction_module", object)
    monkeypatch.setattr(repo, "_get_fx_service", object)

    first = await repo.run_auto_post(as_of=date(2026, 8, 7))
    second = await repo.run_auto_post(as_of=date(2026, 8, 7))

    for result in (first, second):
        assert result["status"] == "unavailable"
        assert result["posted_count"] == 0
        assert result["failure_count"] == 2
        assert [item["code"] for item in result["failures"]] == [
            "contract_invalid",
            "contract_invalid",
        ]
        assert "JPY supports 0 minor units" in result["failures"][0]["message"]
        assert "KWD supports 3 minor units" in result["failures"][1]["message"]


@pytest.mark.asyncio
async def test_auto_post_owns_the_default_business_date_seam(monkeypatch) -> None:
    ledger_id = uuid4()
    session = _AutoPostSession([])

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerSubscriptionRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.subscription.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_transaction_module", object)
    monkeypatch.setattr(repo, "_get_fx_service", object)
    monkeypatch.setattr(
        "vestry.ledger.repositories.subscription.ledger_business_date",
        lambda: date(2026, 8, 7),
    )

    result = await repo.run_auto_post()

    assert result == {
        "as_of": "2026-08-07",
        "status": "available",
        "posted_count": 0,
        "posted": [],
        "failure_count": 0,
        "failures": [],
    }
