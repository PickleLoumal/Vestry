from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest

from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_outcome import ToolOutcome, ToolOutcomeKind


def _public(outcome: ToolOutcome) -> dict[str, object]:
    payload = outcome.public_payload()
    assert isinstance(payload, dict)
    return payload


def _runtime_def(name: str, handler) -> ToolDef:
    return ToolDef(
        name=name,
        input_schema={"type": "object", "properties": {}},
        handler=handler,
    )


def test_runtime_handlers_require_a_tooldef_for_every_handler() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"value": 1}

    with pytest.raises(ValueError, match="missing ToolDef bindings"):
        build_runtime_tool_handlers(
            custom_tool_handlers={"untyped_tool": handler},
            tool_defs=(),
            attribution_run=AttributionRun.open(
                run_id="run-missing-tooldef",
                session_id="session-missing-tooldef",
            ),
        )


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
            "quant_deep_scan": _evidence_handler,
            "market_snapshot": _failing_handler,
        },
        tool_defs=(
            ToolDef(
                name="quant_deep_scan",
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
            _runtime_def("market_snapshot", _failing_handler),
        ),
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )

    evidence_outcome = await handlers["quant_deep_scan"]({}, call_id="call-1")
    failure_outcome = await handlers["market_snapshot"]({}, call_id="call-2")
    evidence_result = _public(evidence_outcome)
    failing_result = _public(failure_outcome)

    materialized = evidence_result["evidence"][0]
    assert materialized["handle"]["alias"].startswith("e_")
    assert materialized["model_ref"] == "v1"
    assert materialized["item"]["origin_call_id"] == "call-1"
    assert materialized["item"]["tool_name"] == "quant_deep_scan"
    assert failing_result == {
        "error": True,
        "kind": "tool_error",
        "error_code": "tool_execution_failed",
        "tool_name": "market_snapshot",
        "summary": "market_snapshot failed during execution.",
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

    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"financial_mission_manage": _conflict},
        tool_defs=(_runtime_def("financial_mission_manage", _conflict),),
        attribution_run=AttributionRun.open(
            run_id="run-mission-conflict",
            session_id="session-mission-conflict",
        ),
    )["financial_mission_manage"]

    outcome = await handler(
        {
            "action": "update_progress",
            "mission_id": mission_id,
            "expected_version": 1,
        },
        call_id="call-mission-conflict",
    )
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
async def test_runtime_tool_returns_safe_actionable_pydantic_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pydantic import BaseModel, ValidationError

    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator import tool_runtime_handlers as runtime_handlers
    from vestry.orchestrator.tool_contract import ToolInputContractError
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    warnings: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        runtime_handlers.logger,
        "warning",
        lambda event, **details: warnings.append((event, details)),
    )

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
        {"path": "$.evidence_ref", "code": "missing"}
    ]
    assert "ValidationError" not in str(output)
    assert "pydantic.dev" not in str(output)

    internal_output = _public(
        await handlers["internally_invalid_tool"](
            {"query": "valid-input"},
            call_id="call-internal-validation",
        )
    )
    assert internal_output["error_code"] == "tool_internal_contract_invalid"
    assert "input" not in str(internal_output)
    internal_warning = next(
        details
        for event, details in warnings
        if event == "tool_handler_contract_validation_failed"
    )
    assert internal_warning["validation_issues"] == [
        {
            "path": "$.evidence_ref",
            "code": "string_type",
        }
    ]
    assert "input" not in internal_warning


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
        name="quant_simulate_spending",
        input_schema={"type": "object", "properties": {}},
        handler=_invalid_output,
        results=ToolResultSpec(model_view="evidence_only"),
        evidence=ToolEvidenceSpec(extractors=(_invalid_evidence,)),
    )
    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"quant_simulate_spending": _invalid_output},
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
    )["quant_simulate_spending"]

    outcome = await handler({}, call_id="call-output-contract")
    output = _public(outcome)
    projected = project_tool_model_output(output, tool_def)

    assert output["error_type"] == "tool_output_contract_validation"
    assert outcome.kind is ToolOutcomeKind.OUTPUT_REJECTED
    assert output["error_stage"] == "evidence_attachment"
    assert output["retryable"] is False
    assert "Continue without" in output["summary"]
    assert projected["status"] == "failed"
    assert projected["error_type"] == "tool_output_contract_validation"
    assert projected["retryable"] is False
    assert projected["summary_text"] == output["summary"]
    assert len(store.completions) == 1
    assert store.completions[0]["outcome"] == "error"
    persisted = ToolOutcome.from_durable_payload(store.completions[0]["output"])
    assert persisted == outcome


