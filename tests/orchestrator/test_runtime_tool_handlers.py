from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest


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
    assert materialized["item"]["origin_call_id"] == "call-1"
    assert materialized["item"]["tool_name"] == "quant_deep_scan"
    assert failing_result == {
        "error": True,
        "error_type": "RuntimeError",
        "error_message": "boom",
        "summary": "Tool 'market_snapshot' failed: RuntimeError: boom",
    }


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
            "formulas": [{"formula": "expense / 30"}],
            "extra_context": {
                "expense": {"value": "900.00", "evidence_alias": handle.alias}
            },
        },
        call_id="call-formula",
    )
    mismatch = await handler(
        {
            "formulas": [{"formula": "expense / 30"}],
            "extra_context": {
                "expense": {"value": "901.00", "evidence_alias": handle.alias}
            },
        },
        call_id="call-mismatch",
    )

    assert output == {"results": []}
    quantity_context = received[0]["_quantity_context"]
    assert quantity_context["expense"]["decimal_value"] == Decimal("900.00")
    assert quantity_context["expense"]["dimension"] == "currency"
    assert quantity_context["expense"]["canonical_unit"] == "HKD"
    assert quantity_context["expense"]["currency"] == "HKD"
    assert mismatch["error"] is True
    assert "differs from its evidence alias" in mismatch["error_message"]
    assert len(received) == 1


@pytest.mark.asyncio
async def test_quant_deep_scan_handler_accepts_cashflow_months_alias(
    monkeypatch,
) -> None:
    from vestry.orchestrator.tools.handlers import quant as quant_handlers_module

    async def _fake_deep_scan_impl(
        *, agent, cash_flow_months: int
    ) -> dict[str, object]:
        return {
            "agent": agent,
            "cash_flow_months": cash_flow_months,
        }

    monkeypatch.setattr(
        quant_handlers_module,
        "quant_deep_scan_impl",
        _fake_deep_scan_impl,
    )

    handlers = quant_handlers_module.build_quant_handlers(quant_agent="fake-agent")
    result = await handlers["quant_deep_scan"]({"cashflow_months": "6"})

    assert result["cash_flow_months"] == 6
