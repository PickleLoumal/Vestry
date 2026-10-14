from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.attribution.anchors import value_anchor
from vestry.attribution.scope import (
    canonical_scope_payload,
    scope_payload_with_fingerprint,
)
from vestry.orchestrator.tools.handlers import goals as goal_handlers


def _funding_only_goal(*, goal_id: str, lifecycle_state: str) -> dict:
    return {
        "id": goal_id,
        "lifecycle_state": lifecycle_state,
        "allowed_lifecycle_targets": {
            "draft": ["active", "archived"],
            "active": ["paused", "archived"],
            "paused": ["active", "archived"],
            "archived": [],
        }[lifecycle_state],
        "definition": {
            "id": f"{goal_id}-revision-1",
            "revision_number": 1,
            "title": "Emergency fund",
            "purpose": None,
            "priority": "high",
            "effective_from": "2026-08-01",
            "factors": [],
            "funding_plan": {"currency": "HKD", "target_amount": "10000"},
            "metadata": {},
            "recorded_at": "2026-08-01T00:00:00Z",
        },
        "assessment": None,
        "funding": None,
        "created_at": "2026-08-01T00:00:00Z",
        "updated_at": "2026-08-07T00:00:00Z",
    }


@pytest.mark.asyncio
async def test_goal_read_tools_are_one_canonical_surface(monkeypatch) -> None:
    calls: list[tuple] = []

    class Service:
        async def portfolio(self, *, lifecycle_states: tuple[str, ...]):
            calls.append(("portfolio", lifecycle_states))
            return {
                "goals": [],
                "total": 0,
                "health_goal_total": 0,
                "health_counts": {
                    "healthy": 0,
                    "at_risk": 0,
                    "critical": 0,
                    "unknown": 0,
                },
                "as_of": date(2026, 8, 7),
                "freshness": {
                    "status": "fresh",
                    "as_of": "2026-08-07",
                    "captured_at": "2026-08-07T00:00:00Z",
                    "evaluator_version": "goal-assessment@2",
                },
            }

        async def definition(self, goal_id: str):
            calls.append(("definition", goal_id))
            return None

        async def health_series_batch(
            self,
            goal_ids: tuple[str, ...],
            *,
            factor_keys: tuple[str, ...] | None,
            start_date: date,
            end_date: date,
            include_partial: bool,
        ):
            calls.append(
                (
                    "series",
                    goal_ids,
                    factor_keys,
                    start_date,
                    end_date,
                    include_partial,
                )
            )
            producer_scope = scope_payload_with_fingerprint(
                {
                    "scope_kind": "goal_health_series_batch",
                    "ledger_id": "ledger-1",
                    "timezone": "Asia/Shanghai",
                    "reporting_currency": "HKD",
                    "goal_ids": list(goal_ids),
                    "factor_keys": list(factor_keys or ()),
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "as_of": end_date.isoformat(),
                    "include_partial": include_partial,
                    "grain": "month",
                    "evaluator_version": "goal-assessment@2",
                }
            )
            freshness = {
                "status": "fresh",
                "as_of": end_date.isoformat(),
                "captured_at": "2026-08-07T00:00:00Z",
                "evaluator_version": "goal-assessment@2",
            }
            return {
                "series": [
                    {
                        "goal_id": goal_id,
                        "title": "Resilience",
                        "priority": "high",
                        "lifecycle_state": "active",
                        "current_or_last_health": None,
                        "weakest_factor_rule_id": None,
                        "point_count": 0,
                        "points": [],
                    }
                    for goal_id in goal_ids
                ],
                "grain": "month",
                "scope_payload": canonical_scope_payload(producer_scope),
                "scope_fingerprint": producer_scope["scope_fingerprint"],
                "as_of": end_date,
                "freshness": freshness,
            }

    async def context(_market_data_provider):
        return Service(), "ledger-1", "HKD"

    monkeypatch.setattr(goal_handlers, "_build_goal_read_context", context)
    monkeypatch.setattr(
        goal_handlers,
        "get_actor_timezone",
        lambda: "Asia/Shanghai",
    )
    handlers = goal_handlers.build_goal_handlers(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    portfolio = await handlers["goal_portfolio_read"](
        {"lifecycle_states": ["active", "paused"]}
    )
    definition = await handlers["goal_definition_read"]({"goal_id": "goal-1"})
    series = await handlers["goal_health_series_read"](
        {
            "goal_ids": ["goal-1"],
            "factor_keys": ["savings_rate_percent"],
            "start_date": "2026-05-07",
            "end_date": "2026-08-07",
            "include_partial": False,
        }
    )
    catalog = await handlers["goal_factor_catalog_read"]({})

    assert portfolio["tool_name"] == "goal_portfolio_read"
    assert "scope_fingerprint" not in portfolio
    assert portfolio["query_scope"]["scope_fingerprint"]
    assert definition["found"] is False
    assert definition["availability"] == "available"
    assert series["availability"] == "available"
    assert catalog["count"] == len(catalog["factors"])
    assert catalog["catalog_version"]
    assert {factor["key"] for factor in catalog["factors"]} >= {
        "net_worth",
        "liquid_assets",
        "monthly_income",
        "monthly_expense",
        "monthly_net_cash_flow",
        "savings_rate_percent",
        "liquidity_coverage_months",
    }
    assert calls == [
        ("portfolio", ("active", "paused")),
        ("definition", "goal-1"),
        (
            "series",
            ("goal-1",),
            ("savings_rate_percent",),
            date(2026, 5, 7),
            date(2026, 8, 7),
            False,
        ),
    ]


@pytest.mark.asyncio
async def test_goal_runtime_validates_then_attaches_one_evidence_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import (
        build_runtime_tool_handlers,
    )
    from vestry.orchestrator.tools.spec import _GOAL_TOOLS, _custom_tool_def

    class Service:
        async def definition(self, goal_id: str):
            return _funding_only_goal(
                goal_id=goal_id,
                lifecycle_state="active",
            )

    async def context(_market_data_provider):
        return Service(), "ledger-1", "HKD"

    monkeypatch.setattr(goal_handlers, "_build_goal_read_context", context)
    monkeypatch.setattr(
        goal_handlers,
        "get_actor_timezone",
        lambda: "Asia/Shanghai",
    )
    raw_handler = goal_handlers.build_goal_handlers(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )["goal_definition_read"]
    schema = next(
        item for item in _GOAL_TOOLS if item["name"] == "goal_definition_read"
    )
    tool_def = _custom_tool_def(schema, handler=raw_handler, group="goals")
    assert tool_def.results.validate_materialized_output is not None
    runtime_handler = build_runtime_tool_handlers(
        custom_tool_handlers={"goal_definition_read": raw_handler},
        attribution_run=AttributionRun.open(
            run_id="run-goal-read",
            session_id="session-goal-read",
        ),
        tool_defs=(tool_def,),
    )["goal_definition_read"]

    output = (
        await runtime_handler(
            {"goal_id": "goal-1"},
            call_id="call-goal-read",
        )
    ).public_payload()

    assert output.get("error") is not True
    assert "error_stage" not in output
    assert output["tool_name"] == "goal_definition_read"
    assert output["found"] is True
    by_locator = {entry["item"]["locator"]: entry for entry in output["evidence"]}
    assert len(by_locator) == len(output["evidence"])  # one owner per source field
    assert set(by_locator) == {
        "goal.definition.title",
        "goal.lifecycle_state",
        "goal.definition.priority",
        "goal.definition.effective_from",
        "goal.definition.funding_plan.target_amount",
    }
    assert len({entry["model_ref"] for entry in by_locator.values()}) == len(by_locator)
    target = by_locator["goal.definition.funding_plan.target_amount"]
    assert target["item"]["quantity"]["decimal_value"] == "10000"
    assert all(entry["item"]["source_span_ids"] for entry in by_locator.values())


def test_legacy_quant_goal_reader_is_not_registered() -> None:
    from vestry.orchestrator.tools.spec import _GOAL_TOOLS

    names = {tool["name"] for tool in _GOAL_TOOLS}

    assert {
        "goal_portfolio_read",
        "goal_definition_read",
        "goal_factor_catalog_read",
        "goal_health_series_read",
    } <= names
    assert "quant_get_goals" not in names


@pytest.mark.parametrize(
    ("tool_name", "payload", "expected_locator"),
    (
        (
            "goal_portfolio_read",
            {"availability": "available", "goals": [], "total": 0},
            "total",
        ),
        (
            "goal_definition_read",
            {"availability": "available", "found": False, "goal": None},
            "found",
        ),
        (
            "goal_health_series_read",
            {
                "availability": "available",
                "series": [
                    {
                        "goal_id": "goal-1",
                        "title": "Resilience",
                        "point_count": 0,
                        "points": [],
                    }
                ],
            },
            "series.0.point_count",
        ),
    ),
)
def test_goal_read_evidence_authors_explicit_empty_result_facts(
    tool_name: str,
    payload: dict,
    expected_locator: str,
) -> None:
    from vestry.orchestrator.tools.evidence import _attach_evidence

    output = _attach_evidence(tool_name, payload)

    assert output.get("error") is not True
    assert expected_locator in [item["locator"] for item in output["evidence"]]


def test_goal_read_evidence_still_requires_evidence_for_nonempty_results() -> None:
    from vestry.orchestrator.tool_contract import ToolOutputContractError
    from vestry.orchestrator.tools.evidence import _attach_evidence

    with pytest.raises(ToolOutputContractError):
        _attach_evidence(
            "goal_definition_read",
            {
                "availability": "available",
                "found": True,
                "goal": {"id": "goal-without-evidence"},
            },
        )


def test_goal_read_evidence_fails_closed_on_a_broken_locator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.attribution.tool_evidence import EvidenceObservation
    from vestry.orchestrator.tool_contract import ToolOutputContractError
    from vestry.orchestrator.tools import evidence as evidence_module

    for tool_name in (
        "goal_portfolio_read",
        "goal_definition_read",
        "goal_health_series_read",
    ):
        assert evidence_module.TOOL_EVIDENCE_CONFIGS[
            tool_name
        ].fail_on_unresolved_locator

    original = evidence_module.TOOL_EVIDENCE_CONFIGS["goal_definition_read"]
    monkeypatch.setitem(
        evidence_module.TOOL_EVIDENCE_CONFIGS,
        "goal_definition_read",
        evidence_module.ToolEvidenceConfig(
            extractors=(
                lambda _payload: [
                    EvidenceObservation(
                        source="ledger",
                        kind="metric",
                        label="Broken Goal value",
                        display_value="1",
                        numeric_value=Decimal("1"),
                        unit="count",
                        locator="goal.assessment.missing_value",
                    )
                ],
            ),
            summary=original.summary,
            source_override=original.source_override,
            fail_on_unresolved_locator=True,
        ),
    )

    with pytest.raises(ToolOutputContractError, match="evidence_attachment"):
        evidence_module._attach_evidence(
            "goal_definition_read",
            {"goal": {"assessment": {}}},
        )


@pytest.mark.parametrize(
    "value_kind", ["current_period_actual", "current_period_run_rate"]
)
def test_goal_evidence_preserves_producer_identity_and_executable_margins(
    value_kind,
) -> None:
    from vestry.orchestrator.tools.evidence import _attach_evidence

    query_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "tool_name": "goal_portfolio_read",
            "as_of": "2026-08-07",
            "timezone": "Asia/Shanghai",
            "reporting_currency": "HKD",
            "goal_id": None,
            "start_date": None,
            "end_date": None,
            "arguments": {},
        }
    )
    observation_scope = scope_payload_with_fingerprint(
        {
            "scope_kind": "goal_factor_observation",
            "ledger_id": "ledger-1",
            "metric_key": "savings_rate_percent",
            "factor_rule_id": "factor-1",
            "scope": {"type": "ledger"},
            "window": {"kind": "calendar_month"},
            "window_start": "2026-08-01",
            "window_end": "2026-08-07",
            "period_state": "current_partial",
            "evaluator_version": "goal-assessment@2",
        }
    )
    payload = {
        "tool_name": "goal_portfolio_read",
        "availability": "partial",
        "summary_text": "Read one Goal.",
        "query_scope": query_scope,
        "goals": [
            {
                "id": "goal-1",
                "lifecycle_state": "active",
                "definition": {
                    "id": "revision-1",
                    "title": "Resilience",
                    "priority": "high",
                    "effective_from": "2026-08-01",
                    "factors": [
                        {
                            "id": "factor-1",
                            "identity_key": (
                                "savings_rate_percent:ledger:calendar_month:-"
                            ),
                            "metric_key": "savings_rate_percent",
                            "enabled": True,
                            "label": "Savings rate",
                            "unit": "percent",
                            "window": {"kind": "calendar_month"},
                            "presentation_role": "primary",
                            "health_effect": "required",
                            "direction": "at_least",
                            "healthy_boundary": 20,
                            "critical_boundary": 5,
                        }
                    ],
                },
                "assessment": {
                    "health": "at_risk",
                    "completeness": "partial",
                    "availability": "partial",
                    "weakest_factor_rule_id": "factor-1",
                    "health_inputs": [
                        {
                            "factor_rule_id": "factor-1",
                            "metric_key": "savings_rate_percent",
                            "health": "at_risk",
                            "health_effect": "required",
                            "availability": "partial",
                            "is_partial": True,
                            "source_record_key": "obs-1",
                            "source_revision": "goal-observation:obs-1@2",
                        }
                    ],
                    "factors": [
                        {
                            "factor_rule_id": "factor-1",
                            "metric_key": "savings_rate_percent",
                            "label": "Savings rate",
                            "health": "at_risk",
                            "signed_gap": -2,
                            "shortfall_to_healthy": 2,
                            "normalized_margin": -0.1333333333333333,
                            "observation": {
                                "metric_key": "savings_rate_percent",
                                "window_start": "2026-08-01",
                                "window_end": "2026-08-07",
                                "canonical_value": 18,
                                "unit": "percent",
                                "availability": "partial",
                                "is_partial": True,
                                "source_record_key": "obs-1",
                                "source_revision": "goal-observation:obs-1@2",
                                "source_locator": "cashflow.savings_rate_percent",
                                "scope_payload": canonical_scope_payload(
                                    observation_scope
                                ),
                                "scope_fingerprint": observation_scope[
                                    "scope_fingerprint"
                                ],
                                "evaluator_version": "goal-assessment@2",
                                "period_state": "current_partial",
                                "value_kind": value_kind,
                                "measure": "savings_rate_percent",
                                "aggregation": "ratio_of_average_monthly_flows",
                                "calculated_at": "2026-08-07T00:00:00Z",
                                "captured_at": "2026-08-07T00:00:01Z",
                                "derivation": {
                                    "operation": "ratio_of_average_monthly_flows",
                                    "expression": (
                                        "((assessed_income_total - "
                                        "assessed_expense_total) / "
                                        "assessed_income_total) * 100"
                                    ),
                                    "inputs": {
                                        "assessed_income_total": 100,
                                        "assessed_expense_total": 82,
                                    },
                                    "evaluator_version": "goal-assessment@2",
                                },
                            },
                        }
                    ],
                },
            }
        ],
    }

    enriched = _attach_evidence("goal_portfolio_read", payload)
    actual = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "goals.0.assessment.factors.0.observation.canonical_value"
    )
    gap = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "goals.0.assessment.factors.0.signed_gap"
    )
    shortfall = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "goals.0.assessment.factors.0.shortfall_to_healthy"
    )
    assert shortfall["quantity"]["decimal_value"] == "2"
    assert shortfall["derivation"]["expression"] == "max(0, -x0)"
    factor_health = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "goals.0.assessment.factors.0.health"
    )
    goal_health = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "goals.0.assessment.health"
    )

    assert actual["source_revision"] == "goal-observation:obs-1@2"
    assert actual["metadata"]["source_record_key"] == "obs-1"
    assert actual["metadata"]["evaluation_record_key"] == (
        "goal:goal-1:factor:factor-1:period:2026-08-07"
    )
    assert actual["metadata"]["producer_source_record_key"] == "obs-1"
    assert actual["metadata"]["scope_payload"] == canonical_scope_payload(
        observation_scope
    )
    assert (
        actual["metadata"]["scope_fingerprint"]
        == observation_scope["scope_fingerprint"]
    )
    assert actual["metadata"]["value_kind"] == value_kind
    assert actual["kind"] == "calculation"
    assert actual["derivation"]["expression"] == "((x0 - x1) / x0) * 100"
    assert gap["kind"] == "calculation"
    assert gap["derivation"]["expression"] == "x0 - x1"
    assert gap["derivation"]["evaluator_version"] == "decimal-expression-v1"
    assert [item["locator"] for item in gap["derivation"]["inputs"]] == [
        "goals.0.assessment.factors.0.observation.canonical_value",
        "goals.0.definition.factors.0.healthy_boundary",
    ]
    assert factor_health["literal"]["lexical_value"] == "at_risk"
    assert factor_health["source_revision"].startswith("goal-factor-evaluation@1:")
    assert goal_health["literal"]["lexical_value"] == "at_risk"
    assert goal_health["source_revision"].startswith("goal-assessment-state@2:")

    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultSnapshot

    run = AttributionRun.open(
        run_id="run-goal-proof",
        session_id="session-goal-proof",
    )
    drafts = tuple(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in enriched["evidence"]
    )
    handles = run.ingest_tool_result(
        call_id="call-goal-proof",
        tool_name="goal_portfolio_read",
        drafts=drafts,
    )
    handles_by_locator = {
        draft.locator: handle for draft, handle in zip(drafts, handles, strict=True)
    }
    # The producer's exact ledger actual is not an opaque model observation.
    # Estimated run-rates remain uncertain, including their downstream formulas.
    actual_handle = handles_by_locator[
        "goals.0.assessment.factors.0.observation.canonical_value"
    ]
    from vestry.agents.guardian import GuardianAgent

    numeric_answer = AnswerAttributor.compile(
        raw_markdown=(
            "Savings rate: "
            + value_anchor(actual_handle.alias, actual_handle.display_value)
            + "."
        ),
        evidence=run.freeze(),
    )
    numeric_report = GuardianAgent().validate(numeric_answer)
    assert ("OPAQUE_DERIVATION" in {issue.code for issue in numeric_report.issues}) == (
        value_kind == "current_period_run_rate"
    )
    numeric_inputs = [
        draft for draft in drafts if ".observation.derivation.inputs." in draft.locator
    ]
    assert numeric_inputs
    assert all(
        draft.kind
        == ("observation" if value_kind == "current_period_run_rate" else "fact")
        for draft in numeric_inputs
    )
    assert all(
        draft.source_revision == "goal-observation:obs-1@2"
        and draft.metadata["scope_fingerprint"]
        == observation_scope["scope_fingerprint"]
        for draft in numeric_inputs
    )
    aggregate_health = handles_by_locator["goals.0.assessment.health"]
    factor_health = handles_by_locator["goals.0.assessment.factors.0.health"]
    availability = handles_by_locator[
        "goals.0.assessment.factors.0.observation.availability"
    ]
    healthy_boundary = handles_by_locator[
        "goals.0.definition.factors.0.healthy_boundary"
    ]
    authored_value_1 = value_anchor(
        aggregate_health.alias, aggregate_health.display_value
    )
    authored_value_2 = value_anchor(factor_health.alias, factor_health.display_value)
    authored_value_3 = value_anchor(availability.alias, availability.display_value)
    authored_value_4 = value_anchor(
        healthy_boundary.alias, healthy_boundary.display_value
    )
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"The Goal is {authored_value_1}, "
            f"with factor state {authored_value_2} "
            f"and observation availability {authored_value_3}, "
            f"with a healthy boundary of {authored_value_4}."
        ),
        evidence=run.freeze(),
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="run-goal-proof",
        user_id="user-goal-proof",
        session_id="session-goal-proof",
        run_id="run-goal-proof",
        call_id="call-goal-proof",
        tool_name="goal_portfolio_read",
        arguments={},
        payload=enriched,
        ledger_id="ledger-1",
    )

    verification = verify_answer_snapshot(
        answer,
        interaction_id="run-goal-proof",
        source_snapshots=(proof,),
    )

    assert verification.status == "passed", [
        (item.evidence_id, item.reason_codes) for item in verification.evidence
    ]
    assert {item.status for item in verification.evidence} == {"passed"}


