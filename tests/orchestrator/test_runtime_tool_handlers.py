from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest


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

    output = await handler({}, call_id="call-strict-evidence")

    assert output["error_type"] == "tool_output_contract_validation"
    assert output["error_stage"] == "evidence_attachment"


@pytest.mark.asyncio
async def test_build_runtime_tool_handlers_materializes_evidence_and_wraps_errors() -> (
    None
):
    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def _evidence_handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "evidence": [
                EvidenceDraft(
                    source="calc",
                    kind="observation",
                    label="Runway",
                    display_value="8.4 months",
                    quantity=CanonicalQuantity(
                        decimal_value=Decimal("8.4"),
                        dimension="duration",
                        canonical_unit="month",
                    ),
                    source_revision="calc-v1",
                    locator="projection.runway_months",
                ).model_dump(mode="json")
            ],
        }

    async def _failing_handler(_arguments: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("boom")

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={
            "quant_deep_scan": _evidence_handler,
            "market_snapshot": _failing_handler,
        },
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )

    evidence_result = await handlers["quant_deep_scan"]({}, call_id="call-1")
    failing_result = await handlers["market_snapshot"]({}, call_id="call-2")

    materialized = evidence_result["evidence"][0]
    assert materialized["handle"]["alias"].startswith("e_")
    assert materialized["model_ref"] == "v1"
    assert materialized["item"]["origin_call_id"] == "call-1"
    assert materialized["item"]["tool_name"] == "quant_deep_scan"
    assert failing_result == {
        "error": True,
        "error_type": "RuntimeError",
        "error_message": "boom",
        "summary": "Tool 'market_snapshot' failed: RuntimeError: boom",
    }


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
        attribution_run=AttributionRun.open(
            run_id="run-validation",
            session_id="session-validation",
        ),
    )

    output = await handlers["structured_tool"]({}, call_id="call-validation")

    assert output == {
        "error": True,
        "error_type": "tool_contract_validation",
        "error_message": "$.evidence_ref: missing",
        "validation_path": "$.evidence_ref",
        "validation_keyword": "missing",
        "validation_issues": [
            {
                "path": "$.evidence_ref",
                "code": "missing",
            }
        ],
        "summary": (
            "Tool 'structured_tool' rejected invalid structured data at "
            "$.evidence_ref (missing). Revise that field using the declared "
            "schema."
        ),
    }
    assert "ValidationError" not in str(output)
    assert "pydantic.dev" not in str(output)

    internal_output = await handlers["internally_invalid_tool"](
        {"query": "valid-input"},
        call_id="call-internal-validation",
    )
    assert internal_output == {
        "error": True,
        "error_type": "tool_execution_contract_validation",
        "error_code": "tool_internal_contract_invalid",
        "error_stage": "handler_execution",
        "error_message": "Tool execution produced invalid internal data.",
        "retryable": False,
        "summary": (
            "Tool 'internally_invalid_tool' encountered an internal contract "
            "failure. Do not retry with different arguments; report this tool "
            "as temporarily unavailable."
        ),
    }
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

    output = await handler({}, call_id="call-output-contract")
    projected = project_tool_model_output(output, tool_def)

    assert output["error_type"] == "tool_output_contract_validation"
    assert output["error_stage"] == "evidence_attachment"
    assert output["retryable"] is False
    assert "Do not retry" in output["summary"]
    assert projected["status"] == "failed"
    assert projected["error_type"] == "tool_output_contract_validation"
    assert projected["retryable"] is False
    assert projected["summary_text"] == output["summary"]
    assert len(store.completions) == 1
    assert store.completions[0]["outcome"] == "error"
    assert store.completions[0]["output"] == output


@pytest.mark.asyncio
async def test_durable_success_waits_for_atomic_evidence_materialization() -> None:
    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.durable_intent import DurableToolExecutionDecision

    async def _invalid_artifact(_arguments):
        return {
            "value": "42",
            "evidence": [
                EvidenceDraft(
                    source="calc",
                    kind="observation",
                    label="Value",
                    display_value="42",
                    quantity=CanonicalQuantity(
                        decimal_value=Decimal("42"),
                        dimension="scalar",
                        canonical_unit="scalar",
                    ),
                    source_revision="calc-v1",
                    locator="value",
                ).model_dump(mode="json")
            ],
            "_artifacts": [{"source_ids": ["src_unknown"]}],
        }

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
        attribution_run=run,
        intent_store=store,  # type: ignore[arg-type]
        intent_user_id="user-materialization",
        intent_session_id="session-materialization",
        intent_run_id="run-materialization",
        intent_lease_id="lease-materialization",
    )["attributed_read"]

    output = await handler({}, call_id="call-materialization")

    assert output["error_stage"] == "evidence_materialization"
    assert run.evidence_count == 0
    assert len(store.completions) == 1
    assert store.completions[0]["outcome"] == "error"
    assert store.completions[0]["output"] == output


