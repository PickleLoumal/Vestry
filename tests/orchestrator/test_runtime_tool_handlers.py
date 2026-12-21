from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest

from vestry.orchestrator.tool_contract import ToolDef, ToolRuntimeSpec
from vestry.orchestrator.tool_outcome import ToolOutcome, ToolOutcomeKind


def _public(outcome: ToolOutcome) -> dict[str, object]:
    payload = outcome.public_payload()
    assert isinstance(payload, dict)
    return payload


def _runtime_def(name: str, handler, *, prepare_arguments=None) -> ToolDef:
    return ToolDef(
        name=name,
        input_schema={"type": "object", "properties": {}},
        handler=handler,
        runtime=ToolRuntimeSpec(prepare_arguments=prepare_arguments),
    )


def test_runtime_handlers_require_a_tooldef_for_every_handler() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"value": 1}

    from vestry.orchestrator.tool_outcome import ToolRuntimeFatalError

    with pytest.raises(ToolRuntimeFatalError, match="missing ToolDef bindings"):
        build_runtime_tool_handlers(
            custom_tool_handlers={"untyped_tool": handler},
            tool_defs=(),
            attribution_run=AttributionRun.open(
                run_id="run-missing-tooldef",
                session_id="session-missing-tooldef",
            ),
        )


@pytest.mark.asyncio
async def test_runtime_preparation_classifies_repair_dependency_and_contract() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.tool_outcome import (
        ToolDependencyUnavailableError,
        ToolResponseAction,
        ToolRuntimeFatalError,
    )
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def producer(_arguments: dict[str, object]) -> dict[str, object]:
        raise AssertionError("preparation failures must not start the handler")

    def _handler_for(name: str, error: Exception):
        def prepare(_arguments, _context):
            raise error

        tool_def = _runtime_def(name, producer, prepare_arguments=prepare)
        return build_runtime_tool_handlers(
            custom_tool_handlers={name: producer},
            tool_defs=(tool_def,),
            attribution_run=AttributionRun.open(
                run_id=f"run-{name}",
                session_id=f"session-{name}",
            ),
        )[name]

    repair = await _handler_for(
        "repairable",
        ToolInputRepairError(
            "Use a known evidence reference.",
            details={"validation_path": "$.inputs[0].evidence_ref"},
        ),
    )({}, call_id="repair-call")
    dependency = await _handler_for(
        "dependency",
        ToolDependencyUnavailableError(
            "snapshot store unavailable",
            error_code="tool_dependency_unavailable",
        ),
    )({}, call_id="dependency-call")

    assert repair.kind is ToolOutcomeKind.INPUT_REJECTED
    assert repair.response_action is ToolResponseAction.REPAIR_CALL
    assert dependency.kind is ToolOutcomeKind.DEPENDENCY_UNAVAILABLE
    with pytest.raises(ToolRuntimeFatalError, match="owned contract"):
        await _handler_for(
            "broken_contract",
            RuntimeError("source resolver returned the wrong proof closure"),
        )({}, call_id="broken-call")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "unlimited,grant", [(True, None), (False, "grant-1"), (False, None)]
)
async def test_runtime_wrapper_installs_and_restores_invocation_context(
    unlimited, grant
) -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
    )
    from vestry.orchestrator.tool_pool import (
        ToolPoolRequest,
        tool_pool_request_from_payload,
        tool_pool_request_payload,
    )
    from vestry.orchestrator.tool_runtime_context import (
        ToolInvocationContext,
        get_active_tool_invocation_context,
        reset_active_tool_invocation_context,
        set_active_tool_invocation_context,
    )
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.durable_intent import DurableToolExecutionDecision

    observed: list[ToolInvocationContext] = []

    async def producer(_arguments: dict[str, object]) -> dict[str, object]:
        context = get_active_tool_invocation_context()
        assert context is not None
        observed.append(context)
        raise RuntimeError("boom")

    class _Journal:
        async def admit_tool_execution_attempt(self, **_kwargs):
            return True

        async def begin_tool_execution(self, **kwargs):
            return DurableToolExecutionDecision(
                action="execute",
                journal_call_id=f"journal:{kwargs['attempt'].provider_call_id}",
            )

        async def record_tool_execution_stage(self, **_kwargs):
            return True

        async def complete_tool_execution(self, **_kwargs):
            return True

    tool_def = ToolDef(
        name="analysis_exec",
        input_schema={"type": "object", "properties": {}},
        handler=producer,
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.WORKSPACE_WRITE),
        catalog=ToolCatalogSpec(
            resource_claims=(ResourceClaim("analysis_workspace", "run-1", "write"),)
        ),
    )
    request = ToolPoolRequest(unlimited=unlimited, auto_approval_grant=grant)
    handler = build_runtime_tool_handlers(
        request_ctx=tool_pool_request_from_payload(tool_pool_request_payload(request)),
        custom_tool_handlers={tool_def.name: producer},
        tool_defs=(tool_def,),
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
        intent_store=_Journal(),  # type: ignore[arg-type]
        intent_actor_id="actor-1",
        intent_user_id="user-1",
        intent_session_id="session-1",
        intent_run_id="run-1",
        intent_lease_id="lease-1",
        snapshot_ledger_id="ledger-1",
        tool_snapshot_id=f"sha256:{'1' * 64}",
    )[tool_def.name]
    sentinel = ToolInvocationContext(
        actor_id="sentinel-actor",
        user_id=None,
        session_id=None,
        run_id=None,
        canonical_call_id="sentinel-canonical",
        provider_call_id="sentinel-provider",
        provider_turn=0,
        tool_ref="sentinel@1",
        tool_snapshot_id=None,
        ledger_id=None,
    )
    token = set_active_tool_invocation_context(sentinel)
    try:
        outcome = await handler({}, call_id="provider-call")
        assert get_active_tool_invocation_context() is sentinel
    finally:
        reset_active_tool_invocation_context(token)

    assert outcome.kind is ToolOutcomeKind.HANDLER_FAILED
    assert observed == [
        ToolInvocationContext(
            actor_id="actor-1",
            user_id="user-1",
            session_id="session-1",
            run_id="run-1",
            canonical_call_id="journal:provider-call",
            provider_call_id="provider-call",
            provider_turn=0,
            tool_ref="analysis_exec@1",
            tool_snapshot_id=f"sha256:{'1' * 64}",
            ledger_id="ledger-1",
            unlimited=unlimited,
            auto_approval_grant=grant,
        )
    ]


