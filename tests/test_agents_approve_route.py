from __future__ import annotations

from uuid import UUID

import anyio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.orchestrator.tool_contract import (
    NativeToolAdapter,
    ToolDef,
    ToolDisplaySpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_pool import ToolRegistry
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import (
    get_proposal_service,
    get_tool_definition_registry,
)
from vestry.presentation.routers import agents


def _agents_app(*, is_admin: bool = True) -> FastAPI:
    app = FastAPI()
    app.include_router(agents.router, prefix="/agents")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=is_admin,
    )
    return app


def _tool_registry_fixture() -> ToolRegistry:
    async def read_handler(arguments: dict[str, object]) -> dict[str, object]:
        from vestry.ledger.tenancy import get_ledger_owner_user_id

        return {
            "summary": f"Read {arguments.get('query', 'default')}",
            "value": 42,
            "owner_user_id": get_ledger_owner_user_id(),
            "facts": [{"id": "fact_1", "value": 42}],
        }

    async def write_handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Should not execute"}

    return ToolRegistry(
        tool_defs=(
            ToolDef(
                name="sample_read",
                input_schema={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "default": "default",
                        }
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
                handler=read_handler,
                description_builder="Read-only fixture tool.",
                display=ToolDisplaySpec(
                    user_facing_name="Sample Read",
                    group="quant",
                ),
            ),
            ToolDef(
                name="sample_write",
                input_schema={"type": "object", "properties": {}},
                handler=write_handler,
                description_builder="Write fixture tool.",
                semantics=ToolSemanticsSpec(is_read_only=lambda _ctx: False),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Write",
                    group="proposal",
                ),
            ),
            ToolDef(
                name="sample_proposal",
                input_schema={"type": "object", "properties": {}},
                handler=write_handler,
                description_builder="Proposal fixture tool.",
                display=ToolDisplaySpec(
                    user_facing_name="Sample Proposal",
                    group="proposal",
                    result_kind="approval",
                ),
            ),
            ToolDef(
                name="sample_deferred",
                input_schema={"type": "object", "properties": {}},
                handler=read_handler,
                description_builder="Deferred fixture tool.",
                semantics=ToolSemanticsSpec(should_defer=True),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Deferred",
                    group="risk",
                ),
            ),
            ToolDef(
                name="web_search",
                input_schema={},
                handler=NativeToolAdapter(name="web_search"),
                description_builder="Native search fixture.",
                display=ToolDisplaySpec(
                    user_facing_name="Web Search",
                    group="native",
                ),
            ),
        )
    )


def test_agents_approve_all_group_returns_404_before_cross_actor_executor() -> None:
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    calls: list[dict[str, object]] = []

    async def _executor(payload: dict[str, object]) -> dict[str, object]:
        calls.append(dict(payload))
        return {"ok": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _executor},
    )

    async def _create_group():
        return await service.create_group_transaction_batch(
            session_id="sess-1",
            actor="00000000-0000-0000-0000-000000000999",
            title="Cross actor",
            summary="Review",
            entries=[
                {
                    "action_type": "create_transaction",
                    "payload": {"amount": 88.2, "description": "Tokyo hotel"},
                    "impact_snapshot": {"cash_delta": -88.2},
                    "summary": "Tokyo hotel",
                    "details": {"currency": "HKD"},
                }
            ],
        )

    doc = anyio.run(_create_group)
    app = _agents_app()
    app.dependency_overrides[get_proposal_service] = lambda: service
    client = TestClient(app)

    response = client.post(
        f"/agents/proposal-groups/{doc.group_id}/approve-all",
        json={"expected_version": doc.version},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 404
    assert calls == []

    async def _read_owner_group():
        return await service.get_group_document(
            doc.group_id,
            actor="00000000-0000-0000-0000-000000000999",
        )

    unchanged = anyio.run(_read_owner_group)
    assert unchanged is not None
    assert unchanged.version == doc.version
    assert unchanged.status == "pending"


def test_agents_tools_catalog_lists_registry_and_execution_state() -> None:
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture
    client = TestClient(app)

    response = client.get(
        "/agents/tools/catalog",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    items = {item["name"]: item for item in response.json()["items"]}
    assert {
        "sample_read",
        "sample_write",
        "sample_proposal",
        "sample_deferred",
        "web_search",
    }.issubset(items)
    assert items["sample_read"]["is_executable"] is True
    assert items["sample_read"]["input_schema"]["required"] == ["query"]
    assert items["sample_deferred"]["should_defer"] is True
    assert items["sample_write"]["is_executable"] is False
    assert "write" in items["sample_write"]["disabled_reason"]
    assert items["sample_proposal"]["result_kind"] == "approval"
    assert items["sample_proposal"]["is_executable"] is False
    assert items["web_search"]["is_native"] is True
    assert items["web_search"]["is_executable"] is False


def test_agents_tools_catalog_requires_admin_user() -> None:
    app = _agents_app(is_admin=False)
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture
    client = TestClient(app)

    response = client.get(
        "/agents/tools/catalog",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 403
    assert "admin" in response.json()["detail"].lower()


def test_agents_tools_execute_runs_read_only_handler() -> None:
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture
    client = TestClient(app)

    response = client.post(
        "/agents/tools/execute",
        json={
            "tool_name": "sample_read",
            "arguments": {"query": "balance"},
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["tool_name"] == "sample_read"
    assert body["status"] == "success"
    assert body["summary"] == "Read balance"
    assert body["output"]["value"] == 42
    assert body["output"]["owner_user_id"] == "00000000-0000-0000-0000-000000000001"
    assert body["facts"] == [{"id": "fact_1", "value": 42}]
    assert body["display"]["user_facing_name"] == "Sample Read"


def test_agents_tools_execute_requires_admin_user() -> None:
    app = _agents_app(is_admin=False)
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture
    client = TestClient(app)

    response = client.post(
        "/agents/tools/execute",
        json={
            "tool_name": "sample_read",
            "arguments": {"query": "balance"},
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 403
    assert "admin" in response.json()["detail"].lower()


def test_agents_tools_execute_rejects_non_executable_tools() -> None:
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture
    client = TestClient(app)

    write_response = client.post(
        "/agents/tools/execute",
        json={"tool_name": "sample_write", "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )
    native_response = client.post(
        "/agents/tools/execute",
        json={"tool_name": "web_search", "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )
    missing_response = client.post(
        "/agents/tools/execute",
        json={"tool_name": "missing_tool", "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert write_response.status_code == 403
    assert "write" in write_response.json()["detail"]
    assert native_response.status_code == 403
    assert "Provider-native" in native_response.json()["detail"]
    assert missing_response.status_code == 404
