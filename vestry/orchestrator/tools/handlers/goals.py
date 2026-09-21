"""Handlers for the canonical Goal read surface."""

from __future__ import annotations

from datetime import date
from typing import Any

from vestry.application.services.goal_assessment import GoalAssessmentService
from vestry.application.services.goal_tool_contract import (
    GoalReadToolName,
    GoalToolQueryArguments,
    make_goal_query_scope,
    validate_goal_tool_arguments,
    validate_goal_tool_result,
)
from vestry.domain.goals import goal_factor_catalog_payload
from vestry.ledger.business_date import (
    get_actor_timezone,
    ledger_business_date,
    normalize_timezone_name,
)
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.market.tools import MarketDataProvider


async def _build_goal_read_context(
    market_data_provider: MarketDataProvider,
) -> tuple[GoalAssessmentService, str, str]:
    goal_repository = LedgerGoalRepository(market_data_provider=market_data_provider)
    analytics_repository = LedgerAnalyticsRepository(
        market_data_provider=market_data_provider
    )
    service = GoalAssessmentService(
        market_data_provider=market_data_provider,
        goal_repository=goal_repository,
        analytics_repository=analytics_repository,
    )
    return (
        service,
        await goal_repository.resolved_ledger_id(),
        await analytics_repository.get_reporting_currency(),
    )


def _availability_for_goal_payload(
    payload: dict[str, Any],
) -> str:
    observations: list[str] = []
    assessments: list[str] = []

    def collect_factor_assessments(value: Any) -> None:
        if not isinstance(value, list):
            return
        for factor in value:
            if not isinstance(factor, dict):
                continue
            observation = factor.get("observation")
            if isinstance(observation, dict):
                observations.append(str(observation.get("availability") or ""))

    goals = payload.get("goals")
    if isinstance(goals, list):
        for goal in goals:
            if not isinstance(goal, dict):
                continue
            assessment = goal.get("assessment")
            if isinstance(assessment, dict):
                assessments.append(str(assessment.get("availability") or ""))
                collect_factor_assessments(assessment.get("factors"))
    goal = payload.get("goal")
    if isinstance(goal, dict):
        assessment = goal.get("assessment")
        if isinstance(assessment, dict):
            assessments.append(str(assessment.get("availability") or ""))
            collect_factor_assessments(assessment.get("factors"))
    series = payload.get("series")
    if isinstance(series, list):
        for item in series:
            if not isinstance(item, dict):
                continue
            for point in item.get("points") or []:
                if not isinstance(point, dict):
                    continue
                assessments.append(str(point.get("availability") or ""))
                collect_factor_assessments(point.get("factors"))
    declared = [state for state in assessments if state]
    states = declared or observations
    if not states:
        return "available"
    if all(state == "available" for state in states):
        return "available"
    if any(state in {"available", "partial"} for state in states):
        return "partial"
    return "unavailable"


