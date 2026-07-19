from __future__ import annotations

import inspect
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import AccountModel
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository


class _FakeScalarResult:
    def __init__(self, values: list[object]) -> None:
        self._values = values

    def all(self) -> list[object]:
        return self._values


class _FakeExecuteResult:
    def __init__(self, values: list[object]) -> None:
        self._values = values

    def scalars(self) -> _FakeScalarResult:
        return _FakeScalarResult(self._values)

    def all(self) -> list[object]:
        return self._values


class _NestedTransaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_exc_info: object) -> None:
        return None


class _AutoPostSession:
    def __init__(
        self,
        *,
        subscription: SimpleNamespace,
        account: SimpleNamespace,
        existing_external_refs: list[str],
        transactions: list[tuple] | None = None,
    ) -> None:
        self._subscription = subscription
        self._account = account
        self._existing_external_refs = existing_external_refs
        self._transactions = transactions or []
        self._execute_calls = 0

    async def execute(self, _stmt: object) -> _FakeExecuteResult:
        self._execute_calls += 1
        if self._execute_calls == 1:
            return _FakeExecuteResult([self._subscription])
        if self._execute_calls in {2, 3}:
            return _FakeExecuteResult(self._existing_external_refs)
        if self._execute_calls == 4:
            return _FakeExecuteResult(self._transactions)
        return _FakeExecuteResult([])

    async def get(self, model: object, key: object) -> SimpleNamespace | None:
        if model is AccountModel and key == self._account.id:
            return self._account
        return None

    def begin_nested(self) -> _NestedTransaction:
        return _NestedTransaction()


class _PaidHistorySession:
    def __init__(
        self,
        *,
        external_refs: list[str],
        transactions: list[tuple[date, str, Decimal, str | None, str | None]],
    ) -> None:
        self._external_refs = external_refs
        self._transactions = transactions
        self._execute_calls = 0

    async def execute(self, _stmt: object) -> _FakeExecuteResult:
        self._execute_calls += 1
        if self._execute_calls == 1:
            return _FakeExecuteResult(self._external_refs)
        if self._execute_calls == 2:
            return _FakeExecuteResult([])
        return _FakeExecuteResult(self._transactions)


class _CapturingWriteService:
    def __init__(self) -> None:
        self.payloads: list[dict[str, object]] = []

    async def create_transaction(self, payload, **_kwargs):
        self.payloads.append(payload)
        return {"transaction": {"id": str(uuid4())}}


class _FixedFxService:
    async def get_rate(self, *_args, **_kwargs) -> Decimal:
        return Decimal("6.8028251913")

    async def convert_amount(self, *_args, **_kwargs) -> Decimal:
        return Decimal("115.57")


def test_subscription_repository_create_signature_rejects_stale_alias() -> None:
    params = inspect.signature(LedgerSubscriptionRepository.create).parameters

    assert "billing_anchor_date" in params
    assert "next_billing_date" not in params


@pytest.mark.asyncio
async def test_subscription_repository_create_rejects_next_billing_date_alias() -> None:
    repo = LedgerSubscriptionRepository()

    with pytest.raises(TypeError, match="next_billing_date"):
        await repo.create(
            name="Netflix",
            amount=Decimal("18.00"),
            currency="HKD",
            frequency="monthly",
            next_billing_date=date(2026, 5, 3),
            category_id=None,
            account_id=str(uuid4()),
        )


@pytest.mark.asyncio
async def test_subscription_repository_update_rejects_next_billing_date_alias(
    monkeypatch,
) -> None:
    @asynccontextmanager
    async def _fake_session_scope():
        yield SimpleNamespace(get=AsyncMock(return_value=None))

    repo = LedgerSubscriptionRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.subscription.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=uuid4()))

    with pytest.raises(TypeError, match="next_billing_date"):
        await repo.update(str(uuid4()), next_billing_date=date(2026, 5, 3))


