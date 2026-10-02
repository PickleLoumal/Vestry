"""
Admin router for destructive and maintenance operations.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from uuid import UUID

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
from vestry.config import settings as _settings
from vestry.logging import get_logger
from vestry.presentation.dependencies.auth import (
    require_csrf_header,
    verify_admin_principal,
)
from vestry.presentation.dependencies.providers import get_market_data_engine
from vestry.presentation.schemas.admin import (
    AuthMeResponse,  # noqa: F401  re-exported by router consumers via OpenAPI
    DiagMonthResponse,
    ImportCookieResponse,
    ResetLedgerResponse,
)

logger = get_logger(__name__)

router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(verify_admin_principal)],
)

MAX_ADMIN_CSV_UPLOAD_BYTES = 5 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 64 * 1024


def _persist_upload_to_temp(upload: UploadFile) -> Path:
    suffix = Path(upload.filename or "upload.csv").suffix or ".csv"
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix="vestry_admin_",
            suffix=suffix,
            delete=False,
        ) as tmp:
            temp_path = Path(tmp.name)
            total = 0
            while True:
                chunk = upload.file.read(UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ADMIN_CSV_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="CSV upload too large (max 5MB)",
                    )
                tmp.write(chunk)
            return temp_path
    except Exception:
        if temp_path is not None and temp_path.exists():
            os.unlink(temp_path)
        raise


@router.post(
    "/import/cookie",
    response_model=ImportCookieResponse,
    dependencies=[Depends(require_csrf_header)],
)
async def admin_import_cookie(
    file: UploadFile = File(..., description="Cookie CSV file"),
) -> ImportCookieResponse:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing file name")

    temp_path = _persist_upload_to_temp(file)
    try:
        result = await import_cookie_csv(
            temp_path,
            market_data_provider=get_market_data_engine(),
        )
        return ImportCookieResponse.model_validate(result)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        if temp_path.exists():
            os.unlink(temp_path)


@router.post(
    "/reset/run",
    response_model=ResetLedgerResponse,
    dependencies=[Depends(require_csrf_header)],
)
async def admin_reset_run(
    file: UploadFile = File(..., description="Cookie CSV file"),
    owner_user_id: str = Form(
        ...,
        min_length=1,
        max_length=64,
        description="Owner user ID for the exact ledger being reset",
    ),
    ledger_id: UUID = Form(..., description="Exact owned ledger ID to reset"),
    apply: bool = Form(False, description="Set true to execute destructive reset"),
    confirm_header: str | None = Header(
        default=None,
        alias="X-Vestry-Admin-Confirm",
        description="Must be RESET when apply=true",
    ),
) -> ResetLedgerResponse:
    if not _settings.admin_destructive_reset_enabled:
        raise HTTPException(
            status_code=403,
            detail=(
                "Destructive ledger reset is disabled. Set "
                "VESTRY_ADMIN_DESTRUCTIVE_RESET_ENABLED=true only for an "
                "explicitly supervised maintenance window."
            ),
        )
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
        result = await reset_from_cookie_csv(
            temp_path,
            apply=apply,
            owner_user_id=owner_user_id,
            ledger_id=str(ledger_id),
            market_data_provider=get_market_data_engine(),
        )
        return ResetLedgerResponse.model_validate(result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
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
    payload = await month_summary(
        year=year,
        month=month,
        market_data_provider=get_market_data_engine(),
    )
    return DiagMonthResponse.model_validate(payload)
