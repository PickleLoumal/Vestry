"""
Ledgers router.

Provides ledger settings and ledger-scoped analytics endpoints.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.application.services.ledger_commands.context import CommandRequestContext
from vestry.application.services.ledger_commands.service import submit_proposal
from vestry.application.services.ledger_history_action import (
    LedgerHistoryPreviewReference,
    LedgerHistoryReadRequest,
    LedgerHistoryReadResult,
    prepare_ledger_history,
    read_ledger_history,
)
from vestry.application.services.ledger_history_repair import LedgerRepairConflict
from vestry.application.services.ledger_reads import (
    LedgerReadService,
    PaymentOccurrenceRangeError,
)
from vestry.application.services.proposal_models import GroupedProposalToolResult
from vestry.application.services.proposals import ProposalService
from vestry.domain.fx import MissingFxRatesError
from vestry.ledger.analysis_scope import CategoryView, FinancialAnalysisScope
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
    get_market_data_engine,
    get_proposal_service,
)
from vestry.presentation.fx_errors import missing_fx_http_exception
from vestry.presentation.schemas.ledger_reads import (
    LedgerPaymentOccurrencesReadResponse,
    LedgerUpcomingPaymentsReadResponse,
)
from vestry.presentation.schemas.ledgers import (
    LedgerListResponse,
    LedgerResponse,
    LedgerUpdateRequest,
)

logger = structlog.get_logger(__name__)
router = APIRouter()


@router.post("/history/preview", response_model=LedgerHistoryReadResult)
async def preview_ledger_history(
    request: LedgerHistoryReadRequest,
    session_id: UUID = Query(...),
    current_user: CurrentUser = Depends(get_current_user),
    market_data_provider: Any = Depends(get_market_data_engine),
) -> LedgerHistoryReadResult:
    try:
        with ledger_owner_scope(current_user.actor):
            result = await read_ledger_history(
                request,
                owner=current_user.actor,
                session_id=str(session_id),
                market_data_provider=market_data_provider,
            )
        return LedgerHistoryReadResult.model_validate(result)
    except LedgerRepairConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/history/proposals", response_model=GroupedProposalToolResult)
async def propose_ledger_history_repair(
    request: LedgerHistoryPreviewReference,
    session_id: UUID = Query(...),
    current_user: CurrentUser = Depends(get_current_user),
    proposal_service: ProposalService = Depends(get_proposal_service),
) -> GroupedProposalToolResult:
    try:
        with ledger_owner_scope(current_user.actor):
            prepared = await prepare_ledger_history(
                request,
                owner=current_user.actor,
                session_id=str(session_id),
            )
        result = await submit_proposal(
            prepared,
            proposal_service=proposal_service,
            context=CommandRequestContext(str(session_id), current_user.actor),
            approval_grant_id=None,
        )
        return GroupedProposalToolResult.model_validate(result)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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


@router.get(
    "/upcoming-payments",
    response_model=LedgerUpcomingPaymentsReadResponse,
    dependencies=[Depends(get_current_user)],
)
async def read_upcoming_payments(
    current_user: CurrentUser = Depends(get_current_user),
    horizon_days: int = Query(7, ge=0, le=365),
    include_overdue: bool = Query(True),
    source_types: list[Literal["subscription", "installment", "card_statement"]]
    | None = Query(None),
) -> LedgerUpcomingPaymentsReadResponse:
    as_of = ledger_business_date()
    with ledger_owner_scope(current_user.actor):
        payload = await LedgerReadService(
            market_data_provider=get_market_data_engine()
        ).upcoming_payments(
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
            payload = await LedgerReadService(
                market_data_provider=get_market_data_engine()
            ).payment_occurrences(
                start_date=start_date,
                end_date=end_date,
                as_of=as_of,
            )
    except PaymentOccurrenceRangeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("payment_occurrences_read_failed")
        raise HTTPException(
            status_code=502, detail="Unable to load payment occurrences."
        ) from exc
    return LedgerPaymentOccurrencesReadResponse.model_validate(payload)


@router.get(
    "/{ledger_id}",
    response_model=LedgerResponse,
    dependencies=[Depends(get_current_user)],
)
async def get_ledger(
    current_user: CurrentUser = Depends(get_current_user),
    ledger_id: UUID = Path(..., description="Canonical ledger ID"),
) -> LedgerResponse:
    repo = LedgerRepository(owner_user_id=current_user.actor)
    item = await repo.get_ledger(str(ledger_id))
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
    ledger_id: UUID = Path(..., description="Canonical ledger ID"),
) -> LedgerResponse:
    repo = LedgerRepository(owner_user_id=current_user.actor)
    try:
        updated = await repo.update_ledger(
            str(ledger_id),
            name=request.name,
            reporting_currency=request.reporting_currency,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Ledger not found")
    return LedgerResponse.model_validate(updated)


@router.get(
    "/{ledger_id}/analytics/net-worth",
    dependencies=[Depends(get_current_user)],
)
async def get_ledger_net_worth(
    current_user: CurrentUser = Depends(get_current_user),
    ledger_id: UUID = Path(..., description="Canonical ledger ID"),
    avg_monthly_expense: float = Query(0.0, ge=0),
) -> dict[str, Any]:
    repo = LedgerAnalyticsRepository(
        ledger_id=str(ledger_id),
        market_data_provider=get_market_data_engine(),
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
    ledger_id: UUID = Path(..., description="Canonical ledger ID"),
    months: int = Query(12, ge=1, le=60),
) -> dict[str, Any]:
    repo = LedgerAnalyticsRepository(
        ledger_id=str(ledger_id),
        market_data_provider=get_market_data_engine(),
        owner_user_id=current_user.actor,
    )
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.TRAILING_MONTHS,
        months=months,
        as_of=ledger_business_date(),
    )
    try:
        scope = FinancialAnalysisScope.create(
            ledger_id=await repo.resolved_ledger_id(),
            window=window,
            reporting_currency=await repo.get_reporting_currency(),
        )
        items = await repo.get_monthly_cashflow(scope=scope)
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    return {"items": items, "total": len(items), "window": window.metadata()}


@router.get(
    "/{ledger_id}/analytics/category-breakdown",
    dependencies=[Depends(get_current_user)],
)
async def get_ledger_category_breakdown(
    current_user: CurrentUser = Depends(get_current_user),
    ledger_id: UUID = Path(..., description="Canonical ledger ID"),
    account_type: str = Query("Expense"),
    months: int = Query(6, ge=1, le=60),
    category_view: CategoryView = Query(CategoryView.ROOT),
) -> dict[str, Any]:
    repo = LedgerAnalyticsRepository(
        ledger_id=str(ledger_id),
        market_data_provider=get_market_data_engine(),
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