def _contractualize_goal_result(
    *,
    tool_name: GoalReadToolName,
    arguments: GoalToolQueryArguments,
    result: dict[str, Any],
    ledger_id: str,
    reporting_currency: str,
    as_of: date,
    goal_id: str | None = None,
    goal_ids: list[str] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    query_scope = make_goal_query_scope(
        ledger_id=ledger_id,
        tool_name=tool_name,
        as_of=as_of.isoformat(),
        timezone=normalize_timezone_name(get_actor_timezone()),
        reporting_currency=reporting_currency,
        arguments=arguments,
        goal_id=goal_id,
        goal_ids=goal_ids,
        start_date=start_date.isoformat() if start_date else None,
        end_date=end_date.isoformat() if end_date else None,
    )
    return validate_goal_tool_result(
        tool_name,
        {
            **result,
            "tool_name": tool_name,
            "query_scope": query_scope,
        },
    )


def build_goal_handlers(
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    async def goal_portfolio_read(arguments: dict[str, Any]) -> dict[str, Any]:
        query_arguments = validate_goal_tool_arguments(
            "goal_portfolio_read",
            arguments,
        )
        service, ledger_id, reporting_currency = await _build_goal_read_context(
            market_data_provider
        )
        lifecycle_states = tuple(query_arguments.lifecycle_states)
        result = await service.portfolio(
            lifecycle_states=lifecycle_states,
        )
        result.update(
            summary_text="Read the requested Goals and their current factor health.",
            availability=_availability_for_goal_payload(result),
        )
        result = _contractualize_goal_result(
            tool_name="goal_portfolio_read",
            arguments=query_arguments,
            result=result,
            ledger_id=ledger_id,
            reporting_currency=reporting_currency,
            as_of=result["as_of"],
        )
        return result

    async def goal_definition_read(arguments: dict[str, Any]) -> dict[str, Any]:
        query_arguments = validate_goal_tool_arguments(
            "goal_definition_read",
            arguments,
        )
        service, ledger_id, reporting_currency = await _build_goal_read_context(
            market_data_provider
        )
        goal_id = query_arguments.goal_id
        goal = await service.definition(goal_id)
        result = {
            "goal": goal,
            "found": goal is not None,
            "summary_text": (
                "Read the Goal definition and current factor health."
                if goal is not None
                else "The requested Goal was not found."
            ),
            "availability": (
                _availability_for_goal_payload({"goal": goal})
                if goal is not None
                else "available"
            ),
        }
        result = _contractualize_goal_result(
            tool_name="goal_definition_read",
            arguments=query_arguments,
            result=result,
            ledger_id=ledger_id,
            reporting_currency=reporting_currency,
            as_of=ledger_business_date(),
            goal_id=goal_id,
        )
        return result

    async def goal_factor_catalog_read(arguments: dict[str, Any]) -> dict[str, Any]:
        query_arguments = validate_goal_tool_arguments(
            "goal_factor_catalog_read",
            arguments,
        )
        _service, ledger_id, reporting_currency = await _build_goal_read_context(
            market_data_provider
        )
        catalog = goal_factor_catalog_payload()
        result = _contractualize_goal_result(
            tool_name="goal_factor_catalog_read",
            arguments=query_arguments,
            result={
                **catalog,
                "count": len(catalog["factors"]),
                "summary_text": "Read the supported Goal factor catalog.",
                "availability": "available",
            },
            ledger_id=ledger_id,
            reporting_currency=reporting_currency,
            as_of=ledger_business_date(),
        )
        return result

    async def goal_health_series_read(arguments: dict[str, Any]) -> dict[str, Any]:
        query_arguments = validate_goal_tool_arguments(
            "goal_health_series_read",
            arguments,
        )
        service, ledger_id, reporting_currency = await _build_goal_read_context(
            market_data_provider
        )
        goal_ids = tuple(query_arguments.goal_ids)
        raw_factor_keys = query_arguments.factor_keys
        factor_keys = tuple(raw_factor_keys) if raw_factor_keys is not None else None
        start_date = query_arguments.start_date
        end_date = query_arguments.end_date
        result = await service.health_series_batch(
            goal_ids,
            factor_keys=factor_keys,
            start_date=start_date,
            end_date=end_date,
            include_partial=query_arguments.include_partial,
        )
        payload = dict(result)
        payload.update(
            summary_text="Read the requested Goal health history.",
            availability=_availability_for_goal_payload(payload),
        )
        payload = _contractualize_goal_result(
            tool_name="goal_health_series_read",
            arguments=query_arguments,
            result=payload,
            ledger_id=ledger_id,
            reporting_currency=reporting_currency,
            as_of=end_date,
            goal_ids=list(goal_ids),
            start_date=start_date,
            end_date=end_date,
        )
        return payload

    return {
        "goal_portfolio_read": goal_portfolio_read,
        "goal_definition_read": goal_definition_read,
        "goal_factor_catalog_read": goal_factor_catalog_read,
        "goal_health_series_read": goal_health_series_read,
    }