@pytest.mark.asyncio
async def test_durable_success_waits_for_atomic_evidence_materialization() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolDef, ToolEvidenceSpec
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.durable_intent import DurableToolExecutionDecision

    async def _invalid_artifact(_arguments):
        return {
            "value": "42",
            "_artifacts": [{"source_ids": ["src_unknown"]}],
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

    assert output["error_stage"] == "evidence_materialization"
    assert outcome.kind is ToolOutcomeKind.OUTPUT_REJECTED
    assert run.evidence_count == 0
    assert len(store.completions) == 1
    assert store.completions[0]["outcome"] == "error"
    assert ToolOutcome.from_durable_payload(store.completions[0]["output"]) == outcome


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
        custom_tool_handlers={"onboarding_stage_review": invalid_review},
        tool_defs=(_runtime_def("onboarding_stage_review", invalid_review),),
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )

    outcome = await handlers["onboarding_stage_review"]({}, call_id="call-1")
    output = _public(outcome)

    assert output["error_code"] == "tool_execution_failed"
    assert "expense_tag_percentages" not in str(output)
    assert outcome.internal_error_type == "InvalidStageDraftError"
    event = ToolResultEvent(
        run_id="run-1",
        sequence=1,
        node="synthesis",
        call_id="call-1",
        tool_name="onboarding_stage_review",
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
async def test_runtime_validates_producer_and_materialized_result_phases() -> None:
    from decimal import Decimal

    from vestry.attribution.run import AttributionRun
    from vestry.attribution.tool_evidence import EvidenceObservation
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec, ToolResultSpec
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def producer(_arguments):
        return {"value": "42"}

    def validate_producer(output):
        assert "evidence" not in output
        return output

    def validate_materialized(output):
        assert output["tool_name"] == "two_phase_result"
        assert output["summary"] == "Two-phase result"
        assert len(output["evidence"]) == 1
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
            materialized_output_schema={"type": "object"},
            validate_materialized_output=validate_materialized,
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

    output = _public(await handlers["first_read"]({}, call_id="call-first"))

    assert output == {"selected": "first"}
    assert calls == ["first"]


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
async def test_formula_handler_binds_alias_to_canonical_quantity_identity() -> None:
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    run = AttributionRun.open(run_id="run-formula", session_id="session-formula")
    handle = run.ingest_tool_result(
        call_id="call-expense",
        tool_name="quant_get_expenses",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Expense to date",
                display_value="HKD 900.00",
                quantity={
                    "decimal_value": Decimal("900.00"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="expense-v1",
                locator="expenses.total",
            ),
        ),
    )[0]
    received: list[dict[str, object]] = []

    async def formula_handler(arguments: dict[str, object]) -> dict[str, object]:
        received.append(arguments)
        return {"results": []}

    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"quant_eval_formula": formula_handler},
        tool_defs=(_runtime_def("quant_eval_formula", formula_handler),),
        attribution_run=run,
    )["quant_eval_formula"]

    output = _public(
        await handler(
            {
                "formulas": [{"formula": "expense / elapsed_days"}],
                "extra_context": {
                    "expense": {"evidence_ref": "v1"},
                    "elapsed_days": {
                        "value": 30,
                        "dimension": "day",
                        "provenance": "analysis_horizon",
                        "start_date": "2026-07-01",
                        "end_date": "2026-07-30",
                        "day_count": "inclusive",
                    },
                },
            },
            call_id="call-formula",
        )
    )
    bad_horizon = _public(
        await handler(
            {
                "formulas": [{"formula": "expense / elapsed_days"}],
                "extra_context": {
                    "expense": {"evidence_ref": "v1"},
                    "elapsed_days": {
                        "value": 29,
                        "dimension": "day",
                        "provenance": "analysis_horizon",
                        "start_date": "2026-07-01",
                        "end_date": "2026-07-30",
                        "day_count": "inclusive",
                    },
                },
            },
            call_id="call-bad-horizon",
        )
    )

    assert output == {"results": []}
    quantity_context = received[0]["_quantity_context"]
    assert quantity_context["expense"]["decimal_value"] == Decimal("900.00")
    assert quantity_context["expense"]["dimension"] == "currency"
    assert quantity_context["expense"]["canonical_unit"] == "HKD"
    assert quantity_context["expense"]["currency"] == "HKD"
    assert quantity_context["elapsed_days"]["dimension"] == "duration"
    assert quantity_context["elapsed_days"]["canonical_unit"] == "day"
    assert received[0]["_scope_context"]["expense"] == {
        "semantic_role": "observation",
        "source_authority": "current_run_live",
        "scope_payload": None,
        "scope_fingerprint": None,
    }
    assert received[0]["extra_context"]["expense"] == {
        "value": "900.00",
        "evidence_alias": handle.alias,
    }
    assert bad_horizon == {"results": []}
    assert (
        "differs from its analysis horizon"
        in received[1]["_input_errors"]["elapsed_days"]
    )
    assert len(received) == 2


