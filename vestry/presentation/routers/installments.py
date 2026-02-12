"""
Installments router.

Bank installment plan management with payment posting.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.installments import (
    InstallmentCreateRequest,
    InstallmentDeleteResponse,
    InstallmentListResponse,
    InstallmentPayRequest,
    InstallmentPayResponse,
    InstallmentResponse,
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
) -> InstallmentListResponse:
    repo = _repo(ledger_id)
    rows = await repo.list()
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
        currency=request.currency,
        installments_total=request.installments_total,
        installment_amount=request.installment_amount,
        start_date=request.start_date,
        next_due_date=request.next_due_date,
        account_id=request.account_id,
        category_id=request.category_id,
    )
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
            status_code=404, detail="Installment not found or fully paid"
        )
    return InstallmentPayResponse(
        success=True,
        installment=InstallmentResponse.model_validate(row),
        message="Installment payment recorded",
    )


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