@pytest.mark.asyncio
async def test_runtime_preparer_resolves_proofs_and_requires_result_snapshot() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import (
        ToolResultProofPersistenceResult,
        ToolResultProofRef,
        ToolResultSnapshot,
    )
    from vestry.orchestrator.tool_contract import (
        PreparedToolArguments,
        ToolResultSnapshotPolicy,
        ToolResultSpec,
    )
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    input_snapshot = ToolResultSnapshot.capture(
        interaction_id="origin-run",
        user_id="user-1",
        session_id="session-1",
        run_id="origin-run",
        call_id="origin-call",
        tool_name="ledger_read",
        arguments={"range": "2026-08"},
        payload={"value": "42"},
    )
    proof_ref = ToolResultProofRef.from_snapshot(input_snapshot)
    persisted: list[ToolResultSnapshot] = []

    async def resolve_source_snapshots(
        proof_refs: tuple[ToolResultProofRef, ...],
    ) -> tuple[ToolResultSnapshot, ...]:
        assert proof_refs == (proof_ref,)
        return (input_snapshot,)

    async def prepare(arguments, context):
        snapshots = await context.resolve_source_snapshots((proof_ref,))
        return PreparedToolArguments(
            handler_arguments={"resolved": snapshots[0].canonical_payload["value"]},
            snapshot_arguments={"request": arguments["request"], "resolved": "42"},
            input_proof_refs=(snapshots[0].snapshot_id,),
        )

    async def producer(arguments: dict[str, object]) -> dict[str, object]:
        assert arguments == {"resolved": "42"}
        return {"artifact_id": "artifact-1"}

    async def persist(
        snapshot: ToolResultSnapshot,
    ) -> ToolResultProofPersistenceResult:
        persisted.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    tool_def = ToolDef(
        name="analysis_exec",
        input_schema={"type": "object", "properties": {}},
        handler=producer,
        runtime=ToolRuntimeSpec(prepare_arguments=prepare),
        results=ToolResultSpec(
            output_schema={"type": "object"},
            validate_output=lambda value: value,
            snapshot_policy=ToolResultSnapshotPolicy.REQUIRED,
        ),
    )
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={tool_def.name: producer},
        tool_defs=(tool_def,),
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
        source_snapshot_sink=persist,
        source_snapshot_resolver=resolve_source_snapshots,
        snapshot_user_id="user-1",
    )[tool_def.name]

    outcome = await handler({"request": "calculate"}, call_id="provider-call")

    assert outcome.succeeded
    assert len(persisted) == 1
    assert persisted[0].canonical_arguments == {
        "_input_proof_refs": [input_snapshot.snapshot_id],
        "request": "calculate",
        "resolved": "42",
    }


