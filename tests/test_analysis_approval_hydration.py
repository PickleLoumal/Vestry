"""Session history merges live proposal status on read (no RAG JSON patch)."""

from __future__ import annotations

import pytest

from vestry.application.services.analysis import _hydrate_approvals_from_proposal_store


class _FakeRecord:
    def __init__(self, *, status: str, execution_result: dict | None) -> None:
        self._status = status
        self._execution_result = execution_result

    def model_dump(self, mode: str = "json") -> dict:
        del mode
        return {
            "status": self._status,
            "execution_result": self._execution_result,
        }


class _FakeProposalStore:
    def __init__(self, records: dict[str, _FakeRecord]) -> None:
        self._records = records
        self.calls: list[tuple[str, str]] = []

    async def get_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        now=None,
    ) -> _FakeRecord | None:
        del now
        self.calls.append((proposal_id, actor))
        return self._records.get(proposal_id)


@pytest.mark.asyncio
async def test_hydrate_approvals_merges_approved_from_store() -> None:
    store = _FakeProposalStore(
        {"prop_x": _FakeRecord(status="approved", execution_result={"success": True})}
    )
    stale = [
        {
            "proposal_id": "prop_x",
            "action_type": "create_transaction",
            "summary": "Ledger proposal",
            "status": "pending",
        }
    ]
    out = await _hydrate_approvals_from_proposal_store(
        stale,
        store,
        actor="user-1",
    )
    assert len(out) == 1
    assert out[0]["status"] == "approved"
    assert out[0]["executionResult"] == {"success": True}
    assert store.calls == [("prop_x", "user-1")]


@pytest.mark.asyncio
async def test_hydrate_approvals_keeps_pending_when_unknown_proposal() -> None:
    store = _FakeProposalStore({})
    stale = [
        {
            "proposal_id": "prop_missing",
            "action_type": "create_transaction",
            "summary": "s",
            "status": "pending",
        }
    ]
    out = await _hydrate_approvals_from_proposal_store(
        stale,
        store,
        actor="user-1",
    )
    assert out[0]["status"] == "pending"


@pytest.mark.asyncio
async def test_hydrate_approvals_no_store_returns_rows() -> None:
    stale = [{"proposal_id": "p", "summary": "s", "action_type": "t"}]
    out = await _hydrate_approvals_from_proposal_store(stale, None, actor="user-1")
    assert out == stale


@pytest.mark.asyncio
async def test_hydrate_approvals_without_actor_skips_live_lookup() -> None:
    store = _FakeProposalStore(
        {"prop_x": _FakeRecord(status="approved", execution_result={"success": True})}
    )
    stale = [{"proposal_id": "prop_x", "summary": "s", "action_type": "t"}]

    out = await _hydrate_approvals_from_proposal_store(stale, store, actor=None)

    assert out == stale
    assert store.calls == []