@pytest.mark.asyncio
async def test_auto_post_backfills_unposted_anchor_occurrences_and_skips_existing(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    subscription_id = uuid4()
    account_id = uuid4()
    existing_ref = f"subscription:{subscription_id}:2026-04-03"
    subscription = SimpleNamespace(
        id=subscription_id,
        ledger_id=ledger_id,
        name="Netflix",
        amount=Decimal("18.00"),
        currency="HKD",
        frequency="monthly",
        billing_anchor_date=date(2026, 5, 3),
        category_id=None,
        account_id=account_id,
        tags=[],
        auto_post=True,
        active=True,
        created_at=datetime(2026, 2, 20, tzinfo=timezone.utc),
    )
    account = SimpleNamespace(id=account_id, ledger_id=ledger_id, currency="HKD")
    session = _AutoPostSession(
        subscription=subscription,
        account=account,
        existing_external_refs=[existing_ref],
    )
    write_service = _CapturingWriteService()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerSubscriptionRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.subscription.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_write_service", lambda: write_service)

    result = await repo.run_auto_post(as_of=date(2026, 5, 27))

    posted_dates = [payload["date"] for payload in write_service.payloads]
    external_refs = [payload["external_ref"] for payload in write_service.payloads]

    assert posted_dates == ["2026-03-03", "2026-05-03"]
    assert external_refs == [
        f"subscription:{subscription_id}:2026-03-03",
        f"subscription:{subscription_id}:2026-05-03",
    ]
    assert result["posted_count"] == 2
    assert [item["posted_date"] for item in result["posted"]] == [
        "2026-03-03",
        "2026-05-03",
    ]
    assert result["posted"][-1]["next_due_date"] == "2026-06-03"


@pytest.mark.asyncio
async def test_auto_post_posts_recently_backdated_anchor_after_subscription_create(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    subscription_id = uuid4()
    account_id = uuid4()
    subscription = SimpleNamespace(
        id=subscription_id,
        ledger_id=ledger_id,
        name="New Service",
        amount=Decimal("28.00"),
        currency="HKD",
        frequency="monthly",
        billing_anchor_date=date(2026, 7, 3),
        category_id=None,
        account_id=account_id,
        tags=[],
        auto_post=True,
        active=True,
        created_at=datetime(2026, 7, 6, tzinfo=timezone.utc),
    )
    account = SimpleNamespace(id=account_id, ledger_id=ledger_id, currency="HKD")
    session = _AutoPostSession(
        subscription=subscription,
        account=account,
        existing_external_refs=[],
    )
    write_service = _CapturingWriteService()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerSubscriptionRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.subscription.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_write_service", lambda: write_service)

    result = await repo.run_auto_post(as_of=date(2026, 7, 6))

    assert [payload["date"] for payload in write_service.payloads] == ["2026-07-03"]
    assert [payload["external_ref"] for payload in write_service.payloads] == [
        f"subscription:{subscription_id}:2026-07-03"
    ]
    assert result["posted_count"] == 1
    assert result["posted"][0]["posted_date"] == "2026-07-03"
    assert result["posted"][0]["next_due_date"] == "2026-08-03"


@pytest.mark.asyncio
async def test_auto_post_does_not_duplicate_imported_foreign_currency_occurrence(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    subscription_id = uuid4()
    account_id = uuid4()
    subscription = SimpleNamespace(
        id=subscription_id,
        ledger_id=ledger_id,
        name="RIZE",
        amount=Decimal("16.99"),
        currency="USD",
        frequency="monthly",
        billing_anchor_date=date(2026, 7, 9),
        category_id=None,
        account_id=account_id,
        tags=["Fixed Expenses"],
        auto_post=True,
        active=True,
        created_at=datetime(2026, 7, 19, tzinfo=timezone.utc),
    )
    account = SimpleNamespace(id=account_id, ledger_id=ledger_id, currency="CNY")
    session = _AutoPostSession(
        subscription=subscription,
        account=account,
        existing_external_refs=[],
        transactions=[
            (
                date(2026, 7, 9),
                "RIZE",
                Decimal("-115.57"),
                "CNY",
                None,
                None,
                Decimal("16.99"),
                "USD",
            ),
        ],
    )
    write_service = _CapturingWriteService()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerSubscriptionRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.subscription.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_write_service", lambda: write_service)
    monkeypatch.setattr(repo, "_get_fx_service", _FixedFxService)

    result = await repo.run_auto_post(as_of=date(2026, 7, 19))

    assert write_service.payloads == []
    assert result["posted_count"] == 0


@pytest.mark.asyncio
async def test_paid_occurrence_dates_match_historical_transactions() -> None:
    subscription_id = uuid4()
    account_id = uuid4()
    row = SimpleNamespace(
        id=subscription_id,
        name="Readwise",
        amount=Decimal("6.50"),
        currency="USD",
        frequency="monthly",
        billing_anchor_date=date(2026, 4, 8),
        account_id=account_id,
        created_at=datetime(2026, 3, 20, tzinfo=timezone.utc),
    )
    session = _PaidHistorySession(
        external_refs=[f"subscription:{subscription_id}:2026-04-08"],
        transactions=[
            (
                date(2026, 5, 8),
                "Readwise",
                Decimal("-6.50"),
                "USD",
                None,
                None,
                None,
                None,
            ),
            (
                date(2026, 5, 9),
                "Readwise",
                Decimal("-5.00"),
                "USD",
                None,
                None,
                None,
                None,
            ),
            (
                date(2026, 5, 10),
                "Other",
                Decimal("-6.50"),
                "USD",
                None,
                None,
                None,
                None,
            ),
            (
                date(2026, 5, 11),
                "Subscription: Readwise",
                Decimal("-1.00"),
                "USD",
                None,
                "subscription_charge",
                None,
                None,
            ),
        ],
    )

    repo = LedgerSubscriptionRepository()
    paid_dates = await repo._load_subscription_paid_occurrence_dates(
        session=session,
        ledger_id=uuid4(),
        row=row,
    )

    assert paid_dates == {
        date(2026, 4, 8),
        date(2026, 5, 8),
        date(2026, 5, 11),
    }


@pytest.mark.asyncio
async def test_paid_occurrence_dates_include_recent_backdated_anchor_tx() -> None:
    subscription_id = uuid4()
    account_id = uuid4()
    row = SimpleNamespace(
        id=subscription_id,
        name="Readwise",
        amount=Decimal("6.50"),
        currency="USD",
        frequency="monthly",
        billing_anchor_date=date(2026, 7, 3),
        account_id=account_id,
        created_at=datetime(2026, 7, 6, tzinfo=timezone.utc),
    )
    session = _PaidHistorySession(
        external_refs=[],
        transactions=[
            (
                date(2026, 7, 3),
                "Readwise",
                Decimal("-6.50"),
                "USD",
                None,
                None,
                None,
                None,
            ),
        ],
    )

    repo = LedgerSubscriptionRepository()
    paid_dates = await repo._load_subscription_paid_occurrence_dates(
        session=session,
        ledger_id=uuid4(),
        row=row,
    )

    assert paid_dates == {date(2026, 7, 3)}


def test_subscription_dict_exposes_paid_occurrence_dates_from_matched_tx() -> None:
    subscription_id = uuid4()
    account_id = uuid4()
    repo = LedgerSubscriptionRepository()
    row = SimpleNamespace(
        id=subscription_id,
        name="Readwise",
        amount=Decimal("6.50"),
        currency="USD",
        frequency="monthly",
        billing_anchor_date=date(2026, 6, 8),
        category_id=None,
        account_id=account_id,
        tags=[],
        auto_post=True,
        active=True,
        created_at=datetime(2026, 3, 20, tzinfo=timezone.utc),
    )

    payload = repo._to_dict(
        row,
        paid_occurrence_dates={date(2026, 4, 8), date(2026, 5, 8)},
        as_of=date(2026, 5, 27),
    )

    assert payload["paid_occurrence_dates"] == ["2026-04-08", "2026-05-08"]
    assert payload["next_due_date"] == "2026-06-08"
