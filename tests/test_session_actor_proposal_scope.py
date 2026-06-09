from __future__ import annotations

from typing import Any

import pytest

from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.runtime.session_actor import ProposalDecisionOp, SessionActor


class _CapturingProposalService:
    """Records the ambient ledger owner at the moment the executor runs.

    Proposal executors build ledger repositories at call time and resolve the
    owner from the tenancy ContextVar. This fake stands in for the real
    service so the test can assert the WS submission loop installed the owner
    scope before invoking it.
    """

    def __init__(self) -> None:
        self.approve_owner: str | None = "UNSET"
        self.reject_owner: str | None = "UNSET"

    async def approve_proposal(self, proposal_id: str, *, actor: str) -> dict[str, Any]:
        self.approve_owner = get_ledger_owner_user_id()
        return {"id": proposal_id, "status": "approved", "actor": actor}

    async def reject_proposal(self, proposal_id: str, *, actor: str) -> dict[str, Any]:
        self.reject_owner = get_ledger_owner_user_id()
        return {"id": proposal_id, "status": "rejected", "actor": actor}


def _actor(service: _CapturingProposalService, *, owner_user_id: str) -> SessionActor:
    return SessionActor(
        "session-1",
        owner_user_id=owner_user_id,
        chat_service=None,  # type: ignore[arg-type]
        event_store=None,  # type: ignore[arg-type]
        proposal_service=service,
    )


@pytest.mark.asyncio
async def test_ws_approve_scopes_ledger_owner_to_actor() -> None:
    """Regression: WS proposal approval must run executors under the actor's
    ledger owner scope, not the unscoped first-created-ledger fallback."""
    service = _CapturingProposalService()
    actor = _actor(service, owner_user_id="user-a")

    await actor._decide_proposal(
        ProposalDecisionOp(kind="approve", proposal_id="p-1", actor="user-a")
    )

    assert service.approve_owner == "user-a"
    # Scope must not leak out of the decision into the shared submission loop.
    assert get_ledger_owner_user_id() is None


@pytest.mark.asyncio
async def test_ws_reject_scopes_ledger_owner_to_actor() -> None:
    service = _CapturingProposalService()
    actor = _actor(service, owner_user_id="user-b")

    await actor._decide_proposal(
        ProposalDecisionOp(kind="reject", proposal_id="p-2", actor="user-b")
    )

    assert service.reject_owner == "user-b"
    assert get_ledger_owner_user_id() is None