def test_goal_model_projection_retains_state_and_only_referenced_quantities() -> None:
    from vestry.orchestrator.tools.model_projection import (
        project_goal_result_for_model,
    )

    output = {
        "tool_name": "goal_definition_read",
        "summary_text": "Read the Goal definition and current factor health.",
        "availability": "partial",
        "found": True,
        "goal": {
            "id": "goal-1",
            "lifecycle_state": "active",
            "definition": {
                "id": "revision-1",
                "title": "Resilience",
                "priority": "high",
                "effective_from": "2026-08-01",
                "factors": [
                    {
                        "id": "factor-1",
                        "metric_key": "savings_rate_percent",
                        "enabled": True,
                        "label": "Savings rate",
                        "window": {"kind": "calendar_month"},
                        "direction": "at_least",
                        "healthy_boundary": 20,
                        "critical_boundary": 5,
                    }
                ],
            },
            "assessment": {
                "health": "at_risk",
                "completeness": "partial",
                "availability": "partial",
                "weakest_factor_rule_id": "factor-1",
                "factors": [
                    {
                        "factor_rule_id": "factor-1",
                        "health": "at_risk",
                        "observation": {
                            "availability": "partial",
                            "value_kind": "current_period_run_rate",
                            "period_state": "current_partial",
                            "canonical_value": 18,
                        },
                    }
                ],
            },
        },
        "evidence": [
            {
                "model_ref": "v1",
                "handle": {"display_value": "18 percent"},
                "item": {
                    "display_value": "18 percent",
                    "kind": "fact",
                    "label": "Savings rate current run-rate",
                    "locator": (
                        "goal.assessment.factors.0.observation.canonical_value"
                    ),
                    "quantity": {
                        "entity_scope": "goal:goal-1",
                        "temporal_scope": "2026-08-07",
                    },
                },
            },
            {
                "model_ref": "v2",
                "handle": {"display_value": "at_risk"},
                "item": {
                    "display_value": "at_risk",
                    "kind": "fact",
                    "label": "Goal health",
                    "locator": "goal.assessment.health",
                    "literal": {"datatype": "string", "lexical_value": "at_risk"},
                },
            },
            {
                "model_ref": "v3",
                "handle": {"display_value": "factor-1"},
                "item": {
                    "display_value": "factor-1",
                    "kind": "fact",
                    "label": "Goal weakest factor",
                    "locator": "goal.assessment.weakest_factor_rule_id",
                    "literal": {"datatype": "string", "lexical_value": "factor-1"},
                },
            },
            {
                "model_ref": "v4",
                "handle": {"display_value": "at_risk"},
                "item": {
                    "display_value": "at_risk",
                    "kind": "fact",
                    "label": "Factor health",
                    "locator": "goal.assessment.factors.0.health",
                    "literal": {"datatype": "string", "lexical_value": "at_risk"},
                },
            },
            {
                "model_ref": "v5",
                "handle": {"display_value": "partial"},
                "item": {
                    "display_value": "partial",
                    "kind": "fact",
                    "label": "Factor availability",
                    "locator": ("goal.assessment.factors.0.observation.availability"),
                    "literal": {"datatype": "string", "lexical_value": "partial"},
                },
            },
        ],
    }

    projected = project_goal_result_for_model(output)

    assert projected["goal"]["lifecycle_state"] == "active"
    assert projected["goal"]["health"]["value_marker"] == value_anchor(
        projected["goal"]["health"]["ref"], "at_risk"
    )
    assert projected["goal"]["health"]["ref"] == "v2"
    assert projected["goal"]["weakest_factor_rule_id"]["value_marker"] == value_anchor(
        projected["goal"]["weakest_factor_rule_id"]["ref"], "factor-1"
    )
    factor = projected["goal"]["factors"][0]
    assert factor["availability"]["value_marker"] == value_anchor(
        factor["availability"]["ref"], "partial"
    )
    assert factor["health"]["value_marker"] == value_anchor(
        factor["health"]["ref"], "at_risk"
    )
    assert factor["enabled"] is True
    assert factor["value_kind"] == "current_period_run_rate"
    assert factor["evidence"]["actual"]["value_marker"] == value_anchor(
        "v1", "18 percent"
    )
    assert "value" not in factor


