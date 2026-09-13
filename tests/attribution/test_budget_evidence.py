from __future__ import annotations

from vestry.agents.guardian import GuardianAgent
from vestry.agents.ledger.evidence import (
    extract_budget_plan_definition_evidence,
    extract_budget_plan_evidence,
)
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import observations_to_evidence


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
            }
        ],
    }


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