@pytest.mark.asyncio
async def test_required_snapshot_persistence_fails_before_evidence_publication() -> (
    None
):
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
    from vestry.attribution.tool_evidence import EvidenceObservation
    from vestry.orchestrator.tool_contract import (
        ToolEvidenceSpec,
        ToolResultSnapshotPolicy,
        ToolResultSpec,
    )
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.durable_intent import DurableToolExecutionDecision

    async def producer(_arguments: dict[str, object]) -> dict[str, object]:
        return {"value": "42"}

    def evidence(_payload):
        return [
            EvidenceObservation(
                source="calc",
                kind="observation",
                label="Value",
                display_value="42",
                numeric_value=Decimal("42"),
                unit="scalar",
                locator="value",
            )
        ]

    async def persist_missing(_snapshot):
        return ToolResultProofPersistenceResult(
            status="missing",
            attempts=3,
            last_error_type="ConnectionError",
        )

    class _RecordingStore:
        def __init__(self) -> None:
            self.completions = []

        async def admit_tool_execution_attempt(self, **_kwargs):
            return True

        async def record_tool_execution_stage(self, **_kwargs):
            return True

        async def begin_tool_execution(self, **_kwargs):
            return DurableToolExecutionDecision(
                action="execute",
                journal_call_id="journal-required-proof",
            )

        async def complete_tool_execution(self, **kwargs):
            self.completions.append(kwargs)
            return True

    tool_def = ToolDef(
        name="attributed_read",
        input_schema={"type": "object", "properties": {}},
        handler=producer,
        results=ToolResultSpec(
            output_schema={"type": "object"},
            validate_output=lambda value: value,
            snapshot_policy=ToolResultSnapshotPolicy.REQUIRED,
        ),
        evidence=ToolEvidenceSpec(extractors=(evidence,)),
    )
    run = AttributionRun.open(run_id="run-required-proof", session_id="session-1")
    store = _RecordingStore()
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={tool_def.name: producer},
        tool_defs=(tool_def,),
        attribution_run=run,
        intent_store=store,  # type: ignore[arg-type]
        intent_user_id="user-1",
        intent_session_id="session-1",
        intent_run_id="run-required-proof",
        intent_lease_id="lease-1",
        source_snapshot_sink=persist_missing,
        snapshot_user_id="user-1",
    )[tool_def.name]

    outcome = await handler({}, call_id="provider-call")
    output = _public(outcome)

    assert outcome.kind is ToolOutcomeKind.OUTPUT_REJECTED
    assert output["error_stage"] == "proof_persistence"
    assert run.evidence_count == 0
    assert len(store.completions) == 1
    assert store.completions[0]["outcome"] == "error"
    assert ToolOutcome.from_durable_payload(store.completions[0]["output"]) == outcome


@pytest.mark.asyncio
async def test_runtime_preparation_contract_failure_is_fatal_before_handler() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ExecutionMode
    from vestry.orchestrator.tool_outcome import ToolRuntimeFatalError
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    handler_started = False

    async def prepare(_arguments, _context):
        raise RuntimeError("proof closure unavailable")

    async def producer(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_started
        handler_started = True
        return {"artifact_id": "artifact-1"}

    tool_def = ToolDef(
        name="analysis_exec",
        input_schema={"type": "object", "properties": {}},
        handler=producer,
        runtime=ToolRuntimeSpec(
            execution_mode=ExecutionMode.WORKSPACE_WRITE,
            prepare_arguments=prepare,
        ),
    )
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={tool_def.name: producer},
        tool_defs=(tool_def,),
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )[tool_def.name]

    with pytest.raises(ToolRuntimeFatalError, match="owned contract"):
        await handler({}, call_id="provider-call")
    assert handler_started is False


@pytest.mark.asyncio
async def test_factual_tool_cannot_bypass_central_evidence_with_empty_list() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolDef, ToolEvidenceSpec
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def _producer(_arguments):
        return {"availability": "available", "value": "42", "evidence": []}

    tool_def = ToolDef(
        name="strict_factual_tool",
        input_schema={"type": "object", "properties": {}},
        handler=_producer,
        evidence=ToolEvidenceSpec(
            extractors=(lambda _payload: [],),
            requires_evidence=True,
        ),
    )
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"strict_factual_tool": _producer},
        tool_defs=(tool_def,),
        attribution_run=AttributionRun.open(
            run_id="run-strict-evidence",
            session_id="session-strict-evidence",
        ),
    )["strict_factual_tool"]

    output = _public(await handler({}, call_id="call-strict-evidence"))

    assert output["error_type"] == "tool_output_contract_validation"
    assert output["error_stage"] == "evidence_validation"


