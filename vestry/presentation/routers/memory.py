"""Current-user curated memory and Dream routes."""

from __future__ import annotations

import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from vestry.infrastructure.rag.profile_signals import ProfileSignalService
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers.admin import (
    _curated_to_item,
    _profile_candidate_to_item,
    _profile_signal_to_item,
    _require_curated_enabled,
    _require_dream_enabled,
    _require_dream_job_service,
    _require_services,
    _track_admin_background_task,
)
from vestry.presentation.schemas.admin import (
    CreateCuratedRequest,
    CreateCuratedResponse,
    CuratedMemoryListResponse,
    DreamRunCancelResponse,
    DreamRunCreateResponse,
    DreamRunListResponse,
    DreamRunStatusResponse,
    EditCuratedRequest,
    EditCuratedResponse,
    ProfileSignalsAuditResponse,
)
from vestry.runtime.dream_jobs import ACTIVE_DREAM_RUN_STATUSES

router = APIRouter(prefix="/memory", tags=["Memory"])


@router.get("/curated", response_model=CuratedMemoryListResponse)
async def list_curated_memory(
    current_user: CurrentUser = Depends(get_current_user),
    memory_type: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
) -> CuratedMemoryListResponse:
    _require_curated_enabled()
    curated, _memory = _require_services()
    rows = await curated.list_for_user(
        user_id=current_user.actor,
        memory_type=memory_type,
        limit=limit,
    )
    return CuratedMemoryListResponse(
        user_id=current_user.actor,
        memory_type=memory_type,
        count=len(rows),
        memories=[_curated_to_item(row) for row in rows],
    )


@router.post("/curated", response_model=CreateCuratedResponse)
async def create_curated_memory(
    body: CreateCuratedRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> CreateCuratedResponse:
    _require_curated_enabled()
    curated, _memory = _require_services()
    memory = await curated.write(
        user_id=current_user.actor,
        memory_type=body.memory_type,
        title=body.title,
        body=body.body,
        source="manual",
        source_session_id=body.source_session_id,
        confidence=body.confidence,
    )
    return CreateCuratedResponse(memory=_curated_to_item(memory))


@router.patch("/curated/{memory_id}", response_model=EditCuratedResponse)
async def edit_curated_memory(
    memory_id: UUID,
    body: EditCuratedRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> EditCuratedResponse:
    _require_curated_enabled()
    curated, _memory = _require_services()
    try:
        memory = await curated.supersede(
            user_id=current_user.actor,
            old_id=memory_id,
            new_title=body.new_title,
            new_body=body.new_body,
            source="manual",
            confidence=body.confidence or 0.8,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return EditCuratedResponse(old_id=memory_id, new=_curated_to_item(memory))


@router.delete("/curated/{memory_id}")
async def delete_curated_memory(
    memory_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    force: bool = Query(default=False),
) -> dict[str, object]:
    _require_curated_enabled()
    curated, _memory = _require_services()
    deleted = await curated.delete(user_id=current_user.actor, memory_id=memory_id)
    return {"deleted": deleted, "memory_id": str(memory_id)}


@router.get("/profile-signals", response_model=ProfileSignalsAuditResponse)
async def list_profile_signals(
    current_user: CurrentUser = Depends(get_current_user),
    limit: int = Query(default=200, ge=1, le=1000),
) -> ProfileSignalsAuditResponse:
    _require_curated_enabled()
    _curated, memory = _require_services()
    service = ProfileSignalService(memory_service=memory)
    signals = await service.list_unconsolidated_signals(
        user_id=current_user.actor,
        limit=limit,
    )
    candidates = await service.list_candidates_for_dream(user_id=current_user.actor)
    return ProfileSignalsAuditResponse(
        user_id=current_user.actor,
        signals=[_profile_signal_to_item(signal) for signal in signals],
        candidates=[_profile_candidate_to_item(candidate) for candidate in candidates],
    )


@router.post("/dream/runs", response_model=DreamRunCreateResponse)
async def create_dream_run(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    force: bool = Query(default=False),
    retry_of_run_id: UUID | None = Query(default=None),
) -> DreamRunCreateResponse:
    _require_dream_enabled()
    service = _require_dream_job_service()
    run = await service.create_run(
        user_id=current_user.actor,
        force=force,
        trigger="manual",
        retry_of_run_id=retry_of_run_id,
    )
    task = asyncio.create_task(
        service.execute_run(
            user_id=current_user.actor,
            force=force,
            trigger="manual",
            retry_of_run_id=retry_of_run_id,
        )
    )
    _track_admin_background_task(request, task)
    return DreamRunCreateResponse(run=run)


@router.get("/dream/runs", response_model=DreamRunListResponse)
async def list_dream_runs(
    current_user: CurrentUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None),
) -> DreamRunListResponse:
    _require_dream_enabled()
    service = _require_dream_job_service()
    if status == "active":
        grouped = [
            run
            for active_status in sorted(ACTIVE_DREAM_RUN_STATUSES)
            for run in await service.list_runs(
                user_id=current_user.actor,
                limit=limit,
                status=active_status,
            )
        ]
        runs = sorted(grouped, key=lambda run: run.created_at, reverse=True)[:limit]
    else:
        runs = await service.list_runs(
            user_id=current_user.actor,
            limit=limit,
            status=status,
        )
    return DreamRunListResponse(user_id=current_user.actor, count=len(runs), runs=runs)


@router.get("/dream/runs/{run_id}", response_model=DreamRunStatusResponse)
async def get_dream_run(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamRunStatusResponse:
    _require_dream_enabled()
    service = _require_dream_job_service()
    run = await service.read_run(run_id)
    if run is None or run.user_id != current_user.actor:
        raise HTTPException(status_code=404, detail="dream run not found")
    return DreamRunStatusResponse(run=run)


@router.post("/dream/runs/{run_id}/cancel", response_model=DreamRunCancelResponse)
async def cancel_dream_run(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    reason: str | None = Query(default=None),
) -> DreamRunCancelResponse:
    _require_dream_enabled()
    service = _require_dream_job_service()
    existing = await service.read_run(run_id)
    if existing is None or existing.user_id != current_user.actor:
        raise HTTPException(status_code=404, detail="dream run not found")
    run = await service.request_cancel(run_id, reason=reason)
    return DreamRunCancelResponse(run=run)


@router.get("/dream/runs/{run_id}/events", response_class=StreamingResponse)
async def stream_dream_run_events(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    after_seq: int = Query(default=0, ge=0),
) -> StreamingResponse:
    _require_dream_enabled()
    service = _require_dream_job_service()
    run = await service.read_run(run_id)
    if run is None or run.user_id != current_user.actor:
        raise HTTPException(status_code=404, detail="dream run not found")

    async def generate():
        async for event in service.stream_events(run_id, after_seq=after_seq):
            yield "event: dream_run_event\n" f"data: {event.model_dump_json()}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
