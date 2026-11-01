from __future__ import annotations

from copy import deepcopy
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.goal_assessment import GoalAssessmentService
from vestry.attribution.scope import canonical_scope_payload, scope_fingerprint
from vestry.domain.fx import MissingFxRatesError
from vestry.presentation.schemas.goals import (
    GoalMetricSeriesResponse,
    GoalObservationScopePayload,
)


def _factor(
    factor_id: str,
    *,
    metric_key: str = "net_worth",
    window: dict | None = None,
    healthy: str = "90",
    critical: str = "60",
    unit: str | None = None,
) -> dict:
    resolved_unit = unit
    if resolved_unit is None:
        if metric_key.endswith("_months"):
            resolved_unit = "months"
        elif metric_key == "savings_rate_percent":
            resolved_unit = "percent"
        else:
            resolved_unit = "HKD"
    window_kind = (window or {}).get("kind", "current_position")
    return {
        "id": factor_id,
        "identity_key": f"{metric_key}:ledger:{window_kind}:-",
        "metric_key": metric_key,
        "enabled": True,
        "label": metric_key.replace("_", " ").title(),
        "unit": resolved_unit,
        "scope": {"type": "ledger"},
        "window": window or {"kind": "current_position"},
        "presentation_role": "primary",
        "health_effect": "required",
        "direction": "at_least",
        "healthy_boundary": Decimal(healthy),
        "critical_boundary": Decimal(critical),
        "position": 0,
    }


def _revision(revision_id: str, effective_from: date, factor: dict) -> dict:
    return {
        "id": revision_id,
        "revision_number": int(revision_id.removeprefix("revision-")),
        "title": "Net worth target",
        "purpose": None,
        "priority": "medium",
        "effective_from": effective_from,
        "factors": [factor],
        "funding_plan": None,
        "metadata": {},
        "recorded_at": datetime(2026, 8, 7, tzinfo=UTC),
    }


def _goal(goal_id: str, revision: dict) -> dict:
    return {
        "id": goal_id,
        "ledger_id": "ledger-1",
        "lifecycle_state": "active",
        "definition": revision,
        "assessment": None,
        "funding": None,
        "created_at": datetime(2026, 6, 1, tzinfo=UTC),
        "updated_at": datetime(2026, 8, 7, tzinfo=UTC),
    }


class GoalRepo:
    def __init__(self, goals: list[dict], revisions: dict[str, list[dict]]) -> None:
        self.goals = goals
        self.revisions = revisions
        self.batch_load_calls = 0
        self.batch_save_calls = 0
        self.snapshots: list[dict] = []

    async def list(
        self, *, lifecycle_states: tuple[str, ...], goal_ids=None, selection=None
    ):
        assert selection is None
        return [
            goal
            for goal in self.goals
            if goal["lifecycle_state"] in lifecycle_states
            and (goal_ids is None or goal["id"] in goal_ids)
        ]

    async def get_by_id(self, goal_id: str):
        return next((goal for goal in self.goals if goal["id"] == goal_id), None)

    async def load_health_series_batch(
        self,
        *,
        goal_ids: tuple[str, ...],
        period_ends: tuple[date, ...],
        evaluator_version: str,
    ):
        self.batch_load_calls += 1
        del period_ends, evaluator_version
        selected = [goal for goal in self.goals if goal["id"] in goal_ids]
        if len(selected) != len(goal_ids):
            raise KeyError(
                next(item for item in goal_ids if item not in self.revisions)
            )
        return {
            "ledger": {"id": "ledger-1", "reporting_currency": "HKD"},
            "goals": selected,
            "revisions_by_goal": {
                goal_id: self.revisions[goal_id] for goal_id in goal_ids
            },
            "snapshots": deepcopy(self.snapshots),
        }

    async def save_assessment_snapshots_batch(self, items: list[dict]):
        self.batch_save_calls += 1
        result = []
        for index, item in enumerate(items):
            point = {
                **item["point"],
                "snapshot_id": f"snapshot-{index}",
                "origin": "closed_period_snapshot",
            }
            result.append({"goal_id": item["goal_id"], "point": point})
        self.snapshots.extend(deepcopy(result))
        return result