@pytest.mark.asyncio
async def test_build_runtime_tool_handlers_materializes_evidence_and_wraps_errors() -> (
    None
):
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.tool_evidence import EvidenceObservation
    from vestry.orchestrator.tool_contract import ToolDef, ToolEvidenceSpec
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def _evidence_handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"projection": {"runway_months": "8.4"}}

    async def _failing_handler(_arguments: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("boom")

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={
            "financial_health": _evidence_handler,
            "failing_read": _failing_handler,
        },
        tool_defs=(
            ToolDef(
                name="financial_health",
                input_schema={"type": "object", "properties": {}},
                handler=None,
                evidence=ToolEvidenceSpec(
                    extractors=(
                        lambda payload: [
                            EvidenceObservation(
                                source="calc",
                                kind="observation",
                                label="Runway",
                                numeric_value=Decimal(
                                    payload["projection"]["runway_months"]
                                ),
                                display_value="8.4 months",
                                unit="month",
                                locator="projection.runway_months",
                            )
                        ],
                    ),
                ),
            ),
            _runtime_def("failing_read", _failing_handler),
        ),
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )

    evidence_outcome = await handlers["financial_health"]({}, call_id="call-1")
    failure_outcome = await handlers["failing_read"]({}, call_id="call-2")
    evidence_result = _public(evidence_outcome)
    failing_result = _public(failure_outcome)

    materialized = evidence_result["evidence"][0]
    assert materialized["handle"]["alias"].startswith("e_")
    assert materialized["model_ref"] == "v1"
    assert materialized["item"]["origin_call_id"] == "call-1"
    assert materialized["item"]["tool_name"] == "financial_health"
    assert failing_result == {
        "response_action": "continue_without_result",
        "error": True,
        "kind": "tool_error",
        "error_code": "tool_execution_failed",
        "tool_name": "failing_read",
        "summary": "failing_read failed during execution.",
    }
    assert failure_outcome.internal_error_type == "RuntimeError"


@pytest.mark.asyncio
async def test_runtime_tool_surfaces_domain_value_error_for_repair() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def _rejected(_arguments: dict[str, object]) -> dict[str, object]:
        raise ValueError("Pass settled_amount in HKD")

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"propose_transaction": _rejected},
        tool_defs=(_runtime_def("propose_transaction", _rejected),),
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )

    outcome = await handlers["propose_transaction"]({}, call_id="call-fx")
    payload = _public(outcome)
    assert payload["error"] is True
    assert payload["error_code"] == "tool_domain_rejection"
    assert payload["summary"] == (
        "propose_transaction rejected the request: Pass settled_amount in HKD"
    )
    assert outcome.internal_error_type == "ValueError"


@pytest.mark.asyncio
async def test_runtime_tool_surfaces_financial_mission_conflict_for_refresh() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.mission.contracts import FinancialMissionConflictError
    from vestry.orchestrator.tool_outcome import (
        ToolResponseAction,
        ToolSideEffectState,
    )
    from vestry.orchestrator.tool_result_store import project_model_output
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    mission_id = "50f17a62-6f73-5fdb-84b3-7f274cb2c3c7"

    async def _conflict(_arguments: dict[str, object]) -> dict[str, object]:
        raise FinancialMissionConflictError(
            "Mission version is 11, expected 1",
            current_version=11,
            expected_version=1,
        )

    from dataclasses import replace

    from vestry.orchestrator.tool_contract import ExecutionMode
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.orchestrator.tool_scheduler import BufferedToolCall, ToolSchedulerV2

    definition = replace(
        _runtime_def("financial_mission_manage", _conflict),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
    )
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={definition.name: _conflict},
        tool_defs=(definition,),
        attribution_run=AttributionRun.open(
            run_id="run-mission-conflict",
            session_id="session-mission-conflict",
        ),
    )[definition.name]
    call = BufferedToolCall(
        index=0,
        call_id="call-mission-conflict",
        wire_tool_name=definition.name,
        effective_tool_name=definition.name,
        tool_ref=definition.tool_ref,
        arguments={
            "action": "update_progress",
            "mission_id": mission_id,
            "expected_version": 1,
        },
        tool_def=definition,
        handler=handler,
        permission=None,
    )
    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    outcome = (
        await scheduler._execute_call_body(call, cancel_on_interrupt=False)
    ).outcome
    payload = _public(outcome)

    assert payload["error_code"] == "financial_mission_conflict"
    assert payload["mission_id"] == mission_id
    assert payload["expected_version"] == 1
    assert payload["current_version"] == 11
    assert payload["conflict"] == {
        "type": "financial_mission",
        "resource_id": mission_id,
        "expected_version": 1,
        "current_version": 11,
    }
    assert payload["recovery"] == {
        "tool_name": "financial_mission_query",
        "action": "get",
        "mission_id": mission_id,
        "instruction": (
            "Load the current Mission, rebuild the intended mutation against "
            "the returned version, and submit it with a new command_id. Do not "
            "reuse a command_id when any arguments change."
        ),
    }
    assert outcome.side_effect_state is ToolSideEffectState.NONE
    assert outcome.response_action is ToolResponseAction.REPAIR_CALL

    model_output = project_model_output(payload, "evidence_only")
    assert model_output["conflict"] == payload["conflict"]
    assert model_output["recovery"] == payload["recovery"]


