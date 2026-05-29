from __future__ import annotations

import json
from pathlib import Path

from vestry.orchestrator.tool_policy import (
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tools import TOOL_FACT_CONFIGS, create_all_tools
from vestry.runtime.turn_context import RuntimeTurnContext

_GOLDEN = Path(__file__).parent / "golden" / "tools_registry_snapshot.json"


class _FakeQuant:  # handlers are never invoked; only captured by closures
    pass


class _FakeScout:
    pass


def _build_registry():
    return create_all_tools(
        quant_agent=_FakeQuant(),
        scout_agent=_FakeScout(),
        proposal_service=None,
    )


def _serialize(reg) -> dict:
    engine = build_default_tool_policy_engine()
    req = RuntimeTurnContext(
        run_id="r", query="q", provider="xai", provider_model=None
    ).tool_pool_request()
    tools = []
    for td in sorted(reg.tool_defs, key=lambda d: d.name):
        decision = engine.evaluate(
            ToolPermissionContext(
                call_id="",
                tool_name=td.name,
                arguments={},
                tool_def=td,
                request_ctx=req,
            )
        )
        tools.append(
            {
                "name": td.name,
                "aliases": sorted(td.semantics.aliases),
                "spec": td.render_tool(),
                "permission": {
                    "decision": decision.decision,
                    "reason": decision.reason,
                    "rule_id": decision.rule_id,
                },
                "results": {
                    "max_result_chars": td.results.max_result_chars,
                    "persist_above_chars": td.results.persist_above_chars,
                    "never_persist": td.results.never_persist,
                    "fetch_tool_name": td.results.fetch_tool_name,
                    "reference_kind": td.results.reference_kind,
                },
                "display": {
                    "user_facing_name": td.display.user_facing_name,
                    "group": td.display.group,
                    "collapse_kind": td.display.collapse_kind,
                    "result_kind": td.display.result_kind,
                },
                "facts": {
                    "extractors": [e.__name__ for e in td.facts.extractors],
                    "fact_source_override": td.facts.fact_source_override,
                    "default_summary": td.facts.default_summary,
                },
                "is_native": td.is_native,
            }
        )
    facts = {
        name: {
            "summary": c.summary,
            "extractors": [e.__name__ for e in c.extractors],
            "fact_source_override": c.fact_source_override,
        }
        for name, c in sorted(TOOL_FACT_CONFIGS.items())
    }
    return {
        "tool_names": sorted(td.name for td in reg.tool_defs),
        "handler_keys": sorted(reg.custom_tool_handlers),
        "exposed_tool_names": sorted(
            t["name"] for t in reg.tools if t.get("type") == "function"
        ),
        "tools": tools,
        "fact_configs": facts,
    }


def _canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False)


def test_tools_registry_matches_golden():
    actual = _canonical(_serialize(_build_registry()))
    expected = _GOLDEN.read_text(encoding="utf-8")
    assert actual == expected
