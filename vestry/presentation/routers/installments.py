"""Installment lifecycle API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.application.services.installments import (
    InstallmentCommand,
    InstallmentLifecycle,
)
from vestry.presentation.dependencies.auth import get_current_user
from vestry.presentation.dependencies.providers import get_market_data_engine
from vestry.presentation.schemas.installments import (
    InstallmentCreateRequest,
    InstallmentListResponse,
    InstallmentPayRequest,
    InstallmentPayResponse,
    InstallmentPreviewRequest,
    InstallmentPreviewResponse,
    InstallmentResponse,
    InstallmentUpdateRequest,
)

router = APIRouter()


def _lifecycle() -> InstallmentLifecycle:
    return InstallmentLifecycle(market_data_provider=get_market_data_engine())


@router.get(
    "",
    response_model=InstallmentListResponse,
    dependencies=[Depends(get_current_user)],
)
async def list_installments(
    active_only: bool = Query(False, description="Only return active plans"),
) -> InstallmentListResponse:
    rows = await _lifecycle().list(active_only=active_only)
    return InstallmentListResponse(
        items=[InstallmentResponse.model_validate(row) for row in rows],
        total=len(rows),
    )


@router.post(
    "/preview",
    response_model=InstallmentPreviewResponse,
    dependencies=[Depends(get_current_user)],
)
async def preview_installment(
    request: InstallmentPreviewRequest,
) -> InstallmentPreviewResponse:
    payload = request.model_dump(mode="json")
    payload["idempotency_key"] = "preview:installment"
    try:
        result = await _lifecycle().preview(InstallmentCommand.from_mapping(payload))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return InstallmentPreviewResponse.model_validate(result)


@router.post(
    "",
    response_model=InstallmentResponse,
    dependencies=[Depends(get_current_user)],
)
async def create_installment(request: InstallmentCreateRequest) -> InstallmentResponse:
    try:
        row = await _lifecycle().create(
            InstallmentCommand.from_mapping(request.model_dump(mode="json"))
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
    changes = request.model_dump(mode="json", exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="No fields to update")
    try:
        row = await _lifecycle().update(installment_id, **changes)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Installment not found")
    return InstallmentResponse.model_validate(row)


@router.post(
    "/{installment_id}/preview",
    response_model=InstallmentResponse,
    dependencies=[Depends(get_current_user)],
)
async def preview_installment_update(
    request: InstallmentUpdateRequest, installment_id: str
) -> InstallmentResponse:
    try:
        row = await _lifecycle().update(
            installment_id,
            preview=True,
            **request.model_dump(mode="json", exclude_unset=True),
        )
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
    try:
        row = await _lifecycle().pay(
            installment_id,
            expected_payment_number=request.expected_payment_number,
            idempotency_key=request.idempotency_key,
            payment_date=request.payment_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Installment not found, fully paid, cancelled, or awaiting repair",
        )
    return InstallmentPayResponse(
        success=True,
        idempotent_replay=bool(row.get("idempotent_replay")),
        installment=InstallmentResponse.model_validate(row),
        message=(
            "Installment payment already recorded"
            if row.get("idempotent_replay")
            else "Installment payment recorded"
        ),
    )
