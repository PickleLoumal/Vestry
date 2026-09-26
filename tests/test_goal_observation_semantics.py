"""Business regressions from the Goal observation ablation."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, getcontext
from types import SimpleNamespace

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.test_goal_assessment_service import (
    AnalyticsRepo,
    GoalRepo,
    _factor,
    _goal,
    _revision,
)
from vestry.application.services.goal_assessment import GoalAssessmentService
from vestry.attribution.validation import _evaluate_formula
from vestry.domain.goals import GOAL_FACTOR_CATALOG
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.presentation.schemas.goals import GoalFactorObservationResponse


class PostedFlows(AnalyticsRepo):
    async def get_cashflow_period(self, **kwargs):
        result = await super().get_cashflow_period(**kwargs)
        for row in result["buckets"]:
            row.update(income=Decimal("30000"), expense=Decimal("12000"))
        return result


def _service(analytics=None, goals=None):
    return GoalAssessmentService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        analytics_repository=analytics or PostedFlows(),
        goal_repository=goals or GoalRepo([], {}),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "as_of", [date(2026, 9, 5), date(2026, 9, 30), date(2024, 2, 29)]
)
@pytest.mark.parametrize("months", [1, 3, 24])
@pytest.mark.parametrize(
    "metric,expected",
    [
        ("monthly_income", Decimal("30000")),
        ("monthly_expense", Decimal("12000")),
        ("monthly_net_cash_flow", Decimal("18000")),
        ("savings_rate_percent", Decimal("60")),
        ("liquidity_coverage_months", Decimal("50") / Decimal("12000")),
        ("survival_runway_months", None),
    ],
)
async def test_posted_salary_is_not_extrapolated_and_derivation_replays(
    as_of, months, metric, expected
):
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.TRAILING_MONTHS, months=months, as_of=as_of
    )
    partial = bool(window.partial_periods)
    factor = _factor(
        "factor-1",
        metric_key=metric,
        window={"kind": "trailing_months", "months": months},
    )
    factor["direction"] = GOAL_FACTOR_CATALOG[metric].direction
    if factor["direction"] == "at_most":
        factor.update(healthy_boundary=Decimal("60"), critical_boundary=Decimal("90"))
    observation = await _service()._observe(
        factor,
        ledger_id="ledger-1",
        as_of=as_of,
        period_state="current_partial" if partial else "closed",
    )
    GoalFactorObservationResponse.model_validate(observation)
    assert observation["window_start"] == window.start_date
    assert observation["window_end"] == window.end_date
    assert observation["canonical_value"] == expected
    assert observation["value_kind"] == (
        "current_period_actual" if partial else "closed_period_actual"
    )
    assert observation["is_partial"] is partial
    if expected is None:
        assert observation["special_state"] == "not_depleting"
        return

    # Replay the actual producer expression with the attribution verifier.
    derivation = observation["derivation"]
    expression = derivation["expression"]
    used_names = set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", expression))
    inputs = [
        (key, value) for key, value in derivation["inputs"].items() if key in used_names
    ]
    for index, (name, _) in enumerate(inputs):
        expression = re.sub(rf"\b{re.escape(name)}\b", f"x{index}", expression)
    replay, _, _ = _evaluate_formula(
        SimpleNamespace(
            expression=expression,
            precision=getcontext().prec,
            rounding_mode=getcontext().rounding,
        ),
        tuple(value for _, value in inputs),
    )
    assert replay == observation["canonical_value"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "metric,income,expense,expected,reason",
    [
        (
            "survival_runway_months",
            "12000",
            "30000",
            Decimal("50") / Decimal("18000"),
            None,
        ),
        ("savings_rate_percent", "12000", "30000", Decimal("-150"), None),
        ("savings_rate_percent", "0", "12000", None, "non_positive_income"),
        ("savings_rate_percent", "-100", "12000", None, "non_positive_income"),
        (
            "liquidity_coverage_months",
            "30000",
            "0",
            None,
            "non_positive_expense_basis",
        ),
        (
            "liquidity_coverage_months",
            "30000",
            "-100",
            None,
            "non_positive_expense_basis",
        ),
    ],
)
async def test_partial_actuals_preserve_finite_runway_and_unavailable_ratios(
    metric, income, expense, expected, reason
):
    class BoundaryFlows(AnalyticsRepo):
        async def get_cashflow_period(self, **kwargs):
            result = await super().get_cashflow_period(**kwargs)
            for row in result["buckets"]:
                row.update(income=Decimal(income), expense=Decimal(expense))
            return result

    factor = _factor(
        "factor-1",
        metric_key=metric,
        window={"kind": "trailing_months", "months": 3},
    )
    observation = await _service(BoundaryFlows())._observe(
        factor,
        ledger_id="ledger-1",
        as_of=date(2026, 9, 5),
        period_state="current_partial",
    )
    assert observation["canonical_value"] == expected
    assert observation["unavailable_reason"] == reason
    assert observation["availability"] == (
        "unavailable" if reason is not None else "available"
    )
    assert observation["special_state"] is None
    assert observation["value_kind"] == "current_period_actual"


@pytest.mark.asyncio
async def test_incomplete_batch_does_not_mix_in_a_second_live_read():
    analytics = PostedFlows()
    service = _service(analytics)
    service._batch_basis = {
        "positions": {},
        "flow": {"reporting_currency": "HKD", "buckets": []},
    }
    with pytest.raises(KeyError):
        await service._position(date(2026, 9, 5))
    with pytest.raises(KeyError):
        await service._flow(
            date(2026, 9, 1), date(2026, 9, 5), ((date(2026, 9, 1), date(2026, 9, 5)),)
        )
    assert analytics.position_calls == analytics.flow_calls == []


@pytest.mark.asyncio
async def test_preview_and_saved_goal_keep_the_same_observation_contract(monkeypatch):
    monkeypatch.setattr(
        "vestry.application.services.goal_assessment.ledger_business_date",
        lambda: date(2026, 9, 5),
    )
    factor = _factor(
        "factor-1", metric_key="monthly_income", window={"kind": "calendar_month"}
    )
    revision = _revision("revision-1", date(2026, 9, 1), factor)
    repo = GoalRepo([_goal("goal-1", revision)], {"goal-1": [revision]})
    service = _service(goals=repo)
    preview = await service.preview_definition(revision)
    saved = (await service.definition("goal-1"))["assessment"]
    assert preview.keys() == saved.keys()
    assert preview["health"] == saved["health"]
    assert preview["completeness"] == saved["completeness"] == "partial"
    for point in [preview, saved]:
        observation = point["factors"][0]["observation"]
        assert observation["canonical_value"] == Decimal("30000")
        assert observation["value_kind"] == "current_period_actual"


@pytest.mark.asyncio
async def test_shared_batch_planning_keeps_health_history_revision_relative(
    monkeypatch,
):
    monkeypatch.setattr(
        "vestry.application.services.goal_assessment.ledger_business_date",
        lambda: date(2026, 9, 5),
    )
    old = _revision(
        "revision-1",
        date(2026, 7, 1),
        _factor("old", metric_key="monthly_income", window={"kind": "calendar_month"}),
    )
    current = _revision(
        "revision-2",
        date(2026, 9, 1),
        _factor(
            "current",
            metric_key="monthly_net_cash_flow",
            window={"kind": "trailing_months", "months": 3},
        ),
    )
    analytics = AnalyticsRepo()
    repo = GoalRepo([_goal("goal-1", current)], {"goal-1": [old, current]})
    service = _service(analytics, repo)
    health = await service.health_series_batch(
        ["goal-1"],
        factor_keys=None,
        start_date=date(2026, 7, 1),
        end_date=date(2026, 9, 5),
        include_partial=True,
    )
    metric = await service.metric_series(
        "goal-1",
        factor_rule_ids=None,
        start_date=date(2026, 7, 1),
        end_date=date(2026, 9, 5),
        include_partial=True,
    )
    assert [
        point["factors"][0]["metric_key"] for point in health["series"][0]["points"]
    ] == ["monthly_income", "monthly_income", "monthly_net_cash_flow"]
    assert metric["series"][0]["metric_key"] == "monthly_net_cash_flow"
    assert len(metric["series"][0]["points"]) == 3
    assert analytics.basis_calls == 2
    assert analytics.position_calls == analytics.flow_calls == []


@pytest.mark.asyncio
async def test_pre_actual_policy_proposal_cannot_execute_under_new_catalog():
    from vestry.agents.ledger.tools import _assert_goal_definition_proposal_fresh

    with pytest.raises(ValueError, match="Goal factor catalog changed"):
        await _assert_goal_definition_proposal_fresh(
            {"_base_factor_catalog_version": "factor-catalog@3"},
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