def test_goal_portfolio_projection_retains_every_factor_and_its_scope() -> None:
    from vestry.orchestrator.tools.model_projection import (
        project_goal_result_for_model,
    )

    goals = []
    for goal_index in range(80):
        factors = [
            {
                "id": f"goal-{goal_index}-factor-{factor_index}",
                "metric_key": f"metric_{factor_index}",
                "enabled": True,
                "presentation_role": ("primary" if factor_index == 0 else "supporting"),
                "window": {"kind": "trailing_months", "months": 12},
                "healthy_boundary": "987654321.123456",
                "critical_boundary": "123456789.654321",
            }
            for factor_index in range(12)
        ]
        goals.append(
            {
                "id": f"goal-{goal_index}",
                "lifecycle_state": "active",
                "definition": {
                    "id": f"revision-{goal_index}",
                    "title": f"Goal {goal_index}",
                    "purpose": (
                        "A deliberately long purpose that belongs to definition read"
                    ),
                    "priority": "medium",
                    "factors": factors,
                    "funding_plan": None,
                },
                "assessment": {
                    "health": "at_risk",
                    "completeness": "complete",
                    "availability": "available",
                    "weakest_factor_rule_id": factors[-1]["id"],
                    "factors": [
                        {
                            "factor_rule_id": factor["id"],
                            "health": "at_risk",
                            "signed_gap": "-987654321.123456",
                            "observation": {
                                "availability": "available",
                                "canonical_value": "999999999.999999",
                            },
                        }
                        for factor in factors
                    ],
                },
            }
        )
    output = {
        "tool_name": "goal_portfolio_read",
        "summary_text": "Read Goal portfolio.",
        "availability": "available",
        "total": len(goals),
        "health_goal_total": len(goals),
        "health_counts": {
            "healthy": 0,
            "at_risk": len(goals),
            "critical": 0,
            "unknown": 0,
        },
        "goals": goals,
        "evidence": [],
    }

    projected = project_goal_result_for_model(output)
    serialized = json.dumps(projected, sort_keys=True)

    assert [goal["goal_id"] for goal in projected["goals"]] == [
        f"goal-{index}" for index in range(80)
    ]
    assert all(len(goal["factors"]) == 12 for goal in projected["goals"])
    assert "window" in serialized
    assert all(
        factor["window"] == {"kind": "trailing_months", "months": 12}
        for goal in projected["goals"]
        for factor in goal["factors"]
    )
    # Unmaterialized raw numbers remain private; real value cells are tested below.
    assert "999999999.999999" not in serialized
    assert "primary_and_weakest_factors" not in serialized


