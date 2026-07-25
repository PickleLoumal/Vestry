"""Authenticated, user-scoped attribution evaluation observability."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from vestry.attribution.observability import (
    AttributionEvaluationAggregate,
    AttributionEvaluationPage,
    AttributionEvaluationRecord,
)
from vestry.infrastructure.rag.attribution_evaluations import (
    RagAttributionEvaluationStore,
)
from vestry.presentation.dependencies import (
    CurrentUser,
    get_attribution_evaluation_store,
    get_current_user,
)

router = APIRouter(
    prefix="/agents/attribution/evaluations",
    tags=["Attribution Evaluations"],
    dependencies=[Depends(get_current_user)],
)

EvaluationStore = Annotated[
    RagAttributionEvaluationStore | None,
    Depends(get_attribution_evaluation_store),
]
AuthenticatedUser = Annotated[CurrentUser, Depends(get_current_user)]


def _require_store(
    store: RagAttributionEvaluationStore | None,
) -> RagAttributionEvaluationStore:
    if store is None:
        raise HTTPException(
            status_code=503,
            detail="Attribution evaluation storage is unavailable",
        )
    return store


def _validate_window(since: datetime | None, until: datetime | None) -> None:
    if since is not None and until is not None and since >= until:
        raise HTTPException(status_code=422, detail="since must be earlier than until")


@router.get("/runs/{run_id}", response_model=AttributionEvaluationRecord)
async def get_run_attribution_evaluation(
    run_id: str,
    current_user: AuthenticatedUser,
    store: EvaluationStore,
) -> AttributionEvaluationRecord:
    result = await _require_store(store).get_for_run(
        run_id=run_id,
        user_id=current_user.actor,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Attribution evaluation not found")
    return result


@router.get("", response_model=AttributionEvaluationPage)
async def list_attribution_evaluations(
    current_user: AuthenticatedUser,
    store: EvaluationStore,
    session_id: Annotated[str | None, Query(min_length=1)] = None,
    evaluator_version: Annotated[str | None, Query(min_length=1)] = None,
    since: Annotated[datetime | None, Query()] = None,
    until: Annotated[datetime | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AttributionEvaluationPage:
    _validate_window(since, until)
    return await _require_store(store).list(
        user_id=current_user.actor,
        session_id=session_id,
        evaluator_version=evaluator_version,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )


@router.get("/metrics", response_model=AttributionEvaluationAggregate)
async def get_attribution_evaluation_metrics(
    current_user: AuthenticatedUser,
    store: EvaluationStore,
    session_id: Annotated[str | None, Query(min_length=1)] = None,
    evaluator_version: Annotated[str | None, Query(min_length=1)] = None,
    since: Annotated[datetime | None, Query()] = None,
    until: Annotated[datetime | None, Query()] = None,
) -> AttributionEvaluationAggregate:
    _validate_window(since, until)
    return await _require_store(store).aggregate(
        user_id=current_user.actor,
        session_id=session_id,
        evaluator_version=evaluator_version,
        since=since,
        until=until,
    )


__all__ = ["router"]
