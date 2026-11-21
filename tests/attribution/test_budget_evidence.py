from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.application.services.ledger_evidence import (
    extract_budget_plan_definition_evidence,
    extract_budget_plan_evidence,
)
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import observations_to_evidence
from vestry.ledger.budget_forecast import FORECAST_OUTPUT_UNITS, budget_scope_forecast


@pytest.mark.parametrize(
    "collection,key,identity",
    [("categories", "category_name", "category_id"), ("tags", "tag", "tag")],
)
def test_each_budget_scope_keeps_the_calculator_units_and_input_closure(
    collection, key, identity
):
    pace = budget_scope_forecast(
        period_start=date(2026, 7, 1),
        period_end=date(2026, 7, 31),
        as_of_date=date(2026, 7, 20),
        currency="HKD",
        allocated=Decimal("1000"),
        components=[
            {
                "daily_spend": [Decimal("0")] * 19 + [Decimal("50")],
                "daily_recurring_spend": [Decimal(0)] * 20,
                "history": [],
                "commitments": [],
            }
        ],
    )
    payload = _payload([])
    payload[collection] = [{identity: "scope", key: "scope", "forecast": pace}]
    observations = extract_budget_plan_evidence(payload)
    prefix = f"/budget-plan/2026-07/{collection}/scope/forecast/"
    fields = {
        o.locator.removeprefix(prefix): o
        for o in observations
        if o.locator.startswith(prefix)
    }
    assert set(FORECAST_OUTPUT_UNITS) <= fields.keys()
    assert fields["expected_pct"].unit == "percent"
    assert fields["historical_window_months"].unit == "month"
    assert fields["historical_sample_count"].unit == "count"
    assert fields["actual_pct"].entity_scope == (
        "category:scope" if collection == "categories" else "budget_tag:scope"
    )
    assert fields["actual_pct"].derivation.inputs[0].locator == prefix + "calculation"
    run = AttributionRun.open(run_id="scoped-pace", session_id="scoped-pace")
    handles = run.ingest_tool_result(
        call_id="budget",
        tool_name="vql",
        drafts=observations_to_evidence(observations, source_revision="scope"),
    )
    answer = AnswerAttributor.compile(
        raw_markdown=" ".join(value_anchor(h.alias) for h in handles),
        evidence=run.freeze(),
    )
    assert GuardianAgent().validate(answer).is_valid


def _payload(categories: list[dict[str, object]]) -> dict[str, object]:
    return {
        "month": "2026-07",
        "currency": "HKD",
        "total_amount": 20000,
        "allocated_amount": 18000,
        "tag_allocated_amount": 0,
        "unallocated_amount": 2000,
        "spent": 7000,
        "remaining": 13000,
        "period_day_count": 31,
        "elapsed_day_count": 20,
        "remaining_day_count": 11,
        "period_daily_budget_amount": 645.16,
        "daily_budget_amount": 1181.82,
        "categories": categories,
        "tags": [
            {
                "tag": "Food/餐饮~夜",
                "allocated_amount": 1000,
                "spent": 1200,
                "remaining": -200,
                "period_daily_budget_amount": 32.26,
                "daily_budget_amount": -18.18,
                "utilization_pct": 120,
                "overspend_amount": 200,
                "overspend_pct": 20,
                "allocation_pct": 5,
            }
        ],
    }


def test_saved_budget_answer_reverifies_with_original_formula():
    from pathlib import Path

    from vestry.attribution.contracts import AttributedAnswer
    from vestry.attribution.validation import validate_attribution

    # Created through the 32fa96e76 VQL producer and answer compiler.
    answer = AttributedAnswer.model_validate_json(
        Path(__file__)
        .with_name("fixtures")
        .joinpath("budget_forecast_v1.json")
        .read_bytes()
    )
    assert len(answer.attribution.formulas) == 1
    assert not validate_attribution(
        document=answer.document, attribution=answer.attribution
    ).issues