def test_goal_special_state_is_literal_evidence_without_fake_infinity() -> None:
    from vestry.agents.quant.evidence import extract_goal_evidence

    observations = extract_goal_evidence(
        {
            "series": [
                {
                    "goal_id": "goal-1",
                    "title": "Survival",
                    "current_or_last_health": "healthy",
                    "weakest_factor_rule_id": "factor-1",
                    "point_count": 1,
                    "points": [
                        {
                            "period_end": "2026-08-07",
                            "captured_at": "2026-08-07T00:00:00Z",
                            "source_revision": "snapshot@1:survival",
                            "definition_revision_id": "revision-1",
                            "health": "healthy",
                            "completeness": "complete",
                            "availability": "partial",
                            "weakest_factor_rule_id": "factor-1",
                            "health_inputs": [
                                {
                                    "factor_rule_id": "factor-1",
                                    "metric_key": "survival_runway_months",
                                    "health": "healthy",
                                    "health_effect": "required",
                                    "availability": "partial",
                                    "is_partial": True,
                                    "source_record_key": "ledger-flow-1",
                                    "source_revision": "ledger-flow@1:abc",
                                }
                            ],
                            "factor_rules": [
                                {
                                    "id": "factor-1",
                                    "enabled": True,
                                    "metric_key": "survival_runway_months",
                                    "label": "Survival runway",
                                    "unit": "months",
                                    "window": {"kind": "calendar_month"},
                                    "direction": "at_least",
                                    "healthy_boundary": "12",
                                    "critical_boundary": "3",
                                }
                            ],
                            "factors": [
                                {
                                    "factor_rule_id": "factor-1",
                                    "health": "healthy",
                                    "observation": {
                                        "canonical_value": None,
                                        "special_state": "not_depleting",
                                        "window_start": "2026-08-01",
                                        "window_end": "2026-08-07",
                                        "measure": "runway_duration_months",
                                        "aggregation": (
                                            "closing_liquid_assets_over_"
                                            "average_monthly_net_burn"
                                        ),
                                        "availability": "partial",
                                        "source_record_key": "ledger-flow-1",
                                        "source_revision": "ledger-flow@1:abc",
                                        "scope_payload": {"ledger_id": "ledger-1"},
                                        "scope_fingerprint": "a" * 64,
                                        "evaluator_version": "goal-assessment@2",
                                        "period_state": "current_partial",
                                        "value_kind": "current_period_run_rate",
                                    },
                                }
                            ],
                        }
                    ],
                }
            ]
        }
    )

    special = next(
        item
        for item in observations
        if item.locator.endswith("observation.special_state")
    )
    assert special.literal is not None
    assert special.literal.lexical_value == "not_depleting"
    assert special.numeric_value is None
    assert "Infinity" not in special.display_value
    current_health = next(
        item
        for item in observations
        if item.locator == "series.0.current_or_last_health"
    )
    weakest = next(
        item
        for item in observations
        if item.locator == "series.0.weakest_factor_rule_id"
    )
    assert current_health.literal is not None
    assert current_health.literal.lexical_value == "healthy"
    assert current_health.source_revision is not None
    assert current_health.source_revision.startswith("goal-assessment-state@2:")
    assert current_health.metadata["producer_source_revision"] == (
        "snapshot@1:survival"
    )
    assert weakest.literal is not None
    assert weakest.literal.lexical_value == "factor-1"


def test_goal_series_keeps_hidden_weakest_factor_aggregate_provenance() -> None:
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.tool_evidence import MaterializedToolEvidence
    from vestry.orchestrator.tools.evidence import _attach_evidence
    from vestry.orchestrator.tools.model_projection import (
        project_goal_result_for_model,
    )

    observation_scope = scope_payload_with_fingerprint(
        {
            "scope_kind": "goal_factor_observation",
            "ledger_id": "ledger-1",
            "goal_id": "goal-1",
            "factor_rule_id": "factor-a",
            "period_end": "2026-08-07",
        }
    )
    payload = {
        "tool_name": "goal_health_series_read",
        "summary_text": "Read requested Goal factor history.",
        "availability": "available",
        "query_scope": {"arguments": {"factor_keys": ["savings_rate_percent"]}},
        "grain": "month",
        "series": [
            {
                "goal_id": "goal-1",
                "title": "Resilience",
                "priority": "high",
                "lifecycle_state": "active",
                "current_or_last_health": "critical",
                "weakest_factor_rule_id": "factor-b",
                "point_count": 1,
                "points": [
                    {
                        "period_start": "2026-08-01",
                        "period_end": "2026-08-07",
                        "definition_revision_id": "revision-1",
                        "source_revision": "goal-assessment@2:all-factors",
                        "captured_at": "2026-08-07T00:00:00Z",
                        "health": "critical",
                        "completeness": "partial",
                        "availability": "partial",
                        "weakest_factor_rule_id": "factor-b",
                        "health_inputs": [
                            {
                                "factor_rule_id": "factor-a",
                                "metric_key": "savings_rate_percent",
                                "health": "healthy",
                                "health_effect": "required",
                                "availability": "available",
                                "is_partial": False,
                                "source_record_key": "source-a",
                                "source_revision": "source-a@1",
                            },
                            {
                                "factor_rule_id": "factor-b",
                                "metric_key": "monthly_expense",
                                "health": "critical",
                                "health_effect": "required",
                                "availability": "partial",
                                "is_partial": True,
                                "source_record_key": "source-b",
                                "source_revision": "source-b@2",
                            },
                        ],
                        # factor_keys filters numeric detail to A. Aggregate state
                        # still reflects the complete ordered A+B input vector.
                        "factor_rules": [
                            {
                                "id": "factor-a",
                                "identity_key": (
                                    "savings_rate_percent:ledger:calendar_month:-"
                                ),
                                "metric_key": "savings_rate_percent",
                                "enabled": True,
                                "label": "Savings rate",
                                "unit": "percent",
                                "window": {"kind": "calendar_month"},
                                "presentation_role": "primary",
                                "health_effect": "required",
                                "direction": "at_least",
                                "healthy_boundary": "20",
                                "critical_boundary": "5",
                            }
                        ],
                        "factors": [
                            {
                                "factor_rule_id": "factor-a",
                                "metric_key": "savings_rate_percent",
                                "label": "Savings rate",
                                "health": "healthy",
                                "signed_gap": "5",
                                "normalized_margin": "0.333333333333333333",
                                "observation": {
                                    "canonical_value": "25",
                                    "window_start": "2026-08-01",
                                    "window_end": "2026-08-07",
                                    "availability": "available",
                                    "is_partial": False,
                                    "measure": "savings_rate_percent",
                                    "aggregation": ("ratio_of_average_monthly_flows"),
                                    "source_record_key": "source-a",
                                    "source_revision": "source-a@1",
                                    "scope_payload": canonical_scope_payload(
                                        observation_scope
                                    ),
                                    "scope_fingerprint": observation_scope[
                                        "scope_fingerprint"
                                    ],
                                    "evaluator_version": "goal-assessment@2",
                                    "period_state": "current_partial",
                                    "value_kind": "current_period_run_rate",
                                },
                            }
                        ],
                    }
                ],
            }
        ],
    }

    enriched = _attach_evidence("goal_health_series_read", payload)
    run = AttributionRun.open(run_id="run-goal", session_id="session-goal")
    drafts = tuple(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in enriched["evidence"]
    )
    handles = run.ingest_tool_result(
        call_id="call-goal",
        tool_name="goal_health_series_read",
        drafts=drafts,
    )
    snapshot = run.freeze()
    items = {item.evidence_id: item for item in snapshot.evidence}
    materialized = {
        **enriched,
        "evidence": [
            {
                **MaterializedToolEvidence(
                    model_ref=f"v{index}",
                    handle=handle,
                    item=items[handle.evidence_id],
                ).model_dump(mode="json"),
            }
            for index, handle in enumerate(handles, start=1)
        ],
    }
    projected = project_goal_result_for_model(materialized)

    hidden_health = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "series.0.points.0.health_inputs.1.health"
    )
    point_weakest = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "series.0.points.0.weakest_factor_rule_id"
    )
    assert hidden_health["literal"]["lexical_value"] == "critical"
    assert (
        point_weakest["metadata"]["ordered_health_inputs"][1]["factor_rule_id"]
        == "factor-b"
    )
    assert (
        "series.0.points.0.health_inputs.1.is_partial"
        in point_weakest["metadata"]["state_input_locators"]
    )

    series = projected["series"][0]
    assert "availability_counts" not in series["history_summary"]
    assert [
        factor["metric_key"] for factor in series["history_summary"]["factors"]
    ] == ["savings_rate_percent"]
    current_weakest = series["current_or_last"]["weakest_factor"]
    assert current_weakest["factor_rule_id"]["value_marker"] == value_anchor(
        current_weakest["factor_rule_id"]["ref"], "factor-b"
    )
    assert current_weakest["metric_key"]["value_marker"] == value_anchor(
        current_weakest["metric_key"]["ref"], "monthly_expense"
    )
    assert current_weakest["health"]["value_marker"] == value_anchor(
        current_weakest["health"]["ref"], "critical"
    )
    assert current_weakest["availability"]["value_marker"] == value_anchor(
        current_weakest["availability"]["ref"], "partial"
    )
    run_weakest = series["history_summary"]["health_runs"][0]["weakest_factor"]
    assert run_weakest["factor_rule_id"]["value_marker"] == value_anchor(
        run_weakest["factor_rule_id"]["ref"], "factor-b"
    )
    assert "monthly_expense" not in json.dumps(
        series["history_summary"]["factors"], sort_keys=True
    )


