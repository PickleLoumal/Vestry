"""Category undo against PostgreSQL, in a disposable schema only.

Run with CATEGORY_UNDO_TEST_DSN=postgresql+asyncpg://.../test_database.
"""

import asyncio
import os
import runpy
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from vestry.ledger.db import _unit_of_work_session
from vestry.ledger.models import (
    Base,
    BudgetModel,
    CategoryDeletionReceiptModel,
    CategoryModel,
    InstallmentModel,
    JournalEntryModel,
    LedgerModel,
    PostingModel,
    SubscriptionModel,
    SubscriptionPauseModel,
)
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.presentation.routers.categories import delete_category, undo_delete_category
from vestry.presentation.schemas.categories import CategoryUndoDeleteRequest


@pytest.fixture
async def undo_db(monkeypatch):
    dsn = os.environ.get("CATEGORY_UNDO_TEST_DSN")
    if not dsn:
        pytest.skip("CATEGORY_UNDO_TEST_DSN is required for isolated PostgreSQL tests")
    schema = f"category_undo_test_{uuid4().hex}"
    admin = create_async_engine(dsn)
    async with admin.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(
        dsn, connect_args={"server_settings": {"search_path": schema}}
    )
    tables = set()

    def include(table):
        if table in tables:
            return
        tables.add(table)
        for fk in table.foreign_keys:
            include(fk.column.table)

    for model in (
        BudgetModel,
        CategoryModel,
        InstallmentModel,
        JournalEntryModel,
        LedgerModel,
        PostingModel,
        SubscriptionModel,
        SubscriptionPauseModel,
    ):
        include(model.__table__)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sync: Base.metadata.create_all(sync, tables=list(tables))
            )
            # Exercise the actual new migration, not create_all for the receipt table.
            migration = runpy.run_path(
                str(
                    Path(__file__).resolve().parents[1]
                    / "alembic/versions/20260925_0105_category_deletion_undo.py"
                )
            )

            def migrate(sync):
                with Operations.context(MigrationContext.configure(sync)):
                    migration["upgrade"]()

            await conn.run_sync(migrate)
        factory = async_sessionmaker(engine, expire_on_commit=False)

        @asynccontextmanager
        async def scope():
            borrowed = _unit_of_work_session.get()
            if borrowed is not None:
                yield borrowed
            else:
                async with factory.begin() as session:
                    yield session

        monkeypatch.setattr("vestry.ledger.repositories.category.session_scope", scope)
        monkeypatch.setattr(
            "vestry.ledger.repositories.category.ledger_business_date",
            lambda: date(2026, 9, 25),
        )
        ledger_id, category_id, parent_id = uuid4(), uuid4(), uuid4()
        async with factory.begin() as session:
            session.add(
                LedgerModel(
                    id=ledger_id,
                    owner_user_id="undo-test",
                    name="Test",
                    reporting_currency="HKD",
                )
            )
            await session.flush()
            session.add(
                CategoryModel(
                    id=parent_id, ledger_id=ledger_id, name="Food", type="expense"
                )
            )
            await session.flush()
            session.add(
                CategoryModel(
                    id=category_id,
                    ledger_id=ledger_id,
                    parent_id=parent_id,
                    name="Lunch",
                    type="expense",
                    notes="Original note",
                    color="#112233",
                    sort_order=7,
                )
            )
        yield (
            factory,
            LedgerCategoryRepository(str(ledger_id), owner_user_id="undo-test"),
            ledger_id,
            category_id,
            parent_id,
        )
    finally:
        await engine.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


