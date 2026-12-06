from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    construction_only_proposal_service,
)
from vestry.orchestrator.tool_policy import (
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tools.evidence import TOOL_EVIDENCE_CONFIGS
from vestry.orchestrator.tools.registry import create_tool_registry
from vestry.runtime.skills.registry import SkillRegistry

_GOLDEN = Path(__file__).parent / "golden" / "tools_registry_snapshot.json"


def _build_registry():
    return compile_tool_execution_snapshot(
        create_tool_registry(
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )


def _serialize(reg) -> dict:
    engine = build_default_tool_policy_engine()
    req = ToolPoolRequest(provider="xai", route="vestry_loop", mode="chat")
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
                "evidence": {
                    "extractors": [e.__name__ for e in td.evidence.extractors],
                    "source_override": td.evidence.source_override,
                    "default_summary": td.evidence.default_summary,
                },
                "catalog": {
                    "tool_ref": td.tool_ref,
                    "namespace": td.catalog.namespace,
                    "contract_version": td.catalog.contract_version,
                    "schema_digest": td.schema_digest,
                    "exposure": td.catalog.exposure,
                    "provider_compatibility": list(td.catalog.provider_compatibility),
                    "permission_class": td.catalog.permission_class,
                    "readiness": td.catalog.readiness,
                },
                "is_native": td.is_native,
            }
        )
    evidence = {
        name: {
            "summary": c.summary,
            "extractors": [e.__name__ for e in c.extractors],
            "source_override": c.source_override,
        }
        for name, c in sorted(TOOL_EVIDENCE_CONFIGS.items())
    }
    return {
        "tool_names": sorted(td.name for td in reg.tool_defs),
        "handler_keys": sorted(reg.handlers),
        "exposed_tool_names": sorted(
            t["name"] for t in reg.provider_tools() if t.get("type") == "function"
        ),
        "tools": tools,
        "evidence_configs": evidence,
    }


def _canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False)


def test_tools_registry_matches_golden():
    actual = _canonical(_serialize(_build_registry()))
    expected = _GOLDEN.read_text(encoding="utf-8").rstrip("\n")
    assert actual == expected


@pytest.mark.asyncio
async def test_work_phase_is_direct_and_hidden_through_completion():
    from pydantic import ValidationError

    from vestry.orchestrator.tool_display import (
        build_tool_call_display,
        build_tool_result_display,
    )

    snapshot = _build_registry()
    name = "update_running_summary"
    assert name in {tool.get("name") for tool in snapshot.provider_tools()}
    handler = snapshot.get_handler(name)
    assert handler is not None
    definition = snapshot.registry.get(name)
    for running, completed in (("Reading receipts", "Read receipts"), ("正在核对收据", "已核对收据")):
        arguments = {"running": running, "completed": completed}
        result = await handler(arguments)
        assert result == arguments
        assert build_tool_call_display(
            definition, tool_name=name, arguments=arguments
        )["hidden"]
        assert build_tool_result_display(
            definition, tool_name=name, summary=None, output=result, status="success"
        )["hidden"]
    with pytest.raises(ValidationError):
        await handler({"labels": ["Done"]})


def test_tool_names_follow_the_cross_provider_function_contract() -> None:
    registry = _build_registry()
    assert all(
        1 <= len(tool.name) <= 64
        and all(
            (character.isascii() and character.isalnum()) or character in "_-"
            for character in tool.name
        )
        for tool in registry.tool_defs
    )

    with pytest.raises(ValueError, match=r"tool name must be 1\.\.64 ASCII"):
        replace(registry.tool_defs[0], name="invalid.tool.name")


def test_registered_tools_publish_explicit_capability_and_surface_contracts():
    registry = _build_registry()
    by_name = {tool.name: tool for tool in registry.tool_defs}

    assert by_name["Skill"].display.capability_kind == "skill"
    assert {"vql_query", "vql_describe", "vql_write"} <= by_name.keys()
    assert by_name["web_search"].display.capability_kind == "search"
    for name in ("analysis_exec", "analysis_write"):
        assert by_name[name].display.capability_kind == "command"
    assert by_name["market_quote_history"].display.capability_kind == "analysis"
    assert {
        "quant_get_expenses",
        "subscription_search",
        "bookkeeping_suggest_defaults",
    }.isdisjoint(by_name)

    proposal = by_name["vql_propose"].display
    assert proposal.capability_kind == "action"
    assert proposal.interaction_kind == "proposal"
    assert proposal.activity_surface == "work"
    assert proposal.result_surface == "answer_body"

    question = by_name["ask_user_question"].display
    assert question.capability_kind == "action"
    assert question.interaction_kind == "question"
    assert question.activity_surface == "work"
    assert question.result_surface == "interaction"