def test_goal_unavailable_observation_keeps_reason_literal_evidence() -> None:
    from vestry.agents.quant.evidence import extract_goal_evidence

    observations = extract_goal_evidence(
        {
            "series": [
                {
                    "goal_id": "goal-1",
                    "title": "Resilience",
                    "points": [
                        {
                            "period_end": "2026-08-07",
                            "definition_revision_id": "revision-1",
                            "health_inputs": [
                                {
                                    "factor_rule_id": "factor-1",
                                    "metric_key": "monthly_income",
                                    "health": "unknown",
                                    "health_effect": "required",
                                    "availability": "unavailable",
                                    "is_partial": False,
                                    "source_record_key": "ledger-flow-1",
                                    "source_revision": "ledger-flow@1:abc",
                                }
                            ],
                            "factor_rules": [
                                {
                                    "id": "factor-1",
                                    "metric_key": "monthly_income",
                                    "label": "Monthly income",
                                    "unit": "HKD",
                                    "direction": "at_least",
                                    "healthy_boundary": "10000",
                                    "critical_boundary": "5000",
                                }
                            ],
                            "factors": [
                                {
                                    "factor_rule_id": "factor-1",
                                    "health": "unknown",
                                    "observation": {
                                        "canonical_value": None,
                                        "window_start": "2026-08-01",
                                        "window_end": "2026-08-07",
                                        "availability": "unavailable",
                                        "unavailable_reason": (
                                            "cashflow_buckets_unavailable"
                                        ),
                                        "unavailable_details": {
                                            "missing_fx_rates": [
                                                {"from": "USD", "to": "HKD"}
                                            ],
                                            "basis_locator": "cashflow.monthly",
                                        },
                                        "measure": "cash_flow_amount",
                                        "aggregation": ("average_monthly_income"),
                                        "source_record_key": "ledger-flow-1",
                                        "source_revision": "ledger-flow@1:abc",
                                        "scope_payload": {"ledger_id": "ledger-1"},
                                        "scope_fingerprint": "a" * 64,
                                        "evaluator_version": "goal-assessment@2",
                                        "period_state": "current_partial",
                                        "value_kind": "current_period_run_rate",
                                        "captured_at": "2026-08-07T00:00:00Z",
                                    },
                                }
                            ],
                        }
                    ],
                }
            ]
        }
    )

    literals = {
        observation.locator: observation.literal.lexical_value
        for observation in observations
        if observation.literal is not None
    }
    assert (
        literals["series.0.points.0.factors.0.observation.availability"]
        == "unavailable"
    )
    assert (
        literals["series.0.points.0.factors.0.observation.unavailable_reason"]
        == "cashflow_buckets_unavailable"
    )
    reason = next(
        observation
        for observation in observations
        if observation.locator.endswith("observation.unavailable_reason")
    )
    assert reason.metadata["unavailable_details"] == {
        "missing_fx_rates": [{"from": "USD", "to": "HKD"}],
        "basis_locator": "cashflow.monthly",
    }


@pytest.mark.parametrize("include_balance", [False, True])
def test_goal_funding_evidence_uses_progress_producer_identity(include_balance) -> None:
    from vestry.agents.quant.evidence import extract_goal_evidence

    funding_scope = scope_payload_with_fingerprint(
        {
            "scope_kind": "goal_funding_progress",
            "ledger_id": "ledger-1",
            "goal_id": "goal-1",
            "definition_revision_id": "revision-1",
            "binding_revision": 7,
            "funding_account_id": "account-goal",
            "currency": "HKD",
            "as_of": "2026-08-07",
            "evaluator_version": "goal-funding-progress@1",
        }
    )
    funding = {
        "binding_revision": 7,
        "funding_mode": "existing",
        "funding_account": {
            "id": "account-goal",
            "name": "Emergency fund Goal",
            "currency_code": "HKD",
            "is_virtual": False,
            "current_balance": "31000",
        },
        "current_amount": "31000" if include_balance else "1000",
        "attributed_amount": "1000",
        "include_account_balance": include_balance,
        "status": "below_target",
        "source_breakdown": [],
        "availability": "available",
        "as_of": "2026-08-07",
        "captured_at": "2026-08-07T01:02:03Z",
        "source_record_key": ("goal-funding-progress:goal-1:7:2026-08-07"),
        "source_revision": "funding-progress@1:content-bound-revision",
        "scope_payload": canonical_scope_payload(funding_scope),
        "scope_fingerprint": funding_scope["scope_fingerprint"],
        "evaluator_version": "goal-funding-progress@1",
    }
    goal = {
        "id": "goal-1",
        "lifecycle_state": "active",
        "definition": {
            "id": "revision-1",
            "title": "Emergency fund",
            "priority": "high",
            "effective_from": "2026-08-01",
            "factors": [],
            "funding_plan": {
                "currency": "HKD",
                "target_amount": "10000",
            },
        },
        "assessment": None,
        "funding": funding,
    }

    observations = extract_goal_evidence({"goal": goal})
    current = next(
        observation
        for observation in observations
        if observation.locator == "goal.funding.current_amount"
    )
    status = next(
        observation
        for observation in observations
        if observation.locator == "goal.funding.status"
    )
    funding_mode = next(
        observation
        for observation in observations
        if observation.locator == "goal.funding.funding_mode"
    )
    account_name = next(
        observation
        for observation in observations
        if observation.locator == "goal.funding.funding_account.name"
    )
    account_is_virtual = next(
        observation
        for observation in observations
        if observation.locator == "goal.funding.funding_account.is_virtual"
    )

    # An individually cited amount still carries the complete authoritative
    # funding basis, so selecting an account balance cannot shed attribution.
    assert current.metadata["goal_context"]["funding"] == funding
    assert (
        status.metadata["goal_context"]["funding"]["include_account_balance"]
        is include_balance
    )
    assert status.metadata["goal_context"]["funding"]["attributed_amount"] == "1000"
    assert status.metadata["goal_context"]["factors"] == []
    assert current.source_revision == "funding-progress@1:content-bound-revision"
    assert current.source_revision != str(funding["binding_revision"])
    assert current.metadata["source_record_key"] == funding["source_record_key"]
    assert current.metadata["scope_payload"] == canonical_scope_payload(funding_scope)
    assert current.metadata["scope_fingerprint"] == funding_scope["scope_fingerprint"]
    assert current.captured_at == "2026-08-07T01:02:03Z"
    assert status.literal is not None
    assert status.literal.lexical_value == "below_target"
    assert status.source_revision == current.source_revision
    assert funding_mode.literal is not None
    assert funding_mode.literal.lexical_value == "existing"
    assert account_name.literal is not None
    assert account_name.literal.lexical_value == "Emergency fund Goal"
    assert account_name.metadata["source_record_key"] == "account-goal"
    assert account_is_virtual.literal is not None
    assert account_is_virtual.literal.lexical_value == "false"
    assert account_is_virtual.metadata["source_record_key"] == "account-goal"

    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.orchestrator.tools.evidence import _attach_evidence

    query_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "tool_name": "goal_definition_read",
            "as_of": "2026-08-07",
        }
    )
    attached = _attach_evidence(
        "goal_definition_read",
        {"query_scope": query_scope, "goal": goal},
    )
    drafts = tuple(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    )
    run = AttributionRun.open(
        run_id="run-goal-funding-proof",
        session_id="session-goal-funding-proof",
    )
    handles = run.ingest_tool_result(
        call_id="call-goal-funding-proof",
        tool_name="goal_definition_read",
        drafts=drafts,
    )
    handles_by_locator = {
        draft.locator: handle for draft, handle in zip(drafts, handles, strict=True)
    }
    funding_target = handles_by_locator["goal.definition.funding_plan.target_amount"]
    current_savings = handles_by_locator["goal.funding.current_amount"]
    funding_account_name = handles_by_locator["goal.funding.funding_account.name"]
    funding_account_virtual = handles_by_locator[
        "goal.funding.funding_account.is_virtual"
    ]
    authored_value_1 = value_anchor(funding_target.alias, funding_target.display_value)
    authored_value_2 = value_anchor(
        current_savings.alias, current_savings.display_value
    )
    authored_value_3 = value_anchor(
        funding_account_name.alias, funding_account_name.display_value
    )
    authored_value_4 = value_anchor(
        funding_account_virtual.alias, funding_account_virtual.display_value
    )
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"The funding target is {authored_value_1}, "
            f"with current savings of {authored_value_2} in "
            f"{authored_value_3} (virtual: "
            f"{authored_value_4})."
        ),
        evidence=run.freeze(),
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="run-goal-funding-proof",
        user_id="user-goal-funding-proof",
        session_id="session-goal-funding-proof",
        run_id="run-goal-funding-proof",
        call_id="call-goal-funding-proof",
        tool_name="goal_definition_read",
        arguments={"goal_id": "goal-1"},
        payload=attached,
        ledger_id="ledger-1",
    )

    verification = verify_answer_snapshot(
        answer,
        interaction_id="run-goal-funding-proof",
        source_snapshots=(proof,),
    )

    assert verification.status == "passed", [
        (item.evidence_id, item.reason_codes) for item in verification.evidence
    ]

    from tests.test_tool_result_projection import _materialize_model_evidence
    from vestry.orchestrator.tools.model_projection import project_goal_result_for_model

    projected = project_goal_result_for_model(
        _materialize_model_evidence(
            tool_name="goal_definition_read",
            output=attached,
        )
    )["goal"]["funding"]
    assert projected["include_account_balance"]["value_marker"] == value_anchor(
        projected["include_account_balance"]["ref"], str(include_balance).lower()
    )
    amounts = projected["evidence"]
    for name, locator, expected in (
        (
            "current",
            "goal.funding.current_amount",
            "31000" if include_balance else "1000",
        ),
        ("attributed_contributions", "goal.funding.attributed_amount", "1000"),
        (
            "account_total_balance",
            "goal.funding.funding_account.current_balance",
            "31000",
        ),
    ):
        draft = next(draft for draft in drafts if draft.locator == locator)
        assert draft.quantity is not None
        assert draft.quantity.decimal_value == Decimal(expected)
        assert amounts[name]["value_marker"] == value_anchor(
            amounts[name]["ref"], draft.display_value
        )
        assert "formula_value" not in amounts[name]
        assert "decimal_value" not in amounts[name]
    assert amounts["current"]["ref"] != amounts["account_total_balance"]["ref"]


