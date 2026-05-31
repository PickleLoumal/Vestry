from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest


@pytest.mark.asyncio
async def test_proposal_service_approve_executes_once_and_is_idempotent() -> None:
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    executions: list[dict[str, object]] = []

    async def _executor(payload: dict[str, object]) -> dict[str, object]:
        executions.append(payload)
        return {"transaction_id": "tx_123", "success": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _executor},
        ttl=timedelta(minutes=15),
    )

    proposal = await service.create_proposal(
        session_id="sess-1",
        actor="dev-token",
        action_type="create_transaction",
        payload={"amount": 88.2, "description": "Tokyo hotel"},
        impact_snapshot={"cash_delta": -88.2},
        summary="Record Tokyo hotel expense",
        details={"currency": "HKD"},
    )

    approved = await service.approve_proposal(proposal.proposal_id, actor="dev-token")
    approved_again = await service.approve_proposal(
        proposal.proposal_id, actor="dev-token"
    )

    assert len(executions) == 1
    assert approved.proposal_id == proposal.proposal_id
    assert approved.status == "approved"
    assert approved.executed_at is not None
    assert approved.execution_result == {"transaction_id": "tx_123", "success": True}
    assert approved_again.proposal_id == proposal.proposal_id
    assert approved_again.status == "approved"
    assert approved_again.execution_result == {
        "transaction_id": "tx_123",
        "success": True,
    }


@pytest.mark.asyncio
async def test_proposal_service_reject_marks_pending_proposal() -> None:
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={},
        ttl=timedelta(minutes=15),
    )

    proposal = await service.create_proposal(
        session_id="sess-2",
        actor="dev-token",
        action_type="save_budget_plan",
        payload={"month": "2026-03", "total_amount": 3000, "scope": "this_month"},
        impact_snapshot={"budget_amount": 3000},
        summary="Create March budget",
        details={"currency": "HKD"},
    )

    rejected = await service.reject_proposal(proposal.proposal_id, actor="dev-token")

    assert rejected.proposal_id == proposal.proposal_id
    assert rejected.status == "rejected"
    assert rejected.executed_at is None
    assert rejected.execution_result is None


@pytest.mark.asyncio
async def test_proposal_service_get_proposal_expires_after_ttl() -> None:
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={},
        ttl=timedelta(minutes=15),
    )

    proposal = await service.create_proposal(
        session_id="sess-3",
        actor="dev-token",
        action_type="create_subscription",
        payload={"name": "Claude", "amount": 20},
        impact_snapshot={"monthly_commitment": 20},
        summary="Create Claude subscription",
        details={"currency": "USD"},
        now=datetime(2026, 3, 26, 12, 0, tzinfo=timezone.utc),
    )

    expired = await service.get_proposal(
        proposal.proposal_id,
        actor="dev-token",
        now=datetime(2026, 3, 26, 12, 16, tzinfo=timezone.utc),
    )

    assert expired is not None
    assert expired.status == "expired"
    assert expired.executed_at is None


@pytest.mark.asyncio
async def test_legacy_proposal_cross_actor_blocks_executor() -> None:
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    executions: list[dict[str, object]] = []

    async def _executor(payload: dict[str, object]) -> dict[str, object]:
        executions.append(dict(payload))
        return {"success": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _executor},
        ttl=timedelta(minutes=15),
    )

    proposal = await service.create_proposal(
        session_id="sess-4",
        actor="owner",
        action_type="create_transaction",
        payload={"amount": 88.2, "description": "Tokyo hotel"},
        impact_snapshot={"cash_delta": -88.2},
        summary="Record Tokyo hotel expense",
        details={"currency": "HKD"},
    )

    with pytest.raises(KeyError):
        await service.approve_proposal(proposal.proposal_id, actor="other")
    with pytest.raises(KeyError):
        await service.reject_proposal(proposal.proposal_id, actor="other")

    assert executions == []
    unchanged = await service.get_proposal(proposal.proposal_id, actor="owner")
    assert unchanged is not None
    assert unchanged.status == "pending"
    assert unchanged.execution_result is None
