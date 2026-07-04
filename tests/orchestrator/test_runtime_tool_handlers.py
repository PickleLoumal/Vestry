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