@pytest.mark.asyncio
async def test_runtime_tool_error_preserves_structured_validation_detail() -> None:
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
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )

    output = await handlers["onboarding_stage_review"]({}, call_id="call-1")

    assert output["error_detail"] == {
        "code": "invalid_stage_draft",
        "message": "Onboarding stage draft is incomplete or invalid",
        "errors": [
            {
                "loc": ["expense_tag_percentages"],
                "msg": "expense tag percentages must use the canonical tags",
                "type": "value_error",
            }
        ],
    }
    event = ToolResultEvent(
        run_id="run-1",
        sequence=1,
        node="synthesis",
        call_id="call-1",
        tool_name="onboarding_stage_review",
        status="error",
        output=output,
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

    output = await handler({}, call_id="call-contract")

    assert output["error"] is True
    assert output["error_type"] == "tool_output_contract_validation"
    assert output["error_stage"] == "output_validation"
    assert output["retryable"] is False
    assert output["error_message"] == "Tool output did not satisfy its contract."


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

    output = await handlers["first_read"]({}, call_id="call-first")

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
        attribution_run=AttributionRun.open(run_id="run-1", session_id="session-1"),
    )["ledger_accounts_read"]

    output = await handler({}, call_id="call-1")
    event = ToolResultEvent(
        run_id="run-1",
        sequence=1,
        node="synthesis",
        call_id="call-1",
        tool_name="ledger_accounts_read",
        status="success",
        output=output,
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
        attribution_run=run,
    )["quant_eval_formula"]

    output = await handler(
        {
            "formulas": [{"formula": "expense / elapsed_days"}],
            "extra_context": {
                "expense": {"value": "900.00", "evidence_ref": "v1"},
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
    mismatch = await handler(
        {
            "formulas": [{"formula": "expense / 30"}],
            "extra_context": {
                "expense": {"value": "901.00", "evidence_ref": "v1"}
            },
        },
        call_id="call-mismatch",
    )
    bad_horizon = await handler(
        {
            "formulas": [{"formula": "expense / elapsed_days"}],
            "extra_context": {
                "expense": {"value": "900.00", "evidence_ref": "v1"},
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

    assert output == {"results": []}
    quantity_context = received[0]["_quantity_context"]
    assert quantity_context["expense"]["decimal_value"] == Decimal("900.00")
    assert quantity_context["expense"]["dimension"] == "currency"
    assert quantity_context["expense"]["canonical_unit"] == "HKD"
    assert quantity_context["expense"]["currency"] == "HKD"
    assert quantity_context["elapsed_days"]["dimension"] == "duration"
    assert quantity_context["elapsed_days"]["canonical_unit"] == "day"
    assert received[0]["_scope_context"]["expense"] == {
        "scope_status": "unscoped"
    }
    assert received[0]["extra_context"]["expense"] == {
        "value": "900.00",
        "evidence_alias": handle.alias,
    }
    assert mismatch == {"results": []}
    assert "differs from its evidence ref" in received[1]["_input_errors"][
        "expense"
    ]
    assert bad_horizon == {"results": []}
    assert "differs from its analysis horizon" in received[2]["_input_errors"][
        "elapsed_days"
    ]
    assert len(received) == 3


@pytest.mark.asyncio
async def test_quant_deep_scan_handler_uses_canonical_cash_flow_months(
    monkeypatch,
) -> None:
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
        quant_handlers_module,
        "validate_quant_tool_result",
        lambda _tool_name, payload: payload,
    )
    monkeypatch.setattr(
        quant_handlers_module,
        "_attach_evidence",
        lambda _tool_name, payload: payload,
    )

    handlers = quant_handlers_module.build_quant_handlers(
        quant_agent=SimpleNamespace(sql_repo=_Repo())
    )
    result = await handlers["quant_deep_scan"]({"cash_flow_months": "6"})

    assert result["cash_flow_months"] == 6
