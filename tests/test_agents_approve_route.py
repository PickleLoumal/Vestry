from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import anyio
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.orchestrator.tool_contract import (
    NativeToolAdapter,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolResultSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_pool import ToolRegistry
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import (
    get_proposal_service,
    get_runtime_store,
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
    app.dependency_overrides[get_runtime_store] = lambda: None
    return app


def _tool_registry_fixture() -> ToolRegistry:
    async def read_handler(arguments: dict[str, object]) -> dict[str, object]:
        from vestry.ledger.tenancy import get_ledger_owner_user_id

        return {
            "summary": f"Read {arguments.get('query', 'default')}",
            "value": 42,
            "owner_user_id": get_ledger_owner_user_id(),
            "query_scope": scope_payload_with_fingerprint(
                {
                    "scope_kind": "fixture_read",
                    "ledger_id": "ledger-fixture",
                    "entity_scope": "ledger:ledger-fixture",
                }
            ),
        }

    def read_evidence(output: dict[str, object]) -> list[EvidenceObservation]:
        return [
            EvidenceObservation(
                source="ledger",
                kind="metric",
                label="Sample value",
                display_value="42",
                numeric_value=Decimal(str(output["value"])),
                unit="scalar",
                source_revision="fixture-v1",
                locator="value",
            )
        ]

    async def write_handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Should not execute"}

    async def structural_handler(
        _arguments: dict[str, object],
    ) -> dict[str, object]:
        return {"summary": "Structural result", "items": []}

    def broken_admission(_context: object) -> bool:
        raise RuntimeError("admission backend unavailable")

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
                evidence=ToolEvidenceSpec(
                    extractors=(read_evidence,),
                    source_override="ledger",
                    default_summary="Sample value",
                ),
                results=ToolResultSpec(
                    validate_output=lambda output: {
                        **output,
                        "output_validated": True,
                    },
                    model_projector=lambda output: {
                        **output,
                        "projection_owner": "sample_read",
                    },
                ),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Read",
                    group="quant",
                    capability_kind="read",
                ),
            ),
            ToolDef(
                name="sample_write",
                input_schema={"type": "object", "properties": {}},
                handler=write_handler,
                description_builder="Write fixture tool.",
                catalog=ToolCatalogSpec(permission_class="write"),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Write",
                    group="proposal",
                    capability_kind="action",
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
                    capability_kind="action",
                    interaction_kind="proposal",
                    result_kind="approval",
                ),
            ),
            ToolDef(
                name="sample_deferred",
                input_schema={"type": "object", "properties": {}},
                handler=read_handler,
                description_builder="Deferred fixture tool.",
                catalog=ToolCatalogSpec(exposure="searchable"),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Deferred",
                    group="risk",
                    capability_kind="analysis",
                ),
            ),
            ToolDef(
                name="sample_structural",
                input_schema={"type": "object", "properties": {}},
                handler=structural_handler,
                description_builder="No-evidence fixture tool.",
                display=ToolDisplaySpec(
                    user_facing_name="Sample Structural",
                    group="quant",
                    capability_kind="read",
                ),
            ),
            ToolDef(
                name="sample_disabled",
                input_schema={"type": "object", "properties": {}},
                handler=read_handler,
                description_builder="Disabled fixture tool.",
                semantics=ToolSemanticsSpec(is_enabled=lambda _ctx: False),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Disabled",
                    group="quant",
                    capability_kind="read",
                ),
            ),
            ToolDef(
                name="sample_unavailable",
                input_schema={"type": "object", "properties": {}},
                handler=read_handler,
                description_builder="Unavailable fixture tool.",
                catalog=ToolCatalogSpec(readiness="unavailable"),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Unavailable",
                    group="quant",
                    capability_kind="read",
                ),
            ),
            ToolDef(
                name="sample_broken_admission",
                input_schema={"type": "object", "properties": {}},
                handler=read_handler,
                description_builder="Broken admission fixture tool.",
                semantics=ToolSemanticsSpec(is_enabled=broken_admission),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Broken Admission",
                    group="quant",
                    capability_kind="read",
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
                    capability_kind="search",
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
        "sample_structural",
        "sample_disabled",
        "sample_unavailable",
        "sample_broken_admission",
        "web_search",
    }.issubset(items)
    assert items["sample_read"]["is_executable"] is True
    assert items["sample_read"]["input_schema"]["required"] == ["query"]
    assert items["sample_read"]["result_metadata"] == {
        "output_schema": None,
        "persist_above_chars": None,
        "never_persist": False,
        "reference_kind": "json_ref",
        "fetch_tool_name": "tool_result_fetch",
        "emits_evidence": True,
        "evidence_source_override": "ledger",
        "default_summary": "Sample value",
    }
    assert items["sample_deferred"]["exposure"] == "searchable"
    assert items["sample_deferred"]["tool_ref"] == "sample_deferred@1"
    assert items["sample_write"]["is_executable"] is False
    assert "write" in items["sample_write"]["disabled_reason"]
    assert items["sample_proposal"]["result_kind"] == "approval"
    assert items["sample_proposal"]["is_executable"] is False
    assert items["sample_disabled"]["is_executable"] is False
    assert "not admitted" in items["sample_disabled"]["disabled_reason"]
    assert items["sample_unavailable"]["is_executable"] is False
    assert "unavailable" in items["sample_unavailable"]["disabled_reason"]
    assert items["sample_broken_admission"]["is_executable"] is False
    assert (
        "could not be evaluated"
        in (items["sample_broken_admission"]["disabled_reason"])
    )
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


