"""
Admin router for destructive and maintenance operations.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import StreamingResponse

from vestry.application.admin.diag import month_summary
from vestry.application.admin.import_cookie import import_cookie_csv
from vestry.application.admin.reset_ledger import reset_from_cookie_csv
from vestry.config import settings as _settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.models import CuratedMemory
from vestry.infrastructure.rag.profile_signals import ProfileSignalService
from vestry.ledger.reconcile import reconcile_opening_balances
from vestry.logging import get_logger
from vestry.presentation.dependencies.auth import (
    AdminPrincipal,
    require_csrf_header,
    verify_admin_principal,
)
from vestry.presentation.schemas.admin import (
    AuthMeResponse,  # noqa: F401  re-exported by router consumers via OpenAPI
    CreateCuratedRequest,
    CreateCuratedResponse,
    CuratedMemoryItem,
    CuratedMemoryListResponse,
    CuratedMemoryUsersResponse,
    CuratedUserSummary,
    DiagMonthResponse,
    DreamRunCancelResponse,
    DreamRunCreateResponse,
    DreamRunEventItem,
    DreamRunListResponse,
    DreamRunStatusResponse,
    DreamRunSummary,
    EditCuratedRequest,
    EditCuratedResponse,
    ImportCookieResponse,
    ProfileClaimCandidateItem,
    ProfileSignalAuditItem,
    ProfileSignalsAuditResponse,
    ReconcileOpeningResponse,
    ResetLedgerResponse,
    SupersedeChainResponse,
)
from vestry.runtime.dream_jobs import ACTIVE_DREAM_RUN_STATUSES

logger = get_logger(__name__)

router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(verify_admin_principal)],
)

MAX_ADMIN_CSV_UPLOAD_BYTES = 5 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 64 * 1024


def _dream_jsonb_dict(value: Any) -> dict[str, Any]:
    parsed = MemoryService._parse_jsonb(value)
    return parsed if isinstance(parsed, dict) else {}


def _dream_jsonb_dict_list(value: Any) -> list[dict[str, Any]]:
    parsed = MemoryService._parse_jsonb(value)
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, dict)]


def _dream_run_summary_from_row(row: Any) -> DreamRunSummary:
    data = dict(row)
    return DreamRunSummary(
        id=data["id"],
        user_id=data["user_id"],
        trigger=data["trigger"],
        force=data["force"],
        retry_of_run_id=data.get("retry_of_run_id"),
        status=data["status"],
        current_phase=data.get("current_phase"),
        gate_status=data.get("gate_status"),
        gate_detail=data.get("gate_detail"),
        sessions_since_last=data.get("sessions_since_last") or 0,
        inventory_size=data.get("inventory_size") or 0,
        profile_candidate_count=data.get("profile_candidate_count") or 0,
        ops_proposed=data.get("ops_proposed") or 0,
        ops_applied=data.get("ops_applied") or 0,
        deleted_ids=data.get("deleted_ids") or [],
        superseded_ids=data.get("superseded_ids") or [],
        rewritten_ids=data.get("rewritten_ids") or [],
        validated_ops=_dream_jsonb_dict_list(data.get("validated_ops")),
        usage=_dream_jsonb_dict(data.get("usage")),
        error=data.get("error"),
        cancel_requested_at=data.get("cancel_requested_at"),
        cancel_reason=data.get("cancel_reason"),
        started_at=data.get("started_at"),
        completed_at=data.get("completed_at"),
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


def _dream_run_event_item_from_row(row: Any) -> DreamRunEventItem:
    data = dict(row)
    return DreamRunEventItem(
        run_id=data["run_id"],
        seq=data["seq"],
        event=data["event"],
        phase=data.get("phase"),
        message=data["message"],
        payload=_dream_jsonb_dict(data.get("payload")),
        created_at=data["created_at"],
    )


def _track_admin_background_task(request: Request, task: asyncio.Task[Any]) -> None:
    background = getattr(request.app.state, "background_tasks", None)
    if background is None:
        background = set()
        request.app.state.background_tasks = background
    background.add(task)
    task.add_done_callback(background.discard)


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
    "/accounts/reconcile-opening",
    response_model=ReconcileOpeningResponse,
    dependencies=[Depends(require_csrf_header)],
)
async def admin_reconcile_opening() -> ReconcileOpeningResponse:
    payload = await reconcile_opening_balances()
    return ReconcileOpeningResponse.model_validate(payload)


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
    dependencies=[Depends(require_csrf_header)],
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


# ---------------------------------------------------------------------------
# Curated memory admin (PR4 + Memory Manager UI / PR B)
#
# Pydantic-typed surface so orval can generate frontend hooks. All routes
# sit under verify_admin_principal (cookie-or-bearer); writes additionally
# require the X-Vestry-Admin CSRF header.
# ---------------------------------------------------------------------------


def _require_curated_enabled() -> None:
    if not _settings.use_curated_memory:
        raise HTTPException(
            status_code=409,
            detail="curated memory is disabled (use_curated_memory=False)",
        )


def _resolve_user_id(user_id: str | None) -> str:
    if user_id:
        return user_id
    from vestry.presentation.dependencies.providers import get_memory_service

    memory = get_memory_service()
    if memory is None:
        raise HTTPException(
            status_code=503, detail="memory service unavailable"
        )
    return getattr(memory, "_default_user_id", "default")


def _curated_to_item(memory: CuratedMemory) -> CuratedMemoryItem:
    """One-shot adapter from the infra Pydantic model to the API schema.

    They're nearly identical today, but kept separate so the API surface
    can evolve (renames, omissions, redactions) without dragging the
    storage model with it.
    """
    return CuratedMemoryItem(
        id=memory.id,
        user_id=memory.user_id,
        memory_type=memory.memory_type,
        title=memory.title,
        body=memory.body,
        source=memory.source,
        source_session_id=memory.source_session_id,
        confidence=memory.confidence,
        superseded_by=memory.superseded_by,
        last_referenced_at=memory.last_referenced_at,
        created_at=memory.created_at,
        updated_at=memory.updated_at,
    )


def _profile_signal_to_item(signal) -> ProfileSignalAuditItem:
    return ProfileSignalAuditItem(
        id=signal.id,
        user_id=signal.user_id,
        signal_key=signal.signal_key,
        signal_type=signal.signal_type,
        source_kind=signal.source_kind,
        source_id=signal.source_id,
        observed_at=signal.observed_at,
        label=signal.label,
        metadata=signal.metadata,
        confidence=signal.confidence,
        consolidated_at=signal.consolidated_at,
        created_at=signal.created_at,
    )


def _profile_candidate_to_item(candidate) -> ProfileClaimCandidateItem:
    return ProfileClaimCandidateItem(
        signal_key=candidate.signal_key,
        signal_type=candidate.signal_type,
        label=candidate.label,
        wording=candidate.wording,
        evidence_ids=list(candidate.evidence_ids),
        evidence_count=candidate.evidence_count,
        source_scope=candidate.source_scope,
        confidence=candidate.confidence,
        metadata=candidate.metadata,
    )


def _require_services():
    """Resolve curated + memory services or raise 503.

    Inlined to a helper because every curated route needs the same
    guard, and provider lookups are imported inside function bodies to
    avoid a module-import cycle (see admin tests + provider module).
    """
    from vestry.presentation.dependencies.providers import (
        get_curated_memory_service,
        get_memory_service,
    )

    curated = get_curated_memory_service()
    memory = get_memory_service()
    if curated is None or memory is None:
        raise HTTPException(
            status_code=503,
            detail="curated memory or memory service unavailable",
        )
    return curated, memory


def _require_dream_enabled() -> None:
    _require_curated_enabled()
    if not _settings.dream_enabled:
        raise HTTPException(
            status_code=409, detail="dream is disabled (dream_enabled=False)"
        )


def _require_dream_job_service():
    """Resolve the persistent Dream job service or raise 503."""
    from vestry.presentation.dependencies.providers import get_dream_job_service

    service = get_dream_job_service()
    if service is None:
        raise HTTPException(
            status_code=503,
            detail="dream job service unavailable",
        )
    return service


@router.get(
    "/memory/curated",
    response_model=CuratedMemoryListResponse,
)
async def admin_list_curated_memory(
    user_id: str | None = Query(default=None),
    memory_type: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
) -> CuratedMemoryListResponse:
    """List active curated memories, optionally filtered by ``user_id``
    and ``memory_type``. Operator-only — surfaces every confidence /
    source / superseded_by field for audit so we deliberately do not
    expose this through the user-facing API."""
    _require_curated_enabled()
    curated, _memory = _require_services()
    resolved_user = _resolve_user_id(user_id)
    try:
        memories = await curated.list_for_user(
            user_id=resolved_user,
            memory_type=memory_type,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return CuratedMemoryListResponse(
        user_id=resolved_user,
        memory_type=memory_type,
        count=len(memories),
        memories=[_curated_to_item(m) for m in memories],
    )


@router.get(
    "/memory/profile-signals",
    response_model=ProfileSignalsAuditResponse,
)
async def admin_list_profile_signals(
    user_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
) -> ProfileSignalsAuditResponse:
    """Return pending profile evidence and thresholded Dream candidates."""
    _require_curated_enabled()
    _curated, memory = _require_services()
    resolved_user = _resolve_user_id(user_id)
    service = ProfileSignalService(memory_service=memory)
    signals = await service.list_unconsolidated_signals(
        user_id=resolved_user,
        limit=limit,
    )
    candidates = await service.list_candidates_for_dream(user_id=resolved_user)
    return ProfileSignalsAuditResponse(
        user_id=resolved_user,
        signals=[_profile_signal_to_item(signal) for signal in signals],
        candidates=[_profile_candidate_to_item(candidate) for candidate in candidates],
    )


@router.post(
    "/memory/curated",
    response_model=CreateCuratedResponse,
    dependencies=[Depends(require_csrf_header)],
)
async def admin_create_curated_memory(
    body: CreateCuratedRequest = Body(...),
    user_id: str | None = Query(default=None),
    principal: AdminPrincipal = Depends(verify_admin_principal),
) -> CreateCuratedResponse:
    """Manually create a curated memory.

    ``financial_state`` is rejected unless ``force=true`` — financial
    numbers should normally come from tools (see AI critic Rule F).
    Operators occasionally need to seed one by hand; the force path
    audit-logs the override.
    """
    _require_curated_enabled()
    curated, _memory = _require_services()

    if body.memory_type == "financial_state" and not body.force:
        raise HTTPException(
            status_code=409,
            detail=(
                "refusing to create financial_state from UI without "
                "force=true (financial numbers should come from tools)"
            ),
        )

    resolved_user = _resolve_user_id(user_id)
    try:
        memory = await curated.write(
            user_id=resolved_user,
            memory_type=body.memory_type,
            title=body.title,
            body=body.body,
            source="user_edit",
            source_session_id=body.source_session_id,
            confidence=body.confidence,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if body.memory_type == "financial_state":
        logger.warning(
            "admin_create_financial_state_force",
            user_id=resolved_user,
            id=str(memory.id),
            principal_via=principal.via,
        )
    logger.info(
        "admin_curated_create",
        user_id=resolved_user,
        memory_type=body.memory_type,
        id=str(memory.id),
        principal_via=principal.via,
    )
    return CreateCuratedResponse(memory=_curated_to_item(memory))


@router.patch(
    "/memory/curated/{memory_id}",
    response_model=EditCuratedResponse,
    dependencies=[Depends(require_csrf_header)],
)
async def admin_edit_curated_memory(
    memory_id: UUID,
    body: EditCuratedRequest = Body(...),
    user_id: str | None = Query(default=None),
    principal: AdminPrincipal = Depends(verify_admin_principal),
) -> EditCuratedResponse:
    """Edit a curated memory by *superseding* it.

    Inserts a new row and points ``old.superseded_by`` at it — never an
    in-place UPDATE. Same audit semantics as agent edits.
    """
    _require_curated_enabled()
    curated, _memory = _require_services()
    resolved_user = _resolve_user_id(user_id)

    matches = await curated.fetch_by_ids(
        user_id=resolved_user, ids=[memory_id]
    )
    if not matches:
        raise HTTPException(status_code=404, detail="memory not found")

    confidence = (
        body.confidence if body.confidence is not None else matches[0].confidence
    )
    try:
        new_memory = await curated.supersede(
            user_id=resolved_user,
            old_id=memory_id,
            new_title=body.new_title,
            new_body=body.new_body,
            source="user_edit",
            confidence=confidence,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    logger.info(
        "admin_curated_edit",
        user_id=resolved_user,
        old_id=str(memory_id),
        new_id=str(new_memory.id),
        memory_type=new_memory.memory_type,
        principal_via=principal.via,
    )
    return EditCuratedResponse(
        old_id=memory_id,
        new=_curated_to_item(new_memory),
    )


@router.get(
    "/memory/users",
    response_model=CuratedMemoryUsersResponse,
)
async def admin_list_curated_users() -> CuratedMemoryUsersResponse:
    """List every user_id that has at least one active curated memory.

    Joined with ``rag_memory_consolidation_log.last_consolidated_at`` so
    the UI can hint when a user is overdue for a dream run. Implemented
    inline against ``memory._connection()`` to avoid spinning up a new
    service surface for a single query.
    """
    _require_curated_enabled()
    _curated, memory = _require_services()

    async with memory._connection() as conn:
        rows = await conn.fetch(
            """
            SELECT
              c.user_id,
              COUNT(*)::INT AS count,
              l.last_consolidated_at
            FROM rag_memory_curated c
            LEFT JOIN rag_memory_consolidation_log l
              ON l.user_id = c.user_id
            WHERE c.superseded_by IS NULL
            GROUP BY c.user_id, l.last_consolidated_at
            ORDER BY count DESC, c.user_id ASC
            """
        )

    return CuratedMemoryUsersResponse(
        users=[
            CuratedUserSummary(
                user_id=row["user_id"],
                count=row["count"],
                last_consolidated_at=row["last_consolidated_at"],
            )
            for row in rows
        ]
    )


@router.get(
    "/memory/curated/{memory_id}/history",
    response_model=SupersedeChainResponse,
)
async def admin_curated_memory_history(
    memory_id: UUID,
    user_id: str | None = Query(default=None),
) -> SupersedeChainResponse:
    """Return the full supersede chain containing ``memory_id``.

    Walks backward from ``memory_id`` (older versions) and forward via
    ``superseded_by`` (newer versions), returning rows in chronological
    order (oldest first).
    """
    _require_curated_enabled()
    _curated, memory = _require_services()
    resolved_user = _resolve_user_id(user_id)

    async with memory._connection() as conn:
        # Confirm the row exists for this user before exposing the chain.
        anchor = await conn.fetchrow(
            """
            SELECT 1 FROM rag_memory_curated
            WHERE id = $1 AND user_id = $2
            """,
            memory_id,
            resolved_user,
        )
        if anchor is None:
            raise HTTPException(status_code=404, detail="memory not found")

        rows = await conn.fetch(
            """
            WITH RECURSIVE backward AS (
                -- Anchor: rows that supersede TO our id (older versions).
                SELECT id, user_id, memory_type, title, body, source,
                       source_session_id, confidence, superseded_by,
                       last_referenced_at, created_at, updated_at
                FROM rag_memory_curated
                WHERE superseded_by = $1 AND user_id = $2
                UNION ALL
                SELECT m.id, m.user_id, m.memory_type, m.title, m.body, m.source,
                       m.source_session_id, m.confidence, m.superseded_by,
                       m.last_referenced_at, m.created_at, m.updated_at
                FROM rag_memory_curated m
                JOIN backward b ON m.superseded_by = b.id
                WHERE m.user_id = $2
            ),
            forward AS (
                SELECT id, user_id, memory_type, title, body, source,
                       source_session_id, confidence, superseded_by,
                       last_referenced_at, created_at, updated_at
                FROM rag_memory_curated
                WHERE id = $1 AND user_id = $2
                UNION ALL
                SELECT m.id, m.user_id, m.memory_type, m.title, m.body, m.source,
                       m.source_session_id, m.confidence, m.superseded_by,
                       m.last_referenced_at, m.created_at, m.updated_at
                FROM rag_memory_curated m
                JOIN forward f ON f.superseded_by = m.id
                WHERE m.user_id = $2
            )
            SELECT * FROM backward
            UNION
            SELECT * FROM forward
            ORDER BY created_at ASC
            """,
            memory_id,
            resolved_user,
        )

    chain = [
        CuratedMemoryItem(
            id=row["id"],
            user_id=row["user_id"],
            memory_type=row["memory_type"],
            title=row["title"],
            body=row["body"],
            source=row["source"],
            source_session_id=row["source_session_id"],
            confidence=float(row["confidence"]),
            superseded_by=row["superseded_by"],
            last_referenced_at=row["last_referenced_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        for row in rows
    ]
    return SupersedeChainResponse(chain=chain)


@router.delete(
    "/memory/curated/{memory_id}",
    dependencies=[Depends(require_csrf_header)],
)
async def admin_delete_curated_memory(
    memory_id: UUID,
    user_id: str | None = Query(default=None),
    force: bool = Query(default=False),
    principal: AdminPrincipal = Depends(verify_admin_principal),
) -> dict[str, Any]:
    """Hard-delete a curated memory. Refuses ``user_profile`` rows
    unless ``force=true`` — same guardrail as the dream runner and the
    ``/forget`` slash command."""
    _require_curated_enabled()
    curated, _memory = _require_services()

    resolved_user = _resolve_user_id(user_id)
    matches = await curated.fetch_by_ids(
        user_id=resolved_user, ids=[memory_id]
    )
    if not matches:
        raise HTTPException(status_code=404, detail="memory not found")

    target = matches[0]
    if target.memory_type == "user_profile" and not force:
        raise HTTPException(
            status_code=409,
            detail=(
                "refusing to delete user_profile memory without force=true"
            ),
        )

    deleted = await curated.delete(
        user_id=resolved_user, memory_id=memory_id
    )
    logger.info(
        "admin_curated_delete",
        user_id=resolved_user,
        id=str(memory_id),
        memory_type=target.memory_type,
        force=force,
        principal_via=principal.via,
    )
    return {
        "user_id": resolved_user,
        "id": str(memory_id),
        "memory_type": target.memory_type,
        "deleted": bool(deleted),
    }


@router.post(
    "/memory/dream/runs",
    response_model=DreamRunCreateResponse,
    dependencies=[Depends(require_csrf_header)],
)
async def admin_create_dream_run(
    request: Request,
    user_id: str | None = Query(default=None),
    force: bool = Query(default=False),
    retry_of_run_id: UUID | None = Query(default=None),
) -> DreamRunCreateResponse:
    """Create or attach to a persistent Dream run."""
    _require_dream_enabled()
    service = _require_dream_job_service()
    resolved_user = _resolve_user_id(user_id)
    try:
        run = await service.create_run(
            user_id=resolved_user,
            force=force,
            trigger="manual",
            retry_of_run_id=retry_of_run_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    task = asyncio.create_task(
        service.execute_run(
            user_id=resolved_user,
            force=force,
            trigger="manual",
            retry_of_run_id=retry_of_run_id,
        )
    )
    _track_admin_background_task(request, task)
    return DreamRunCreateResponse(run=run)


@router.get(
    "/memory/dream/runs",
    response_model=DreamRunListResponse,
)
async def admin_list_dream_runs(
    user_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None),
) -> DreamRunListResponse:
    """List persistent Dream runs for the selected user."""
    _require_dream_enabled()
    service = _require_dream_job_service()
    resolved_user = _resolve_user_id(user_id)

    if status == "active":
        grouped = [
            run
            for active_status in sorted(ACTIVE_DREAM_RUN_STATUSES)
            for run in await service.list_runs(
                user_id=resolved_user,
                limit=limit,
                status=active_status,
            )
        ]
        runs = sorted(grouped, key=lambda run: run.created_at, reverse=True)[:limit]
    else:
        runs = await service.list_runs(
            user_id=resolved_user,
            limit=limit,
            status=status,
        )

    return DreamRunListResponse(
        user_id=resolved_user,
        count=len(runs),
        runs=runs,
    )


@router.get(
    "/memory/dream/runs/{run_id}",
    response_model=DreamRunStatusResponse,
)
async def admin_get_dream_run(run_id: UUID) -> DreamRunStatusResponse:
    """Return one persistent Dream run by id."""
    _require_dream_enabled()
    service = _require_dream_job_service()
    run = await service.read_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="dream run not found")
    return DreamRunStatusResponse(run=run)


@router.post(
    "/memory/dream/runs/{run_id}/cancel",
    response_model=DreamRunCancelResponse,
    dependencies=[Depends(require_csrf_header)],
)
async def admin_cancel_dream_run(
    run_id: UUID,
    reason: str | None = Query(default=None),
) -> DreamRunCancelResponse:
    """Request cancellation for a queued or running Dream run."""
    _require_dream_enabled()
    service = _require_dream_job_service()
    try:
        run = await service.request_cancel(run_id, reason=reason)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return DreamRunCancelResponse(run=run)


@router.get(
    "/memory/dream/runs/{run_id}/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "SSE stream of DreamRunEventItem payloads.",
            "content": {
                "text/event-stream": {
                    "schema": {
                        "type": "string",
                        "description": (
                            "Frames use event: dream_run_event and data JSON "
                            "matching DreamRunEventItem."
                        ),
                    }
                }
            },
        }
    },
)
async def admin_stream_dream_run_events(
    run_id: UUID,
    after_seq: int = Query(default=0, ge=0),
) -> StreamingResponse:
    """Stream replayable Dream run events as SSE frames."""
    _require_dream_enabled()
    service = _require_dream_job_service()
    run = await service.read_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="dream run not found")

    async def generate():
        async for event in service.stream_events(run_id, after_seq=after_seq):
            yield (
                "event: dream_run_event\n"
                f"data: {event.model_dump_json()}\n\n"
            )

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
