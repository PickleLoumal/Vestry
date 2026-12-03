"""Authenticated CSV import endpoints."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from pydantic import ValidationError

from vestry.imports.category_strategies import category_strategy_presets
from vestry.imports.contracts import MAX_CSV_IMPORT_BYTES, CsvImportRowPage
from vestry.imports.dispatch import create_csv_import_task_dispatcher
from vestry.imports.errors import (
    CsvImportNotFoundError,
    CsvImportStateError,
    CsvImportVersionConflictError,
)
from vestry.imports.review_resolution_events import (
    RESOLUTION_LEASE_SIGNAL_EVENT,
    CsvReviewResolutionLeaseSignal,
    CsvReviewResolutionTransportError,
    get_csv_review_resolution_event_bus,
)
from vestry.imports.service import CsvImportService, CsvImportValidationError
from vestry.imports.store import PostgresCsvImportStore
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
    get_market_data_engine,
    get_model_preferences_repository,
)
from vestry.presentation.dependencies.ledger import (
    AccountRepositoryDep,
    CategoryRepositoryDep,
    TransactionRepositoryDep,
)
from vestry.presentation.schemas.csv_imports import (
    CsvImportAccountsConfirmRequest,
    CsvImportApproveRequest,
    CsvImportCategoriesConfirmRequest,
    CsvImportCategoryStrategyResponse,
    CsvImportMappingUpdateRequest,
    CsvImportRecurringReviewRequest,
    CsvImportRowCurrencyUpdateRequest,
    CsvImportRowDecisionsRequest,
    CsvImportRowDuplicateDecisionRequest,
    CsvImportRowPageResponse,
    CsvImportRowResponse,
    CsvImportRowsAssignmentRequest,
    CsvImportRowsBatchRequest,
    CsvImportRowSettlementUpdateRequest,
    CsvImportRowUpdateRequest,
    CsvImportSessionResponse,
    CsvImportVersionRequest,
    CsvReviewResolutionBatchAcceptRequest,
    CsvReviewResolutionBatchAcceptResponse,
    CsvReviewResolutionBatchReceiptResponse,
    CsvReviewResolutionItemAcceptResponse,
    CsvReviewResolutionResultResponse,
    CsvReviewResolutionRunResponse,
    CsvReviewResolutionStartRequest,
)
from vestry.presentation.websocket_auth import (
    accepted_ws_subprotocol,
    authorize_ws,
    has_bearer_subprotocol,
    ws_origin_allowed,
)

router = APIRouter(prefix="/imports", tags=["Imports"])

_TERMINAL_REVIEW_ROW_STATUSES = frozenset(
    {"ready", "needs_user", "accepted", "stale", "failed"}
)
_MAX_RESOLUTION_EVENT_WAIT_SECONDS = 1.0


async def _send_ws_error_and_close(
    websocket: WebSocket,
    *,
    code: int,
    error_code: str,
    detail: str,
) -> None:
    await websocket.send_json(
        {
            "type": "error",
            "code": error_code,
            "detail": detail,
        }
    )
    await websocket.close(code=code, reason=detail)


def _selected_resolution_rows_are_terminal(
    selected_row_ids: tuple[UUID, ...],
    row_statuses: dict[str, str],
) -> bool:
    return bool(selected_row_ids) and all(
        row_statuses.get(str(row_id)) in _TERMINAL_REVIEW_ROW_STATUSES
        for row_id in selected_row_ids
    )


def _resolution_result_contract_error(
    event: dict[str, Any],
    *,
    run_id: UUID,
    session_id: UUID,
) -> str | None:
    if event.get("event") != "resolution_result":
        return "CSV review resolution transport emitted an unsupported event"
    try:
        result = CsvReviewResolutionResultResponse.model_validate(
            event,
            strict=False,
        )
    except ValidationError:
        return "CSV review resolution transport emitted an invalid result contract"
    if result.run_id != run_id or result.session_id != session_id:
        return "CSV review resolution transport emitted an event for another run"
    return None


def _parse_resolution_lease_signal(
    event: dict[str, Any],
    *,
    run_id: UUID,
    session_id: UUID,
) -> tuple[CsvReviewResolutionLeaseSignal | None, str | None]:
    try:
        signal = CsvReviewResolutionLeaseSignal.model_validate(event)
    except ValidationError:
        return None, "CSV review resolution transport emitted an invalid lease signal"
    if signal.run_id != run_id or signal.session_id != session_id:
        return None, "CSV review resolution transport emitted a lease for another run"
    return signal, None


def _resolution_lease_seconds_remaining(
    lease_expires_at: datetime | None,
    *,
    now: datetime | None = None,
) -> float:
    if (
        lease_expires_at is None
        or lease_expires_at.tzinfo is None
        or lease_expires_at.utcoffset() is None
    ):
        return 0.0
    current = now or datetime.now(UTC)
    return max(0.0, (lease_expires_at - current).total_seconds())


async def _cancel_task(task: asyncio.Task[Any]) -> None:
    if not task.done():
        task.cancel()
    with suppress(
        asyncio.CancelledError,
        WebSocketDisconnect,
        CsvReviewResolutionTransportError,
    ):
        await task


async def _resolve_ledger_id(owner_user_id: str) -> UUID:
    return await LedgerRepository(owner_user_id=owner_user_id).ensure_primary_ledger()


@lru_cache(maxsize=1)
def get_csv_import_service() -> CsvImportService:
    market_data_provider = get_market_data_engine()
    model_preferences_repository = get_model_preferences_repository()
    return CsvImportService(
        market_data_provider=market_data_provider,
        store=PostgresCsvImportStore(),
        task_dispatcher=create_csv_import_task_dispatcher(
            market_data_provider=market_data_provider,
            model_preferences_repository=model_preferences_repository,
        ),
        ledger_id_resolver=_resolve_ledger_id,
        model_preferences_repository=model_preferences_repository,
    )


async def _duplicate_transaction_lookup(
    result: CsvImportRowPage,
    transaction_repo: LedgerTransactionRepository,
) -> dict[str, dict[str, Any]]:
    """Fetch identity details for ledger transactions referenced by duplicates.

    Older sessions persisted duplicate matches without description/date/amount,
    so the review UI could not show *which* transaction matched. Hydrate those
    references at read time.
    """
    wanted: set[str] = set()
    for row in result.items:
        if not isinstance(row.duplicate, dict):
            continue
        matches = row.duplicate.get("matches")
        if not isinstance(matches, list):
            continue
        for match in matches:
            if not isinstance(match, dict) or match.get("description") is not None:
                continue
            transaction_id = str(match.get("transaction_id") or "")
            if transaction_id and not transaction_id.startswith("csv-row:"):
                wanted.add(transaction_id)
    if not wanted:
        return {}
    records = await transaction_repo.get_transactions_by_ids(sorted(wanted))
    return {str(record["id"]): record for record in records}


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
    initialization_only: bool = Form(
        False,
        description="Extract onboarding entities without transaction posting analysis.",
    ),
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
            initialization_only=initialization_only,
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
    transaction_repo: TransactionRepositoryDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    decision: Literal["include", "exclude"] | None = Query(None),
    attention: Literal["incomplete"] | None = Query(None),
    resolution_status: (
        Literal["unprocessed", "resolved", "applied", "needs_user", "failed"] | None
    ) = Query(None),
    pending_only: bool = Query(False),
    recurring_only: bool = Query(False),
    transaction_type: Literal["expense", "income", "transfer"] | None = Query(None),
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
        attention=attention,
        resolution_status=resolution_status,
        pending_only=pending_only,
        recurring_only=recurring_only,
        transaction_type=transaction_type,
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
    transaction_lookup = await _duplicate_transaction_lookup(result, transaction_repo)
    resolution_statuses, resolution_items = await service.get_review_resolution_overlay(
        owner_user_id=current_user.actor,
        session_id=session_id,
        row_ids={row.id for row in result.items},
    )
    return CsvImportRowPageResponse.from_domain(
        result,
        mapping=session.mapping,
        account_matches=session.account_matches,
        transaction_lookup=transaction_lookup,
        resolution_statuses=resolution_statuses,
        resolution_items=resolution_items,
    )


@router.post(
    "/{session_id}/rows/batch",
    response_model=list[CsvImportRowResponse],
)
async def get_csv_import_rows_batch(
    session_id: UUID,
    request: CsvImportRowsBatchRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
    transaction_repo: TransactionRepositoryDep,
) -> list[CsvImportRowResponse]:
    try:
        rows = await service.get_rows_by_ids(
            owner_user_id=current_user.actor,
            session_id=session_id,
            row_ids=set(request.row_ids),
        )
    except CsvImportNotFoundError as exc:
        _raise_csv_import_state_error(exc)
    session = await service.get_import(
        owner_user_id=current_user.actor,
        session_id=session_id,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="CSV import not found")
    result = CsvImportRowPage(
        items=rows,
        page=1,
        page_size=len(rows),
        total=len(rows),
        pages=1,
        transaction_type_counts={},
    )
    transaction_lookup = await _duplicate_transaction_lookup(result, transaction_repo)
    resolution_statuses, resolution_items = await service.get_review_resolution_overlay(
        owner_user_id=current_user.actor,
        session_id=session_id,
        row_ids={row.id for row in rows},
    )
    return CsvImportRowPageResponse.from_domain(
        result,
        mapping=session.mapping,
        account_matches=session.account_matches,
        transaction_lookup=transaction_lookup,
        resolution_statuses=resolution_statuses,
        resolution_items=resolution_items,
    ).items


@router.get(
    "/{session_id}/rows/{row_id}",
    response_model=CsvImportRowResponse,
)
async def get_csv_import_row(
    session_id: UUID,
    row_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
    transaction_repo: TransactionRepositoryDep,
) -> CsvImportRowResponse:
    row = await service.get_row(
        owner_user_id=current_user.actor,
        session_id=session_id,
        row_id=row_id,
    )
    session = await service.get_import(
        owner_user_id=current_user.actor,
        session_id=session_id,
    )
    if row is None or session is None:
        raise HTTPException(status_code=404, detail="CSV import row not found")
    result = CsvImportRowPage(
        items=(row,),
        page=1,
        page_size=1,
        total=1,
        pages=1,
        transaction_type_counts={},
    )
    transaction_lookup = await _duplicate_transaction_lookup(result, transaction_repo)
    resolution_statuses, resolution_items = await service.get_review_resolution_overlay(
        owner_user_id=current_user.actor,
        session_id=session_id,
        row_ids={row.id},
    )
    return CsvImportRowPageResponse.from_domain(
        result,
        mapping=session.mapping,
        account_matches=session.account_matches,
        transaction_lookup=transaction_lookup,
        resolution_statuses=resolution_statuses,
        resolution_items=resolution_items,
    ).items[0]


@router.post(
    "/{session_id}/review-resolution-runs",
    response_model=CsvReviewResolutionRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_csv_review_resolution(
    session_id: UUID,
    request: CsvReviewResolutionStartRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvReviewResolutionRunResponse:
    try:
        run = await service.start_review_resolution(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            row_ids=tuple(request.row_ids),
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvReviewResolutionRunResponse.from_domain(run)


@router.get(
    "/{session_id}/review-resolution-runs/active",
    response_model=CsvReviewResolutionRunResponse | None,
)
async def get_latest_active_csv_review_resolution(
    session_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvReviewResolutionRunResponse | None:
    try:
        run = await service.get_latest_active_review_resolution(
            owner_user_id=current_user.actor,
            session_id=session_id,
        )
    except CsvImportNotFoundError as exc:
        _raise_csv_import_state_error(exc)
    return CsvReviewResolutionRunResponse.from_domain(run) if run is not None else None


@router.get(
    "/{session_id}/review-resolution-runs/{run_id}",
    response_model=CsvReviewResolutionRunResponse,
)
async def get_csv_review_resolution(
    session_id: UUID,
    run_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvReviewResolutionRunResponse:
    run = await service.get_review_resolution(
        owner_user_id=current_user.actor,
        session_id=session_id,
        run_id=run_id,
    )
    if run is None:
        raise HTTPException(status_code=404, detail="AI review resolution not found")
    return CsvReviewResolutionRunResponse.from_domain(run)


@router.websocket("/{session_id}/review-resolution-runs/{run_id}/ws")
async def stream_csv_review_resolution(
    websocket: WebSocket,
    session_id: UUID,
    run_id: UUID,
) -> None:
    """Stream durable row-resolution projections over the shared Redis bus."""

    if has_bearer_subprotocol(websocket):
        await websocket.close(
            code=4401,
            reason="Bearer tokens are not accepted as WebSocket subprotocols",
        )
        return
    if not ws_origin_allowed(websocket):
        await websocket.close(code=4403, reason="WebSocket origin is not allowed")
        return
    await websocket.accept(subprotocol=accepted_ws_subprotocol(websocket))

    socket_closed = False
    try:
        try:
            first = await websocket.receive_json()
        except ValueError:
            socket_closed = True
            await _send_ws_error_and_close(
                websocket,
                code=4400,
                error_code="invalid_subscription",
                detail="First WebSocket frame must be valid JSON",
            )
            return
        if not isinstance(first, dict) or first.get("op") != "subscribe":
            socket_closed = True
            await _send_ws_error_and_close(
                websocket,
                code=4400,
                error_code="invalid_subscription",
                detail="First op must be 'subscribe'",
            )
            return
        access_token = first.get("access_token")
        if access_token is not None and not isinstance(access_token, str):
            socket_closed = True
            await _send_ws_error_and_close(
                websocket,
                code=4400,
                error_code="invalid_access_token",
                detail="access_token must be a string",
            )
            return
        authorized, actor = await authorize_ws(
            websocket,
            access_token=access_token,
        )
        if not authorized:
            socket_closed = True
            await _send_ws_error_and_close(
                websocket,
                code=4401,
                error_code="unauthorized",
                detail="Unauthorized",
            )
            return

        service = get_csv_import_service()
        event_bus = get_csv_review_resolution_event_bus()
        async with event_bus.subscribe(run_id) as subscription:
            with ledger_owner_scope(actor):
                run = await service.get_review_resolution(
                    owner_user_id=actor,
                    session_id=session_id,
                    run_id=run_id,
                )
            if run is None:
                socket_closed = True
                await _send_ws_error_and_close(
                    websocket,
                    code=4404,
                    error_code="resolution_not_found",
                    detail="AI review resolution not found",
                )
                return
            await websocket.send_json(
                {
                    "type": "snapshot",
                    "run": CsvReviewResolutionRunResponse.from_domain(run).model_dump(
                        mode="json"
                    ),
                }
            )
            row_statuses = dict(run.row_statuses)
            if run.status.value in {"ready", "failed"} or (
                _selected_resolution_rows_are_terminal(
                    run.selected_row_ids,
                    row_statuses,
                )
            ):
                socket_closed = True
                await websocket.close(
                    code=1000,
                    reason="CSV review resolution stream is complete",
                )
                return

            lease_expires_at = run.lease_expires_at
            disconnect = asyncio.create_task(websocket.receive())
            try:
                while True:
                    lease_seconds_remaining = _resolution_lease_seconds_remaining(
                        lease_expires_at
                    )
                    if lease_seconds_remaining <= 0:
                        socket_closed = True
                        await websocket.close(
                            code=1011,
                            reason="CSV review resolution stream stalled",
                        )
                        return
                    result = asyncio.create_task(
                        event_bus.receive(
                            subscription,
                            timeout=min(
                                _MAX_RESOLUTION_EVENT_WAIT_SECONDS,
                                lease_seconds_remaining,
                            ),
                        )
                    )
                    done, _pending = await asyncio.wait(
                        {disconnect, result},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if disconnect in done:
                        await _cancel_task(result)
                        client_message = disconnect.result()
                        if client_message.get("type") == "websocket.disconnect":
                            socket_closed = True
                            return
                        socket_closed = True
                        await _send_ws_error_and_close(
                            websocket,
                            code=4400,
                            error_code="unexpected_client_operation",
                            detail="No client operations are accepted after subscribe",
                        )
                        return

                    event = result.result()
                    if event is None:
                        continue
                    if event.get("event") == RESOLUTION_LEASE_SIGNAL_EVENT:
                        signal, signal_error = _parse_resolution_lease_signal(
                            event,
                            run_id=run_id,
                            session_id=session_id,
                        )
                        if signal_error is not None or signal is None:
                            socket_closed = True
                            await _send_ws_error_and_close(
                                websocket,
                                code=4402,
                                error_code="resolution_transport_contract_error",
                                detail=signal_error
                                or "CSV review resolution lease signal is invalid",
                            )
                            return
                        if (
                            lease_expires_at is None
                            or signal.lease_expires_at > lease_expires_at
                        ):
                            lease_expires_at = signal.lease_expires_at
                        continue
                    contract_error = _resolution_result_contract_error(
                        event,
                        run_id=run_id,
                        session_id=session_id,
                    )
                    if contract_error is not None:
                        socket_closed = True
                        await _send_ws_error_and_close(
                            websocket,
                            code=4402,
                            error_code="resolution_transport_contract_error",
                            detail=contract_error,
                        )
                        return

                    await websocket.send_json({"type": "event", "data": event})
                    row_statuses.update(event["row_statuses"])
                    if _selected_resolution_rows_are_terminal(
                        run.selected_row_ids,
                        row_statuses,
                    ):
                        socket_closed = True
                        await websocket.close(
                            code=1000,
                            reason="CSV review resolution stream is complete",
                        )
                        return
            finally:
                await _cancel_task(disconnect)
    except WebSocketDisconnect:
        return
    except CsvReviewResolutionTransportError:
        if socket_closed:
            return
        with suppress(WebSocketDisconnect, RuntimeError):
            await websocket.close(
                code=1011,
                reason="CSV review resolution transport is unavailable",
            )


@router.post(
    "/{session_id}/review-resolution-items/accept-batch",
    response_model=CsvReviewResolutionBatchAcceptResponse,
)
async def accept_csv_review_resolution_items(
    session_id: UUID,
    request: CsvReviewResolutionBatchAcceptRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvReviewResolutionBatchAcceptResponse:
    try:
        session, receipt = await service.accept_review_resolution_items(
            owner_user_id=current_user.actor,
            session_id=session_id,
            item_ids=tuple(request.item_ids),
            version=request.version,
            idempotency_key=request.idempotency_key,
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvReviewResolutionBatchAcceptResponse(
        session=CsvImportSessionResponse.from_domain(session),
        receipt=CsvReviewResolutionBatchReceiptResponse.from_domain(receipt),
    )


@router.post(
    "/{session_id}/review-resolution-items/{item_id}/accept",
    response_model=CsvReviewResolutionItemAcceptResponse,
)
async def accept_csv_review_resolution_item(
    session_id: UUID,
    item_id: UUID,
    request: CsvImportVersionRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvReviewResolutionItemAcceptResponse:
    try:
        session, update = await service.accept_review_resolution_item(
            owner_user_id=current_user.actor,
            session_id=session_id,
            item_id=item_id,
            version=request.version,
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvReviewResolutionItemAcceptResponse(
        session=CsvImportSessionResponse.from_domain(session),
        result=CsvReviewResolutionResultResponse.from_domain(update),
    )


@router.post(
    "/{session_id}/review-resolution-items/{item_id}/reject",
    response_model=CsvReviewResolutionResultResponse,
)
async def reject_csv_review_resolution_item(
    session_id: UUID,
    item_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvReviewResolutionResultResponse:
    try:
        update = await service.reject_review_resolution_item(
            owner_user_id=current_user.actor,
            session_id=session_id,
            item_id=item_id,
        )
    except CsvImportNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="AI review suggestion not found",
        ) from exc
    except CsvImportStateError as exc:
        _raise_csv_import_state_error(exc)
    return CsvReviewResolutionResultResponse.from_domain(update)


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


@router.patch(
    "/{session_id}/rows/duplicates",
    response_model=CsvImportSessionResponse,
)
async def update_csv_import_duplicate_decisions(
    session_id: UUID,
    request: CsvImportRowDuplicateDecisionRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        session = await service.apply_duplicate_decisions(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            row_ids=set(request.row_ids),
            decision=request.decision,
            match_transaction_id=request.match_transaction_id,
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvImportSessionResponse.from_domain(session)


async def _proposal_assignment_entity(
    *,
    service: CsvImportService,
    owner_user_id: str,
    session_id: UUID,
    field: str,
    proposal_key: str,
) -> dict | None:
    """Build the row entity shape for a proposed (not yet created) match."""

    session = await service.get_import(
        owner_user_id=owner_user_id,
        session_id=session_id,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="CSV import not found")
    matches = (
        session.account_matches
        if field in {"account", "counter_account"}
        else session.category_matches
    )
    match = next(
        (
            dict(item)
            for item in matches
            if str(item.get("proposal_key") or "") == proposal_key
            and item.get("resolution") == "create"
        ),
        None,
    )
    if match is None:
        return None
    name = str(match.get("entity_name") or match.get("source_value") or "").strip()
    if not name:
        return None
    entity: dict = {
        "id": None,
        "name": name,
        "source_value": match.get("source_value"),
        "proposal_key": proposal_key,
    }
    if field in {"account", "counter_account"}:
        entity["currency"] = str(match.get("currency") or "").upper()
    elif field == "category":
        path = [str(value) for value in match.get("path") or [] if str(value).strip()]
        entity["path"] = path or [name]
        entity["type"] = str(match.get("category_type") or "")
    return entity


@router.patch(
    "/{session_id}/rows/assignments",
    response_model=CsvImportSessionResponse,
)
async def assign_csv_import_rows(
    session_id: UUID,
    request: CsvImportRowsAssignmentRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
    account_repo: AccountRepositoryDep,
    category_repo: CategoryRepositoryDep,
) -> CsvImportSessionResponse:
    if request.proposal_key:
        entity = await _proposal_assignment_entity(
            service=service,
            owner_user_id=current_user.actor,
            session_id=session_id,
            field=request.field,
            proposal_key=request.proposal_key,
        )
    elif request.field in {"account", "counter_account"}:
        record = await account_repo.get_account_by_id(str(request.entity_id))
        entity = (
            {
                "id": str(record["id"]),
                "name": str(record["name"]),
                "currency": str(record.get("currency_code") or "").upper(),
            }
            if record is not None
            else None
        )
    else:
        record = await category_repo.get_by_id(str(request.entity_id))
        entity = (
            {
                "id": str(record["id"]),
                "name": str(record["name"]),
                "path": str(record.get("full_path") or record["name"]).split(" / "),
                "type": str(record.get("type") or ""),
            }
            if record is not None
            else None
        )
    if entity is None:
        raise HTTPException(
            status_code=404,
            detail=f"{request.field.replace('_', ' ').title()} not found",
        )
    try:
        session = await service.assign_rows(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            row_ids=set(request.row_ids),
            field=request.field,
            entity=entity,
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvImportSessionResponse.from_domain(session)


@router.patch(
    "/{session_id}/rows/{row_id}/settlement",
    response_model=CsvImportSessionResponse,
)
async def update_csv_import_row_settlement(
    session_id: UUID,
    row_id: UUID,
    request: CsvImportRowSettlementUpdateRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        session = await service.update_row_settlement(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            row_id=row_id,
            settled_amount=float(request.settled_amount),
            settled_currency=request.settled_currency,
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvImportSessionResponse.from_domain(session)


@router.patch(
    "/{session_id}/rows/{row_id}/currency",
    response_model=CsvImportSessionResponse,
)
async def update_csv_import_row_currency(
    session_id: UUID,
    row_id: UUID,
    request: CsvImportRowCurrencyUpdateRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        session = await service.update_row_currency(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            row_id=row_id,
            currency=request.currency,
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvImportSessionResponse.from_domain(session)


@router.patch(
    "/{session_id}/rows/{row_id}",
    response_model=CsvImportSessionResponse,
)
async def update_csv_import_row(
    session_id: UUID,
    row_id: UUID,
    request: CsvImportRowUpdateRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        version = request.version
        if request.transaction_type is not None:
            session = await service.update_row_transaction_type(
                owner_user_id=current_user.actor,
                session_id=session_id,
                version=version,
                row_id=row_id,
                transaction_type=request.transaction_type,
            )
            version = session.version
        if request.description is not None or request.tags is not None:
            session = await service.update_row_details(
                owner_user_id=current_user.actor,
                session_id=session_id,
                version=version,
                row_id=row_id,
                details=request.model_dump(include={"description", "tags"}, exclude_none=True),
            )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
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


@router.get(
    "/{session_id}/category-strategies",
    response_model=list[CsvImportCategoryStrategyResponse],
)
async def list_csv_import_category_strategies(
    session_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> list[CsvImportCategoryStrategyResponse]:
    session = await service.get_import(
        owner_user_id=current_user.actor,
        session_id=session_id,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="CSV import not found")
    return [
        CsvImportCategoryStrategyResponse.model_validate(preset)
        for preset in category_strategy_presets()
    ]


@router.post(
    "/{session_id}/accounts/confirm",
    response_model=CsvImportSessionResponse,
)
async def confirm_csv_import_accounts(
    session_id: UUID,
    request: CsvImportAccountsConfirmRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        session = await service.confirm_accounts(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            assignments=[account.to_domain() for account in request.accounts],
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvImportSessionResponse.from_domain(session)


@router.post(
    "/{session_id}/categories/confirm",
    response_model=CsvImportSessionResponse,
)
async def confirm_csv_import_categories(
    session_id: UUID,
    request: CsvImportCategoriesConfirmRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        session = await service.confirm_categories(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            source=request.source,
            strategy_id=request.strategy_id,
            tree=[node.to_domain() for node in request.tree],
        )
    except (
        CsvImportNotFoundError,
        CsvImportVersionConflictError,
        CsvImportStateError,
    ) as exc:
        _raise_csv_import_state_error(exc)
    return CsvImportSessionResponse.from_domain(session)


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


@router.patch(
    "/{session_id}/recurring/{candidate_id}",
    response_model=CsvImportSessionResponse,
)
async def review_csv_import_recurring_candidate(
    session_id: UUID,
    candidate_id: str,
    request: Annotated[CsvImportRecurringReviewRequest, Body()],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> CsvImportSessionResponse:
    try:
        session = await service.review_recurring_candidate(
            owner_user_id=current_user.actor,
            session_id=session_id,
            version=request.version,
            candidate_id=candidate_id,
            classification=request.classification,
            details=request.details.model_dump(mode="json", exclude_none=True),
            confirmed_fields=list(request.confirmed_fields),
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


@router.delete(
    "/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_csv_import(
    session_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CsvImportService, Depends(get_csv_import_service)],
) -> None:
    deleted = await service.delete_session(
        owner_user_id=current_user.actor,
        session_id=session_id,
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="CSV import not found")
