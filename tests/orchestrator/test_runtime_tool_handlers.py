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