def test_wrong_version_does_not_reinterpret_recorded_inputs():
    from vestry.attribution.validation import validate_attribution

    forecast = budget_scope_forecast(
        period_start=date(2026, 7, 1),
        period_end=date(2026, 7, 31),
        as_of_date=date(2026, 7, 20),
        currency="HKD",
        allocated=Decimal(1000),
        components=[
            {
                "daily_spend": [Decimal(10)] * 20,
                "daily_recurring_spend": [Decimal(0)] * 20,
                "history": [],
                "commitments": [],
            }
        ],
    )
    forecast["calculation"]["evaluator_version"] = "budget-forecast-v1"
    payload = {**_payload([]), "forecast": forecast}
    run = AttributionRun.open(run_id="version-boundary", session_id="version-boundary")
    handles = run.ingest_tool_result(
        call_id="budget",
        tool_name="vql",
        drafts=observations_to_evidence(
            extract_budget_plan_evidence(payload), source_revision="versioned"
        ),
    )
    answer = AnswerAttributor.compile(
        raw_markdown=" ".join(value_anchor(h.alias) for h in handles),
        evidence=run.freeze(),
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert any(issue.code == "FORMULA_EVALUATION_ERROR" for issue in report.issues)


@pytest.mark.parametrize(
    "collection,key,identity",
    [("categories", "category_name", "category_id"), ("tags", "tag", "tag")],
)
def test_equal_statistics_keep_their_entity_and_actual_historical_window(
    collection, key, identity
):
    from vestry.ledger.budget_statistics import BudgetStatistics

    payload = _payload([])
    payload[collection] = [
        {
            identity: name,
            key: name,
            "allocation_stats": BudgetStatistics.calculate(
                monthly_amounts={
                    month: Decimal(value)
                    for month, value in zip(months, (0, 100, 150, 150), strict=True)
                },
                currency="HKD",
            ),
        }
        for name, months in (
            ("Dining", ["2026-01", "2026-02", "2026-03", "2026-04"]),
            ("Travel", ["2026-03", "2026-04", "2026-05", "2026-06"]),
        )
    ]
    facts = [
        o
        for o in extract_budget_plan_evidence(payload)
        if "/allocation_stats/" in o.locator and o.numeric_value is not None
    ]
    assert len(facts) == 2 * len(BudgetStatistics.output_units)
    by_key = {
        (o.metadata["budget_scope_name"], o.metadata["statistic"]): o for o in facts
    }
    dining = by_key["Dining", "mean_amount"]
    travel = by_key["Travel", "mean_amount"]
    assert dining.numeric_value == travel.numeric_value == Decimal("100.00")
    assert dining.entity_scope != travel.entity_scope
    assert dining.temporal_scope == "2026-01/2026-04"
    assert travel.temporal_scope == "2026-03/2026-06"
    three = by_key["Dining", "three_month_average_amount"]
    assert three.temporal_scope == "2026-02/2026-04"
    assert three.metadata["months"] == ["2026-02", "2026-03", "2026-04"]
    assert dining.metadata["budget_plan_month"] == "2026-07"
    assert dining.currency == "HKD"
    assert dining.per_unit == "month"
    assert dining.derivation is not None
    assert by_key["Dining", "coefficient_of_variation"].unit == "ratio"
    assert by_key["Dining", "active_months"].unit == "month"


def test_budget_locators_use_stable_scope_identity_and_rfc6901_tags() -> None:
    first = extract_budget_plan_evidence(
        _payload(
            [
                {
                    "category_id": "cat-b",
                    "category_name": "Dining",
                    "allocated_amount": 900,
                    "spent": 1551,
                    "remaining": -651,
                },
                {
                    "category_id": "cat-a",
                    "category_name": "Housing",
                    "allocated_amount": 5000,
                    "spent": 5000,
                    "remaining": 0,
                },
            ]
        )
    )
    reordered = extract_budget_plan_evidence(
        _payload(
            [
                {
                    "category_id": "cat-a",
                    "category_name": "Home renamed",
                    "allocated_amount": 5000,
                    "spent": 5000,
                    "remaining": 0,
                },
                {
                    "category_id": "cat-b",
                    "category_name": "Food renamed",
                    "allocated_amount": 900,
                    "spent": 1551,
                    "remaining": -651,
                },
            ]
        )
    )

    first_locators = {item.locator for item in first}
    reordered_locators = {item.locator for item in reordered}
    assert first_locators == reordered_locators
    assert "/budget-plan/2026-07/categories/cat-b/spent" in first_locators
    assert "/budget-plan/2026-07/tags/food~1餐饮~0夜/spent" in first_locators
    category_spend = next(
        item
        for item in first
        if item.locator == "/budget-plan/2026-07/categories/cat-b/spent"
    )
    assert category_spend.temporal_scope == "2026-07"
    assert category_spend.entity_scope == "category:cat-b"
    monthly_budget = next(
        item for item in first if item.locator == "/budget-plan/2026-07/total_amount"
    )
    assert monthly_budget.metadata["metric_type"] == "total_amount"
    assert monthly_budget.metadata["month"] == "2026-07"


def test_budget_plan_definition_evidence_excludes_execution_metrics() -> None:
    observations = extract_budget_plan_definition_evidence(
        _payload(
            [
                {
                    "category_id": "cat-shopping",
                    "category_name": "Shopping",
                    "allocated_amount": 500,
                    "spent": 1_015.12,
                    "remaining": -515.12,
                }
            ]
        )
    )
    locators = {item.locator for item in observations}

    assert "/budget-plan/2026-07/total_amount" in locators
    assert "/budget-plan/2026-07/categories/cat-shopping/allocated_amount" in locators
    assert not any(locator.endswith("/spent") for locator in locators)
    assert not any("daily_budget" in locator for locator in locators)
    assert not any("utilization" in locator for locator in locators)


def test_budget_definition_unallocated_has_authoritative_formula_inputs() -> None:
    observations = extract_budget_plan_definition_evidence(_payload([]))
    run = AttributionRun.open(run_id="budget-definition", session_id="session-1")
    run.ingest_tool_result(
        call_id="definition",
        tool_name="analysis_exec",
        drafts=observations_to_evidence(observations, source_revision="budget-v1"),
    )
    snapshot = run.freeze()
    unallocated = next(
        item
        for item in snapshot.evidence
        if item.locator.endswith("/unallocated_amount")
    )
    formula = next(
        item
        for item in snapshot.formulas
        if item.output_evidence_id == unallocated.evidence_id
    )
    inputs = [
        item
        for item in snapshot.evidence
        if item.evidence_id in formula.input_evidence_ids
    ]
    assert {item.kind for item in inputs} == {"fact"}
    assert {item.quantity.decimal_value for item in inputs} == {20000, 18000}
    handle = next(
        item for item in snapshot.handles if item.evidence_id == unallocated.evidence_id
    )
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor(handle.alias, handle.display_value), evidence=snapshot
    )
    assert GuardianAgent().validate(answer).is_valid is True