@pytest.mark.asyncio
async def test_runtime_tool_returns_safe_actionable_pydantic_validation() -> None:
    from pydantic import BaseModel, ValidationError

    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolInputContractError
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    class _Input(BaseModel):
        evidence_ref: str

    async def _invalid(arguments):
        try:
            _Input.model_validate(arguments)
        except ValidationError as exc:
            raise ToolInputContractError("structured_tool", cause=exc) from exc
        return {}

    async def _invalid_internal(_arguments):
        _Input.model_validate({"evidence_ref": 42})
        return {}

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={
            "structured_tool": _invalid,
            "internally_invalid_tool": _invalid_internal,
        },
        tool_defs=(
            _runtime_def("structured_tool", _invalid),
            _runtime_def("internally_invalid_tool", _invalid_internal),
        ),
        attribution_run=AttributionRun.open(
            run_id="run-validation",
            session_id="session-validation",
        ),
    )

    output = _public(await handlers["structured_tool"]({}, call_id="call-validation"))

    assert output["error_code"] == "tool_input_contract_invalid"
    assert output["validation_path"] == "$.evidence_ref"
    assert output["validation_keyword"] == "missing"
    assert output["validation_issues"] == [
        {"path": "$.evidence_ref", "code": "missing", "message": "Field required"}
    ]
    assert "ValidationError" not in str(output)
    assert "pydantic.dev" not in str(output)

    internal = await handlers["internally_invalid_tool"](
        {"query": "valid-input"}, call_id="call-internal-validation"
    )
    internal_output = _public(internal)
    assert internal_output["error_code"] == "tool_internal_contract_invalid"
    assert "input" not in str(internal_output)
    assert isinstance(internal.diagnostic_exception, ValidationError)
    (issue,) = internal.diagnostic_exception.errors(
        include_input=False, include_url=False
    )
    assert issue == {
        "loc": ("evidence_ref",),
        "type": "string_type",
        "msg": "Input should be a valid string",
    }


@pytest.mark.asyncio
async def test_output_contract_failure_survives_evidence_only_projection() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import (
        ToolDef,
        ToolEvidenceSpec,
        ToolResultSpec,
    )
    from vestry.orchestrator.tool_result_store import project_tool_model_output
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.durable_intent import DurableToolExecutionDecision

    async def _invalid_output(_arguments):
        return {"reporting_currency": "CNY"}

    def _invalid_evidence(_payload):
        raise ValueError("currency observations require an ISO currency code")

    class _RecordingStore:
        def __init__(self) -> None:
            self.completions = []

        async def admit_tool_execution_attempt(self, **_kwargs):
            return True

        async def record_tool_execution_stage(self, **_kwargs):
            return True

        async def begin_tool_execution(self, **_kwargs):
            return DurableToolExecutionDecision(
                action="execute",
                journal_call_id="journal-output-contract",
            )

        async def complete_tool_execution(self, **kwargs):
            self.completions.append(kwargs)
            return True

    store = _RecordingStore()

    tool_def = ToolDef(
        name="market_fx_rates",
        input_schema={"type": "object", "properties": {}},
        handler=_invalid_output,
        results=ToolResultSpec(model_view="evidence_only"),
        evidence=ToolEvidenceSpec(extractors=(_invalid_evidence,)),
    )
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"market_fx_rates": _invalid_output},
        tool_defs=(tool_def,),
        attribution_run=AttributionRun.open(
            run_id="run-output-contract",
            session_id="session-output-contract",
        ),
        intent_store=store,  # type: ignore[arg-type]
        intent_user_id="user-output-contract",
        intent_session_id="session-output-contract",
        intent_run_id="run-output-contract",
        intent_lease_id="lease-output-contract",
    )["market_fx_rates"]

    outcome = await handler({}, call_id="call-output-contract")
    output = _public(outcome)
    projected = project_tool_model_output(output, tool_def)

    assert output["error_type"] == "tool_output_contract_validation"
    assert outcome.kind is ToolOutcomeKind.OUTPUT_REJECTED
    assert output["error_stage"] == "evidence_attachment"
    assert output["retryable"] is False
    assert "Continue without" in output["summary"]
    assert projected == output
    assert projected["kind"] == "tool_error"
    assert projected["error_type"] == "tool_output_contract_validation"
    assert projected["retryable"] is False
    assert len(store.completions) == 1
    assert store.completions[0]["outcome"] == "error"
    persisted = ToolOutcome.from_durable_payload(store.completions[0]["output"])
    assert persisted == outcome


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_artifact", [True, False])
async def test_durable_success_waits_for_atomic_evidence_materialization(
    invalid_artifact: bool,
) -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolDef, ToolEvidenceSpec
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.durable_intent import DurableToolExecutionDecision

    async def _invalid_artifact(_arguments):
        return {
            "value": "42",
            "_artifacts": [{"source_ids": ["src_unknown"]}] if invalid_artifact else [],
        }

    def _value_evidence(_payload):
        from vestry.attribution.tool_evidence import EvidenceObservation

        return [
            EvidenceObservation(
                source="calc",
                kind="observation",
                label="Value",
                display_value="42",
                numeric_value=Decimal("42"),
                unit="scalar",
                locator="value",
            )
        ]

    class _RecordingStore:
        def __init__(self) -> None:
            self.completions = []

        async def admit_tool_execution_attempt(self, **_kwargs):
            return True

        async def record_tool_execution_stage(self, **_kwargs):
            return True

        async def begin_tool_execution(self, **_kwargs):
            return DurableToolExecutionDecision(
                action="execute",
                journal_call_id="journal-materialization",
            )

        async def complete_tool_execution(self, **kwargs):
            self.completions.append(kwargs)
            return True

    store = _RecordingStore()
    run = AttributionRun.open(
        run_id="run-materialization",
        session_id="session-materialization",
    )
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"attributed_read": _invalid_artifact},
        tool_defs=(
            ToolDef(
                name="attributed_read",
                input_schema={"type": "object", "properties": {}},
                handler=_invalid_artifact,
                evidence=ToolEvidenceSpec(extractors=(_value_evidence,)),
            ),
        ),
        attribution_run=run,
        intent_store=store,  # type: ignore[arg-type]
        intent_user_id="user-materialization",
        intent_session_id="session-materialization",
        intent_run_id="run-materialization",
        intent_lease_id="lease-materialization",
    )["attributed_read"]

    outcome = await handler({}, call_id="call-materialization")
    output = _public(outcome)

    assert len(store.completions) == 1
    persisted = ToolOutcome.from_durable_payload(store.completions[0]["output"])
    if invalid_artifact:
        assert output["error_stage"] == "evidence_materialization"
        assert outcome.kind is ToolOutcomeKind.OUTPUT_REJECTED
        assert run.evidence_count == 0
        assert store.completions[0]["outcome"] == "error"
        assert persisted == outcome
    else:
        assert outcome.succeeded
        assert run.evidence_count == 1
        assert len(output["evidence"]) == 1
        assert store.completions[0]["outcome"] == "success"
        assert persisted.canonical_payload() == {"value": "42", "_artifacts": []}
        assert _value_evidence(persisted.canonical_payload())[0].numeric_value == 42