class AnalyticsRepo:
    def __init__(self, *, position_unavailable: bool = False) -> None:
        self.position_unavailable = position_unavailable
        self.position_calls: list[date] = []
        self.flow_calls: list[tuple[date, date]] = []
        self.basis_calls = 0

    async def get_reporting_currency(self) -> str:
        return "HKD"

    async def get_net_worth(self, *, as_of: date, exact: bool):
        assert exact is True
        self.position_calls.append(as_of)
        if self.position_unavailable:
            raise MissingFxRatesError([{"from": "USD", "to": "HKD"}])
        return {
            "reporting_currency": "HKD",
            "net_worth": Decimal("100"),
            "financial_structure": {"liquid_assets": Decimal("50")},
        }

    async def get_cashflow_period(self, *, start_date: date, end_date: date, buckets):
        self.flow_calls.append((start_date, end_date))
        return {
            "reporting_currency": "HKD",
            "buckets": [
                {
                    "start_date": bucket_start.isoformat(),
                    "end_date": bucket_end.isoformat(),
                    "income": Decimal("700"),
                    "expense": Decimal("350"),
                }
                for bucket_start, bucket_end in buckets
            ],
        }

    async def get_goal_assessment_basis(
        self,
        *,
        position_dates,
        flow_start_date,
        flow_end_date,
        flow_buckets,
    ):
        self.basis_calls += 1
        return {
            "ledger_id": "ledger-1",
            "reporting_currency": "HKD",
            "positions": {
                as_of: {
                    "reporting_currency": "HKD",
                    "net_worth": Decimal("100"),
                    "financial_structure": {"liquid_assets": Decimal("50")},
                }
                for as_of in position_dates
            },
            "flow": (
                {
                    "reporting_currency": "HKD",
                    "buckets": [
                        {
                            "start_date": bucket_start,
                            "end_date": bucket_end,
                            "income": Decimal("700"),
                            "expense": Decimal("350"),
                        }
                        for bucket_start, bucket_end in flow_buckets
                    ],
                }
                if flow_start_date is not None and flow_end_date is not None
                else None
            ),
        }