@pytest.mark.asyncio
async def test_formula_handler_accepts_authorized_display_decimal_and_canonicalizes_it() -> (
    None
):
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    run = AttributionRun.open(
        run_id="run-formula-presentation",
        session_id="session-formula-presentation",
    )
    handles = run.ingest_tool_result(
        call_id="call-average-expense",
        tool_name="quant_deep_scan",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Average monthly expense",
                display_value="HKD 33,752.08/月",
                quantity={
                    "decimal_value": Decimal("33752.075000000004"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                    "per_unit": "month",
                },
                presentations=(
                    {
                        "transform_id": "presentation-two-decimals",
                        "operation": "quantize",
                        "display_decimal": Decimal("33752.08"),
                        "canonical_unit": "HKD",
                        "quantum": Decimal("0.01"),
                        "rounding_mode": "ROUND_HALF_EVEN",
                        "notation_scale": Decimal("1"),
                    },
                ),
                source_revision="expense-v1",
                locator="metrics.avg_monthly_expense",
            ),
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Liquid assets",
                display_value="HKD 90,666.71",
                quantity={
                    "decimal_value": Decimal("90666.70992519536"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                presentations=(
                    {
                        "transform_id": "presentation-two-decimals-liquid",
                        "operation": "quantize",
                        "display_decimal": Decimal("90666.71"),
                        "canonical_unit": "HKD",
                        "quantum": Decimal("0.01"),
                        "rounding_mode": "ROUND_HALF_EVEN",
                        "notation_scale": Decimal("1"),
                    },
                ),
                source_revision="balance-v1",
                locator="metrics.liquid_assets",
            ),
        ),
    )
    received: list[dict[str, object]] = []

    async def formula_handler(arguments: dict[str, object]) -> dict[str, object]:
        received.append(arguments)
        return {"results": []}

    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"quant_eval_formula": formula_handler},
        tool_defs=(_runtime_def("quant_eval_formula", formula_handler),),
        attribution_run=run,
    )["quant_eval_formula"]

    output = _public(
        await handler(
            {
                "formulas": [{"formula": "liquid / expense"}],
                "extra_context": {
                    "expense": {"evidence_ref": "v1"},
                    "liquid": {"evidence_ref": "v2"},
                },
            },
            call_id="call-formula-presentation",
        )
    )

    assert output == {"results": []}
    assert received[0]["extra_context"]["expense"] == {
        "value": "33752.075000000004",
        "evidence_alias": handles[0].alias,
    }
    assert received[0]["extra_context"]["liquid"] == {
        "value": "90666.70992519536",
        "evidence_alias": handles[1].alias,
    }
    assert "expense" not in received[0]["_input_errors"]


