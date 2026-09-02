from __future__ import annotations

import json
from pathlib import Path

from vestry.orchestrator.tool_policy import (
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tools import TOOL_EVIDENCE_CONFIGS, create_all_tools

_GOLDEN = Path(__file__).parent / "golden" / "tools_registry_snapshot.json"


class _FakeQuant:  # handlers are never invoked; only captured by closures
    pass


def _build_registry():
    return create_all_tools(
        quant_agent=_FakeQuant(),
        proposal_service=None,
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


def test_registered_tools_publish_explicit_capability_and_surface_contracts():
    registry = _build_registry()
    by_name = {tool.name: tool for tool in registry.tool_defs}

    assert by_name["Skill"].display.capability_kind == "skill"
    assert by_name["ledger_transactions_query"].display.capability_kind == "read"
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


def test_legacy_quant_get_accounts_is_not_registered() -> None:
    registry = _build_registry()

    assert "quant_get_accounts" not in {tool.name for tool in registry.tool_defs}
    assert "quant_get_accounts" not in registry.handlers


def test_every_model_capability_has_exactly_one_supported_addressing_path():
    registry = _build_registry()
    from vestry.orchestrator.tool_pool import (
        ToolPoolRequest,
        ToolRegistry,
        compile_tool_execution_snapshot,
    )

    catalog = ToolRegistry(registry.tool_defs)
    provider_function_names = {
        tool["name"]
        for tool in registry.provider_tools()
        if tool.get("type") == "function"
    }
    assert {"tool_search", "use_tool"}.issubset(provider_function_names)

    for tool_def in registry.tool_defs:
        if tool_def.catalog.exposure == "direct":
            if not tool_def.is_native:
                scoped = compile_tool_execution_snapshot(
                    catalog,
                    ToolPoolRequest(
                        mode="chat",
                        enabled_tool_names=frozenset({tool_def.name}),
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
    by_name = {tool.name: tool.render_tool() for tool in registry.tool_defs}
    defs_by_name = {tool.name: tool for tool in registry.tool_defs}

    upcoming_description = by_name["ledger_upcoming_payments_read"]["description"]
    upcoming_parameters = by_name["ledger_upcoming_payments_read"]["parameters"]
    preview_description = by_name["ledger_card_statement_read"]["description"]
    payment_read_description = by_name["ledger_credit_card_payment_options_read"][
        "description"
    ]
    payment_read_parameters = by_name["ledger_credit_card_payment_options_read"][
        "parameters"
    ]
    payment_write_description = by_name["propose_credit_card_payment"]["description"]
    accounts_description = by_name["ledger_accounts_read"]["description"]

    assert "explicitly reminder-suppressed" in upcoming_description
    assert "Never infer an overdue recommendation" in upcoming_description
    assert "canonical upcoming obligations" in upcoming_description
    assert "source and occurrence identity" in upcoming_description
    assert "attributable totals" in upcoming_description
    assert upcoming_parameters["properties"]["source_types"]["items"]["enum"] == [
        "subscription",
        "installment",
        "card_statement",
    ]
    assert "as_of" in upcoming_parameters["required"]
    assert "manual close or disabled carry-forward" in preview_description
    assert "never an amount currently due or overdue" in accounts_description
    assert "the accruing open cycle are both payable" in payment_read_description
    assert "mid-cycle prepayment" in payment_read_description
    assert "Reminder suppression" in payment_read_description
    assert set(payment_read_parameters["required"]) == {"as_of", "account_id"}
    assert defs_by_name["ledger_credit_card_payment_options_read"].tool_ref == (
        "ledger_credit_card_payment_options_read@3"
    )
    assert "exact payable statement_id" in payment_write_description
    assert "creates no ledger transaction until approved" in (payment_write_description)
    assert defs_by_name["propose_credit_card_payment"].tool_ref == (
        "propose_credit_card_payment@3"
    )
    assert by_name["propose_credit_card_payment"]["parameters"]["properties"][
        "funding_amount"
    ]["type"] == "string"