@pytest.mark.asyncio
async def test_runtime_tool_error_does_not_publish_exception_detail() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.onboarding.errors import InvalidStageDraftError
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.contracts import ToolResultEvent

    async def invalid_review(_arguments):
        raise InvalidStageDraftError(
            "Onboarding stage draft is incomplete or invalid",
            errors=[
                {
                    "loc": ("expense_tag_percentages",),
                    "msg": "expense tag percentages must use the canonical tags",
                    "type": "value_error",
                }
            ],
        )

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"form_draft_review": invalid_review},
        tool_defs=(_runtime_def("form_draft_review", invalid_review),),
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )

    outcome = await handlers["form_draft_review"]({}, call_id="call-1")
    output = _public(outcome)

    assert output["error_code"] == "tool_execution_failed"
    assert "expense_tag_percentages" not in str(output)
    assert outcome.internal_error_type == "InvalidStageDraftError"
    event = ToolResultEvent(
        run_id="run-1",
        sequence=1,
        node="synthesis",
        call_id="call-1",
        tool_name="form_draft_review",
        status="error",
        output=output,
        outcome=outcome.audit_record(),
    )
    assert event.model_dump(mode="json")["output"] == output


@pytest.mark.asyncio
async def test_runtime_tool_rejects_output_that_breaks_owning_contract() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolDef, ToolResultSpec
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def invalid_handler(_arguments):
        return {"availability": "available"}

    def validate_output(output):
        if "query_scope" not in output:
            raise ValueError("query_scope is required")

    tool_def = ToolDef(
        name="contractual_read",
        input_schema={"type": "object", "properties": {}},
        handler=invalid_handler,
        description_builder="Read a contractual result",
        results=ToolResultSpec(validate_output=validate_output),
    )
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"contractual_read": invalid_handler},
        tool_defs=(tool_def,),
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )["contractual_read"]

    output = _public(await handler({}, call_id="call-contract"))

    assert output["error"] is True
    assert output["error_type"] == "tool_output_contract_validation"
    assert output["error_stage"] == "output_validation"
    assert output["retryable"] is False
    assert "query_scope is required" not in str(output)


@pytest.mark.asyncio
async def test_runtime_decodes_producer_once_and_preserves_attached_evidence() -> None:
    from decimal import Decimal

    from vestry.attribution.run import AttributionRun
    from vestry.attribution.tool_evidence import EvidenceObservation
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec, ToolResultSpec
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def producer(_arguments):
        return {"value": "42"}

    decoded = []

    def validate_producer(output):
        assert "evidence" not in output
        decoded.append(output)
        return output

    tool_def = ToolDef(
        name="two_phase_result",
        input_schema={"type": "object", "properties": {}},
        handler=producer,
        evidence=ToolEvidenceSpec(
            extractors=(
                lambda payload: [
                    EvidenceObservation(
                        source="calc",
                        kind="observation",
                        label="Value",
                        numeric_value=Decimal(payload["value"]),
                        display_value=f"{payload['value']} months",
                        unit="month",
                        locator="value",
                    )
                ],
            ),
            default_summary="Two-phase result",
        ),
        results=ToolResultSpec(
            output_schema={"type": "object"},
            validate_output=validate_producer,
        ),
    )
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"two_phase_result": producer},
        tool_defs=(tool_def,),
        attribution_run=AttributionRun.open(
            run_id="run-two-phase-result",
            session_id="session-two-phase-result",
        ),
    )["two_phase_result"]

    outcome = await handler({}, call_id="call-two-phase-result")

    assert outcome.kind is ToolOutcomeKind.SUCCEEDED
    assert len(decoded) == 1
    assert _public(outcome)["tool_name"] == "two_phase_result"
    assert _public(outcome)["summary"] == "Two-phase result"
    assert len(_public(outcome)["evidence"]) == 1


