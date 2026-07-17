"""Authenticated CSV import endpoints."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)

from vestry.imports.contracts import MAX_CSV_IMPORT_BYTES
from vestry.imports.dispatch import create_csv_import_task_dispatcher
from vestry.imports.errors import (
    CsvImportNotFoundError,
    CsvImportStateError,
    CsvImportVersionConflictError,
)
from vestry.imports.service import CsvImportService, CsvImportValidationError
from vestry.imports.store import PostgresCsvImportStore
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.schemas.csv_imports import (
    CsvImportApproveRequest,
    CsvImportMappingUpdateRequest,
    CsvImportRowDecisionsRequest,
    CsvImportRowPageResponse,
    CsvImportSessionResponse,
    CsvImportVersionRequest,
)

router = APIRouter(prefix="/imports", tags=["Imports"])


async def _resolve_ledger_id(owner_user_id: str) -> UUID:
    return await LedgerRepository(owner_user_id=owner_user_id).ensure_primary_ledger()


@lru_cache(maxsize=1)
def get_csv_import_service() -> CsvImportService:
    return CsvImportService(
        store=PostgresCsvImportStore(),
        task_dispatcher=create_csv_import_task_dispatcher(),
        ledger_id_resolver=_resolve_ledger_id,
    )


async def _read_upload(file: UploadFile) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(64 * 1024):
        total += len(chunk)
        if total > MAX_CSV_IMPORT_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="CSV file exceeds the 25MB limit",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post(
    "/csv",
    response_model=CsvImportSessionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_csv(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
    file: UploadFile = File(..., description="Transaction CSV file"),
    ai_enabled: bool = Form(
        False,
        description=(
            "Allow AI fallback for this import when the server capability is enabled."
        ),
    ),
) -> CsvImportSessionResponse:
    try:
        session = await service.create_import(
            owner_user_id=current_user.actor,
            filename=file.filename or "",
            content_type=file.content_type,
            raw_bytes=await _read_upload(file),
            ai_enabled=ai_enabled,
        )
    except CsvImportValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return CsvImportSessionResponse.from_domain(session)


@router.get("", response_model=list[CsvImportSessionResponse])
async def list_csv_imports(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
    limit: int = Query(50, ge=1, le=100),
) -> list[CsvImportSessionResponse]:
    sessions = await service.list_imports(
        owner_user_id=current_user.actor,
        limit=limit,
    )
    return [CsvImportSessionResponse.from_domain(session) for session in sessions]


@router.get("/{session_id}", response_model=CsvImportSessionResponse)
async def get_csv_import(
    session_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    session = await service.get_import(
        owner_user_id=current_user.actor,
        session_id=session_id,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="CSV import not found")
    return CsvImportSessionResponse.from_domain(session)


@router.get("/{session_id}/rows", response_model=CsvImportRowPageResponse)
async def list_csv_import_rows(
    session_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=250),
    decision: Literal["pending", "include", "exclude"] | None = Query(None),
    confidence: Literal["high", "medium", "low"] | None = Query(None),
    account_id: UUID | None = Query(None),
    category_id: UUID | None = Query(None),
) -> CsvImportRowPageResponse:
    result = await service.list_rows(
        owner_user_id=current_user.actor,
        session_id=session_id,
        page=page,
        page_size=page_size,
        decision=decision,
        confidence=confidence,
        account_id=account_id,
        category_id=category_id,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="CSV import not found")
    session = await service.get_import(
        owner_user_id=current_user.actor,
        session_id=session_id,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="CSV import not found")
    return CsvImportRowPageResponse.from_domain(result, mapping=session.mapping)


@router.patch(
    "/{session_id}/rows/decisions",
    response_model=CsvImportSessionResponse,
)
async def update_csv_import_row_decisions(
    session_id: UUID,
    request: CsvImportRowDecisionsRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        session = await service.apply_row_decisions(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            decisions={item.row_id: item.decision for item in request.decisions},
        )
    except CsvImportNotFoundError as exc:
        raise HTTPException(status_code=404, detail="CSV import row not found") from exc
    except CsvImportVersionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "message": str(exc),
                "current_version": exc.current_version,
            },
        ) from exc
    except CsvImportStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return CsvImportSessionResponse.from_domain(session)


def _raise_csv_import_state_error(exc: Exception) -> None:
    if isinstance(exc, CsvImportNotFoundError):
        raise HTTPException(status_code=404, detail="CSV import not found") from exc
    if isinstance(exc, CsvImportVersionConflictError):
        raise HTTPException(
            status_code=409,
            detail={
                "message": str(exc),
                "current_version": exc.current_version,
            },
        ) from exc
    if isinstance(exc, CsvImportStateError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise exc


@router.patch("/{session_id}/mapping", response_model=CsvImportSessionResponse)
async def update_csv_import_mapping(
    session_id: UUID,
    request: CsvImportMappingUpdateRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        current = await service.get_import(
            owner_user_id=current_user.actor,
            session_id=session_id,
        )
        if current is None:
            raise CsvImportNotFoundError(session_id)
        session = await service.update_mapping(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            mapping=request.to_domain_mapping(base_mapping=current.mapping),
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvImportSessionResponse.from_domain(session)


@router.post(
    "/{session_id}/reanalyze",
    response_model=CsvImportSessionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reanalyze_csv_import(
    session_id: UUID,
    request: CsvImportVersionRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        session = await service.reanalyze(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvImportSessionResponse.from_domain(session)


@router.post(
    "/{session_id}/approve",
    response_model=CsvImportSessionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def approve_csv_import(
    session_id: UUID,
    request: CsvImportApproveRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        session = await service.approve(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            idempotency_key=request.idempotency_key,
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvImportSessionResponse.from_domain(session)


@router.post(
    "/{session_id}/retry",
    response_model=CsvImportSessionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_csv_import(
    session_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        session = await service.retry(
            owner_user_id=current_user.actor,
            session_id=session_id,
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvImportSessionResponse.from_domain(session)


@router.delete(
    "/{session_id}/raw-data",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_csv_import_raw_data(
    session_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> None:
    deleted = await service.delete_raw_data(
        owner_user_id=current_user.actor,
        session_id=session_id,
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="CSV import not found")
