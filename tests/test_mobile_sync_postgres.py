"""Real Journal writes, revision index, retry and transaction rollback checks.

Run only against an explicitly configured disposable schema/database.
"""

import asyncio
import os
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from vestry.application.services.mobile_transactions import (
    MobileTransactionService,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.db import close_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    JournalEntryModel,
    TransactionSyncRevisionModel,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.revision import LedgerRevisionNotFoundError, LedgerRevisionService
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.fixture
async def case(monkeypatch):
    from vestry.ledger import db

    await close_ledger_engine()
    monkeypatch.setattr(db.settings, "ledger_db_mode", "local")
    monkeypatch.setattr(
        db.settings, "ledger_db_local_dsn", os.environ["VESTRY_TEST_POSTGRES_DSN"]
    )
    owner = str(uuid4())
    try:
        with ledger_owner_scope(owner):
            ledger = await LedgerRepository(owner_user_id=owner).ensure_primary_ledger()
            async with session_scope() as session:
                account = AccountModel(
                    ledger_id=ledger,
                    name="Mobile test cash",
                    type="asset",
                    currency="HKD",
                    opening_balance=Decimal("1000"),
                    opening_balance_as_of=date(2026, 10, 1),
                )
                session.add(account)
                await session.flush()
                account_id = str(account.id)
            module = LedgerTransactionModule(
                str(ledger), owner_user_id=owner, market_data_provider=PROVIDER
            )
            payload = {
                "type": "expense",
                "amount": Decimal("80.10"),
                "currency": "HKD",
                "description": "Mobile lunch",
                "date": date(2026, 10, 10),
                "source_account_id": account_id,
                "idempotency_key": "mobile:" + str(uuid4()),
            }
            yield ledger, module, payload, MobileTransactionService(actor=owner)
    finally:
        await close_ledger_engine()


async def test_create_retry_revision_retry_void_and_restore_are_incremental(case):
    ledger, module, payload, feed = case
    empty = await feed.page(ledger_id=ledger)
    first = (await module.create(payload))["transaction"]
    repeated = (await module.create(payload))["transaction"]
    assert first["id"] == repeated["id"]
    created = await feed.page(ledger_id=ledger, known_revision=empty["revision"])
    assert [r["id"] for r in created["transactions"]] == [first["id"]]
    assert created["transactions"][0]["amount_decimal"] == "80.1000"
    patch = {
        "description": "Edited on phone",
        "expected_journal_entry_id": first["journal_entry_id"],
    }
    updated = (await module.revise(first["id"], patch))["transaction"]
    retried = (await module.revise(first["id"], patch))["transaction"]
    assert updated["journal_entry_id"] == retried["journal_entry_id"]
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(JournalEntryModel)
                .where(JournalEntryModel.transaction_id == UUID(first["id"]))
            )
            == 2
        )
    with pytest.raises(ValueError, match="revision conflict"):
        await module.revise(first["id"], patch | {"description": "Different request"})
    edited = await feed.page(ledger_id=ledger, known_revision=created["revision"])
    assert edited["transactions"][0]["description"] == "Edited on phone"
    assert await module.void(
        first["id"], expected_journal_entry_id=updated["journal_entry_id"]
    )
    assert await module.void(
        first["id"], expected_journal_entry_id=updated["journal_entry_id"]
    )
    deleted = await feed.page(ledger_id=ledger, known_revision=edited["revision"])
    assert deleted["transactions"] == [] and deleted["deleted_ids"] == [first["id"]]
    await module.restore(
        first["id"], expected_journal_entry_id=updated["journal_entry_id"]
    )
    restored = await feed.page(ledger_id=ledger, known_revision=deleted["revision"])
    assert len(restored["transactions"]) == 1 and restored["deleted_ids"] == []
    with pytest.raises(ValueError, match="revision conflict"):
        await module.void(
            first["id"], expected_journal_entry_id=updated["journal_entry_id"]
        )


async def test_no_duplicate_concurrent_retries_and_isolated_ownership(case):
    ledger, module, payload, feed = case
    results = await asyncio.gather(module.create(payload), module.create(payload))
    assert results[0]["transaction"]["id"] == results[1]["transaction"]["id"]
    original = results[0]["transaction"]
    patch = {
        "description": "Concurrent retry",
        "expected_journal_entry_id": original["journal_entry_id"],
    }
    revisions = await asyncio.gather(
        module.revise(original["id"], patch), module.revise(original["id"], patch)
    )
    assert (
        revisions[0]["transaction"]["journal_entry_id"]
        == revisions[1]["transaction"]["journal_entry_id"]
    )
    page = await feed.page(ledger_id=ledger)
    with ledger_owner_scope(str(uuid4())), pytest.raises(LedgerRevisionNotFoundError):
        await feed.page(ledger_id=ledger, known_revision=page["revision"])


