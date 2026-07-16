from __future__ import annotations

import json
from pathlib import Path

from vestry.orchestrator.tool_policy import (
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tools import TOOL_FACT_CONFIGS, create_all_tools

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
    req = ToolPoolRequest(provider="xai", route="langgraph", mode="chat")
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
                    "model_view": td.results.model_view,
                    "fetch_tool_name": td.results.fetch_tool_name,
                    "reference_kind": td.results.reference_kind,
                },
                "display": {
                    "user_facing_name": td.display.user_facing_name,
                    "group": td.display.group,
                    "capability_kind": td.display.capability_kind,
                    "interaction_kind": td.display.interaction_kind,
                    "activity_surface": td.display.activity_surface,
                    "result_surface": td.display.result_surface,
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


def test_registered_tools_publish_explicit_capability_and_surface_contracts():
    registry = _build_registry()
    by_name = {tool.name: tool for tool in registry.tool_defs}

    assert by_name["Skill"].display.capability_kind == "skill"
    assert by_name["ledger_recent_spending_read"].display.capability_kind == "read"
    assert by_name["web_search"].display.capability_kind == "search"
    assert by_name["code_interpreter"].display.capability_kind == "command"
    assert by_name["quant_get_expenses"].display.capability_kind == "analysis"

    # These lookup tools used to inherit proposal semantics merely because they
    # were returned by the same factory. Their contract must reflect what they
    # actually do, not which Python list happened to contain them.
    assert by_name["budget_get_plan"].display.capability_kind == "read"
    assert by_name["budget_get_plan"].display.interaction_kind == "none"
    assert by_name["subscription_search"].display.capability_kind == "search"
    assert by_name["subscription_search"].display.interaction_kind == "none"

    proposal = by_name["propose_transaction"].display
    assert proposal.capability_kind == "action"
    assert proposal.interaction_kind == "proposal"
    assert proposal.activity_surface == "work"
    assert proposal.result_surface == "answer_body"

    question = by_name["ask_user_question"].display
    assert question.capability_kind == "action"
    assert question.interaction_kind == "question"
    assert question.activity_surface == "work"
    assert question.result_surface == "interaction"