def budget(ledger_id, *, category_id=None, month="2026-09", template=False):
    return BudgetModel(
        id=uuid4(),
        ledger_id=ledger_id,
        period_type="template" if template else "month",
        period_value=month,
        scope_type="category" if category_id else "total",
        category_id=category_id,
        scope_ref_id=category_id,
        amount=Decimal("123.4500"),
        currency="HKD",
        budget_amount_original=Decimal("123.4500"),
        budget_currency_original="HKD",
        comparison_amount_base=Decimal("123.4500"),
        comparison_currency="HKD",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("history", [False, True])
async def test_undo_preserves_identity_metadata_and_exact_budgets(undo_db, history):
    factory, repo, ledger_id, category_id, parent_id = undo_db
    async with factory.begin() as session:
        session.add_all(
            [
                budget(ledger_id, category_id=category_id),
                budget(ledger_id, category_id=parent_id),
                budget(ledger_id),
            ]
        )
        if history:
            session.add_all(
                [
                    budget(
                        ledger_id,
                        category_id=category_id,
                        month="2026-08",
                        template=True,
                    ),
                    budget(ledger_id, month="2026-08", template=True),
                ]
            )
    async with factory() as session:
        original_category = repo._undo_snapshot(
            await session.get(CategoryModel, category_id)
        )
        original_budgets = await repo._undo_budget_snapshot(session, ledger_id)
    token = await repo.delete_with_undo(str(category_id))
    async with factory() as session:
        removed = await session.get(CategoryModel, category_id)
        assert (
            (removed is not None and removed.archived_at is not None)
            if history
            else removed is None
        )
        assert await repo._undo_budget_snapshot(session, ledger_id) != original_budgets
    # Concurrent clicks/network retries must not duplicate budgets.
    await asyncio.gather(repo.undo_delete(token), repo.undo_delete(token))
    async with factory() as session:
        assert (
            repo._undo_snapshot(await session.get(CategoryModel, category_id))
            == original_category
        )
        assert await repo._undo_budget_snapshot(session, ledger_id) == original_budgets


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "conflict", ["duplicate", "parent", "budget", "expired", "owner"]
)
async def test_conflicts_never_partially_restore(undo_db, conflict):
    factory, repo, ledger_id, category_id, parent_id = undo_db
    async with factory.begin() as session:
        session.add(budget(ledger_id, category_id=category_id))
    token = await repo.delete_with_undo(str(category_id))
    async with factory.begin() as session:
        if conflict == "duplicate":
            session.add(
                CategoryModel(
                    ledger_id=ledger_id,
                    parent_id=parent_id,
                    name="LUNCH",
                    type="expense",
                )
            )
        elif conflict == "parent":
            (await session.get(CategoryModel, parent_id)).archived_at = datetime.now(
                UTC
            )
        elif conflict == "budget":
            session.add(budget(ledger_id))
        elif conflict == "expired":
            (
                await session.get(CategoryDeletionReceiptModel, UUID(token))
            ).expires_at = datetime.now(UTC) - timedelta(seconds=1)
        else:
            other_id = uuid4()
            session.add(
                LedgerModel(
                    id=other_id,
                    owner_user_id="other",
                    name="Other",
                    reporting_currency="HKD",
                )
            )
            await session.flush()
            (
                await session.get(CategoryDeletionReceiptModel, UUID(token))
            ).ledger_id = other_id
    with pytest.raises(ValueError):
        await repo.undo_delete(token)
    async with factory() as session:
        assert await session.get(CategoryModel, category_id) is None
        assert (
            await session.get(CategoryDeletionReceiptModel, UUID(token))
        ).restored_at is None


@pytest.mark.asyncio
async def test_failed_delete_leaves_no_receipt_or_budget_change(undo_db):
    factory, repo, ledger_id, _, parent_id = undo_db
    async with factory.begin() as session:
        session.add(budget(ledger_id, category_id=parent_id))
    with pytest.raises(ValueError, match="child categories"):
        await repo.delete_with_undo(str(parent_id))
    async with factory() as session:
        assert len(await repo._undo_budget_snapshot(session, ledger_id)) == 1
        assert (await session.scalars(select(CategoryDeletionReceiptModel))).all() == []


@pytest.mark.asyncio
async def test_delete_and_undo_router_contract():
    repo = AsyncMock()
    repo.delete_with_undo.return_value = "server-receipt"
    removed = await delete_category(repo=repo, category_id="category")
    assert removed.undo_token == "server-receipt"
    restored = await undo_delete_category(
        request=CategoryUndoDeleteRequest(undo_token=removed.undo_token), repo=repo
    )
    repo.undo_delete.assert_awaited_once_with("server-receipt")
    assert restored.success and restored.message == "Category restored"


@pytest.mark.asyncio
async def test_delete_router_returns_not_found_without_receipt():
    repo = AsyncMock()
    repo.delete_with_undo.return_value = None
    with pytest.raises(HTTPException) as error:
        await delete_category(repo=repo, category_id="missing")
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_undo_router_surfaces_conflicts():
    repo = AsyncMock()
    repo.undo_delete.side_effect = ValueError("Budgets changed after removal")
    with pytest.raises(HTTPException) as error:
        await undo_delete_category(
            request=CategoryUndoDeleteRequest(undo_token="receipt"), repo=repo
        )
    assert error.value.status_code == 409
    assert error.value.detail == "Budgets changed after removal"