def test_active_skill_tool_allowlists_use_the_canonical_registry_surface() -> None:
    registered = {tool.name for tool in _build_registry().tool_defs}
    manifests = SkillRegistry.default().manifests_in_listing_order()

    missing = {
        manifest.id: sorted(set(manifest.allowed_tools) - registered)
        for manifest in manifests
        if manifest.id != "dream-profile"
        and not set(manifest.allowed_tools).issubset(registered)
    }

    # Dream profile tools are installed only when its consolidation service is
    # present; their own construction contract is covered in test_dream_profile_tools.
    assert missing == {}


def test_legacy_quant_get_accounts_is_not_registered() -> None:
    registry = _build_registry()

    assert "quant_get_accounts" not in {tool.name for tool in registry.tool_defs}
    assert "quant_get_accounts" not in registry.handlers


@pytest.mark.parametrize("unlimited", [False, True])
def test_every_model_capability_has_exactly_one_supported_addressing_path(unlimited):
    registry = _build_registry()
    from vestry.orchestrator.tool_pool import (
        ToolPoolRequest,
        ToolRegistry,
        compile_tool_execution_snapshot,
        is_tool_admitted,
    )

    catalog = ToolRegistry(registry.tool_defs)
    registry = compile_tool_execution_snapshot(
        catalog, ToolPoolRequest(mode="chat", unlimited=unlimited)
    )
    provider_function_names = {
        tool["name"]
        for tool in registry.provider_tools()
        if tool.get("type") == "function"
    }
    assert "tool_search" in provider_function_names
    assert "use_tool" not in provider_function_names

    for tool_def in registry.tool_defs:
        if not is_tool_admitted(tool_def, registry.request):
            assert tool_def.name not in provider_function_names
            continue
        if tool_def.catalog.exposure == "direct":
            if not tool_def.is_native:
                scoped = compile_tool_execution_snapshot(
                    catalog,
                    ToolPoolRequest(
                        mode="chat",
                        enabled_tool_names=frozenset({tool_def.name}),
                        unlimited=unlimited,
                    ),
                )
                assert any(
                    rendered.get("name") == tool_def.name
                    for rendered in scoped.rendered_tools
                )
            continue
        assert tool_def.name not in provider_function_names
        if tool_def.catalog.exposure == "searchable":
            assert tool_def.custom_handler is not None


def test_card_payment_tools_forbid_advice_from_suppressed_statements():
    registry = _build_registry()
    defs_by_name = {tool.name: tool for tool in registry.tool_defs}

    from vestry.application.services.ledger_commands.approval_catalog import (
        PROPOSAL_COMMANDS,
    )
    from vestry.application.services.vql import build_catalog

    catalog = build_catalog(None)
    upcoming = catalog.resolve("payment")
    statements = catalog.resolve("account", "statements")
    choices = catalog.resolve("account", "payment_options")
    assert "reminder-suppressed" in upcoming.meaning
    assert "never infer an overdue recommendation" in upcoming.meaning
    assert "source and occurrence identity" in upcoming.meaning
    assert "attributable totals" in upcoming.meaning
    assert "User-handled (manually closed)" in statements.meaning
    assert "omitted before evidence generation" in statements.meaning
    assert "payment choices, not additive cash obligations" in choices.meaning
    assert "recommendation_allowed" in choices.columns
    assert statements.rows == "cards.*.statements"
    assert choices.rows == "cards.*.payable_statements"
    commands = {d.action: d for d in PROPOSAL_COMMANDS if d.domain == "payment"}
    control = commands["statement_control"].parameters.model_json_schema()
    assert set(control["properties"]["action"]["enum"]) == {
        "close",
        "reopen",
        "disable_carry_forward",
        "restore_carry_forward",
    }
    assert "control" not in control["properties"]
    assert {"account_id", "statement_id", "source_result_id"} <= set(
        commands["pay_statement"].parameters.model_json_schema()["required"]
    )
    proposal = defs_by_name["vql_propose"]
    assert proposal.catalog.exposure == "searchable"
    assert proposal.display.interaction_kind == "proposal"
    assert defs_by_name["vql_write"].catalog.permission_class == "write"


def test_general_execution_replaces_domain_calculators():
    registry = _build_registry()
    names = {tool.name for tool in registry.tool_defs}
    assert {"analysis_exec", "analysis_write"} <= names
    assert not names.intersection(
        {
            "quant_eval_formula",
            "travel_budget_builder",
            "travel_scenario_compare",
            "travel_budget_affordability_table",
            "travel_recovery_plan",
        }
    )
