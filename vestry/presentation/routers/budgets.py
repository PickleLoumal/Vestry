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


def _repo(ledger_id: str) -> LedgerBudgetRepository:
    return LedgerBudgetRepository(ledger_id=ledger_id)


@router.get(
    "", response_model=BudgetListResponse, dependencies=[Depends(verify_bearer_token)]
)
async def list_budgets(
    ledger_id: str = Query(..., description="Ledger ID"),
    period_type: str | None = Query(default=None),
) -> BudgetListResponse:
    repo = _repo(ledger_id)
    rows = await repo.list(period_type=period_type)
    return BudgetListResponse(
        items=[BudgetResponse.model_validate(row) for row in rows], total=len(rows)
    )


@router.put(
    "", response_model=BudgetResponse, dependencies=[Depends(verify_bearer_token)]
)
async def upsert_budget(request: BudgetUpsertRequest) -> BudgetResponse:
    repo = _repo(request.ledger_id)
    try:
        row = await repo.upsert(
            period_type=request.period_type,
            period_value=request.period_value,
            amount=request.amount,
            currency=request.currency,
            category_id=request.category_id,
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
    ledger_id: str = Query(..., description="Ledger ID"),
    period_type: str = Query(..., description="week|month|year"),
    period_value: str = Query(..., description="2026-W07 | 2026-02 | 2026"),
) -> BudgetComparisonResponse:
    repo = _repo(ledger_id)
    try:
        payload = await repo.get_budget_vs_spending(
            period_type=period_type, period_value=period_value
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
    ledger_id: str = Query(..., description="Ledger ID"),
) -> BudgetDeleteResponse:
    repo = _repo(ledger_id)
    deleted = await repo.delete(budget_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Budget not found")
    return BudgetDeleteResponse(success=True, message="Budget deleted")