@pytest.mark.asyncio
async def test_metric_series_uses_current_definition_across_the_requested_history() -> (
    None
):
    """Goal analytics describes the metric, not only post-creation health."""

    revision = _revision("revision-1", date(2026, 6, 1), _factor("factor-1"))
    service = GoalAssessmentService(
        goal_repository=GoalRepo([_goal("goal-1", revision)], {"goal-1": [revision]}),
        analytics_repository=AnalyticsRepo(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await service.metric_series(
        "goal-1",
        factor_rule_ids=("factor-1",),
        start_date=date(2026, 5, 1),
        end_date=date(2026, 7, 31),
        include_partial=False,
    )

    assert result["goal_id"] == "goal-1"
    assert [point["period_end"] for point in result["series"][0]["points"]] == [
        date(2026, 5, 31),
        date(2026, 6, 30),
        date(2026, 7, 31),
    ]
    assert [
        point["observation"]["canonical_value"]
        for point in result["series"][0]["points"]
    ] == [Decimal("100"), Decimal("100"), Decimal("100")]
    validated = GoalMetricSeriesResponse.model_validate(result)
    assert validated.scope_payload.factor_rule_ids == ["factor-1"]


@pytest.mark.asyncio
async def test_current_portfolio_uses_signed_gap_and_source_identity() -> None:
    revision = _revision("revision-1", date(2026, 6, 1), _factor("factor-1"))
    analytics = AnalyticsRepo()
    service = GoalAssessmentService(
        goal_repository=GoalRepo([_goal("goal-1", revision)], {"goal-1": [revision]}),
        analytics_repository=analytics,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await service.portfolio()

    assessment = result["goals"][0]["assessment"]
    factor = assessment["factors"][0]
    assert assessment["health"] == "healthy"
    assert factor["signed_gap"] == Decimal("10")
    assert factor["shortfall_to_healthy"] == Decimal("0")
    assert factor["normalized_margin"] == Decimal("1") / Decimal("3")
    assert factor["observation"]["source_revision"].startswith(
        "ledger-goal-observation@4:"
    )
    assert len(factor["observation"]["scope_fingerprint"]) == 64
    typed_scope = GoalObservationScopePayload.model_validate(
        factor["observation"]["scope_payload"]
    ).model_dump(mode="json")
    assert factor["observation"]["scope_fingerprint"] == scope_fingerprint(
        canonical_scope_payload(typed_scope)
    )


@pytest.mark.asyncio
async def test_current_actual_keeps_availability_and_partialness_separate() -> None:
    factor = _factor(
        "factor-1",
        metric_key="monthly_income",
        window={"kind": "calendar_month"},
        healthy="3000",
        critical="2000",
    )
    revision = _revision("revision-1", date(2026, 8, 1), factor)
    service = GoalAssessmentService(
        goal_repository=GoalRepo([], {}),
        analytics_repository=AnalyticsRepo(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    point = await service._assessment(
        {"id": "goal-1", "ledger_id": "ledger-1", "definition": revision},
        as_of=date(2026, 8, 7),
        period_state="current_partial",
        captured_at=datetime(2026, 8, 7, tzinfo=UTC),
    )

    observation = point["factors"][0]["observation"]
    assert observation["canonical_value"] == Decimal("700")
    assert observation["availability"] == "available"
    assert observation["is_partial"] is True
    assert observation["value_kind"] == "current_period_actual"
    assert point["health"] == "critical"
    assert point["completeness"] == "partial"


@pytest.mark.asyncio
async def test_history_uses_revision_identity_and_batch_snapshot_io(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.goal_assessment.ledger_business_date",
        lambda: date(2026, 8, 7),
    )
    first = _revision(
        "revision-1",
        date(2026, 6, 1),
        _factor("factor-1", healthy="90"),
    )
    second = _revision(
        "revision-2",
        date(2026, 8, 1),
        _factor("factor-2", healthy="120"),
    )
    repo = GoalRepo([_goal("goal-1", second)], {"goal-1": [first, second]})
    service = GoalAssessmentService(
        goal_repository=repo,
        analytics_repository=AnalyticsRepo(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await service.health_series_batch(
        ["goal-1"],
        factor_keys=None,
        start_date=date(2026, 6, 30),
        end_date=date(2026, 8, 7),
        include_partial=True,
    )

    points = result["series"][0]["points"]
    assert [point["definition_revision_id"] for point in points] == [
        "revision-1",
        "revision-1",
        "revision-2",
    ]
    assert [point["definition_effective_from"] for point in points] == [
        date(2026, 6, 1),
        date(2026, 6, 1),
        date(2026, 8, 1),
    ]
    assert [point["origin"] for point in points] == [
        "closed_period_snapshot",
        "closed_period_snapshot",
        "live",
    ]
    assert repo.batch_load_calls == 1
    assert repo.batch_save_calls == 1
    assert service._analytics.basis_calls == 1


@pytest.mark.asyncio
async def test_closed_snapshot_hits_before_health_evaluation(monkeypatch) -> None:
    monkeypatch.setattr(
        "vestry.application.services.goal_assessment.ledger_business_date",
        lambda: date(2026, 8, 7),
    )
    revision = _revision("revision-1", date(2026, 6, 1), _factor("factor-1"))
    repo = GoalRepo([_goal("goal-1", revision)], {"goal-1": [revision]})
    service = GoalAssessmentService(
        goal_repository=repo,
        analytics_repository=AnalyticsRepo(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    arguments = {
        "goal_ids": ["goal-1"],
        "factor_keys": None,
        "start_date": date(2026, 6, 30),
        "end_date": date(2026, 6, 30),
        "include_partial": False,
    }

    await service.health_series_batch(**arguments)
    monkeypatch.setattr(
        "vestry.application.services.goal_assessment.assess_factor",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("materialized snapshot should bypass health evaluation")
        ),
    )
    replay = await service.health_series_batch(**arguments)

    assert replay["series"][0]["points"][0]["origin"] == ("closed_period_snapshot")
    assert repo.batch_save_calls == 1


@pytest.mark.asyncio
async def test_batch_series_shares_position_observation_across_goals(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.goal_assessment.ledger_business_date",
        lambda: date(2026, 8, 7),
    )
    first = _revision("revision-1", date(2026, 8, 1), _factor("factor-1"))
    second = _revision("revision-2", date(2026, 8, 1), _factor("factor-2"))
    goals = [_goal("goal-1", first), _goal("goal-2", second)]
    repo = GoalRepo(goals, {"goal-1": [first], "goal-2": [second]})
    analytics = AnalyticsRepo()
    service = GoalAssessmentService(
        goal_repository=repo,
        analytics_repository=analytics,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await service.health_series_batch(
        ["goal-1", "goal-2"],
        factor_keys=None,
        start_date=date(2026, 8, 7),
        end_date=date(2026, 8, 7),
        include_partial=True,
    )

    assert [item["goal_id"] for item in result["series"]] == [
        "goal-1",
        "goal-2",
    ]
    assert analytics.position_calls == []
    assert analytics.basis_calls == 1
    assert repo.batch_load_calls == 1


@pytest.mark.asyncio
async def test_batch_memoizes_raw_observation_without_rule_identity(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.goal_assessment.ledger_business_date",
        lambda: date(2026, 8, 7),
    )
    calculation_count = 0
    original = GoalAssessmentService._flow_metric_values

    def counted_flow_metric_values(**kwargs):
        nonlocal calculation_count
        calculation_count += 1
        return original(**kwargs)

    monkeypatch.setattr(
        GoalAssessmentService,
        "_flow_metric_values",
        staticmethod(counted_flow_metric_values),
    )
    window = {"kind": "calendar_month"}
    first = _revision(
        "revision-1",
        date(2026, 8, 1),
        _factor(
            "factor-1",
            metric_key="monthly_income",
            window=window,
            healthy="3000",
            critical="2000",
        ),
    )
    second = _revision(
        "revision-2",
        date(2026, 8, 1),
        _factor(
            "factor-2",
            metric_key="monthly_income",
            window=window,
            healthy="4000",
            critical="2500",
        ),
    )
    repo = GoalRepo(
        [_goal("goal-1", first), _goal("goal-2", second)],
        {"goal-1": [first], "goal-2": [second]},
    )
    service = GoalAssessmentService(
        goal_repository=repo,
        analytics_repository=AnalyticsRepo(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await service.health_series_batch(
        ["goal-1", "goal-2"],
        factor_keys=None,
        start_date=date(2026, 8, 7),
        end_date=date(2026, 8, 7),
        include_partial=True,
    )

    observations = [
        item["points"][0]["factors"][0]["observation"] for item in result["series"]
    ]
    assert calculation_count == 1
    assert observations[0]["scope_fingerprint"] == observations[1]["scope_fingerprint"]
    assert observations[0]["calculated_at"] == observations[1]["calculated_at"]
    assert "factor_rule_id" not in observations[0]["scope_payload"]


@pytest.mark.asyncio
async def test_reporting_currency_change_fails_factor_closed() -> None:
    revision = _revision(
        "revision-1",
        date(2026, 6, 1),
        _factor("factor-1", unit="USD"),
    )
    service = GoalAssessmentService(
        goal_repository=GoalRepo([], {}),
        analytics_repository=AnalyticsRepo(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    point = await service._assessment(
        {"id": "goal-1", "ledger_id": "ledger-1", "definition": revision},
        as_of=date(2026, 8, 7),
        period_state="closed",
        captured_at=datetime(2026, 8, 7, tzinfo=UTC),
    )

    observation = point["factors"][0]["observation"]
    assert observation["availability"] == "unavailable"
    assert observation["unavailable_reason"] == "reporting_currency_mismatch"
    assert observation["unavailable_details"]["expected_currency"] == "USD"
    assert observation["unavailable_details"]["actual_currency"] == "HKD"
    assert observation["scope_payload"]["reporting_currency"] == "HKD"
    assert point["health"] == "unknown"


@pytest.mark.asyncio
async def test_one_unavailable_factor_does_not_abort_portfolio() -> None:
    position_revision = _revision(
        "revision-1",
        date(2026, 8, 1),
        _factor("factor-position"),
    )
    flow_revision = _revision(
        "revision-2",
        date(2026, 8, 1),
        _factor(
            "factor-flow",
            metric_key="monthly_income",
            window={"kind": "calendar_month"},
            healthy="3000",
            critical="2000",
        ),
    )
    goals = [
        _goal("goal-position", position_revision),
        _goal("goal-flow", flow_revision),
    ]
    service = GoalAssessmentService(
        goal_repository=GoalRepo(
            goals,
            {
                "goal-position": [position_revision],
                "goal-flow": [flow_revision],
            },
        ),
        analytics_repository=AnalyticsRepo(position_unavailable=True),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await service.portfolio()

    assert result["goals"][0]["assessment"]["health"] == "unknown"
    assert result["goals"][1]["assessment"]["health"] != "unknown"
    assert result["goals"][0]["assessment"]["availability"] == "unavailable"
    assert result["goals"][1]["assessment"]["availability"] == "available"


@pytest.mark.asyncio
async def test_goal_position_observation_preserves_decimal_beyond_float_precision() -> (
    None
):
    class ExactAnalytics(AnalyticsRepo):
        async def get_net_worth(self, *, as_of: date, exact: bool):
            assert exact is True
            self.position_calls.append(as_of)
            return {
                "reporting_currency": "HKD",
                "net_worth": Decimal("9007199254740993.123456"),
                "financial_structure": {"liquid_assets": Decimal("50")},
            }

    revision = _revision(
        "revision-1",
        date(2026, 8, 1),
        _factor(
            "factor-1",
            healthy="9007199254740993.000000",
            critical="9007199254740992.000000",
        ),
    )
    service = GoalAssessmentService(
        goal_repository=GoalRepo([_goal("goal-1", revision)], {"goal-1": [revision]}),
        analytics_repository=ExactAnalytics(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await service.portfolio()

    factor = result["goals"][0]["assessment"]["factors"][0]
    assert factor["observation"]["canonical_value"] == Decimal(
        "9007199254740993.123456"
    )
    assert factor["signed_gap"] == Decimal("0.123456")


@pytest.mark.asyncio
async def test_factor_filter_keeps_all_ordered_health_inputs_for_replay(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.goal_assessment.ledger_business_date",
        lambda: date(2026, 8, 7),
    )
    visible = _factor(
        "factor-visible",
        metric_key="liquid_assets",
        healthy="40",
        critical="20",
    )
    hidden = _factor(
        "factor-hidden",
        metric_key="net_worth",
        healthy="120",
        critical="110",
    )
    hidden["presentation_role"] = "supporting"
    hidden["position"] = 1
    revision = _revision("revision-1", date(2026, 8, 1), visible)
    revision["factors"] = [visible, hidden]
    repo = GoalRepo([_goal("goal-1", revision)], {"goal-1": [revision]})
    service = GoalAssessmentService(
        goal_repository=repo,
        analytics_repository=AnalyticsRepo(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await service.health_series_batch(
        ["goal-1"],
        factor_keys=["liquid_assets"],
        start_date=date(2026, 8, 7),
        end_date=date(2026, 8, 7),
        include_partial=True,
    )

    point = result["series"][0]["points"][0]
    assert [factor["metric_key"] for factor in point["factors"]] == ["liquid_assets"]
    assert [item["metric_key"] for item in point["health_inputs"]] == [
        "liquid_assets",
        "net_worth",
    ]
    assert point["health"] == "critical"
    assert point["weakest_factor_rule_id"] == "factor-hidden"
