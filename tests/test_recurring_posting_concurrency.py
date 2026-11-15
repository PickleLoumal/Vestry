"""Real recurring repository locks/bindings/outbox; journal adapter is isolated.

This covers scheduling concurrency and rollback, not journal balance projection.
"""

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from uuid import uuid4

import asyncpg
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.models import (
    AccountModel,
    AutomationEventOutboxModel,
    Base,
    CategoryModel,
    LedgerModel,
    SubscriptionModel,
    SubscriptionOccurrenceBindingModel,
    SubscriptionPauseModel,
    SubscriptionScheduleRevisionModel,
    TransactionAggregateModel,
)
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_journal", [False, True])
async def test_multiple_workers_share_occurrence_lock_and_atomic_outbox(
    monkeypatch, fail_journal
):
    dsn = os.environ.get("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_POSTGRES_DSN to an isolated PostgreSQL instance")
    schema = "recurring_lock_" + uuid4().hex
    conn = await asyncpg.connect(dsn)
    await conn.execute(f"CREATE SCHEMA {schema}")
    engine = create_async_engine(
        dsn.replace("postgresql://", "postgresql+asyncpg://"),
        connect_args={"server_settings": {"search_path": f"{schema},public"}},
    )
    models = (
        AccountModel,
        AutomationEventOutboxModel,
        CategoryModel,
        LedgerModel,
        SubscriptionModel,
        SubscriptionOccurrenceBindingModel,
        SubscriptionPauseModel,
        SubscriptionScheduleRevisionModel,
        TransactionAggregateModel,
    )
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync: Base.metadata.create_all(
                sync, tables=[m.__table__ for m in models]
            )
        )
    factory = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def session_scope():
        async with factory() as session, session.begin():
            yield session

    monkeypatch.setattr(
        "vestry.ledger.repositories.subscription.session_scope", session_scope
    )
    owner = str(uuid4())
    ledger, account, subscription, revision = (uuid4() for _ in range(4))
    entered, release = asyncio.Event(), asyncio.Event()

    class JournalAdapter:
        async def create(self, _payload, *, session, ledger_id):
            aggregate = TransactionAggregateModel(ledger_id=ledger_id)
            session.add(aggregate)
            await session.flush()
            entered.set()
            await release.wait()
            if fail_journal:
                raise RuntimeError("synthetic journal failure inside transaction")
            return {"transaction": {"id": str(aggregate.id)}}

    monkeypatch.setattr(
        LedgerSubscriptionRepository,
        "_get_transaction_module",
        lambda _: JournalAdapter(),
    )
    monkeypatch.setattr(LedgerSubscriptionRepository, "_get_fx_service", lambda _: None)
    try:
        async with session_scope() as session:
            session.add(
                LedgerModel(
                    id=ledger,
                    name="Synthetic",
                    reporting_currency="HKD",
                    owner_user_id=owner,
                )
            )
            await session.flush()
            session.add(
                AccountModel(
                    id=account,
                    ledger_id=ledger,
                    name="Synthetic card",
                    type="asset",
                    currency="HKD",
                )
            )
            await session.flush()
            session.add(
                SubscriptionModel(
                    id=subscription,
                    ledger_id=ledger,
                    name="Synthetic plan",
                    amount=Decimal("10"),
                    currency="HKD",
                    account_id=account,
                    auto_post=True,
                )
            )
            await session.flush()
            session.add(
                SubscriptionScheduleRevisionModel(
                    id=revision,
                    subscription_id=subscription,
                    frequency="monthly",
                    subscription_date=date(2026, 11, 1),
                    effective_from=date(2026, 11, 1),
                    timezone="Asia/Hong_Kong",
                )
            )
        kwargs = {
            "ledger_id": str(ledger),
            "owner_user_id": owner,
            "market_data_provider": CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        }
        first = asyncio.create_task(
            LedgerSubscriptionRepository(**kwargs).run_auto_post(
                as_of=date(2026, 11, 1)
            )
        )
        await asyncio.wait_for(entered.wait(), timeout=2)
        second = await LedgerSubscriptionRepository(**kwargs).run_auto_post(
            as_of=date(2026, 11, 1)
        )
        assert second["posted_count"] == second["failure_count"] == 0
        release.set()
        result = await first
        assert result["posted_count"] == (0 if fail_journal else 1)
        assert result["failure_count"] == (1 if fail_journal else 0)
        async with session_scope() as session:
            for model in (
                TransactionAggregateModel,
                SubscriptionOccurrenceBindingModel,
                AutomationEventOutboxModel,
            ):
                assert await session.scalar(
                    select(func.count()).select_from(model)
                ) == (0 if fail_journal else 1)
        if not fail_journal:
            assert (
                await LedgerSubscriptionRepository(**kwargs).run_auto_post(
                    as_of=date(2026, 11, 1)
                )
            )["posted_count"] == 0
        with pytest.raises(ValueError, match="Ledger not found"):
            await LedgerSubscriptionRepository(
                **{**kwargs, "owner_user_id": "another-owner"}
            ).run_auto_post(as_of=date(2026, 11, 1))
    finally:
        release.set()
        await engine.dispose()
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
        await conn.close()
