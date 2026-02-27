"""
Admin router for destructive and maintenance operations.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    UploadFile,
)

from vestry.application.admin.diag import month_summary
from vestry.application.admin.import_cookie import import_cookie_csv
from vestry.application.admin.reset_ledger import reset_from_cookie_csv
from vestry.ledger.reconcile import reconcile_opening_balances
from vestry.presentation.dependencies import verify_strict_bearer_token
from vestry.presentation.schemas.admin import (
    DiagMonthResponse,
    ImportCookieResponse,
    ReconcileOpeningResponse,
    ResetLedgerResponse,
)

router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(verify_strict_bearer_token)],
)


def _persist_upload_to_temp(upload: UploadFile) -> Path:
    suffix = Path(upload.filename or "upload.csv").suffix or ".csv"
    with tempfile.NamedTemporaryFile(
        prefix="vestry_admin_",
        suffix=suffix,
        delete=False,
    ) as tmp:
        content = upload.file.read()
        tmp.write(content)
        return Path(tmp.name)


@router.post(
    "/accounts/reconcile-opening",
    response_model=ReconcileOpeningResponse,
)
async def admin_reconcile_opening() -> ReconcileOpeningResponse:
    payload = await reconcile_opening_balances()
    return ReconcileOpeningResponse.model_validate(payload)


@router.post(
    "/import/cookie",
    response_model=ImportCookieResponse,
)
async def admin_import_cookie(
    file: UploadFile = File(..., description="Cookie CSV file"),
) -> ImportCookieResponse:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing file name")

    temp_path = _persist_upload_to_temp(file)
    try:
        result = await import_cookie_csv(temp_path)
        return ImportCookieResponse.model_validate(result)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        if temp_path.exists():
            os.unlink(temp_path)


@router.post(
    "/reset/run",
    response_model=ResetLedgerResponse,
)
async def admin_reset_run(
    file: UploadFile = File(..., description="Cookie CSV file"),
    apply: bool = Form(False, description="Set true to execute destructive reset"),
    confirm_header: str | None = Header(
        default=None,
        alias="X-Vestry-Admin-Confirm",
        description="Must be RESET when apply=true",
    ),
) -> ResetLedgerResponse:
    if apply and confirm_header != "RESET":
        raise HTTPException(
            status_code=400,
            detail=(
                "Missing or invalid X-Vestry-Admin-Confirm header. "
                "Use RESET when apply=true."
            ),
        )

    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing file name")

    temp_path = _persist_upload_to_temp(file)
    try:
        result = await reset_from_cookie_csv(temp_path, apply=apply)
        return ResetLedgerResponse.model_validate(result)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        if temp_path.exists():
            os.unlink(temp_path)


@router.get(
    "/diag/month",
    response_model=DiagMonthResponse,
)
async def admin_diag_month(
    year: int = Query(2026, ge=1900, le=2200),
    month: int = Query(2, ge=1, le=12),
) -> DiagMonthResponse:
    payload = await month_summary(year=year, month=month)
    return DiagMonthResponse.model_validate(payload)
