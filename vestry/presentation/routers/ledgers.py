"""
Ledgers router.

Provides multi-ledger CRUD and ledger-scoped analytics endpoints.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.ledgers import (
    LedgerCreateRequest,
    LedgerDeleteResponse,
    LedgerListResponse,
    LedgerResponse,
    LedgerUpdateRequest,
)

router = APIRouter()


@router.get(
    "", response_model=LedgerListResponse, dependencies=[Depends(verify_bearer_token)]
)
async def list_ledgers() -> LedgerListResponse:
    repo = LedgerRepository()
    items = await repo.list_ledgers()
    return LedgerListResponse(
        items=[LedgerResponse.model_validate(item) for item in items], total=len(items)
    )


@router.post(
    "", response_model=LedgerResponse, dependencies=[Depends(verify_bearer_token)]
)
async def create_ledger(request: LedgerCreateRequest) -> LedgerResponse:
    repo = LedgerRepository()
    created = await repo.create_ledger(
        name=request.name, base_currency=request.base_currency
    )
    return LedgerResponse.model_validate(created)


@router.get(
    "/{ledger_id}",
    response_model=LedgerResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def get_ledger(
    ledger_id: str = Path(..., description="Ledger ID"),
) -> LedgerResponse:
    repo = LedgerRepository()
    item = await repo.get_ledger(ledger_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Ledger not found")
    return LedgerResponse.model_validate(item)


@router.patch(
    "/{ledger_id}",
    response_model=LedgerResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def update_ledger(
    request: LedgerUpdateRequest,
    ledger_id: str = Path(..., description="Ledger ID"),
) -> LedgerResponse:
    repo = LedgerRepository()
    updated = await repo.update_ledger(
        ledger_id,
        name=request.name,
        base_currency=request.base_currency,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Ledger not found")
    return LedgerResponse.model_validate(updated)


@router.delete(
    "/{ledger_id}",
    response_model=LedgerDeleteResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def delete_ledger(
    ledger_id: str = Path(..., description="Ledger ID"),
) -> LedgerDeleteResponse:
    repo = LedgerRepository()
    existing = await repo.get_ledger(ledger_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Ledger not found")
    deleted = await repo.delete_ledger(ledger_id)
    if not deleted:
        raise HTTPException(
            status_code=409, detail="Cannot delete the final remaining ledger"
        )
    return LedgerDeleteResponse(success=True, message="Ledger deleted")


@router.get(
    "/{ledger_id}/analytics/net-worth",
    dependencies=[Depends(verify_bearer_token)],
)
async def get_ledger_net_worth(
    ledger_id: str = Path(..., description="Ledger ID"),
    avg_monthly_expense: float = Query(0.0, ge=0),
) -> dict[str, Any]:
    repo = LedgerAnalyticsRepository(ledger_id=ledger_id)
    return await repo.get_net_worth(avg_monthly_expense=avg_monthly_expense)


@router.get(
    "/{ledger_id}/analytics/cashflow",
    dependencies=[Depends(verify_bearer_token)],
)
async def get_ledger_cashflow(
    ledger_id: str = Path(..., description="Ledger ID"),
    months: int = Query(12, ge=1, le=60),
) -> dict[str, Any]:
    repo = LedgerAnalyticsRepository(ledger_id=ledger_id)
    items = await repo.get_monthly_cashflow(months=months)
    return {"items": items, "total": len(items)}


@router.get(
    "/{ledger_id}/analytics/category-breakdown",
    dependencies=[Depends(verify_bearer_token)],
)
async def get_ledger_category_breakdown(
    ledger_id: str = Path(..., description="Ledger ID"),
    account_type: str = Query("Expense"),
) -> dict[str, Any]:
    repo = LedgerAnalyticsRepository(ledger_id=ledger_id)
    rows = await repo.get_category_breakdown(account_type=account_type)
    return {
        "items": [
            {"name": name, "amount_display": amount_display}
            for name, amount_display in rows
        ],
        "total": len(rows),
    }
