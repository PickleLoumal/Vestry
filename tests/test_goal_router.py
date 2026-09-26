from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

from vestry.attribution.scope import scope_fingerprint
from vestry.presentation.routers import goals as goal_router
from vestry.presentation.schemas.goals import GoalLifecycleState


def test_goal_router_exposes_only_the_revisioned_contract() -> None:
    routes = {
        (route.path, method)
        for route in goal_router.router.routes
        for method in route.methods
    }

    assert ("/factors/catalog", "GET") in routes
    assert ("/portfolio", "GET") in routes
    assert ("/health-series", "GET") in routes
    assert ("/{goal_id}/metric-series", "GET") in routes
    assert ("/{goal_id}", "GET") in routes
    assert ("", "POST") in routes
    assert ("/{goal_id}/definition-revisions", "POST") in routes
    assert ("/{goal_id}/lifecycle-transitions", "POST") in routes
    assert ("/{goal_id}/funding-bindings", "POST") in routes
    assert ("/{goal_id}/funding-bindings/rebind", "POST") in routes
    assert ("/{goal_id}/funding-bindings/unbind", "POST") in routes
    assert ("/{goal_id}/archive", "POST") in routes
    assert not any(path == "/factor-catalog" for path, _method in routes)
    assert not any(path == "/{goal_id}/health-series" for path, _method in routes)
    assert not any(path == "/evaluate" for path, _method in routes)
    assert not any(method == "PATCH" for _path, method in routes)


@pytest.mark.asyncio
async def test_portfolio_defaults_only_when_lifecycle_states_are_omitted(
    monkeypatch,
) -> None:
    calls: list[tuple[str, ...]] = []

    class Service:
        async def portfolio(self, *, lifecycle_states: tuple[str, ...]):
            calls.append(lifecycle_states)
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
                "as_of": "2026-08-07",
                "freshness": {
                    "status": "fresh",
                    "as_of": "2026-08-07",
                    "captured_at": "2026-08-07T08:00:00Z",
                    "evaluator_version": "goal-assessment@2",
                },
            }

    monkeypatch.setattr(goal_router, "_get_assessment_service", lambda: Service())

    default_result = await goal_router.get_goal_portfolio()
    explicit_result = await goal_router.get_goal_portfolio(
        lifecycle_states=[GoalLifecycleState.ARCHIVED]
    )

    assert calls == [("active", "paused"), ("archived",)]
    assert default_result.total == explicit_result.total == 0
    assert default_result.as_of == explicit_result.as_of == date(2026, 8, 7)
    assert default_result.freshness.status.value == "fresh"


@pytest.mark.asyncio
async def test_batch_health_series_uses_one_service_request(monkeypatch) -> None:
    calls: list[tuple[list[str], tuple[str, ...] | None, date, date, bool]] = []

    class Service:
        async def health_series_batch(
            self,
            goal_ids,
            *,
            factor_keys,
            start_date,
            end_date,
            include_partial,
        ):
            calls.append((goal_ids, factor_keys, start_date, end_date, include_partial))
            producer_scope = {
                "scope_kind": "goal_health_series_batch",
                "ledger_id": "ledger-1",
                "timezone": "Asia/Shanghai",
                "reporting_currency": "HKD",
                "goal_ids": list(goal_ids),
                "factor_keys": [],
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "as_of": end_date.isoformat(),
                "include_partial": include_partial,
                "grain": "month",
                "evaluator_version": "goal-assessment@2",
            }
            return {
                "series": [
                    {
                        "goal_id": goal_id,
                        "title": f"Goal {goal_id}",
                        "lifecycle_state": "active",
                        "priority": "medium",
                        "current_or_last_health": None,
                        "weakest_factor_rule_id": None,
                        "point_count": 0,
                        "points": [],
                    }
                    for goal_id in goal_ids
                ],
                "grain": "month",
                "scope_payload": producer_scope,
                "scope_fingerprint": scope_fingerprint(producer_scope),
                "as_of": end_date,
                "freshness": {
                    "status": "fresh",
                    "as_of": end_date,
                    "captured_at": "2026-08-07T08:00:00Z",
                    "evaluator_version": "goal-assessment@2",
                },
            }

    monkeypatch.setattr(goal_router, "_get_assessment_service", lambda: Service())

    result = await goal_router.get_goal_health_series_batch(
        goal_ids=["goal-1", "goal-2"],
        start_date=date(2026, 5, 7),
        end_date=date(2026, 8, 7),
    )

    assert [item.goal_id for item in result.series] == ["goal-1", "goal-2"]
    assert calls == [
        (
            ["goal-1", "goal-2"],
            None,
            date(2026, 5, 7),
            date(2026, 8, 7),
            True,
        )
    ]


@pytest.mark.asyncio
async def test_batch_health_series_reports_missing_goal(monkeypatch) -> None:
    class Service:
        async def health_series_batch(self, *_args, **_kwargs):
            raise KeyError("goal-missing")

    monkeypatch.setattr(goal_router, "_get_assessment_service", lambda: Service())

    with pytest.raises(HTTPException) as exc_info:
        await goal_router.get_goal_health_series_batch(
            goal_ids=["goal-missing"],
            start_date=date(2026, 5, 7),
            end_date=date(2026, 8, 7),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Goal not found: goal-missing"


@pytest.mark.asyncio
async def test_get_goal_maps_malformed_identity_to_bad_request(monkeypatch) -> None:
    class Service:
        async def definition(self, _goal_id: str):
            raise ValueError("Invalid Goal id")

    monkeypatch.setattr(goal_router, "_get_assessment_service", lambda: Service())

    with pytest.raises(HTTPException) as exc_info:
        await goal_router.get_goal("not-a-uuid")

    assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_get_goal_maps_valid_missing_identity_to_not_found(monkeypatch) -> None:
    class Service:
        async def definition(self, _goal_id: str):
            return None

    monkeypatch.setattr(goal_router, "_get_assessment_service", lambda: Service())

    with pytest.raises(HTTPException) as exc_info:
        await goal_router.get_goal("00000000-0000-0000-0000-000000000001")

    assert exc_info.value.status_code == 404