@pytest.mark.asyncio
async def test_formula_handler_preserves_source_bound_threshold_role() -> None:
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    run = AttributionRun.open(
        run_id="run-formula-policy",
        session_id="session-formula-policy",
    )
    target = run.ingest_tool_result(
        call_id="call-profile",
        tool_name="retrieved_profile",
        drafts=(
            EvidenceDraft(
                source="user",
                source_authority="historical_profile",
                kind="fact",
                label="Savings-rate target",
                display_value="15%",
                quantity={
                    "decimal_value": Decimal("15"),
                    "dimension": "percentage",
                    "canonical_unit": "percent",
                    "semantic_role": "policy_threshold",
                },
                source_revision="profile-v1",
                locator="profile.savings_rate_target",
            ),
        ),
    )[0]
    received: list[dict[str, object]] = []

    async def formula_handler(arguments: dict[str, object]) -> dict[str, object]:
        received.append(arguments)
        return {"results": []}

    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"quant_eval_formula": formula_handler},
        tool_defs=(_runtime_def("quant_eval_formula", formula_handler),),
        attribution_run=run,
    )["quant_eval_formula"]

    await handler(
        {
            "formulas": [{"formula": "target_rate"}],
            "extra_context": {"target_rate": {"evidence_ref": "v1"}},
        },
        call_id="call-formula-policy",
    )

    assert received[0]["_quantity_context"]["target_rate"]["semantic_role"] == (
        "policy_threshold"
    )
    assert received[0]["_scope_context"]["target_rate"] == {
        "semantic_role": "policy_threshold",
        "source_authority": "historical_profile",
        "scope_payload": None,
        "scope_fingerprint": None,
    }
    assert received[0]["extra_context"]["target_rate"]["evidence_alias"] == (
        target.alias
    )


@pytest.mark.asyncio
async def test_formula_handler_accepts_metric_label_redline_from_profile() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.scope import (
        canonical_scope_payload,
        scope_payload_with_fingerprint,
    )
    from vestry.attribution.user_evidence import text_quantity_evidence
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    run = AttributionRun.open(
        run_id="run-formula-profile-redline",
        session_id="session-formula-profile-redline",
    )
    target = run.ingest_tool_result(
        call_id="call-profile-redline",
        tool_name="memory:dream_financial_profile",
        drafts=text_quantity_evidence(
            "15% 储蓄率红线",
            input_kind="dream_financial_profile",
            source_title="Financial profile",
            locator_prefix="/retrieval/profile/bytes",
        ),
    )[0]
    income_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-profile-redline",
            "entity_scope": "ledger:ledger-profile-redline",
            "range": "2026-08",
        }
    )
    income = run.ingest_tool_result(
        call_id="call-income",
        tool_name="quant_get_cashflow",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Monthly income",
                display_value="HKD 40,000.00",
                quantity={
                    "decimal_value": Decimal("40000"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="cashflow-v1",
                locator="cashflow.income",
                metadata={
                    "scope_payload": canonical_scope_payload(income_scope),
                    "scope_fingerprint": income_scope["scope_fingerprint"],
                },
            ),
        ),
    )[0]

    async def formula_handler(arguments: dict[str, object]) -> dict[str, object]:
        return await quant_eval_formula_impl(SimpleNamespace(), **arguments)

    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"quant_eval_formula": formula_handler},
        tool_defs=(_runtime_def("quant_eval_formula", formula_handler),),
        attribution_run=run,
    )["quant_eval_formula"]
    output = _public(
        await handler(
            {
                "formulas": [
                    {
                        "label": "Monthly savings target",
                        "formula": "income * target_rate / percent_scale",
                        "unit": "currency",
                        "currency": "HKD",
                    }
                ],
                "extra_context": {
                    "target_rate": {"evidence_ref": "v1"},
                    "income": {"evidence_ref": "v2"},
                    "percent_scale": {
                        "value": 100,
                        "dimension": "scalar",
                        "provenance": "unit_conversion",
                        "conversion": "ratio_to_percentage",
                    },
                },
            },
            call_id="call-formula-profile-redline",
        )
    )

    assert target.alias != income.alias
    assert output["batch_status"] == "success"
    assert output["results"][0]["computed"] == "6000"
    assert output["results"][0]["derived_scope"]["ledger_id"] == (
        "ledger-profile-redline"
    )


