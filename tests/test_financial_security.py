"""Financial relations bind the active actor at execution, including reused catalogs."""

import pytest

from vestry.application.services import vql_financial
from vestry.data_contract import columns_for_model
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.orchestrator.runtime_context import set_runtime_identity


@pytest.mark.asyncio
async def test_financial_reads_resolve_the_active_actor(monkeypatch):
    owners = []

    async def observe(*, repo, **params):
        owners.append(repo.owner_user_id)
        return {
            "analysis_scope": {"reporting_currency": "HKD"},
            "health": {"status": "healthy"},
        }

    monkeypatch.setattr(vql_financial.analysis, "balance", observe)
    relation = next(
        r
        for r in vql_financial.financial_relations(None, columns_for_model)
        if r.view == "balance"
    )
    args = relation.parameters(as_of="2026-10-01")
    with ledger_owner_scope("ledger-owner"):
        await relation.execute(args)
        with set_runtime_identity(user_id="chat-user", session_id="sess"):
            await relation.execute(args)
    assert owners == ["ledger-owner", "chat-user"]