def test_budget_formulas_are_call_local_and_include_overspend_closure() -> None:
    observations = extract_budget_plan_evidence(
        _payload(
            [
                {
                    "category_id": "cat-social",
                    "category_name": "Social",
                    "allocated_amount": 900,
                    "spent": 1551,
                    "remaining": -651,
                    "period_daily_budget_amount": 29.03,
                    "daily_budget_amount": -59.18,
                    "utilization_pct": 172.33,
                    "overspend_amount": 651,
                    "overspend_pct": 72.33,
                    "allocation_pct": 4.5,
                }
            ]
        )
    )
    drafts = observations_to_evidence(observations, source_revision="budget-v1")
    run = AttributionRun.open(run_id="budget-run", session_id="session-1")

    run.ingest_tool_result(
        call_id="budget-call-1",
        tool_name="budget_get_plan",
        drafts=drafts,
    )
    run.ingest_tool_result(
        call_id="budget-call-2",
        tool_name="budget_get_plan",
        drafts=drafts,
    )
    snapshot = run.freeze()

    overspend_outputs = [
        item for item in snapshot.evidence if item.locator.endswith("/overspend_amount")
    ]
    assert len(overspend_outputs) == 4  # one category + one tag, across two calls
    for output in overspend_outputs:
        formula = next(
            item
            for item in snapshot.formulas
            if item.output_evidence_id == output.evidence_id
        )
        input_calls = {
            item.origin_call_id
            for item in snapshot.evidence
            if item.evidence_id in formula.input_evidence_ids
        }
        assert input_calls == {output.origin_call_id}

    daily = next(
        item
        for item in snapshot.evidence
        if item.origin_call_id == "budget-call-1"
        and item.locator.endswith("/categories/cat-social/period_daily_budget_amount")
    )
    remaining_daily = next(
        item
        for item in snapshot.evidence
        if item.origin_call_id == "budget-call-1"
        and item.locator.endswith("/categories/cat-social/daily_budget_amount")
    )
    plan_daily = next(
        item
        for item in snapshot.evidence
        if item.origin_call_id == "budget-call-1"
        and item.locator == "/budget-plan/2026-07/daily_budget_amount"
    )
    assert daily.quantity.per_unit == "day"
    assert remaining_daily.quantity.per_unit == "day"
    assert plan_daily.quantity.per_unit == "day"
    handle = next(
        item for item in snapshot.handles if item.evidence_id == daily.evidence_id
    )
    annotation = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Daily allowance is {annotation}.",
        evidence=snapshot,
    )

    assert GuardianAgent().validate(answer).is_valid is True


