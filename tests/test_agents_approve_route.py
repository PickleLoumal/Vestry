from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies.providers import get_proposal_service
from vestry.presentation.routers import agents


def _agents_app() -> FastAPI:
    app = FastAPI()
    app.include_router(agents.router, prefix="/agents")
    return app


def _proposal_record(status: str = "pending") -> dict[str, object]:
    return {
        "proposal_id": "prop_123",
        "session_id": "sess-1",
        "actor": "dev-token",
        "action_type": "create_transaction",
        "summary": "Record Tokyo hotel expense",
        "details": {"currency": "HKD"},
        "impact_snapshot": {"cash_delta": -88.2},
        "payload": {"amount": 88.2, "description": "Tokyo hotel"},
        "status": status,
        "created_at": "2026-03-26T12:00:00Z",
        "approved_at": "2026-03-26T12:01:00Z" if status == "approved" else None,
        "executed_at": "2026-03-26T12:01:00Z" if status == "approved" else None,
        "execution_result": {"transaction_id": "tx_123", "success": True}
        if status == "approved"
        else None,
    }


def test_agents_approve_route_approves_proposal_via_service() -> None:
    class _ProposalService:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        async def approve_proposal(self, proposal_id: str, *, actor: str):
            self.calls.append((proposal_id, actor))
            return _proposal_record(status="approved")

    service = _ProposalService()
    app = _agents_app()
    app.dependency_overrides[get_proposal_service] = lambda: service
    client = TestClient(app)

    response = client.post(
        "/agents/approve",
        json={"proposal_id": "prop_123", "approved": True},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert service.calls == [("prop_123", "dev-token")]
    body = response.json()
    assert body["proposal"]["proposal_id"] == "prop_123"
    assert body["proposal"]["status"] == "approved"
    assert body["proposal"]["execution_result"] == {
        "transaction_id": "tx_123",
        "success": True,
    }


def test_agents_approve_route_rejects_proposal_via_service() -> None:
    class _ProposalService:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        async def reject_proposal(self, proposal_id: str, *, actor: str):
            self.calls.append((proposal_id, actor))
            return _proposal_record(status="rejected")

    service = _ProposalService()
    app = _agents_app()
    app.dependency_overrides[get_proposal_service] = lambda: service
    client = TestClient(app)

    response = client.post(
        "/agents/approve",
        json={"proposal_id": "prop_123", "approved": False},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert service.calls == [("prop_123", "dev-token")]
    body = response.json()
    assert body["proposal"]["proposal_id"] == "prop_123"
    assert body["proposal"]["status"] == "rejected"
