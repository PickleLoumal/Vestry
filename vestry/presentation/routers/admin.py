"""
Admin router for destructive and maintenance operations.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any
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
from vestry.infrastructure.rag.dream import DreamRunner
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


# ---------------------------------------------------------------------------
# Curated memory admin (PR4)
#
# These routes are intentionally JSON-shaped (no Pydantic response models)
# so the curated-memory layer can evolve without a parallel schema file
# until the surface stabilizes. All three sit under the existing strict
# bearer auth — there is no public read path for curated memories.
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


@router.get("/memory/curated")
async def admin_list_curated_memory(
    user_id: str | None = Query(default=None),
    memory_type: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    """List active curated memories, optionally filtered by ``user_id``
    and ``memory_type``. Operator-only — surfaces every confidence /
    source / superseded_by field for audit so we deliberately do not
    expose this through the user-facing API."""
    _require_curated_enabled()

    from vestry.presentation.dependencies.providers import (
        get_curated_memory_service,
    )

    curated = get_curated_memory_service()
    if curated is None:
        raise HTTPException(
            status_code=503, detail="curated memory service unavailable"
        )

    resolved_user = _resolve_user_id(user_id)
    try:
        memories = await curated.list_for_user(
            user_id=resolved_user,
            memory_type=memory_type,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "user_id": resolved_user,
        "memory_type": memory_type,
        "count": len(memories),
        "memories": [
            {
                "id": str(m.id),
                "memory_type": m.memory_type,
                "title": m.title,
                "body": m.body,
                "source": m.source,
                "source_session_id": m.source_session_id,
                "confidence": m.confidence,
                "superseded_by": (
                    str(m.superseded_by) if m.superseded_by else None
                ),
                "last_referenced_at": (
                    m.last_referenced_at.isoformat()
                    if m.last_referenced_at
                    else None
                ),
                "created_at": (
                    m.created_at.isoformat() if m.created_at else None
                ),
                "updated_at": (
                    m.updated_at.isoformat() if m.updated_at else None
                ),
            }
            for m in memories
        ],
    }


@router.delete("/memory/curated/{memory_id}")
async def admin_delete_curated_memory(
    memory_id: UUID,
    user_id: str | None = Query(default=None),
    force: bool = Query(default=False),
) -> dict[str, Any]:
    """Hard-delete a curated memory. Refuses ``user_profile`` rows
    unless ``force=true`` — same guardrail as the dream runner and the
    ``/forget`` slash command."""
    _require_curated_enabled()

    from vestry.presentation.dependencies.providers import (
        get_curated_memory_service,
    )

    curated = get_curated_memory_service()
    if curated is None:
        raise HTTPException(
            status_code=503, detail="curated memory service unavailable"
        )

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
    return {
        "user_id": resolved_user,
        "id": str(memory_id),
        "memory_type": target.memory_type,
        "deleted": bool(deleted),
    }


@router.post("/memory/dream")
async def admin_run_dream(
    user_id: str | None = Query(default=None),
    force: bool = Query(default=False),
) -> dict[str, Any]:
    """Trigger a consolidation pass on demand. Respects the per-user
    advisory lock so a manual run racing the background loop never
    double-applies. ``force`` bypasses the time / session minima but
    still refuses to delete ``user_profile`` rows."""
    _require_curated_enabled()
    if not _settings.dream_enabled:
        raise HTTPException(
            status_code=409, detail="dream is disabled (dream_enabled=False)"
        )

    from vestry.presentation.dependencies.providers import (
        get_curated_memory_service,
        get_langgraph_provider_registry,
        get_memory_service,
    )

    curated = get_curated_memory_service()
    memory = get_memory_service()
    if curated is None or memory is None:
        raise HTTPException(
            status_code=503,
            detail="curated memory or memory service unavailable",
        )

    runner = DreamRunner(
        memory=memory,
        curated=curated,
        provider_registry=get_langgraph_provider_registry(),
        settings=_settings,
    )
    resolved_user = _resolve_user_id(user_id)
    result = await runner.run(user_id=resolved_user, force=force)
    return {
        "user_id": resolved_user,
        "status": result.status,
        "reason": result.reason,
        "ops_proposed": result.ops_proposed,
        "ops_applied": result.ops_applied,
        "deleted_ids": [str(i) for i in result.deleted_ids],
        "superseded_ids": [str(i) for i in result.superseded_ids],
        "rewritten_ids": [str(i) for i in result.rewritten_ids],
        "error": result.error,
    }