def test_budget_evidence_preserves_producer_rounding_and_zero_measures() -> None:
    from decimal import Decimal

    payload = _payload(
        [
            {
                "category_id": "cash",
                "category_name": "Cash",
                "allocated_amount": 200,
                "spent": 70,
                "remaining": 130,
                "daily_budget_amount": 8.13,
                "utilization_pct": 35,
                "overspend_amount": 0,
                "overspend_pct": 0,
            }
        ]
    )
    payload["remaining_day_count"] = 16
    payload["daily_budget_amount"] = 812.5
    payload["tags"] = []
    payload["categories"].append(
        {
            "category_id": "unbudgeted",
            "category_name": "Unbudgeted",
            "allocated_amount": 0,
            "spent": 2,
            "remaining": -2,
            "utilization_pct": 0,
            "overspend_amount": 2,
            "overspend_pct": 0,
        }
    )
    # The shared producer uses monetary half-up; round(Decimal('8.125'), 2)
    # would silently substitute 8.12 in the evidence layer.
    observations = extract_budget_plan_evidence(payload)
    by_path = {row.locator: row for row in observations}
    prefix = "/budget-plan/2026-07/categories/cash"
    daily = by_path[prefix + "/daily_budget_amount"]
    assert daily.numeric_value == Decimal("8.13")
    assert daily.derivation.rounding_mode == "ROUND_HALF_UP"
    assert by_path[prefix + "/overspend_amount"].numeric_value == 0
    assert by_path[prefix + "/overspend_pct"].numeric_value == 0

    from vestry.attribution.formula_semantics import evaluate_decimal_expression

    value, _, _ = evaluate_decimal_expression(
        daily.derivation.expression,
        (Decimal(130), Decimal(16)),
        rounding_mode=daily.derivation.rounding_mode,
    )
    assert value == daily.numeric_value
    run = AttributionRun.open(run_id="budget-zero", session_id="budget-zero")
    handles = run.ingest_tool_result(
        call_id="budget",
        tool_name="vql",
        drafts=observations_to_evidence(observations, source_revision="budget-zero"),
    )
    answer = AnswerAttributor.compile(
        raw_markdown=" ".join(value_anchor(handle.alias) for handle in handles),
        evidence=run.freeze(),
    )
    assert GuardianAgent().validate(answer).is_valid


def test_closed_period_daily_allowance_is_source_zero_not_division_by_zero():
    from decimal import Decimal

    payload = _payload([])
    payload.update(elapsed_day_count=31, remaining_day_count=0, daily_budget_amount=0)
    payload["tags"][0]["daily_budget_amount"] = 0
    observations = extract_budget_plan_evidence(payload)
    daily = [o for o in observations if o.locator.endswith("/daily_budget_amount")]
    assert len(daily) == 2
    assert all(o.numeric_value == Decimal(0) and o.derivation is None for o in daily)
    assert "Closed budget period" in daily[0].calculation_method
    assert any(o.locator.endswith("/remaining_day_count") for o in observations)
    run = AttributionRun.open(run_id="closed-budget", session_id="session")
    handles = run.ingest_tool_result(
        call_id="budget",
        tool_name="vql",
        drafts=observations_to_evidence(observations, source_revision="closed-budget"),
    )
    snapshot = run.freeze()
    answer = AnswerAttributor.compile(
        raw_markdown=" ".join(value_anchor(h.alias) for h in handles), evidence=snapshot
    )
    assert GuardianAgent().validate(answer).is_valid
    # Complete graph compilation covers the source zero without fabricating a ratio.
    assert not any(
        i.code == "FORMULA_EVALUATION_ERROR" for i in answer.attribution.issues
    )