@pytest.mark.asyncio
async def test_read_singleflight_keeps_the_selected_handler_identity() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolDef
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    calls: list[str] = []

    async def first_handler(_arguments):
        calls.append("first")
        return {"selected": "first"}

    async def second_handler(_arguments):
        calls.append("second")
        return {"selected": "second"}

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={
            "first_read": first_handler,
            "second_read": second_handler,
        },
        tool_defs=(
            ToolDef(
                name="first_read",
                input_schema={"type": "object", "properties": {}},
                handler=first_handler,
            ),
            ToolDef(
                name="second_read",
                input_schema={"type": "object", "properties": {}},
                handler=second_handler,
            ),
        ),
        attribution_run=AttributionRun.open(
            run_id="run-handler-identity",
            session_id="session-handler-identity",
        ),
    )

    first = await handlers["first_read"]({}, call_id="call-first")
    second = await handlers["first_read"]({}, call_id="call-second")
    output = _public(first)

    assert output == {"selected": "first"}
    assert calls == ["first"]
    assert first is second
    output["selected"] = "mutated"
    assert _public(second) == {"selected": "first"}


@pytest.mark.asyncio
async def test_runtime_tool_output_crosses_the_json_event_boundary() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.tool_evidence import tool_result_payload_hash
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.contracts import ToolResultEvent

    raw_output = {
        "account_id": UUID("00000000-0000-0000-0000-000000000001"),
        "opening_balance_as_of": date(2026, 5, 4),
        "amount": Decimal("1200.50"),
    }

    async def account_handler(_arguments):
        return raw_output

    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"ledger_accounts_read": account_handler},
        tool_defs=(_runtime_def("ledger_accounts_read", account_handler),),
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )["ledger_accounts_read"]

    outcome = await handler({}, call_id="call-1")
    output = _public(outcome)
    event = ToolResultEvent(
        run_id="run-1",
        sequence=1,
        node="synthesis",
        call_id="call-1",
        tool_name="ledger_accounts_read",
        status="success",
        output=output,
        outcome=outcome.audit_record(),
    )

    assert event.model_dump(mode="json")["output"] == {
        "account_id": "00000000-0000-0000-0000-000000000001",
        "opening_balance_as_of": "2026-05-04",
        "amount": "1200.50",
    }
    assert tool_result_payload_hash(
        tool_name="ledger_accounts_read",
        payload=raw_output,
    ) == tool_result_payload_hash(
        tool_name="ledger_accounts_read",
        payload=output,
    )


@pytest.mark.asyncio
async def test_native_health_reader_passes_the_resolved_window(
    monkeypatch,
) -> None:
    from vestry.application.services import vql_financial
    from vestry.data_contract import columns_for_model

    resolved_window = object()

    async def _fake_financial_report_impl(*, repo: object, window) -> dict[str, object]:
        assert window is resolved_window
        return {
            "report": {},
            "health": {"status": "available"},
        }

    class _Repo:
        async def resolve_cashflow_window(self, **parameters):
            assert parameters == {
                "as_of": date(2026, 10, 15),
                "period": "last_6_complete_months",
                "start_date": None,
                "end_date": None,
            }
            return resolved_window

        async def resolved_ledger_id(self) -> str:
            return "ledger-test"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    monkeypatch.setattr(vql_financial.analysis, "health", _fake_financial_report_impl)
    monkeypatch.setattr(
        vql_financial,
        "LedgerAnalyticsRepository",
        lambda **_: _Repo(),
    )
    relation = next(
        r
        for r in vql_financial.financial_relations(None, columns_for_model)
        if r.view == "health"
    )
    result = await relation.execute(
        relation.parameters.model_validate(
            {"period": "last_6_complete_months", "as_of": "2026-10-15"}
        )
    )

    assert result["query_scope"]["parameters"]["period"] == "last_6_complete_months"


