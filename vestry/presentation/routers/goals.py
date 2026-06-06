"""Goal router — quantified financial guardrails and planning targets."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.logging import get_logger
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
    get_quant_agent,
)
from vestry.presentation.fx_errors import missing_fx_http_exception
from vestry.presentation.schemas.goals import (
    GoalCreateRequest,
    GoalEvaluationResponse,
    GoalListResponse,
    GoalMutationResponse,
    GoalResponse,
    GoalUpdateRequest,
)
from vestry.presentation.schemas.quant import QuantDeepScanRequest

logger = get_logger(__name__)

router = APIRouter(dependencies=[Depends(get_current_user)])


def _get_repository():
    from vestry.ledger.repositories.goal import LedgerGoalRepository

    return LedgerGoalRepository()


def _get_evaluation_service():
    from vestry.application.services.goal_evaluation import GoalEvaluationService

    return GoalEvaluationService(repository=_get_repository())


def _map_goal(row: dict[str, Any]) -> GoalResponse:
    return GoalResponse.model_validate(row)


def _actor_from_current_user(current_user: CurrentUser | dict[str, Any]) -> str | None:
    if isinstance(current_user, dict):
        actor = current_user.get("actor")
        return str(actor) if actor else None
    actor = getattr(current_user, "actor", None)
    return str(actor) if actor else None


@router.get("", response_model=GoalListResponse)
async def list_goals(
    active_only: Annotated[
        bool,
        Query(description="When true, return only active goals for chat guardrails."),
    ] = False,
) -> GoalListResponse:
    repo = _get_repository()
    try:
        rows = await repo.list(active_only=active_only)
        goals = [_map_goal(row) for row in rows]
        return GoalListResponse(goals=goals, total=len(goals))
    except Exception as exc:
        logger.exception("goals_list_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Failed to fetch goals") from exc


@router.get("/{goal_id}", response_model=GoalResponse)
async def get_goal(goal_id: str) -> GoalResponse:
    repo = _get_repository()
    try:
        row = await repo.get_by_id(goal_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return _map_goal(row)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("goal_get_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(status_code=500, detail="Failed to fetch goal") from exc


@router.post("", response_model=GoalMutationResponse)
async def create_goal(request: GoalCreateRequest) -> GoalMutationResponse:
    repo = _get_repository()
    try:
        row = await repo.create(request.model_dump(mode="json"))
        return GoalMutationResponse(
            success=True,
            goal=_map_goal(row),
            message="Goal created successfully",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_create_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Failed to create goal") from exc


@router.post("/evaluate", response_model=GoalEvaluationResponse)
async def evaluate_goals(
    agent: Annotated[Any, Depends(get_quant_agent)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    body: QuantDeepScanRequest = Body(default_factory=QuantDeepScanRequest),
) -> GoalEvaluationResponse:
    try:
        actor = _actor_from_current_user(current_user)
        if actor and hasattr(agent, "sql_repo"):
            agent.sql_repo = LedgerAnalyticsRepository(owner_user_id=actor)
        quant_report = await agent.perform_deep_scan(
            cash_flow_months=body.cash_flow_months,
            shock_income_drop_pct=body.shock_income_drop_pct,
            shock_expense_increase_pct=body.shock_expense_increase_pct,
            fx_rates=body.fx_rates,
            account_id=body.account_id,
            account_activity_days=body.account_activity_days,
            tag=body.tag,
            overview_anchor_date=body.overview_anchor_date,
        )
        snapshots = await _get_evaluation_service().evaluate_active_goals(quant_report)
        return GoalEvaluationResponse.model_validate(
            {"snapshots": snapshots, "total": len(snapshots)}
        )
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except Exception as exc:
        logger.exception("goals_evaluate_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Failed to evaluate goals") from exc


@router.patch("/{goal_id}", response_model=GoalMutationResponse)
async def update_goal(
    goal_id: str,
    request: GoalUpdateRequest,
) -> GoalMutationResponse:
    repo = _get_repository()
    try:
        row = await repo.update(goal_id, request.to_patch())
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return GoalMutationResponse(
            success=True,
            goal=_map_goal(row),
            message="Goal updated successfully",
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_update_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(status_code=500, detail="Failed to update goal") from exc
