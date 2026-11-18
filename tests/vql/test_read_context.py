"""One read identity across repositories, with actor and write lifetimes intact."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services import ledger_read_context
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.reporting_context import load_reporting_currency
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.tenancy import get_resolved_ledger, ledger_owner_scope
from vestry.query_session import QuerySession, query_session_scope, writing_scope
from vestry.vql.contracts import Program


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "view", ["health", "health_factors", "health_rules", "health_inputs"]
)
async def test_goal_history_can_persist_but_plain_reads_stay_readonly(
    monkeypatch, view
):
    engine = build_domain_engine(CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER)
    row = SimpleNamespace(id=uuid4(), reporting_currency="HKD")
    monkeypatch.setattr(
        LedgerRepositoryBase, "_find_existing_ledger", AsyncMock(return_value=row)
    )
    opened = []

    @asynccontextmanager
    async def session():
        yield object()

    @asynccontextmanager
    async def snapshot(**options):
        opened.append(options)
        yield SimpleNamespace(
            execute=AsyncMock(return_value=SimpleNamespace(one=lambda: ("HKD", 1)))
        )

    monkeypatch.setattr(ledger_read_context, "session_scope", session)
    monkeypatch.setattr(ledger_read_context, "ledger_read_snapshot_scope", snapshot)
    for query, readonly in [
        (
            {
                "name": "history",
                "domain": "goal",
                "view": view,
                "parameters": {
                    "goal_ids": [str(uuid4())],
                    "start_date": "2026-09-01",
                    "end_date": "2026-10-31",
                },
            },
            False,
        ),
        ({"name": "categories", "domain": "category"}, True),
    ]:
        prepared = engine.prepare(Program.model_validate({"queries": [query]}))
        with ledger_owner_scope("synthetic-owner"):
            async with ledger_read_context.ledger_read_context(prepared.plan.reads):
                assert opened[-1] == {"reuse_existing": True, "readonly": readonly}


@pytest.mark.asyncio
async def test_context_shares_metadata_across_tasks_and_refreshes_after_write(
    monkeypatch,
):
    row = SimpleNamespace(id=uuid4(), reporting_currency="HKD")
    lookup = AsyncMock(return_value=row)
    monkeypatch.setattr(LedgerRepositoryBase, "_find_existing_ledger", lookup)

    @asynccontextmanager
    async def session():
        yield object()

    monkeypatch.setattr(ledger_read_context, "session_scope", session)

    @asynccontextmanager
    async def snapshot(**_kwargs):
        yield SimpleNamespace(
            execute=AsyncMock(
                return_value=SimpleNamespace(one=lambda: (row.reporting_currency, 1))
            )
        )

    monkeypatch.setattr(ledger_read_context, "ledger_read_snapshot_scope", snapshot)
    sql = SimpleNamespace(
        execute=AsyncMock(side_effect=AssertionError("redundant identity read")),
        scalar=AsyncMock(side_effect=AssertionError("redundant currency read")),
    )

    async def read():
        repository = LedgerRepositoryBase()
        ledger_id = await repository._resolve_ledger_id(sql)
        return ledger_id, await load_reporting_currency(sql, ledger_id)

    with ledger_owner_scope("owner"), query_session_scope(QuerySession(), "run"):
        for _ in range(2):
            async with ledger_read_context.ledger_read_context():
                assert (
                    await asyncio.gather(*(read() for _ in range(4)))
                    == [(row.id, "HKD")] * 4
                )
                with pytest.raises(ValueError, match="Ledger not found"):
                    await LedgerRepositoryBase(
                        ledger_id=str(uuid4())
                    )._resolve_ledger_id(sql)
            assert get_resolved_ledger("owner") is None
        assert lookup.await_count == 1
        with writing_scope():
            row.reporting_currency = "USD"
        async with ledger_read_context.ledger_read_context():
            assert await read() == (row.id, "USD")
        assert lookup.await_count == 2


@pytest.mark.asyncio
async def test_read_identity_does_not_cross_actors_or_exception_exit(monkeypatch):
    ledgers = {
        owner: SimpleNamespace(id=uuid4(), reporting_currency="HKD")
        for owner in ("alice", "bob")
    }

    async def find(self, _session):
        return ledgers[self._owner_user_id]

    @asynccontextmanager
    async def session():
        yield object()

    monkeypatch.setattr(LedgerRepositoryBase, "_find_existing_ledger", find)
    monkeypatch.setattr(ledger_read_context, "session_scope", session)

    @asynccontextmanager
    async def snapshot(**_kwargs):
        yield SimpleNamespace(
            execute=AsyncMock(return_value=SimpleNamespace(one=lambda: ("HKD", 1)))
        )

    monkeypatch.setattr(ledger_read_context, "ledger_read_snapshot_scope", snapshot)
    with query_session_scope(QuerySession(), "shared-run"), ledger_owner_scope("alice"):
        with pytest.raises(RuntimeError, match="interrupted"):
            async with ledger_read_context.ledger_read_context():
                assert get_resolved_ledger("alice").ledger_id == ledgers["alice"].id
                with ledger_owner_scope("bob"):
                    assert get_resolved_ledger("bob") is None
                    async with ledger_read_context.ledger_read_context():
                        assert get_resolved_ledger("bob").ledger_id == ledgers["bob"].id
                assert get_resolved_ledger("alice").ledger_id == ledgers["alice"].id
                raise RuntimeError("interrupted")
        assert get_resolved_ledger("alice") is None