@pytest.mark.asyncio
async def test_reported_formula_batch_failure_is_an_error_outcome() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolDef, ToolResultSpec
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    def validate_formula_output(payload: object) -> object:
        from vestry.application.services.quant_tool_contract import QuantFormulaResults

        return QuantFormulaResults.model_validate(payload)

    async def formula_handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "results": [
                {
                    "formula": "income * target_rate",
                    "ok": False,
                    "error_code": "formula_scope_mismatch",
                    "error": "scope mismatch",
                }
            ],
            "batch_status": "failed",
            "success_count": 0,
            "failure_count": 1,
            "error": True,
            "error_code": "formula_batch_failed",
            "summary": "Formula evaluation failed.",
        }

    handler = build_runtime_tool_handlers(
        custom_tool_handlers={"quant_eval_formula": formula_handler},
        tool_defs=(
            ToolDef(
                name="quant_eval_formula",
                input_schema={"type": "object", "properties": {}},
                handler=formula_handler,
                results=ToolResultSpec(
                    output_schema={"type": "object"},
                    validate_output=validate_formula_output,
                ),
            ),
        ),
        attribution_run=AttributionRun.open(
            run_id="run-formula-failed",
            session_id="session-formula-failed",
        ),
    )["quant_eval_formula"]

    outcome = await handler({"formulas": []}, call_id="call-formula-failed")

    assert outcome.kind is ToolOutcomeKind.OUTPUT_REJECTED
    assert outcome.event_status == "error"
    assert outcome.error_code == "tool_output_contract_invalid"
    assert outcome.evidence() is None
    assert _public(outcome)["retryable"] is False


@pytest.mark.asyncio
async def test_quant_deep_scan_handler_uses_canonical_cash_flow_months(
    monkeypatch,
) -> None:
    from vestry.orchestrator.tools.handlers import (
        financial as financial_handlers_module,
    )
    from vestry.orchestrator.tools.handlers import quant as quant_handlers_module

    async def _fake_deep_scan_impl(
        *, agent: object, cash_flow_months: int
    ) -> dict[str, object]:
        del agent
        return {
            "report": {},
            "cash_flow_months": cash_flow_months,
        }

    class _Repo:
        async def resolved_ledger_id(self) -> str:
            return "ledger-test"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    tools = SimpleNamespace(quant_deep_scan_impl=_fake_deep_scan_impl)
    monkeypatch.setattr(quant_handlers_module, "_quant_tools", lambda: tools)
    monkeypatch.setattr(
        financial_handlers_module,
        "validate_quant_tool_result",
        lambda _tool_name, payload: payload,
    )
    handlers = quant_handlers_module.build_quant_handlers(
        quant_agent=SimpleNamespace(sql_repo=_Repo())
    )
    result = await handlers["quant_deep_scan"]({"cash_flow_months": "6"})

    assert result["cash_flow_months"] == 6


@pytest.mark.asyncio
async def test_durable_replay_restores_the_same_typed_outcome_without_execution() -> (
    None
):
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolDef
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.durable_intent import DurableToolExecutionDecision

    physical_calls = 0
    persisted = ToolOutcome.succeeded_result(
        tool_name="replayed_read",
        output={"summary": "replayed", "value": 42},
        read_only=True,
    )

    async def _producer(_arguments):
        nonlocal physical_calls
        physical_calls += 1
        return {"summary": "new"}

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
    )["replayed_read"]

    outcome = await handler({}, call_id="provider-replay")

    assert outcome == persisted
    assert physical_calls == 0
