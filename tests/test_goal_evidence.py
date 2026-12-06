from __future__ import annotations

import json
from decimal import Decimal

import pytest

from tests.support.vql_reads import attach_relation_evidence, evidence_cells
from vestry.attribution.anchors import value_anchor
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.scope import (
    canonical_scope_payload,
    scope_payload_with_fingerprint,
)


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


@pytest.mark.parametrize(
    ("payload", "expected_locator"),
    (
        (
            {"availability": "available", "goals": [], "total": 0},
            "total",
        ),
        (
            {"availability": "available", "found": False, "goal": None},
            "found",
        ),
        (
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
    payload: dict,
    expected_locator: str,
) -> None:
    output = attach_relation_evidence("goal", payload)

    assert output.get("error") is not True
    assert expected_locator in [item["locator"] for item in output["evidence"]]


@pytest.mark.parametrize(
    "value_kind", ["current_period_actual", "current_period_run_rate"]
)
def test_goal_evidence_preserves_producer_identity_and_executable_margins(
    value_kind,
) -> None:
    query_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "relation": "goal",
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
        "relation": "goal",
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

    enriched = attach_relation_evidence("goal", payload)
    actual = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "goals.0.assessment.factors.0.observation.canonical_value"
    )
    assert actual["metadata"]["period_is_partial"] is True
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
        tool_name="goal.default",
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
        tool_name="goal.default",
        arguments={},
        payload=enriched,
        ledger_id="ledger-1",
    )

    verification = verify_answer_snapshot(
        answer,
        interaction_id="run-goal-proof",
        source_snapshots=(proof,),
    )

    assert verification.status == "passed", verification.model_dump_json(indent=2)
    assert {item.status for item in verification.evidence} == {"passed"}


def test_goal_special_state_is_literal_evidence_without_fake_infinity() -> None:
    from vestry.financial.evidence import extract_goal_evidence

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
        "relation": "goal",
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

    enriched = attach_relation_evidence("goal", payload, view="health")
    run = AttributionRun.open(run_id="run-goal", session_id="session-goal")
    drafts = tuple(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in enriched["evidence"]
    )
    run.ingest_tool_result(
        call_id="call-goal",
        tool_name="goal.health",
        drafts=drafts,
    )
    snapshot = run.freeze()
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

    cells = evidence_cells(snapshot)
    weakest = cells["series.0.points.0.weakest_factor_rule_id"]
    assert weakest["value_marker"] == value_anchor(weakest["ref"], "factor-b")
    assert (
        ModelEvidenceReferenceIndex.from_snapshot(snapshot)
        .evidence_for_reference(weakest["ref"])
        .locator
        == "series.0.points.0.weakest_factor_rule_id"
    )
    for field, value in (
        ("metric_key", "monthly_expense"),
        ("health", "critical"),
        ("availability", "partial"),
    ):
        cell = cells[f"series.0.points.0.health_inputs.1.{field}"]
        assert cell["value_marker"] == value_anchor(cell["ref"], value)


def test_goal_unavailable_observation_keeps_reason_literal_evidence() -> None:
    from vestry.financial.evidence import extract_goal_evidence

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
    from vestry.financial.evidence import extract_goal_evidence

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
    from vestry.vql.field_context import ScopeProjector, observation_context

    code_context = observation_context(
        current.model_dump(mode="json"), {}, ScopeProjector({}), origin=None
    )
    assert code_context["include_account_balance"] is include_balance
    assert code_context["funding_mode"] == "existing"
    selected_amount = (
        "funding_account.current_balance" if include_balance else "attributed_amount"
    )
    assert selected_amount in code_context["definition"]
    assert current.source == "ledger"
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

    query_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "relation": "goal",
            "as_of": "2026-08-07",
        }
    )
    attached = attach_relation_evidence(
        "goal",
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
        tool_name="goal.default",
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
    binding_revision = handles_by_locator["goal.funding.binding_revision"]
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"The funding target is {authored_value_1}, "
            f"with current savings of {authored_value_2} in "
            f"{authored_value_3} (virtual: "
            f"{authored_value_4}), binding revision "
            f"{value_anchor(binding_revision.alias)}."
        ),
        evidence=run.freeze(),
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="run-goal-funding-proof",
        user_id="user-goal-funding-proof",
        session_id="session-goal-funding-proof",
        run_id="run-goal-funding-proof",
        call_id="call-goal-funding-proof",
        tool_name="goal.default",
        arguments={"goal_id": "goal-1"},
        payload=attached,
        ledger_id="ledger-1",
    )

    verification = verify_answer_snapshot(
        answer,
        interaction_id="run-goal-funding-proof",
        source_snapshots=(proof,),
    )

    assert verification.status == "passed", verification.model_dump_json(indent=2)

    cells = evidence_cells(run.freeze())
    flag = cells["goal.funding.include_account_balance"]
    assert flag["value_marker"] == value_anchor(
        flag["ref"], str(include_balance).lower()
    )
    for _name, locator, expected in (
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
        cell = cells[locator]
        assert (
            ModelEvidenceReferenceIndex.from_snapshot(run.freeze())
            .evidence_for_reference(cell["ref"])
            .locator
            == locator
        )
        assert "formula_value" not in cell
        assert "decimal_value" not in cell
    assert (
        cells["goal.funding.current_amount"]["ref"]
        != cells["goal.funding.funding_account.current_balance"]["ref"]
    )


def test_goal_gap_revision_binds_observation_and_definition_revisions() -> None:
    from vestry.financial.evidence import extract_goal_evidence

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
    from vestry.financial.evidence import extract_goal_evidence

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
