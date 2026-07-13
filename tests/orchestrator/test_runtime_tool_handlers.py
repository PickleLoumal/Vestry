from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_build_runtime_tool_handlers_materializes_facts_and_wraps_errors() -> None:
    from vestry.application.services.facts import FactCollector
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    async def _factful_handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "facts": [
                {
                    "source": "calc",
                    "kind": "metric",
                    "label": "Runway",
                    "display_value": "8.4 months",
                    "numeric_value": 8.4,
                    "fact_scope": "derived",
                }
            ]
        }

    async def _failing_handler(_arguments: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("boom")

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={
            "quant_deep_scan": _factful_handler,
            "market_snapshot": _failing_handler,
        },
        fact_collector=FactCollector(id_prefix="q", pad_width=3),
    )

    factful_result = await handlers["quant_deep_scan"]({})
    failing_result = await handlers["market_snapshot"]({})

    assert factful_result["facts"][0]["id"] == "q_001"
    assert factful_result["facts"][0]["tool_name"] == "quant_deep_scan"
    assert failing_result == {
        "error": True,
        "error_type": "RuntimeError",
        "error_message": "boom",
        "summary": "Tool 'market_snapshot' failed: RuntimeError: boom",
    }


@pytest.mark.asyncio
async def test_build_runtime_tool_handlers_dedupes_reused_fact_ids() -> None:
    from vestry.application.services.facts import FactCollector
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    fact = {
        "source": "quant",
        "kind": "metric",
        "label": "Net Worth",
        "display_value": "HKD 100",
        "numeric_value": 100.0,
        "unit": "currency",
        "currency": "HKD",
        "fact_scope": "user_financial",
    }

    async def _duplicate_fact_handler(
        _arguments: dict[str, object],
    ) -> dict[str, object]:
        return {"facts": [fact, dict(fact)]}

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"quant_deep_scan": _duplicate_fact_handler},
        fact_collector=FactCollector(id_prefix="q", pad_width=3),
    )

    result = await handlers["quant_deep_scan"]({})

    assert [row["id"] for row in result["facts"]] == ["q_001"]


@pytest.mark.asyncio
async def test_runtime_tool_error_preserves_structured_validation_detail() -> None:
    from vestry.application.services.facts import FactCollector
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
        fact_collector=FactCollector(),
    )

    output = await handlers["onboarding_stage_review"]({})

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
async def test_quant_deep_scan_handler_accepts_cashflow_months_alias(monkeypatch) -> None:
    from vestry.orchestrator.tools.handlers import quant as quant_handlers_module

    async def _fake_deep_scan_impl(*, agent, cash_flow_months: int) -> dict[str, object]:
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