def test_goal_gap_revision_binds_observation_and_definition_revisions() -> None:
    from vestry.agents.quant.evidence import extract_goal_evidence

    def gap_revision(
        *,
        definition_revision_id: str,
        healthy_boundary: str,
        signed_gap: str,
    ) -> str:
        observations = extract_goal_evidence(
            {
                "series": [
                    {
                        "goal_id": "goal-1",
                        "title": "Resilience",
                        "points": [
                            {
                                "period_end": "2026-08-07",
                                "definition_revision_id": definition_revision_id,
                                "health_inputs": [
                                    {
                                        "factor_rule_id": "factor-1",
                                        "metric_key": "savings_rate_percent",
                                        "health": "at_risk",
                                        "health_effect": "required",
                                        "availability": "available",
                                        "is_partial": False,
                                        "source_record_key": "ledger-flow-1",
                                        "source_revision": "ledger-flow@1:same",
                                    }
                                ],
                                "factor_rules": [
                                    {
                                        "id": "factor-1",
                                        "metric_key": "savings_rate_percent",
                                        "label": "Savings rate",
                                        "unit": "percent",
                                        "direction": "at_least",
                                        "healthy_boundary": healthy_boundary,
                                        "critical_boundary": "5",
                                    }
                                ],
                                "factors": [
                                    {
                                        "factor_rule_id": "factor-1",
                                        "health": "at_risk",
                                        "signed_gap": signed_gap,
                                        "observation": {
                                            "canonical_value": "18",
                                            "window_start": "2026-08-01",
                                            "window_end": "2026-08-07",
                                            "availability": "available",
                                            "measure": "savings_rate_percent",
                                            "aggregation": (
                                                "ratio_of_average_monthly_flows"
                                            ),
                                            "source_record_key": "ledger-flow-1",
                                            "source_revision": "ledger-flow@1:same",
                                            "scope_payload": {"ledger_id": "ledger-1"},
                                            "scope_fingerprint": "a" * 64,
                                            "evaluator_version": ("goal-assessment@2"),
                                            "period_state": "closed",
                                            "value_kind": "closed_period_actual",
                                        },
                                    }
                                ],
                            }
                        ],
                    }
                ]
            }
        )
        gap = next(
            observation
            for observation in observations
            if observation.locator.endswith(".signed_gap")
        )
        assert gap.metadata["producer_source_revision"] == ("ledger-flow@1:same")
        return str(gap.source_revision)

    first = gap_revision(
        definition_revision_id="revision-1",
        healthy_boundary="20",
        signed_gap="-2",
    )
    second = gap_revision(
        definition_revision_id="revision-2",
        healthy_boundary="25",
        signed_gap="-7",
    )

    assert first != second


def test_goal_percent_evidence_rounds_numeric_values_to_two_decimal_places() -> None:
    from vestry.agents.quant.evidence import extract_goal_evidence

    observations = extract_goal_evidence(
        {
            "goal": {
                "id": "goal-1",
                "definition": {
                    "id": "revision-1",
                    "title": "2030 net worth",
                    "effective_from": "2026-08-01",
                    "factors": [
                        {
                            "id": "factor-1",
                            "metric_key": "savings_rate_percent",
                            "label": "Savings rate",
                            "unit": "percent",
                            "direction": "at_least",
                            "healthy_boundary": "15.000000",
                            "critical_boundary": "-10",
                        }
                    ],
                },
                "assessment": {
                    "assessed_at": "2026-08-15T00:00:00Z",
                    "data_as_of": "2026-08-15",
                    "health": "critical",
                    "completeness": "complete",
                    "availability": "available",
                    "weakest_factor_rule_id": "factor-1",
                    "evaluator_version": "goal-assessment@2",
                    "scope_payload": {"ledger_id": "ledger-1"},
                    "scope_fingerprint": "a" * 64,
                    "health_inputs": [
                        {
                            "factor_rule_id": "factor-1",
                            "metric_key": "savings_rate_percent",
                            "health": "critical",
                            "health_effect": "required",
                            "availability": "available",
                            "is_partial": False,
                            "source_record_key": "ledger-flow-1",
                            "source_revision": "ledger-flow@1:same",
                        }
                    ],
                    "factors": [
                        {
                            "factor_rule_id": "factor-1",
                            "health": "critical",
                            "signed_gap": "-18.910945321583281979982818125",
                            "observation": {
                                "canonical_value": "-3.910945321583281979982818125",
                                "window_start": "2026-02-15",
                                "window_end": "2026-08-15",
                                "availability": "available",
                                "measure": "savings_rate_percent",
                                "aggregation": "ratio_of_average_monthly_flows",
                                "source_record_key": "ledger-flow-1",
                                "source_revision": "ledger-flow@1:same",
                                "scope_payload": {"ledger_id": "ledger-1"},
                                "scope_fingerprint": "b" * 64,
                                "evaluator_version": "goal-assessment@2",
                                "period_state": "closed",
                                "value_kind": "closed_period_actual",
                                "captured_at": "2026-08-15T00:00:00Z",
                            },
                        }
                    ],
                },
            }
        }
    )

    by_locator = {observation.locator: observation for observation in observations}

    actual = by_locator["goal.assessment.factors.0.observation.canonical_value"]
    healthy_boundary = by_locator["goal.definition.factors.0.healthy_boundary"]
    signed_gap = by_locator["goal.assessment.factors.0.signed_gap"]

    assert actual.numeric_value == Decimal("-3.910945321583281979982818125")
    assert actual.display_value == "-3.91%"
    assert healthy_boundary.display_value == "15.00%"
    assert healthy_boundary.semantic_role == "goal_threshold"
    assert actual.semantic_role == "observation"
    assert signed_gap.display_value == "-18.91 pp"
    assert signed_gap.unit == "percentage_point"
    from vestry.attribution.references import model_evidence_cell
    from vestry.attribution.tool_evidence import observation_to_evidence

    actual_cell = model_evidence_cell(
        "v1",
        observation_to_evidence(actual, source_revision="test").model_dump(mode="json"),
    )
    assert actual_cell["temporal_scope"] == "2026-02-15/2026-08-15"


