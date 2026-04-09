"""
Budgets router.

Week/month/year budget targets and spending comparison.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.budgets import (
    BudgetComparisonResponse,
    BudgetDeleteResponse,
    BudgetListResponse,
    BudgetResponse,
    BudgetUpsertRequest,
)

router = APIRouter()


def _repo() -> LedgerBudgetRepository:
    return LedgerBudgetRepository()


@router.get(
    "", response_model=BudgetListResponse, dependencies=[Depends(verify_bearer_token)]
)
async def list_budgets(
    period_type: str | None = Query(default=None),
    scope_family: str | None = Query(
        default=None,
        description="Filter by scope family: 'category' | 'tag' | 'all' (default: all)",
    ),
) -> BudgetListResponse:
    repo = _repo()
    rows = await repo.list(period_type=period_type, scope_family=scope_family)
    return BudgetListResponse(
        items=[BudgetResponse.model_validate(row) for row in rows], total=len(rows)
    )


@router.put(
    "", response_model=BudgetResponse, dependencies=[Depends(verify_bearer_token)]
)
async def upsert_budget(request: BudgetUpsertRequest) -> BudgetResponse:
    repo = _repo()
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
    "/comparison",
    response_model=BudgetComparisonResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def budget_comparison(
    period_type: str = Query(..., description="week|month|day|year|quarter"),
    period_value: str = Query(
        ...,
        description="2026-W07 | 2026-02 | 2026-02-14 | 2026 | 2026-Q1",
    ),
    template_period_value: str | None = Query(
        None,
        description=(
            "Optional YYYY-MM: repeat that month's saved budgets across each month in the "
            "comparison window. Spending still uses the real calendar window."
        ),
    ),
    scope_family: str | None = Query(
        None,
        description="Filter comparison to a scope family: 'category' | 'tag' | 'all'",
    ),
) -> BudgetComparisonResponse:
    repo = _repo()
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
    dependencies=[Depends(verify_bearer_token)],
)
async def delete_budget(
    budget_id: str = Path(..., description="Budget ID"),
) -> BudgetDeleteResponse:
    repo = _repo()
    deleted = await repo.delete(budget_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Budget not found")
    return BudgetDeleteResponse(success=True, message="Budget deleted")
