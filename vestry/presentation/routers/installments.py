"""
Installments router.

Bank installment plan management (IPP / statement installments) with
payment posting and auto-post scheduling.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.application.services.installments import (
    InstallmentSettlementCommand,
    InstallmentSettlementService,
)
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.presentation.dependencies import get_current_user
from vestry.presentation.schemas.installments import (
    InstallmentAutoPostResponse,
    InstallmentCreateRequest,
    InstallmentDeleteResponse,
    InstallmentListResponse,
    InstallmentPayRequest,
    InstallmentPayResponse,
    InstallmentResponse,
    InstallmentSettlePreviewRequest,
    InstallmentSettlePreviewResponse,
    InstallmentSettleRequest,
    InstallmentSettleResponse,
    InstallmentUpdateRequest,
)

router = APIRouter()


def _repo() -> LedgerInstallmentRepository:
    return LedgerInstallmentRepository()


def _service() -> InstallmentSettlementService:
    return InstallmentSettlementService()


@router.get(
    "",
    response_model=InstallmentListResponse,
    dependencies=[Depends(get_current_user)],
)
async def list_installments(
    active_only: bool = Query(False, description="Only return active plans"),
) -> InstallmentListResponse:
    repo = _repo()
    rows = await repo.list(active_only=active_only)
    return InstallmentListResponse(
        items=[InstallmentResponse.model_validate(row) for row in rows],
        total=len(rows),
    )


@router.post(
    "/settle/preview",
    response_model=InstallmentSettlePreviewResponse,
    dependencies=[Depends(get_current_user)],
)
async def preview_installment_settle(
    request: InstallmentSettlePreviewRequest,
) -> InstallmentSettlePreviewResponse:
    service = _service()
    payload = await service.preview(
        InstallmentSettlementCommand.from_mapping(request.model_dump())
    )
    return InstallmentSettlePreviewResponse.model_validate(payload)


@router.post(
    "/settle",
    response_model=InstallmentSettleResponse,
    dependencies=[Depends(get_current_user)],
)
async def settle_installment(
    request: InstallmentSettleRequest,
) -> InstallmentSettleResponse:
    service = _service()
    try:
        payload = await service.settle(
            InstallmentSettlementCommand.from_mapping(request.model_dump())
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return InstallmentSettleResponse.model_validate(payload)


@router.post(
    "", response_model=InstallmentResponse, dependencies=[Depends(get_current_user)]
)
async def create_installment(request: InstallmentCreateRequest) -> InstallmentResponse:
    repo = _repo()
    try:
        row = await repo.create(
            name=request.name,
            total_amount=request.total_amount,
            original_amount=request.original_amount,
            currency=request.currency,
            frequency=request.frequency,
            installments_total=request.installments_total,
            installments_paid=request.installments_paid,
            installment_amount=request.installment_amount,
            fee_total=request.fee_total,
            fee_per_period=request.fee_per_period,
            start_date=request.start_date,
            next_due_date=request.next_due_date,
            account_id=request.account_id,
            category_id=request.category_id,
            tags=request.tags,
            source_transaction_id=request.source_transaction_id,
            auto_post=request.auto_post,
            exclude_from_budget=request.exclude_from_budget,
            exclude_from_ei=request.exclude_from_ei,
            notes=request.notes,
            onboarding_idempotency_key=request.onboarding_idempotency_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return InstallmentResponse.model_validate(row)


@router.patch(
    "/{installment_id}",
    response_model=InstallmentResponse,
    dependencies=[Depends(get_current_user)],
)
async def update_installment(
    request: InstallmentUpdateRequest,
    installment_id: str = Path(..., description="Installment ID"),
) -> InstallmentResponse:
    repo = _repo()
    changes = request.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="No fields to update")
    try:
        row = await repo.update(installment_id, **changes)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Installment not found")
    return InstallmentResponse.model_validate(row)


@router.post(
    "/{installment_id}/pay",
    response_model=InstallmentPayResponse,
    dependencies=[Depends(get_current_user)],
)
async def pay_installment(
    request: InstallmentPayRequest,
    installment_id: str = Path(..., description="Installment ID"),
) -> InstallmentPayResponse:
    repo = _repo()
    try:
        row = await repo.pay(
            installment_id=installment_id,
            payment_date=request.payment_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(
            status_code=404, detail="Installment not found, fully paid, or cancelled"
        )
    return InstallmentPayResponse(
        success=True,
        installment=InstallmentResponse.model_validate(row),
        message="Installment payment recorded",
    )


@router.post(
    "/auto-post",
    response_model=InstallmentAutoPostResponse,
    dependencies=[Depends(get_current_user)],
)
async def run_installment_auto_post() -> InstallmentAutoPostResponse:
    repo = _repo()
    result = await repo.run_auto_post()
    return InstallmentAutoPostResponse.model_validate(result)


@router.delete(
    "/{installment_id}",
    response_model=InstallmentDeleteResponse,
    dependencies=[Depends(get_current_user)],
)
async def delete_installment(
    installment_id: str = Path(..., description="Installment ID"),
) -> InstallmentDeleteResponse:
    repo = _repo()
    try:
        deleted = await repo.delete(installment_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Installment not found")
    return InstallmentDeleteResponse(success=True, message="Installment deleted")