@pytest.mark.parametrize(
    "legacy_field",
    ["status", "current_status", "health_score", "points"],
)
def test_goal_tool_contract_rejects_legacy_top_level_fields(
    legacy_field: str,
) -> None:
    from vestry.application.services.goal_tool_contract import (
        validate_goal_tool_result,
    )

    query_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "tool_name": "goal_portfolio_read",
            "as_of": "2026-08-07",
            "timezone": "Asia/Shanghai",
            "reporting_currency": "HKD",
            "goal_id": None,
            "goal_ids": None,
            "start_date": None,
            "end_date": None,
            "arguments": {"lifecycle_states": ["active", "paused"]},
        }
    )
    payload = {
        "tool_name": "goal_portfolio_read",
        "availability": "available",
        "query_scope": query_scope,
        "summary_text": "Read no Goals.",
        "goals": [],
        "total": 0,
        "health_goal_total": 0,
        "health_counts": {
            "healthy": 0,
            "at_risk": 0,
            "critical": 0,
            "unknown": 0,
        },
        "as_of": "2026-08-07",
        "freshness": {
            "status": "fresh",
            "as_of": "2026-08-07",
            "captured_at": "2026-08-07T00:00:00Z",
            "evaluator_version": "goal-assessment@2",
        },
        legacy_field: [] if legacy_field == "points" else "legacy",
    }

    with pytest.raises(ValueError):
        validate_goal_tool_result("goal_portfolio_read", payload)


def test_goal_definition_contract_rejects_unrelated_goal_identity() -> None:
    from vestry.application.services.goal_tool_contract import (
        make_goal_query_scope,
        validate_goal_tool_arguments,
        validate_goal_tool_result,
    )

    query_scope = make_goal_query_scope(
        ledger_id="ledger-1",
        tool_name="goal_definition_read",
        as_of="2026-08-07",
        timezone="Asia/Shanghai",
        reporting_currency="HKD",
        goal_id="goal-1",
        arguments=validate_goal_tool_arguments(
            "goal_definition_read",
            {"goal_id": "goal-1"},
        ),
    )
    payload = {
        "tool_name": "goal_definition_read",
        "availability": "available",
        "query_scope": query_scope,
        "summary_text": "Read one Goal.",
        "goal": _funding_only_goal(goal_id="goal-2", lifecycle_state="active"),
        "found": True,
    }

    with pytest.raises(ValueError, match="identity differs"):
        validate_goal_tool_result("goal_definition_read", payload)


def test_goal_portfolio_contract_rejects_lifecycle_outside_query() -> None:
    from vestry.application.services.goal_tool_contract import (
        make_goal_query_scope,
        validate_goal_tool_arguments,
        validate_goal_tool_result,
    )

    query_scope = make_goal_query_scope(
        ledger_id="ledger-1",
        tool_name="goal_portfolio_read",
        as_of="2026-08-07",
        timezone="Asia/Shanghai",
        reporting_currency="HKD",
        arguments=validate_goal_tool_arguments(
            "goal_portfolio_read",
            {"lifecycle_states": ["active", "paused"]},
        ),
    )
    payload = {
        "tool_name": "goal_portfolio_read",
        "availability": "available",
        "query_scope": query_scope,
        "summary_text": "Read one Goal.",
        "goals": [_funding_only_goal(goal_id="goal-1", lifecycle_state="draft")],
        "total": 1,
        "health_goal_total": 0,
        "health_counts": {
            "healthy": 0,
            "at_risk": 0,
            "critical": 0,
            "unknown": 0,
        },
        "as_of": "2026-08-07",
        "freshness": {
            "status": "fresh",
            "as_of": "2026-08-07",
            "captured_at": "2026-08-07T00:00:00Z",
            "evaluator_version": "goal-assessment@2",
        },
    }

    with pytest.raises(ValueError, match="lifecycle states outside"):
        validate_goal_tool_result("goal_portfolio_read", payload)


@pytest.mark.parametrize("mismatch", ["health_total", "health_counts"])
def test_goal_portfolio_contract_rejects_inconsistent_health_aggregates(
    mismatch: str,
) -> None:
    from vestry.application.services.goal_tool_contract import (
        make_goal_query_scope,
        validate_goal_tool_arguments,
        validate_goal_tool_result,
    )

    query_scope = make_goal_query_scope(
        ledger_id="ledger-1",
        tool_name="goal_portfolio_read",
        as_of="2026-08-07",
        timezone="Asia/Shanghai",
        reporting_currency="HKD",
        arguments=validate_goal_tool_arguments(
            "goal_portfolio_read",
            {"lifecycle_states": ["active", "paused"]},
        ),
    )
    health_counts = {
        "healthy": 0,
        "at_risk": 0,
        "critical": 0,
        "unknown": 0,
    }
    health_total = 0
    if mismatch == "health_total":
        health_total = 1
    else:
        health_counts["healthy"] = 1
    payload = {
        "tool_name": "goal_portfolio_read",
        "availability": "available",
        "query_scope": query_scope,
        "summary_text": "Read one Goal.",
        "goals": [_funding_only_goal(goal_id="goal-1", lifecycle_state="active")],
        "total": 1,
        "health_goal_total": health_total,
        "health_counts": health_counts,
        "as_of": "2026-08-07",
        "freshness": {
            "status": "fresh",
            "as_of": "2026-08-07",
            "captured_at": "2026-08-07T00:00:00Z",
            "evaluator_version": "goal-assessment@2",
        },
    }

    with pytest.raises(ValueError, match=r"health (total|counts)"):
        validate_goal_tool_result("goal_portfolio_read", payload)


def test_goal_health_series_contract_rejects_unrelated_producer_scope() -> None:
    from vestry.application.services.goal_tool_contract import (
        validate_goal_tool_result,
    )

    query_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "tool_name": "goal_health_series_read",
            "as_of": "2026-08-07",
            "timezone": "Asia/Shanghai",
            "reporting_currency": "HKD",
            "goal_id": None,
            "goal_ids": ["goal-1"],
            "start_date": "2026-07-01",
            "end_date": "2026-08-07",
            "arguments": {
                "goal_ids": ["goal-1"],
                "factor_keys": ["monthly_income"],
                "start_date": "2026-07-01",
                "end_date": "2026-08-07",
                "include_partial": True,
            },
        }
    )
    producer_scope = scope_payload_with_fingerprint(
        {
            "scope_kind": "goal_health_series_batch",
            "ledger_id": "ledger-1",
            "timezone": "UTC",
            "reporting_currency": "USD",
            "goal_ids": ["goal-1"],
            "factor_keys": ["monthly_income"],
            "start_date": "2026-07-01",
            "end_date": "2026-08-07",
            "as_of": "2026-08-07",
            "include_partial": True,
            "grain": "month",
            "evaluator_version": "goal-assessment@2",
        }
    )
    payload = {
        "tool_name": "goal_health_series_read",
        "availability": "unavailable",
        "query_scope": query_scope,
        "summary_text": "Read Goal health history.",
        "series": [
            {
                "goal_id": "goal-1",
                "title": "Resilience",
                "lifecycle_state": "active",
                "priority": "high",
                "current_or_last_health": None,
                "weakest_factor_rule_id": None,
                "point_count": 0,
                "points": [],
            }
        ],
        "grain": "month",
        "scope_payload": canonical_scope_payload(producer_scope),
        "scope_fingerprint": producer_scope["scope_fingerprint"],
        "as_of": "2026-08-07",
        "freshness": {
            "status": "fresh",
            "as_of": "2026-08-07",
            "captured_at": "2026-08-07T00:00:00Z",
            "evaluator_version": "goal-assessment@2",
        },
    }

    with pytest.raises(ValueError, match="producer scope differs"):
        validate_goal_tool_result("goal_health_series_read", payload)


