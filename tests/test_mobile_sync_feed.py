from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy.dialects import postgresql

from vestry.application.services import mobile_transactions as module
from vestry.ledger.revision import LedgerRevisionNotFoundError


def row(identity, **overrides):
    values = {
        "id": identity,
        "journal_entry_id": uuid4(),
        "idempotency_key": None,
        "type": "expense",
        "amount": Decimal("80.1000"),
        "currency": "HKD",
        "description": "Lunch",
        "date": date(2026, 10, 10),
        "account_id": uuid4(),
        "counter_account_id": None,
        "category_id": None,
        "tags": ["Daily Expenses"],
        "entry_kind": "expense",
        "source_type": "manual",
        "exclude_from_budget": False,
        "exclude_from_ei": False,
    }
    return SimpleNamespace(**(values | overrides))


@pytest.fixture
def feed(monkeypatch):
    revisions = AsyncMock(return_value=7)
    monkeypatch.setattr(
        module, "LedgerRevisionService", lambda: SimpleNamespace(current=revisions)
    )
    query = AsyncMock(return_value=[])

    @asynccontextmanager
    async def scope():
        yield SimpleNamespace(execute=query)

    monkeypatch.setattr(module, "session_scope", scope)
    return module.MobileTransactionService(actor="owner"), revisions, query


async def test_keyset_pages_preserve_exact_money_and_ledger_scope(feed):
    service, revisions, query = feed
    ledger_id, start = uuid4(), UUID(int=1)
    query.return_value = [
        (UUID(int=2), row(UUID(int=2))),
        (UUID(int=3), row(UUID(int=3))),
    ]
    page = await service.page(
        ledger_id=ledger_id, snapshot_revision=7, after_id=start, limit=1
    )
    assert page["transactions"][0]["amount_decimal"] == "80.1000"
    assert page["next_after_id"] == str(UUID(int=2))
    assert page["revision"] == 7 and not page["unchanged"]
    sql = str(
        query.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert (
        str(ledger_id) in sql and "transaction_sync_revisions.transaction_id >" in sql
    )
    assert (
        "ORDER BY transaction_sync_revisions.transaction_id" in sql and "LIMIT 2" in sql
    )
    assert "transaction_sync_revisions.revision <= 7" in sql
    assert revisions.await_count == 1


async def test_unchanged_short_circuit_never_reads_rows(feed):
    service, revisions, query = feed
    result = await service.page(ledger_id=uuid4(), known_revision=7)
    assert result["unchanged"] and result["transactions"] == []
    query.assert_not_awaited()
    assert revisions.await_count == 1


async def test_foreign_ledger_does_not_reveal_revision_or_rows(feed):
    service, revisions, query = feed
    revisions.side_effect = LedgerRevisionNotFoundError("Ledger not found")
    with pytest.raises(LedgerRevisionNotFoundError):
        await service.page(ledger_id=uuid4(), known_revision=7)
    query.assert_not_awaited()


async def test_concurrent_write_keeps_original_window(feed):
    service, revisions, query = feed
    revisions.return_value = 8
    page = await service.page(
        ledger_id=uuid4(), snapshot_revision=7, after_id=uuid4()
    )
    assert page["revision"] == 7
    sql = str(
        query.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "transaction_sync_revisions.revision <= 7" in sql


@pytest.mark.parametrize(
    "options", [{"snapshot_revision": 8}, {"known_revision": 8}]
)
async def test_revision_ahead_of_server_does_not_advance_checkpoint(feed, options):
    service, _, query = feed
    with pytest.raises(module.MobileSnapshotChanged):
        await service.page(ledger_id=uuid4(), **options)
    query.assert_not_awaited()


async def test_empty_snapshot_is_authoritative(feed):
    service, _, _ = feed
    result = await service.page(ledger_id=uuid4(), known_revision=6)
    assert not result["unchanged"] and result["transactions"] == []
    assert result["next_after_id"] is None


@pytest.mark.parametrize(
    "options",
    [
        {"after_id": uuid4()},
        {"limit": 0},
        {"limit": 501},
    ],
)
async def test_invalid_page_contract_does_not_query(feed, options):
    service, revisions, query = feed
    with pytest.raises(ValueError):
        await service.page(ledger_id=uuid4(), **options)
    revisions.assert_not_awaited()
    query.assert_not_awaited()


async def test_incremental_page_returns_explicit_deletions(feed):
    service, _, query = feed
    deleted = uuid4()
    query.return_value = [(deleted, None)]
    result = await service.page(
        ledger_id=uuid4(), known_revision=5, snapshot_revision=7
    )
    assert result["deleted_ids"] == [str(deleted)]
    assert result["transactions"] == []
    sql = str(
        query.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "transaction_sync_revisions.revision > 5" in sql