async def test_pages_survive_concurrent_changes_and_rollbacks_preserve_checkpoint(case):
    ledger, module, payload, feed = case
    await module.create(payload)
    await module.create(payload | {"idempotency_key": "mobile:" + str(uuid4())})
    page = await feed.page(ledger_id=ledger, limit=1)
    assert page["next_after_id"]
    next_page = await feed.page(
        ledger_id=ledger,
        limit=1,
        snapshot_revision=page["revision"],
        after_id=UUID(page["next_after_id"]),
    )
    assert len(next_page["transactions"]) == 1 and next_page["next_after_id"] is None
    before = await LedgerRevisionService().current(ledger_id=ledger)
    with pytest.raises(RuntimeError, match="rollback"):
        async with session_scope() as session:
            await module.create(
                payload | {"idempotency_key": "mobile:" + str(uuid4())},
                session=session,
                ledger_id=ledger,
            )
            raise RuntimeError("rollback")
    assert await LedgerRevisionService().current(ledger_id=ledger) == before
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(TransactionSyncRevisionModel)
                .where(TransactionSyncRevisionModel.ledger_id == ledger)
            )
            == 2
        )
    # Modify an already delivered ID and delete a not-yet-delivered ID. Both
    # must appear in the next window, independent of their cursor position.
    delivered = page["transactions"][0]
    pending = next_page["transactions"][0]
    await module.revise(
        delivered["id"],
        {
            "description": "Changed behind cursor",
            "expected_journal_entry_id": delivered["journal_entry_id"],
        },
    )
    await module.void(
        pending["id"], expected_journal_entry_id=pending["journal_entry_id"]
    )
    new = (
        await module.create(payload | {"idempotency_key": "mobile:" + str(uuid4())})
    )["transaction"]
    continued = await feed.page(
        ledger_id=ledger,
        snapshot_revision=page["revision"],
        after_id=UUID(page["next_after_id"]),
    )
    assert continued["revision"] == page["revision"]
    assert continued["transactions"] == [] and continued["next_after_id"] is None
    delta = await feed.page(ledger_id=ledger, known_revision=continued["revision"])
    assert {r["id"] for r in delta["transactions"]} == {delivered["id"], new["id"]}
    assert delta["deleted_ids"] == [pending["id"]]
    assert (
        next(r for r in delta["transactions"] if r["id"] == delivered["id"])[
            "description"
        ]
        == "Changed behind cursor"
    )


async def test_one_change_does_not_download_other_history(case):
    ledger, module, payload, feed = case
    transactions = []
    for _ in range(20):
        transactions.append(
            (
                await module.create(
                    payload | {"idempotency_key": "mobile:" + str(uuid4())}
                )
            )["transaction"]
        )
    baseline = await feed.page(ledger_id=ledger)
    target = transactions[7]
    await module.revise(
        target["id"],
        {
            "description": "Only changed row",
            "expected_journal_entry_id": target["journal_entry_id"],
        },
    )
    delta = await feed.page(ledger_id=ledger, known_revision=baseline["revision"])
    assert [r["id"] for r in delta["transactions"]] == [target["id"]]
    assert delta["deleted_ids"] == []
    async with session_scope() as session:
        # Every index row refers to a real historical aggregate; no copied money.
        columns = set(
            (
                await session.scalars(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name='transaction_sync_revisions'"
                    )
                )
            ).all()
        )
    assert columns == {"ledger_id", "transaction_id", "revision"}


async def test_category_hierarchy_rename_archive_and_transaction_assignment(case):
    from vestry.application.services.mobile_reference import MobileReferenceService
    from vestry.ledger.repositories.category import LedgerCategoryRepository

    ledger, module, payload, feed = case
    categories = LedgerCategoryRepository(str(ledger), owner_user_id=feed.actor)
    parent = await categories.create("Daily")
    leaf = await categories.create("Dining", parent_id=parent["id"])
    await module.create(payload | {"category_id": leaf["id"], "tags": ["Client A"]})
    reference = MobileReferenceService(
        actor=feed.actor, timezone="Asia/Hong_Kong", market_data_provider=PROVIDER
    )
    first = await reference.snapshot()
    first_categories = {row["id"]: row for row in first["categories"]}
    assert first_categories[leaf["id"]]["parent_id"] == parent["id"]
    assert first_categories[leaf["id"]]["full_path"] == "Daily / Dining"
    await categories.update(parent["id"], name="Living")
    renamed = await reference.snapshot(known_revision=first["revision"])
    assert not renamed["unchanged"]
    assert (
        next(c for c in renamed["categories"] if c["id"] == leaf["id"])["full_path"]
        == "Living / Dining"
    )
    assert await categories.delete(leaf["id"])
    archived = await reference.snapshot(known_revision=renamed["revision"])
    assert (
        next(c for c in archived["categories"] if c["id"] == leaf["id"])["archived_at"]
        is not None
    )
    transactions = await feed.page(ledger_id=ledger)
    assert transactions["transactions"][0]["category_id"] == leaf["id"]
    assert "Client A" in {tag["name"] for tag in archived["tags"]}
    unchanged = await reference.snapshot(known_revision=archived["revision"])
    assert unchanged["unchanged"]


async def test_large_history_pages_are_complete_and_http_feed_is_incremental(case):
    import httpx
    from fastapi import FastAPI

    from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
    from vestry.presentation.routers.mobile_sync import router

    ledger, module, payload, feed = case
    async with session_scope() as session:
        for _ in range(1001):
            await module.create(
                payload | {"idempotency_key": "mobile:" + str(uuid4())},
                session=session,
                ledger_id=ledger,
            )
    app = FastAPI()
    app.include_router(router, prefix="/sync")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID(feed.actor),
        username="sync-test",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    ids = []
    params = {"ledger_id": str(ledger), "limit": 200}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        while True:
            response = await client.get("/sync/transactions", params=params)
            assert response.status_code == 200, response.text
            page = response.json()
            ids.extend(row["id"] for row in page["transactions"])
            if page["next_after_id"] is None:
                break
            params.update(
                snapshot_revision=page["revision"], after_id=page["next_after_id"]
            )
        assert len(ids) == len(set(ids)) == 1001
        unchanged = await client.get(
            "/sync/transactions",
            params={"ledger_id": str(ledger), "known_revision": page["revision"]},
        )
        assert unchanged.status_code == 200 and unchanged.json()["unchanged"]
        assert len(unchanged.content) < 300
