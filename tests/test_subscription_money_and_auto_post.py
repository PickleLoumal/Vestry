from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy import inspect

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.models import SubscriptionModel
from vestry.ledger.repositories.subscription import (
    InvalidSubscriptionMoneyError,
    LedgerSubscriptionRepository,
    StaleSubscriptionVersionError,
    normalize_subscription_money,
)
from vestry.ledger.subscription_recurrence import (
    SubscriptionScheduleRevision,
    project_schedule,
)


@pytest.mark.asyncio
async def test_posting_a_charge_invalidates_the_pending_proposal_snapshot() -> None:
    as_of = date(2026, 9, 9)
    row = SubscriptionModel(
        id=uuid4(),
        name="Railway",
        amount=Decimal("5"),
        currency="USD",
        account_id=uuid4(),
        tags=[],
        version=7,
    )
    revision = SubscriptionScheduleRevision(
        revision_id=str(uuid4()),
        subscription_date=as_of,
        effective_from=as_of,
        effective_until=None,
        timezone="Asia/Hong_Kong",
        frequency="monthly",
    )
    occurrence = project_schedule(
        subscription_id=str(row.id),
        revisions=(revision,),
        posted_due_dates=set(),
        as_of=as_of,
    ).next_due
    transaction_module = SimpleNamespace(
        create=AsyncMock(return_value={"transaction": {"id": str(uuid4())}})
    )
    session = SimpleNamespace(add=Mock(), flush=AsyncMock())
    result = await LedgerSubscriptionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._post_occurrence(
        session=session,
        ledger_id=uuid4(),
        row=row,
        account=SimpleNamespace(id=row.account_id, currency="USD"),
        occurrence=occurrence,
        transaction_module=transaction_module,
        fx_service=None,
        as_of=as_of,
        revisions=(revision,),
        pauses=(),
        posted_dates=set(),
    )
    assert result["next_due_date"] == "2026-10-09"
    with pytest.raises(StaleSubscriptionVersionError):
        LedgerSubscriptionRepository._assert_version(row, 7)
    transaction_module.create.assert_awaited_once()


class _Rows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def mappings(self):
        return self

    def __iter__(self):
        return iter(self._rows)

    def scalars(self) -> _Rows:
        return self

    def all(self) -> list[object]:
        return self._rows


class _AutoPostSession:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    async def execute(self, statement: object) -> _Rows:
        return _Rows(
            self._rows
            if statement.column_descriptions[0]["entity"] is SubscriptionModel
            else []
        )

    async def get(self, _model: object, _key: object) -> None:
        return None

    @asynccontextmanager
    async def begin_nested(self):
        raise AssertionError("invalid money must fail before posting")
        yield


@pytest.mark.asyncio
async def test_subscription_serializer_refreshes_server_updated_timestamp() -> None:
    updated_at = datetime(2026, 8, 10, tzinfo=UTC)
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

    repo = LedgerSubscriptionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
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

    repo = LedgerSubscriptionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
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