def test_goal_series_model_projection_is_compact_and_reference_only() -> None:
    from vestry.orchestrator.tools.model_projection import (
        project_goal_result_for_model,
    )

    start = date(2021, 9, 1)
    points = []
    for index in range(60):
        period_start = start + timedelta(days=index * 30)
        points.append(
            {
                "period_start": period_start.isoformat(),
                "period_end": (period_start + timedelta(days=29)).isoformat(),
                "definition_revision_id": "revision-1",
                "period_state": "closed",
                "availability": "available",
                "health": "healthy" if index < 30 else "at_risk",
                "factor_rules": [
                    {
                        "id": "factor-1",
                        "identity_key": (
                            "savings_rate_percent:ledger:calendar_month:-"
                        ),
                        "enabled": True,
                        "metric_key": "savings_rate_percent",
                        "label": "Savings rate",
                        "window": {"kind": "calendar_month"},
                        "presentation_role": "primary",
                        "health_effect": "required",
                        "direction": "at_least",
                        "healthy_boundary": "20",
                        "critical_boundary": "5",
                    }
                ],
                "factors": [
                    {
                        "factor_rule_id": "factor-1",
                        "health": "healthy" if index < 30 else "at_risk",
                        "observation": {
                            "canonical_value": "999999.123456789",
                            "availability": "available",
                            "period_state": "closed",
                            "value_kind": "closed_period_actual",
                        },
                    }
                ],
            }
        )
    output = {
        "tool_name": "goal_health_series_read",
        "summary_text": "Read a long Goal history.",
        "availability": "available",
        "query_scope": {"arguments": {"factor_keys": ["savings_rate_percent"]}},
        "grain": "month",
        "series": [
            {
                "goal_id": "goal-1",
                "title": "Resilience",
                "priority": "high",
                "lifecycle_state": "active",
                "current_or_last_health": "at_risk",
                "weakest_factor_rule_id": "factor-1",
                "grain": "month",
                "point_count": 60,
                "points": points,
            }
        ],
        "evidence": [
            {
                "model_ref": "v1",
                "handle": {"display_value": "at_risk"},
                "item": {
                    "display_value": "at_risk",
                    "kind": "fact",
                    "label": "Current Goal health",
                    "locator": "series.0.current_or_last_health",
                    "literal": {"datatype": "string", "lexical_value": "at_risk"},
                },
            },
            {
                "model_ref": "v2",
                "handle": {"display_value": "factor-1"},
                "item": {
                    "display_value": "factor-1",
                    "kind": "fact",
                    "label": "Current weakest factor",
                    "locator": "series.0.weakest_factor_rule_id",
                    "literal": {"datatype": "string", "lexical_value": "factor-1"},
                },
            },
            {
                "model_ref": "v3",
                "handle": {"display_value": "60 periods"},
                "item": {
                    "display_value": "60 periods",
                    "kind": "metric",
                    "label": "Goal history point count",
                    "locator": "series.0.point_count",
                    "quantity": {
                        "decimal_value": "60",
                        "dimension": "count",
                        "canonical_unit": "count",
                    },
                },
            },
        ],
    }

    projected = project_goal_result_for_model(output)
    serialized = json.dumps(projected, sort_keys=True)
    summary = projected["series"][0]["history_summary"]
    assert summary["point_count"]["value_marker"] == "[60 periods](value:v3)"
    assert len(summary["health_runs"]) == 2
    assert len(summary["factors"]) == 1
    assert len(summary["factors"][0]["threshold_revision_steps"]) == 1
    current = projected["series"][0]["current_or_last"]
    assert current["health"]["value_marker"] == value_anchor("v1", "at_risk")
    assert current["weakest_factor_rule_id"]["value_marker"] == value_anchor(
        current["weakest_factor_rule_id"]["ref"], "factor-1"
    )
    assert "999999.123456789" not in serialized
    assert '"points"' not in serialized
    assert len(serialized) < 12_000


def test_goal_series_projection_keeps_same_metric_windows_distinct() -> None:
    from vestry.orchestrator.tools.model_projection import (
        project_goal_result_for_model,
    )

    calendar_identity = "monthly_expense:ledger:calendar_month:-"
    trailing_identity = "monthly_expense:ledger:trailing_months:3"
    rules = [
        {
            "id": "calendar-rule",
            "identity_key": calendar_identity,
            "metric_key": "monthly_expense",
            "enabled": True,
            "label": "Monthly expense",
            "window": {"kind": "calendar_month"},
            "presentation_role": "primary",
            "health_effect": "required",
            "direction": "at_most",
            "healthy_boundary": "1000",
            "critical_boundary": "2000",
        },
        {
            "id": "trailing-rule",
            "identity_key": trailing_identity,
            "metric_key": "monthly_expense",
            "enabled": True,
            "label": "Trailing expense",
            "window": {"kind": "trailing_months", "months": 3},
            "presentation_role": "supporting",
            "health_effect": "informational",
            "direction": "at_most",
            "healthy_boundary": "1200",
            "critical_boundary": "2200",
        },
    ]
    output = {
        "tool_name": "goal_health_series_read",
        "summary_text": "Read Goal history.",
        "availability": "available",
        "query_scope": {"arguments": {"factor_keys": ["monthly_expense"]}},
        "grain": "month",
        "series": [
            {
                "goal_id": "goal-1",
                "title": "Expense resilience",
                "priority": "high",
                "lifecycle_state": "active",
                "current_or_last_health": "at_risk",
                "weakest_factor_rule_id": "calendar-rule",
                "grain": "month",
                "point_count": 1,
                "points": [
                    {
                        "period_start": "2026-07-01",
                        "period_end": "2026-07-31",
                        "definition_revision_id": "revision-1",
                        "period_state": "closed",
                        "availability": "available",
                        "health": "at_risk",
                        "factor_rules": rules,
                        "factors": [
                            {
                                "factor_rule_id": rule["id"],
                                "health": "at_risk" if index == 0 else "healthy",
                                "observation": {
                                    "canonical_value": str(1500 - index * 100),
                                    "availability": "available",
                                    "period_state": "closed",
                                    "value_kind": "closed_period_actual",
                                },
                            }
                            for index, rule in enumerate(rules)
                        ],
                    }
                ],
            }
        ],
    }

    projected = project_goal_result_for_model(output)
    summaries = projected["series"][0]["history_summary"]["factors"]

    assert [summary["identity_key"] for summary in summaries] == [
        calendar_identity,
        trailing_identity,
    ]
    assert [summary["metric_key"] for summary in summaries] == [
        "monthly_expense",
        "monthly_expense",
    ]
    assert all(summary["latest"] is not None for summary in summaries)


def test_goal_series_threshold_step_uses_definition_effective_date() -> None:
    from vestry.orchestrator.tools.model_projection import (
        project_goal_result_for_model,
    )

    output = {
        "tool_name": "goal_health_series_read",
        "summary_text": "Read Goal history.",
        "availability": "available",
        "query_scope": {"arguments": {"factor_keys": ["monthly_expense"]}},
        "grain": "month",
        "series": [
            {
                "goal_id": "goal-1",
                "title": "Expense resilience",
                "priority": "high",
                "lifecycle_state": "active",
                "points": [
                    {
                        # A trailing window begins before the revision. It must
                        # never become the boundary's effective date.
                        "period_start": "2025-09-01",
                        "period_end": "2026-08-31",
                        "definition_revision_id": "revision-2",
                        "definition_effective_from": "2026-08-01",
                        "period_state": "closed",
                        "availability": "available",
                        "health": "healthy",
                        "completeness": "complete",
                        "health_inputs": [],
                        "factor_rules": [
                            {
                                "id": "factor-1",
                                "identity_key": (
                                    "monthly_expense:ledger:trailing_months:12"
                                ),
                                "metric_key": "monthly_expense",
                                "enabled": True,
                                "label": "Trailing expense",
                                "window": {
                                    "kind": "trailing_months",
                                    "months": 12,
                                },
                                "presentation_role": "primary",
                                "health_effect": "required",
                                "direction": "at_most",
                                "healthy_boundary": "1000",
                                "critical_boundary": "2000",
                            }
                        ],
                        "factors": [],
                    }
                ],
            }
        ],
        "evidence": [
            {
                "model_ref": "v1",
                "handle": {"display_value": "2026-08-01"},
                "item": {
                    "display_value": "2026-08-01",
                    "kind": "fact",
                    "label": "Definition effective date",
                    "locator": ("series.0.points.0.definition_effective_from"),
                    "literal": {
                        "lexical_value": "2026-08-01",
                        "datatype": "date",
                    },
                },
            }
        ],
    }

    projected = project_goal_result_for_model(output)
    step = projected["series"][0]["history_summary"]["factors"][0][
        "threshold_revision_steps"
    ][0]

    assert step["effective_period"]["value_marker"] == value_anchor(
        step["effective_period"]["ref"], "2026-08-01"
    )
    assert step["effective_period"]["ref"] == "v1"
    assert "2025-09-01" not in json.dumps(step, sort_keys=True)


@pytest.mark.asyncio
async def test_goal_read_context_resolves_owner_per_call(monkeypatch):
    from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
    from vestry.ledger.repositories.goal import LedgerGoalRepository
    from vestry.ledger.tenancy import ledger_owner_scope

    async def ledger_id(self):
        return f"ledger-for-{self._owner_user_id}"

    async def currency(_self):
        return "HKD"

    monkeypatch.setattr(LedgerGoalRepository, "resolved_ledger_id", ledger_id)
    monkeypatch.setattr(LedgerAnalyticsRepository, "get_reporting_currency", currency)
    for owner in ("user-a", "user-b"):
        with ledger_owner_scope(owner):
            service, ledger, _ = await goal_handlers._build_goal_read_context(
                CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
            )
        assert ledger == f"ledger-for-{owner}"
        assert service._goals._owner_user_id == owner
        assert service._analytics._owner_user_id == owner
