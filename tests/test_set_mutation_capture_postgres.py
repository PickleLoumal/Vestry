"""Statement-set notifications preserve commit order, affected ledgers and sync."""

import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, insert, select, text, update

from tests.test_credit_card_payment_postgres_integration import _delete_test_ledger
from vestry.ledger.db import (
    close_ledger_engine,
    initialize_ledger_engine,
    session_scope,
)
from vestry.ledger.models import (
    CategoryModel,
    LedgerMutationFrontierModel,
    MissionLedgerEventOutboxModel,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.fixture
async def ledgers():
    ids = []
    try:
        for _ in range(2):
            with ledger_owner_scope(str(uuid4())):
                ids.append(await LedgerRepository().ensure_primary_ledger())
        yield ids
    finally:
        for ledger in ids:
            await _delete_test_ledger(ledger)
        await close_ledger_engine()


async def revisions(ledgers):
    async with session_scope() as session:
        return dict(
            (
                await session.execute(
                    select(
                        LedgerMutationFrontierModel.ledger_id,
                        LedgerMutationFrontierModel.revision,
                    ).where(LedgerMutationFrontierModel.ledger_id.in_(ledgers))
                )
            ).all()
        )


async def test_statement_sets_notify_both_ledgers_and_rollback_atomically(ledgers):
    before = await revisions(ledgers)
    async with session_scope() as session:
        await session.execute(
            insert(CategoryModel).returning(CategoryModel.id),
            [
                {"ledger_id": ledger, "name": f"Category {i}", "type": "expense"}
                for ledger in ledgers
                for i in range(20)
            ],
        )
        # Several statements in one commit still produce one revision per ledger.
        await session.execute(
            update(CategoryModel)
            .where(CategoryModel.ledger_id.in_(ledgers))
            .values(notes="updated")
        )
    after = await revisions(ledgers)
    assert after == {key: value + 1 for key, value in before.items()}
    async with session_scope() as session:
        events = list(
            await session.scalars(
                select(MissionLedgerEventOutboxModel).where(
                    MissionLedgerEventOutboxModel.ledger_id.in_(ledgers),
                    MissionLedgerEventOutboxModel.frontier_revision
                    == after[ledgers[0]],
                )
            )
        )
        assert len(events) == 2
        assert all(set(e.payload["changed_sources"]) == {"categories"} for e in events)
        await session.execute(
            delete(CategoryModel).where(CategoryModel.name == "no matching category")
        )
    assert await revisions(ledgers) == after
    with pytest.raises(RuntimeError, match="rollback"):
        async with session_scope() as session:
            await session.execute(
                delete(CategoryModel).where(CategoryModel.ledger_id.in_(ledgers))
            )
            raise RuntimeError("rollback")
    assert await revisions(ledgers) == after
    async with session_scope() as session:
        await session.execute(
            delete(CategoryModel).where(CategoryModel.ledger_id.in_(ledgers))
        )
    assert await revisions(ledgers) == {key: value + 1 for key, value in after.items()}


async def test_update_captures_old_and_new_ledger(ledgers):
    async with session_scope() as session:
        category_id = await session.scalar(
            insert(CategoryModel).returning(CategoryModel.id),
            {"ledger_id": ledgers[0], "name": "Moved category", "type": "expense"},
        )
    before = await revisions(ledgers)
    async with session_scope() as session:
        await session.execute(
            update(CategoryModel)
            .where(CategoryModel.id == category_id)
            .values(ledger_id=ledgers[1])
        )
    assert await revisions(ledgers) == {key: value + 1 for key, value in before.items()}


async def test_trigger_migration_round_trip_preserves_installed_events(monkeypatch):
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/20261016_0124_set_mutation_capture.py"
    )
    spec = importlib.util.spec_from_file_location("set_mutation_capture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    query = text("""SELECT c.relname, t.tgname, t.tgtype, t.tgargs,
        pg_get_triggerdef(t.oid)
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname=current_schema() AND NOT t.tgisinternal
        ORDER BY c.relname,t.tgname""")
    engine = await initialize_ledger_engine()
    try:
        async with engine.connect() as conn:
            transaction = await conn.begin()
            try:
                before = (await conn.execute(query)).all()

                def round_trip(sync_connection):
                    monkeypatch.setattr(
                        module,
                        "op",
                        Operations(MigrationContext.configure(sync_connection)),
                    )
                    module.downgrade()
                    module.upgrade()

                await conn.run_sync(round_trip)
                after = (await conn.execute(query)).all()
                assert before == after
            finally:
                await transaction.rollback()
    finally:
        await close_ledger_engine()
