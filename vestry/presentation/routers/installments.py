"""
Installments router.

Bank installment plan management (IPP / statement installments) with
payment posting and auto-post scheduling.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.installments import (
    InstallmentAutoPostResponse,
    InstallmentCreateRequest,
    InstallmentDeleteResponse,
    InstallmentListResponse,
    InstallmentPayRequest,
    InstallmentPayResponse,
    InstallmentResponse,
    InstallmentUpdateRequest,
)

router = APIRouter()


def _repo(ledger_id: str) -> LedgerInstallmentRepository:
    return LedgerInstallmentRepository(ledger_id=ledger_id)


@router.get(
    "",
    response_model=InstallmentListResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def list_installments(
    ledger_id: str = Query(..., description="Ledger ID"),
    active_only: bool = Query(False, description="Only return active plans"),
) -> InstallmentListResponse:
    repo = _repo(ledger_id)
    rows = await repo.list(active_only=active_only)
    return InstallmentListResponse(
        items=[InstallmentResponse.model_validate(row) for row in rows],
        total=len(rows),
    )


@router.post(
    "", response_model=InstallmentResponse, dependencies=[Depends(verify_bearer_token)]
)
async def create_installment(request: InstallmentCreateRequest) -> InstallmentResponse:
    repo = _repo(request.ledger_id)
    row = await repo.create(
        name=request.name,
        total_amount=request.total_amount,
        original_amount=request.original_amount,
        currency=request.currency,
        installments_total=request.installments_total,
        installment_amount=request.installment_amount,
        fee_total=request.fee_total,
        fee_per_period=request.fee_per_period,
        start_date=request.start_date,
        next_due_date=request.next_due_date,
        account_id=request.account_id,
        category_id=request.category_id,
        source_transaction_id=request.source_transaction_id,
        auto_post=request.auto_post,
        notes=request.notes,
    )
    return InstallmentResponse.model_validate(row)


@router.patch(
    "/{installment_id}",
    response_model=InstallmentResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def update_installment(
    request: InstallmentUpdateRequest,
    installment_id: str = Path(..., description="Installment ID"),
    ledger_id: str = Query(..., description="Ledger ID"),
) -> InstallmentResponse:
    repo = _repo(ledger_id)
    changes = request.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="No fields to update")
    row = await repo.update(installment_id, **changes)
    if row is None:
        raise HTTPException(status_code=404, detail="Installment not found")
    return InstallmentResponse.model_validate(row)


@router.post(
    "/{installment_id}/pay",
    response_model=InstallmentPayResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def pay_installment(
    request: InstallmentPayRequest,
    installment_id: str = Path(..., description="Installment ID"),
    ledger_id: str = Query(..., description="Ledger ID"),
) -> InstallmentPayResponse:
    repo = _repo(ledger_id)
    row = await repo.pay(
        installment_id=installment_id,
        payment_date=request.payment_date,
        next_due_date=request.next_due_date,
    )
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
    dependencies=[Depends(verify_bearer_token)],
)
async def run_installment_auto_post(
    ledger_id: str = Query(..., description="Ledger ID"),
) -> InstallmentAutoPostResponse:
    repo = _repo(ledger_id)
    result = await repo.run_auto_post()
    return InstallmentAutoPostResponse.model_validate(result)


@router.delete(
    "/{installment_id}",
    response_model=InstallmentDeleteResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def delete_installment(
    installment_id: str = Path(..., description="Installment ID"),
    ledger_id: str = Query(..., description="Ledger ID"),
) -> InstallmentDeleteResponse:
    repo = _repo(ledger_id)
    deleted = await repo.delete(installment_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Installment not found")
    return InstallmentDeleteResponse(success=True, message="Installment deleted")