def test_agents_tool_openapi_exposes_only_canonical_evidence_contract() -> None:
    schemas = _agents_app().openapi()["components"]["schemas"]

    result_metadata = schemas["ToolResultMetadata"]["properties"]
    assert "emits_evidence" in result_metadata
    assert "evidence_source_override" in result_metadata
    assert "extracts_facts" not in result_metadata
    assert "fact_source_override" not in result_metadata

    execute_response = schemas["ToolExecuteResponse"]["properties"]
    assert "run_id" in execute_response
    assert "call_id" in execute_response
    assert "evidence" in execute_response
    assert "proof" in execute_response
    assert "facts" not in execute_response


@pytest.mark.parametrize("persistence_delay", [0, 0.02])
def test_agents_tools_execute_runs_read_only_handler(
    monkeypatch, persistence_delay
) -> None:
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-tool-attribution-secret")
    snapshots = []

    class SnapshotStore:
        async def save_tool_result_snapshot(self, snapshot):
            await anyio.sleep(persistence_delay)
            snapshots.append(snapshot)
            return snapshot

    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture
    app.dependency_overrides[get_runtime_store] = SnapshotStore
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
    assert body["run_id"]
    assert body["call_id"]
    assert body["status"] == "success", body["output"]
    assert body["summary"] == "Read balance"
    assert body["output"]["value"] == 42
    assert body["output"]["owner_user_id"] == "00000000-0000-0000-0000-000000000001"
    assert body["output"]["output_validated"] is True
    assert body["output"]["projection_owner"] == "sample_read"
    assert len(body["evidence"]) == 1
    evidence = body["evidence"][0]
    assert evidence["handle"]["alias"].startswith("e_")
    assert evidence["item"]["origin_run_id"] == body["run_id"]
    assert evidence["item"]["origin_call_id"] == body["call_id"]
    assert evidence["item"]["label"] == "Sample value"
    assert "evidence" not in body["output"]
    assert body["attribution_token"]
    assert body["proof"] == {
        "status": "available",
        "attempts": 1,
        "last_error_type": None,
    }
    assert body["display"]["user_facing_name"] == "Sample Read"
    assert len(snapshots) == 1
    assert snapshots[0].run_id == body["run_id"]
    assert snapshots[0].call_id == body["call_id"]
    assert snapshots[0].ledger_id == "ledger-fixture"

    continued = client.post(
        "/agents/tools/execute",
        json={
            "tool_name": "sample_read",
            "arguments": {"query": "balance"},
            "attribution_token": body["attribution_token"],
        },
        headers={"Authorization": "Bearer dev-token"},
    )
    assert continued.status_code == 200
    continued_body = continued.json()
    assert continued_body["run_id"] == body["run_id"]
    assert continued_body["attribution_token"] != body["attribution_token"]
    assert len(snapshots) == 2

    invalid = client.post(
        "/agents/tools/execute",
        json={"tool_name": "sample_read", "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )
    assert invalid.status_code == 422
    invalid_detail = invalid.json()["detail"]
    assert invalid_detail["code"] == "schema_validation_failed"
    assert invalid_detail["validation_path"] == "$.query"
    assert invalid_detail["validation_keyword"] == "required"

    multiple = client.post(
        "/agents/tools/execute",
        json={"tool_name": "sample_read", "arguments": {"unknown": "private"}},
        headers={"Authorization": "Bearer dev-token"},
    )
    assert multiple.status_code == 422
    assert {i["path"] for i in multiple.json()["detail"]["validation_issues"]} == {
        "$.query",
        "$.unknown",
    }
    assert "private" not in multiple.text

    token = body["attribution_token"]
    token_prefix, signature = token.rsplit(".", 1)
    tampered_signature = f"{'A' if signature[0] != 'A' else 'B'}{signature[1:]}"
    tampered_token = f"{token_prefix}.{tampered_signature}"
    rejected = client.post(
        "/agents/tools/execute",
        json={
            "tool_name": "sample_read",
            "arguments": {"query": "balance"},
            "attribution_token": tampered_token,
        },
        headers={"Authorization": "Bearer dev-token"},
    )
    assert rejected.status_code == 422
    assert "invalid or expired" in rejected.json()["detail"]


def test_agents_tools_execute_keeps_result_available_without_proof_store(
    monkeypatch,
) -> None:
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-tool-attribution-secret")
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture

    response = TestClient(app).post(
        "/agents/tools/execute",
        json={
            "tool_name": "sample_read",
            "arguments": {"query": "balance"},
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert len(body["evidence"]) == 1
    assert body["output"]["value"] == 42
    assert body["output"]["output_validated"] is True
    assert body["proof"] == {
        "status": "missing",
        "attempts": 1,
        "last_error_type": "ProofStoreUnavailable",
    }


def test_agents_tools_execute_allows_no_evidence_result_without_proof_store(
    monkeypatch,
) -> None:
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-tool-attribution-secret")
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture

    response = TestClient(app).post(
        "/agents/tools/execute",
        json={"tool_name": "sample_structural", "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["evidence"] == []
    assert body["output"] == {
        "summary": "Structural result",
        "items": [],
    }
    assert body["proof"] == {
        "status": "not_required",
        "attempts": 0,
        "last_error_type": None,
    }


def test_agents_tools_execute_allows_legal_empty_evidence_without_proof_store(
    monkeypatch,
) -> None:
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-tool-attribution-secret")

    async def empty_handler(
        _arguments: dict[str, object],
    ) -> dict[str, object]:
        return {"summary": "No rows", "items": []}

    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="sample_empty_evidence",
                input_schema={"type": "object", "properties": {}},
                handler=empty_handler,
                evidence=ToolEvidenceSpec(
                    extractors=(lambda _output: [],),
                    requires_evidence=True,
                    is_empty_result=lambda output: output.get("items") == [],
                ),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Empty Evidence",
                    group="quant",
                    capability_kind="read",
                ),
            ),
        )
    )
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = lambda: registry

    response = TestClient(app).post(
        "/agents/tools/execute",
        json={"tool_name": "sample_empty_evidence", "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["evidence"] == []
    assert body["output"]["summary"] == "No rows"
    assert body["proof"]["status"] == "not_required"


def test_agents_tools_execute_keeps_result_when_proof_cannot_be_saved(
    monkeypatch,
) -> None:
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-tool-attribution-secret")

    class FailingSnapshotStore:
        async def save_tool_result_snapshot(self, _snapshot):
            raise ValueError("proof identity conflict")

    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture
    app.dependency_overrides[get_runtime_store] = FailingSnapshotStore

    response = TestClient(app).post(
        "/agents/tools/execute",
        json={
            "tool_name": "sample_read",
            "arguments": {"query": "balance"},
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert len(body["evidence"]) == 1
    assert body["output"]["value"] == 42
    assert body["output"]["output_validated"] is True
    assert body["proof"]["status"] == "missing"
    assert body["proof"]["last_error_type"] == "ValueError"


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


@pytest.mark.parametrize(
    ("tool_name", "reason"),
    [
        ("sample_disabled", "not admitted"),
        ("sample_unavailable", "unavailable"),
        ("sample_broken_admission", "could not be evaluated"),
    ],
)
def test_agents_tools_execute_enforces_canonical_capability_admission(
    tool_name: str,
    reason: str,
) -> None:
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture

    response = TestClient(app).post(
        "/agents/tools/execute",
        json={"tool_name": tool_name, "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 403
    assert reason in response.json()["detail"]


def test_agents_tools_execute_rejects_legacy_fact_payloads(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "test-tool-attribution-secret")

    async def legacy_handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Legacy", "facts": [{"id": "q_001"}]}

    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="legacy_read",
                input_schema={"type": "object", "properties": {}},
                handler=legacy_handler,
                display=ToolDisplaySpec(
                    user_facing_name="Legacy Read",
                    group="test",
                    capability_kind="read",
                ),
            ),
        )
    )
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = lambda: registry

    response = TestClient(app).post(
        "/agents/tools/execute",
        json={"tool_name": "legacy_read", "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "error"
    assert body["summary"] == (
        "legacy_read produced an invalid result. Continue without this tool result."
    )
    assert body["output"]["error_code"] == "tool_output_contract_invalid"
    assert body["output"]["error_stage"] == "evidence_validation"
    assert body["evidence"] == []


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
