from __future__ import annotations

from uuid import uuid4

import pytest

from vestry.orchestrator.mission_tool_names import (
    FINANCIAL_MISSION_MANAGE_TOOL_NAME,
    FINANCIAL_MISSION_QUERY_TOOL_NAME,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tools_mission import make_financial_mission_tool_defs
from vestry.runtime.loop.context import TurnContextSnapshot


@pytest.fixture(autouse=True)
def _enable_missions(monkeypatch):
    from vestry.config import get_settings

    monkeypatch.setattr(get_settings(), "financial_missions_enabled", True)


def _mission_tool_defs() -> tuple:
    return make_financial_mission_tool_defs(object())


def test_financial_tool_unions_project_as_deepseek_object_parameters() -> None:
    tool_defs = _mission_tool_defs()
    names = frozenset(
        {FINANCIAL_MISSION_QUERY_TOOL_NAME, FINANCIAL_MISSION_MANAGE_TOOL_NAME}
    )
    snapshot = compile_tool_execution_snapshot(
        ToolRegistry(tool_defs=tool_defs),
        ToolPoolRequest(
            provider="deepseek",
            mode="financial_mission",
            enabled_tool_names=names,
        ),
    )

    declarations = snapshot.provider_tools()
    assert {item["name"] for item in declarations} == names
    assert all(item["parameters"]["type"] == "object" for item in declarations)
    assert (
        compile_tool_execution_snapshot(
            ToolRegistry(tool_defs=tool_defs),
            ToolPoolRequest(provider="deepseek", mode="chat"),
        ).provider_tools()
        == []
    )


def test_mission_tool_fields_expose_the_same_types_as_the_command_branches() -> None:
    from jsonschema import Draft202012Validator

    for tool in _mission_tool_defs():
        schema = tool.render_tool()["parameters"]
        properties = schema["properties"]
        # Empty root fields previously invited stringified graph/updates/version
        # despite the command branches requiring objects, arrays and integers.
        assert all(properties.values())
        assert set(schema["required"]) == (
            {"action", "command_id"}
            if tool.name == FINANCIAL_MISSION_MANAGE_TOOL_NAME
            else {"action"}
        )
        if tool.name != FINANCIAL_MISSION_MANAGE_TOOL_NAME:
            continue
        validator = Draft202012Validator(schema)
        create = {
            "action": "create",
            "command_id": "create-test",
            "objective": "Read monthly cash flow",
            "graph": {"nodes": [{"node_key": "read", "title": "Read cash flow"}]},
        }
        assert validator.is_valid(create)
        assert not validator.is_valid({**create, "graph": '{"nodes": []}'})
        progress = {
            "action": "update_progress",
            "command_id": "progress-test",
            "mission_id": str(uuid4()),
            "expected_version": 1,
            "updates": [{"node_key": "read", "status": "succeeded"}],
        }
        assert validator.is_valid(progress)
        assert not validator.is_valid({**progress, "expected_version": "1"})
        assert not validator.is_valid({**progress, "updates": "[]"})
        assert not validator.is_valid({**progress, "objective": "stray field"})


def test_financial_mission_turn_opens_with_the_normal_analysis_catalog() -> None:
    context = TurnContextSnapshot.from_chat_stream(
        run_id="chat-run-1",
        query="Break down last month's expenses",
        session_id="chat-session-1",
        provider="deepseek",
        provider_model="deepseek-chat",
        actor="user-1",
        active_ledger_id=str(uuid4()),
        enable_web_search=True,
        extra_metadata={
            "financial_mission_mode": "required",
            "turn_execution_kind": "financial_mission",
        },
    )

    request = context.tool_pool_request()
    assert request.mode == "financial_mission"
    assert request.enabled_tool_names == frozenset()


@pytest.mark.asyncio
async def test_claims_resolution_failure_publishes_a_model_recoverable_error() -> None:
    from dataclasses import replace

    from vestry.infrastructure.clients.responses_types import ResponseToolCall
    from vestry.runtime.loop.model_loop import ModelToolLoop

    tool_def = next(
        item
        for item in _mission_tool_defs()
        if item.name == FINANCIAL_MISSION_QUERY_TOOL_NAME
    )

    def _exploding_claims(_arguments):
        raise ValueError("claims resolution failed on purpose")

    exploding = replace(
        tool_def,
        catalog=replace(tool_def.catalog, resource_claims=_exploding_claims),
    )
    loop = ModelToolLoop(
        client=object(),
        tool_registry=compile_tool_execution_snapshot(
            ToolRegistry((exploding,)),
            ToolPoolRequest(mode="financial_mission"),
        ),
    )
    buffered = await loop._buffer_tool_call(
        ResponseToolCall(
            call_id="claims-failure",
            tool_name=exploding.name,
            arguments='{"action": "by_session"}',
        ),
        metadata=None,
        index=0,
        provider_turn=0,
        advertised_names=loop._resolved_tools().function_names,
    )

    outcome = await buffered.handler({}, call_id="claims-failure")
    assert outcome.execution_state.value == "not_started"
    output = outcome.public_payload()
    assert output["error"] is True
    assert output["recovery"]["code"] == "resource_claims_resolution_failed"
    assert "claims resolution failed on purpose" in output["summary"]


def test_simple_mission_needs_only_the_objective_and_meaningful_steps() -> None:
    from vestry.orchestrator.tools_mission import _MANAGE_ARGS

    args = _MANAGE_ARGS.validate_python(
        {
            "action": "create",
            "command_id": "create-1",
            "objective": "Assess cash safety",
            "graph": {"nodes": [{"node_key": "cash", "title": "Assess cash safety"}]},
        }
    )
    assert args.acceptance_clauses == ()
    assert args.graph.nodes[0].executor == "vestry"
    assert args.graph.nodes[0].instruction == "Assess cash safety"
    assert args.graph.edges == ()


def test_step_instructions_keep_the_database_nonempty_contract() -> None:
    from pydantic import ValidationError

    from vestry.mission.contracts import FinancialMissionNodeDefinition

    for fields in ({"instruction": "  "}, {"title": "  "}):
        with pytest.raises(ValidationError):
            FinancialMissionNodeDefinition.model_validate(
                {"node_key": "cash", "title": "Assess cash", **fields}
            )


def test_acceptance_patch_derives_all_clause_ids_and_rejects_server_fields() -> None:
    from pydantic import ValidationError

    from vestry.mission.public_contracts import FinancialMissionDefinitionChanges

    changes = FinancialMissionDefinitionChanges.model_validate(
        {
            "acceptance_clauses": [
                {
                    "type": "required_deliverable",
                    "clause_id": "report",
                    "deliverable_key": "report",
                },
                {"type": "required_metric", "clause_id": "npv", "metric_key": "npv"},
            ],
        }
    ).to_domain()
    assert changes.outcome_evaluation_plan.clause_ids == ("report", "npv")
    for payload in (
        {},
        {"status": "completed"},
        {"active_ledger_revision": 99},
        {"outcome_evaluation_plan": {"clause_ids": []}},
    ):
        with pytest.raises(ValidationError):
            FinancialMissionDefinitionChanges.model_validate(payload)
    with pytest.raises(ValidationError, match="unique"):
        FinancialMissionDefinitionChanges.model_validate(
            {
                "acceptance_clauses": [
                    {
                        "type": "required_metric",
                        "clause_id": "npv",
                        "metric_key": "npv",
                    },
                    {
                        "type": "required_metric",
                        "clause_id": "npv",
                        "metric_key": "npv2",
                    },
                ],
            }
        )


def test_model_projection_keeps_recovery_state_without_repeating_storage() -> None:
    from tests.test_financial_mission_contracts import _succeeded_node
    from tests.test_financial_mission_turn_finalizer import _commit, _snapshot
    from vestry.mission.contracts import (
        FinancialMissionStatus,
        project_financial_mission,
    )
    from vestry.orchestrator.tools_mission import (
        FinancialMissionManageResult,
        _manage_model_projector,
    )

    snapshot = _snapshot(
        mission_id=uuid4(), status=FinancialMissionStatus.ACTIVE, version=3
    )
    snapshot = snapshot.model_copy(update={"nodes": (_succeeded_node(),)})
    event = _commit(snapshot).event
    result = FinancialMissionManageResult(
        action="create",
        summary="Created",
        mission=project_financial_mission(snapshot),
        event=event,
    )
    canonical = result.model_dump(mode="json")
    model = _manage_model_projector(canonical)
    assert model["mission"]["mission"]["version"] == 3
    assert model["mission"]["mission"]["origin_session_id"] == "session-1"
    assert model["mission"]["nodes"][0]["node_key"] == "compute"
    assert "payload" not in model["event"]
    assert "input_fingerprint" not in model["mission"]["nodes"][0]
    assert canonical["mission"]["nodes"][0]["input_fingerprint"]
    assert "payload" in canonical["event"]


def test_resumed_mission_keeps_its_binding_without_a_second_session_query() -> None:
    from vestry.orchestrator.tool_runtime_state import FinancialMissionBinding
    from vestry.runtime.loop.execution import _FinancialMissionPlanningGate

    binding = FinancialMissionBinding(
        mission_id=str(uuid4()), ledger_id=str(uuid4()), ledger_revision=1
    )
    gate = _FinancialMissionPlanningGate(
        turn_context=TurnContextSnapshot.from_chat_stream(
            run_id="run",
            query="Assess cash safety",
            session_id="session-1",
            provider="deepseek",
            provider_model="deepseek-chat",
            actor="user-1",
            extra_metadata={"financial_mission_mode": "required"},
        ),
        objective="Assess cash safety",
        resume_payload=None,
        binding=binding,
    )
    assert gate.binding == binding


def test_disabled_mission_is_absent_from_discovery_and_execution(monkeypatch):
    from vestry.config import get_settings
    from vestry.orchestrator.tool_invocation import (
        ToolInvocationResolutionError,
        resolve_effective_tool_call,
    )
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.presentation.dependencies.providers import get_financial_mission_service

    monkeypatch.setattr(get_settings(), "financial_missions_enabled", False)
    get_financial_mission_service.cache_clear()
    try:
        assert get_financial_mission_service() is None
        snapshot = compile_tool_execution_snapshot(
            ToolRegistry(tool_defs=_mission_tool_defs()),
            ToolPoolRequest(provider="glm", mode="financial_mission"),
        )
        assert snapshot.provider_tools() == []
        for tool_def in snapshot.tool_defs:
            with pytest.raises(ToolInvocationResolutionError) as error:
                resolve_effective_tool_call(
                    call_id="disabled-mission",
                    wire_tool_name=tool_def.name,
                    wire_arguments={},
                    snapshot=snapshot,
                    advertised_names=snapshot.prepared_provider_tools().function_names,
                    runtime_state=ToolRuntimeState(),
                )
            assert error.value.code == "capability_not_admitted"
    finally:
        get_financial_mission_service.cache_clear()
