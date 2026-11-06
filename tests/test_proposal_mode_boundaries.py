from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.test_loop_execution import _execution_context
from tests.test_tools_registry_golden import _build_registry
from vestry.application.services.ledger_commands.approval_catalog import (
    PROPOSAL_COMMANDS,
)
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.orchestrator.tool_pool import (
    compile_tool_execution_snapshot,
    tool_pool_request_payload,
)
from vestry.runtime.durable_intent import IntentContractSnapshot
from vestry.runtime.loop.execution import (
    AgentTurnExecutor,
    _contract_snapshot_from_resume,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("before", ["manual", "approve_for_me", "unlimited"])
@pytest.mark.parametrize("after", ["manual", "approve_for_me", "unlimited"])
async def test_mode_changes_apply_at_new_admission_and_revoke_old_auto_grants(
    before, after
):
    execute = AsyncMock(return_value={"saved": True})
    service = ProposalService(
        store=InMemoryProposalStore(), executors={"change": execute}
    )
    registry = _build_registry()
    executor = AgentTurnExecutor(
        tool_registry=registry,
        system_prompt_builder=lambda **_: "mode test",
        proposal_service=service,
    )
    context = _execution_context()
    await service.set_approval_mode(actor="user-1", mode=before)
    admitted = await executor.prepare_tool_pool(context.request, context.provider)
    snapshot = compile_tool_execution_snapshot(registry.registry, admitted)
    contract = IntentContractSnapshot.create(
        system_prompt="mode test",
        active_user_request=context.request.query,
        tool_snapshot_id=snapshot.snapshot_id,
        provider=context.provider.name.value,
        provider_model=context.provider.model,
    )
    await service.set_approval_mode(actor="user-1", mode=after)
    for kind in ("intent_resume", "tool_permission_resume"):
        request = replace(
            context.request,
            metadata={
                **dict(context.request.metadata),
                kind: {"tool_pool_request": tool_pool_request_payload(admitted)},
            },
        )
        restored = await executor.prepare_tool_pool(request, context.provider)
        assert restored == admitted
        current = compile_tool_execution_snapshot(registry.registry, restored)
        assert (
            _contract_snapshot_from_resume(
                context=replace(context, request=request, tool_pool_request=restored),
                intent_payload={"contract_snapshot": contract.model_dump(mode="json")},
                tool_snapshot_id=current.snapshot_id,
            )
            == contract
        )
    if not admitted.unlimited:
        group = await service.create_group(
            session_id="session",
            actor="user-1",
            title="Change",
            summary="",
            entries=[{"action_type": "change", "payload": {}, "summary": "Change"}],
            approval_grant_id=admitted.auto_approval_grant,
        )
        automatic = before == after == "approve_for_me"
        assert group.status == ("approved" if automatic else "pending")
        assert execute.await_count == int(automatic)
    next_turn = await executor.prepare_tool_pool(context.request, context.provider)
    assert next_turn.unlimited == (after == "unlimited")
    assert bool(next_turn.auto_approval_grant) == (after == "approve_for_me")


@pytest.mark.parametrize("writable", [False, True])
def test_runtime_catalog_describes_the_executable_transport(
    monkeypatch, tmp_path, writable
):
    from vestry.presentation.dependencies import providers

    monkeypatch.setattr(
        "vestry.config.get_settings",
        lambda: SimpleNamespace(
            analysis_workspace_root=str(tmp_path),
            analysis_terminate_grace_seconds=1,
        ),
    )
    monkeypatch.setattr(providers, "get_market_data_engine", lambda: None)
    workspace = providers.get_analysis_workspace_service.__wrapped__()
    for command in PROPOSAL_COMMANDS:
        schema = workspace._domain_catalog(
            writable=writable, domain=command.domain, action=command.action
        )
        actual = schema["commands"][f"{command.domain}.{command.action}"]
        assert actual["execution"] == ("direct_write" if writable else "proposal")
        if not writable:
            assert actual["tool"] == "vql_propose"
            assert actual["parameters"] == command.describe()["parameters"]
