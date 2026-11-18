"""
Budgets router.

Week/month/year budget targets and spending comparison.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.application.services.budget_plan import (
    BudgetHistoryReadResult,
    BudgetPlanAvailable,
    BudgetPlanReadResult,
    BudgetPlanService,
    SpendingForecastReadResult,
)
from vestry.application.services.ledger_read_context import ledger_read_context
from vestry.presentation.dependencies.ledger import BudgetRepositoryDep
from vestry.presentation.schemas.budgets import (
    BudgetComparisonResponse,
    BudgetDeleteResponse,
    BudgetListResponse,
    BudgetPlanSaveRequest,
    BudgetResponse,
    BudgetUpsertRequest,
)
from vestry.presentation.schemas.financial_wire import financial_wire_type

router = APIRouter()


async def budget_read_context():
    async with ledger_read_context():
        yield


@router.get("", response_model=BudgetListResponse)
async def list_budgets(
    repo: BudgetRepositoryDep,
    period_type: str | None = Query(default=None),
    scope_family: str | None = Query(
        default=None,
        description="Filter by scope family: 'category' | 'tag' | 'all' (default: all)",
    ),
) -> BudgetListResponse:
    rows = await repo.list(period_type=period_type, scope_family=scope_family)
    return BudgetListResponse(
        items=[BudgetResponse.model_validate(row) for row in rows], total=len(rows)
    )


@router.put("", response_model=BudgetResponse)
async def upsert_budget(
    request: BudgetUpsertRequest,
    repo: BudgetRepositoryDep,
) -> BudgetResponse:
    try:
        row = await repo.upsert(
            period_type=request.period_type,
            period_value=request.period_value,
            amount=request.amount,
            currency=request.currency,
            comparison_amount_base=request.comparison_amount_base,
            comparison_currency=request.comparison_currency,
            comparison_policy=request.comparison_policy,
            category_id=request.category_id,
            scope_type=request.scope_type,
            scope_value=request.scope_value,
            scope_ref_id=request.scope_ref_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return BudgetResponse.model_validate(row)


@router.get(
    "/plan",
    response_model=financial_wire_type(BudgetPlanReadResult, include_provenance=False),
    dependencies=[Depends(budget_read_context)],
)
async def get_budget_plan(
    repo: BudgetRepositoryDep,
    month: str = Query(..., description="Budget month in YYYY-MM format"),
    as_of_date: date = Query(
        ...,
        description="User-local date used for pacing and spend cut-off",
    ),
    assume_total: Annotated[
        Decimal | None,
        Query(
            gt=0,
            allow_inf_nan=False,
            description=(
                "When no saved plan exists, backfill this total budget so real "
                "spending can still be returned."
            ),
        ),
    ] = None,
) -> BudgetPlanReadResult:
    try:
        return await BudgetPlanService(repo).get_plan(
            month=month,
            as_of_date=as_of_date,
            assume_total=assume_total,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "/forecast",
    response_model=financial_wire_type(
        SpendingForecastReadResult, include_provenance=False
    ),
    dependencies=[Depends(budget_read_context)],
)
async def get_spending_forecast(
    repo: BudgetRepositoryDep,
    as_of_date: date = Query(...),
    account_id: str | None = Query(None),
):
    try:
        return await BudgetPlanService(repo).get_forecast(
            as_of_date=as_of_date, account_id=account_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "/plan/history",
    response_model=financial_wire_type(
        BudgetHistoryReadResult, include_provenance=False
    ),
)
async def get_budget_history(
    repo: BudgetRepositoryDep,
    assume_total: Annotated[
        Decimal,
        Query(
            gt=0,
            allow_inf_nan=False,
            description="Fallback monthly total when no saved plan exists",
        ),
    ],
    start_month: date = Query(
        ...,
        description="Inclusive first month, aligned to YYYY-MM-01",
    ),
    end_month: date = Query(
        ...,
        description="Inclusive last month, aligned to YYYY-MM-01",
    ),
    as_of_date: date = Query(
        ...,
        description="User-local cut-off date for the current month",
    ),
) -> BudgetHistoryReadResult:
    try:
        return await BudgetPlanService(repo).get_history(
            start_month=start_month,
            end_month=end_month,
            as_of_date=as_of_date,
            assume_total=assume_total,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put(
    "/plan",
    response_model=financial_wire_type(BudgetPlanAvailable, include_provenance=False),
)
async def save_budget_plan(
    request: BudgetPlanSaveRequest,
    repo: BudgetRepositoryDep,
) -> BudgetPlanAvailable:
    try:
        payload = await repo.save_plan(
            scope=request.scope,
            month=request.month,
            total_amount=request.total_amount,
            currency=request.currency,
            allocations=[allocation.model_dump() for allocation in request.allocations],
            tag_allocations=[
                allocation.model_dump() for allocation in request.tag_allocations
            ],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    validated = BudgetPlanService.validate(payload)
    if not isinstance(validated, BudgetPlanAvailable):
        raise HTTPException(
            status_code=500,
            detail="Saved budget plan did not resolve as available",
        )
    return validated


@router.get(
    "/comparison",
    response_model=BudgetComparisonResponse,
)
async def budget_comparison(
    repo: BudgetRepositoryDep,
    period_type: str = Query(..., description="week|month|day|year|quarter"),
    period_value: str = Query(
        ...,
        description="2026-W07 | 2026-02 | 2026-02-14 | 2026 | 2026-Q1",
    ),
    template_period_value: str | None = Query(
        None,
        description=(
            "Optional YYYY-MM: repeat that month's saved budgets across each "
            "month in the comparison window. Spending still uses the real "
            "calendar window."
        ),
    ),
    scope_family: str | None = Query(
        None,
        description="Filter comparison to a scope family: 'category' | 'tag' | 'all'",
    ),
) -> BudgetComparisonResponse:
    try:
        payload = await repo.get_budget_vs_spending(
            period_type=period_type,
            period_value=period_value,
            template_period_value=template_period_value,
            scope_family=scope_family,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return BudgetComparisonResponse.model_validate(payload)


@router.delete(
    "/{budget_id}",
    response_model=BudgetDeleteResponse,
)
async def delete_budget(
    repo: BudgetRepositoryDep,
    budget_id: str = Path(..., description="Budget ID"),
) -> BudgetDeleteResponse:
    deleted = await repo.delete(budget_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Budget not found")
    return BudgetDeleteResponse(success=True, message="Budget deleted")
