"""
Ledgers router.

Provides ledger settings and ledger-scoped analytics endpoints.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.application.services.ledger_reads import LedgerReadService
from vestry.ledger.analysis_scope import CategoryView, FinancialAnalysisScope
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.fx_errors import missing_fx_http_exception
from vestry.presentation.schemas.ledger_reads import (
    LedgerPaymentOccurrencesReadResponse,
    LedgerUpcomingPaymentsReadResponse,
)
from vestry.presentation.schemas.ledgers import (
    LedgerCreateRequest,
    LedgerDeleteResponse,
    LedgerListResponse,
    LedgerResponse,
    LedgerUpdateRequest,
)

router = APIRouter()


@router.get(
    "", response_model=LedgerListResponse, dependencies=[Depends(get_current_user)]
)
async def list_ledgers(
    current_user: CurrentUser = Depends(get_current_user),
) -> LedgerListResponse:
    repo = LedgerRepository(owner_user_id=current_user.actor)
    items = await repo.list_ledgers()
    return LedgerListResponse(
        items=[LedgerResponse.model_validate(item) for item in items], total=len(items)
    )


@router.post(
    "", response_model=LedgerResponse, dependencies=[Depends(get_current_user)]
)
async def create_ledger(
    request: LedgerCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> LedgerResponse:
    repo = LedgerRepository(owner_user_id=current_user.actor)
    created = await repo.create_ledger(
        name=request.name, reporting_currency=request.reporting_currency
    )
    return LedgerResponse.model_validate(created)


@router.get(
    "/upcoming-payments",
    response_model=LedgerUpcomingPaymentsReadResponse,
    dependencies=[Depends(get_current_user)],
)
async def read_upcoming_payments(
    current_user: CurrentUser = Depends(get_current_user),
    horizon_days: int = Query(7, ge=0, le=365),
    include_overdue: bool = Query(True),
    source_types: list[
        Literal["subscription", "installment", "card_statement"]
    ]
    | None = Query(None),
) -> LedgerUpcomingPaymentsReadResponse:
    as_of = ledger_business_date()
    with ledger_owner_scope(current_user.actor):
        payload = await LedgerReadService().upcoming_payments(
            as_of=as_of,
            horizon_days=horizon_days,
            include_overdue=include_overdue,
            source_types=source_types,
        )
    return LedgerUpcomingPaymentsReadResponse.model_validate(payload)


@router.get(
    "/payment-occurrences",
    response_model=LedgerPaymentOccurrencesReadResponse,
)
async def read_payment_occurrences(
    current_user: CurrentUser = Depends(get_current_user),
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    as_of: date | None = Query(None),
) -> LedgerPaymentOccurrencesReadResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            payload = await LedgerReadService().payment_occurrences(
                start_date=start_date,
                end_date=end_date,
                as_of=as_of,
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return LedgerPaymentOccurrencesReadResponse.model_validate(payload)


@router.get(
    "/{ledger_id}",
    response_model=LedgerResponse,
    dependencies=[Depends(get_current_user)],
)
async def get_ledger(
    current_user: CurrentUser = Depends(get_current_user),
    ledger_id: str = Path(..., description="Ledger ID"),
) -> LedgerResponse:
    repo = LedgerRepository(owner_user_id=current_user.actor)
    item = await repo.get_ledger(ledger_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Ledger not found")
    return LedgerResponse.model_validate(item)


@router.patch(
    "/{ledger_id}",
    response_model=LedgerResponse,
    dependencies=[Depends(get_current_user)],
)
async def update_ledger(
    request: LedgerUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    ledger_id: str = Path(..., description="Ledger ID"),
) -> LedgerResponse:
    repo = LedgerRepository(owner_user_id=current_user.actor)
    updated = await repo.update_ledger(
        ledger_id,
        name=request.name,
        reporting_currency=request.reporting_currency,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Ledger not found")
    return LedgerResponse.model_validate(updated)


@router.delete(
    "/{ledger_id}",
    response_model=LedgerDeleteResponse,
    dependencies=[Depends(get_current_user)],
)
async def delete_ledger(
    current_user: CurrentUser = Depends(get_current_user),
    ledger_id: str = Path(..., description="Ledger ID"),
) -> LedgerDeleteResponse:
    repo = LedgerRepository(owner_user_id=current_user.actor)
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
    dependencies=[Depends(get_current_user)],
)
async def get_ledger_net_worth(
    current_user: CurrentUser = Depends(get_current_user),
    ledger_id: str = Path(..., description="Ledger ID"),
    avg_monthly_expense: float = Query(0.0, ge=0),
) -> dict[str, Any]:
    repo = LedgerAnalyticsRepository(
        ledger_id=ledger_id,
        owner_user_id=current_user.actor,
    )
    try:
        return await repo.get_net_worth(avg_monthly_expense=avg_monthly_expense)
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc


@router.get(
    "/{ledger_id}/analytics/cashflow",
    dependencies=[Depends(get_current_user)],
)
async def get_ledger_cashflow(
    current_user: CurrentUser = Depends(get_current_user),
    ledger_id: str = Path(..., description="Ledger ID"),
    months: int = Query(12, ge=1, le=60),
) -> dict[str, Any]:
    repo = LedgerAnalyticsRepository(
        ledger_id=ledger_id,
        owner_user_id=current_user.actor,
    )
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.TRAILING_MONTHS,
        months=months,
        as_of=ledger_business_date(),
    )
    try:
        items = await repo.get_monthly_cashflow(window=window)
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    return {"items": items, "total": len(items), "window": window.metadata()}


@router.get(
    "/{ledger_id}/analytics/category-breakdown",
    dependencies=[Depends(get_current_user)],
)
async def get_ledger_category_breakdown(
    current_user: CurrentUser = Depends(get_current_user),
    ledger_id: str = Path(..., description="Ledger ID"),
    account_type: str = Query("Expense"),
    months: int = Query(6, ge=1, le=60),
    category_view: CategoryView = Query(CategoryView.ROOT),
) -> dict[str, Any]:
    repo = LedgerAnalyticsRepository(
        ledger_id=ledger_id,
        owner_user_id=current_user.actor,
    )
    try:
        window = CashFlowWindow.resolve(
            mode=CashFlowWindowMode.COMPLETE_MONTHS,
            months=months,
            as_of=ledger_business_date(),
        )
        scope = FinancialAnalysisScope.create(
            ledger_id=await repo.resolved_ledger_id(),
            window=window,
            reporting_currency=await repo.get_reporting_currency(),
            category_view=category_view,
        )
        rows = await repo.get_category_breakdown(
            account_type=account_type,
            scope=scope,
        )
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    return {
        "items": rows,
        "total": len(rows),
        "analysis_scope": scope.metadata(),
    }
