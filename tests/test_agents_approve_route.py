from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import (
    get_langgraph_chat_service,
    get_proposal_service,
)
from vestry.presentation.routers import agents
from vestry.runtime import (
    AnswerDeltaEvent,
    RunCompletedEvent,
    RunOutput,
    ToolPermissionResolvedEvent,
)


def _agents_app() -> FastAPI:
    app = FastAPI()
    app.include_router(agents.router, prefix="/agents")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=True,
    )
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
    assert service.calls == [("prop_123", "00000000-0000-0000-0000-000000000001")]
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
    assert service.calls == [("prop_123", "00000000-0000-0000-0000-000000000001")]
    body = response.json()
    assert body["proposal"]["proposal_id"] == "prop_123"
    assert body["proposal"]["status"] == "rejected"


def test_agents_tool_permission_resolve_route_streams_runtime_events() -> None:
    class _ChatService:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def resolve_tool_permission_stream(
            self,
            *,
            session_id: str,
            call_id: str,
            approved: bool,
            actor: str,
            user_id: str | None = None,
            answers: dict[str, str] | None = None,
        ):
            del answers
            self.calls.append(
                {
                    "session_id": session_id,
                    "call_id": call_id,
                    "approved": approved,
                    "actor": actor,
                    "user_id": user_id,
                }
            )
            yield ToolPermissionResolvedEvent(
                run_id="run_perm_1",
                sequence=0,
                call_id=call_id,
                tool_name="propose_transaction",
                decision="allow",
            )
            yield AnswerDeltaEvent(
                run_id="run_perm_1",
                sequence=1,
                delta="Transaction recorded.",
            )
            yield RunCompletedEvent(
                run_id="run_perm_1",
                sequence=2,
                output=RunOutput(
                    answer={"format": "markdown", "text": "Transaction recorded."},
                    duration_ms=120,
                ),
            )

    chat_service = _ChatService()
    app = _agents_app()
    app.dependency_overrides[get_langgraph_chat_service] = lambda: chat_service
    client = TestClient(app)

    response = client.post(
        "/agents/tool-permissions/resolve/sse",
        json={
            "session_id": "sess-1",
            "call_id": "call_ask_1",
            "approved": True,
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert chat_service.calls == [
        {
            "session_id": "sess-1",
            "call_id": "call_ask_1",
            "approved": True,
            "actor": "00000000-0000-0000-0000-000000000001",
            "user_id": "00000000-0000-0000-0000-000000000001",
        }
    ]
    payload = response.text
    assert "event: tool_permission_resolved" in payload
    assert "event: answer_delta" in payload
    assert "event: run_completed" in payload