@pytest.mark.parametrize("window", ["3", 5, 3.5])
def test_native_health_boundary_rejects_noncanonical_window(window) -> None:
    from pydantic import ValidationError

    from vestry.vql.parameters import Health

    with pytest.raises(ValidationError):
        Health.model_validate({"as_of": "2026-10-15", "period": window})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "proof_case",
    ["available", "missing", "foreign_owner", "wrong_output", "unavailable"],
)
@pytest.mark.parametrize("execution_mode", ["read", "workspace_write"])
async def test_durable_replay_restores_proof_without_execution(
    proof_case: str, execution_mode: str
) -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import (
        ToolResultProofPersistenceResult,
        ToolResultProofRef,
        ToolResultSnapshot,
    )
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        PreparedToolArguments,
        ToolDef,
        ToolResultSnapshotPolicy,
        ToolResultSpec,
        ToolRuntimeSpec,
    )
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.durable_intent import DurableToolExecutionDecision

    physical_calls = 0
    preparation_calls = 0
    snapshot_calls = 0
    persisted = ToolOutcome.succeeded_result(
        tool_name="replayed_read",
        output={"summary": "replayed", "value": 42},
        execution_mode=ExecutionMode(execution_mode),
    )

    async def _producer(_arguments):
        nonlocal physical_calls
        physical_calls += 1
        return {"summary": "new"}

    async def _prepare(arguments, _context):
        nonlocal preparation_calls
        preparation_calls += 1
        return PreparedToolArguments.passthrough(arguments)

    async def _persist_snapshot(_snapshot):
        nonlocal snapshot_calls
        snapshot_calls += 1
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    proof_reads = []
    proof_tasks = {}
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-replay",
        user_id="another-user" if proof_case == "foreign_owner" else "user-replay",
        session_id="session-replay",
        run_id="run-replay",
        call_id="journal-replay",
        tool_name="replayed_read",
        arguments={},
        payload={
            "summary": "replayed",
            "value": 99 if proof_case == "wrong_output" else 42,
        },
    )

    async def _resolve_snapshot(references):
        proof_reads.append(references)
        if proof_case == "unavailable":
            raise RuntimeError("proof storage unavailable")
        return () if proof_case == "missing" else (snapshot,)

    class _ReplayStore:
        async def admit_tool_execution_attempt(self, **_kwargs):
            return True

        async def record_tool_execution_stage(self, **_kwargs):
            return True

        async def begin_tool_execution(self, **_kwargs):
            return DurableToolExecutionDecision(
                action="replay",
                journal_call_id="journal-replay",
                output=persisted.to_durable_payload(),
            )

        async def complete_tool_execution(self, **_kwargs):
            raise AssertionError("replayed outcomes must not be committed again")

    tool_def = ToolDef(
        name="replayed_read",
        input_schema={"type": "object", "properties": {}},
        handler=_producer,
        runtime=ToolRuntimeSpec(
            prepare_arguments=_prepare, execution_mode=ExecutionMode(execution_mode)
        ),
        results=ToolResultSpec(
            output_schema={"type": "object"},
            validate_output=lambda value: value,
            snapshot_policy=ToolResultSnapshotPolicy.REQUIRED,
        ),
    )
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"replayed_read": _producer},
        tool_defs=(tool_def,),
        attribution_run=AttributionRun.open(
            run_id="run-replay",
            session_id="session-replay",
        ),
        intent_store=_ReplayStore(),  # type: ignore[arg-type]
        intent_user_id="user-replay",
        intent_session_id="session-replay",
        intent_run_id="run-replay",
        intent_lease_id="lease-replay",
        source_snapshot_sink=_persist_snapshot,
        source_snapshot_tasks=proof_tasks,
        source_snapshot_resolver=_resolve_snapshot,
        snapshot_user_id="user-replay",
    )["replayed_read"]

    outcome = await handler({}, call_id="provider-replay")

    if proof_case == "available":
        assert outcome == persisted
    else:
        assert not outcome.succeeded
        assert _public(outcome)["error_stage"] == "proof_persistence"
    assert proof_reads == [
        (ToolResultProofRef(run_id="run-replay", call_id="journal-replay"),)
    ]
    proof = await proof_tasks["journal-replay"]
    assert proof.status == ("available" if proof_case == "available" else "missing")
    assert physical_calls == 0
    assert preparation_calls == 0
    assert snapshot_calls == 0


@pytest.mark.asyncio
async def test_failed_read_is_shared_only_with_current_waiters():
    import asyncio
    from unittest.mock import AsyncMock

    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    entered, release = asyncio.Event(), asyncio.Event()

    async def read(_arguments):
        if producer.await_count == 1:
            entered.set()
            await release.wait()
            raise TimeoutError
        return {"value": 42}

    producer = AsyncMock(side_effect=read)
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"read": producer},
        tool_defs=(_runtime_def("read", producer),),
        attribution_run=AttributionRun.open(run_id="run", session_id="session"),
    )["read"]
    first = asyncio.create_task(handler({}, call_id="a"))
    await entered.wait()
    second = asyncio.create_task(handler({}, call_id="b"))
    await asyncio.sleep(0)
    release.set()
    one, two = await asyncio.gather(first, second)
    assert one is two and one.error_code == "tool_timeout"
    assert one.response_action.value == "retry_runtime"
    recovered = await handler({}, call_id="c")
    assert recovered.succeeded
    assert await handler({}, call_id="d") is recovered
    assert producer.await_count == 2
