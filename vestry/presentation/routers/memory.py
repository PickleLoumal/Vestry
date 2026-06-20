"""Current-user curated memory and Dream routes."""

from __future__ import annotations

import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from vestry.application.services.memory_dream import (
    coerce_dream_mode_id,
    dream_mode_options,
)
from vestry.application.services.use_case_context import UseCaseContext
from vestry.infrastructure.rag.dream_profile import (
    DreamProfileConflictError,
)
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.auth import require_user_write_header
from vestry.presentation.dependencies.memory import (
    curated_to_item,
    get_memory_dream_facade,
    profile_candidate_to_item,
    profile_signal_to_item,
    require_curated_enabled,
    require_dream_enabled,
    track_background_task,
)
from vestry.presentation.dependencies.memory import (
    settings as memory_settings,
)
from vestry.presentation.schemas.admin import (
    CreateCuratedRequest,
    CreateCuratedResponse,
    CuratedMemoryListResponse,
    DreamPreferencesUpdateRequest,
    DreamPreferencesUpdateResponse,
    DreamProfilePatchRequest,
    DreamProfileResponse,
    DreamRunCancelResponse,
    DreamRunCreateResponse,
    DreamRunEvidenceResponse,
    DreamRunEvidenceSessionItem,
    DreamRunEvidenceTransactionItem,
    DreamRunListResponse,
    DreamRunStatusResponse,
    DreamStatusResponse,
    EditCuratedRequest,
    EditCuratedResponse,
    ProfileSignalsAuditResponse,
)
from vestry.runtime.dream_jobs import ACTIVE_DREAM_RUN_STATUSES

router = APIRouter(prefix="/memory", tags=["Memory"])


def _ctx(current_user: CurrentUser) -> UseCaseContext:
    return UseCaseContext.for_current_user(
        current_user.actor,
        surface="memory",
    )


def _dream_profile_to_response(profile) -> DreamProfileResponse:
    return DreamProfileResponse(
        id=profile.id,
        user_id=profile.user_id,
        title=profile.title,
        current_revision_id=profile.current_revision_id,
        exists=profile.exists,
        sections=profile.sections,
        rendered_markdown=profile.rendered_markdown,
        source=profile.source,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


@router.get("/curated", response_model=CuratedMemoryListResponse)
async def list_curated_memory(
    current_user: CurrentUser = Depends(get_current_user),
    memory_type: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
) -> CuratedMemoryListResponse:
    require_curated_enabled()
    facade = get_memory_dream_facade()
    rows = await facade.list_curated(
        _ctx(current_user),
        memory_type=memory_type,
        limit=limit,
    )
    return CuratedMemoryListResponse(
        user_id=current_user.actor,
        memory_type=memory_type,
        count=len(rows),
        memories=[curated_to_item(row) for row in rows],
    )


@router.get("/dream/profile", response_model=DreamProfileResponse)
async def get_dream_profile(
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileResponse:
    require_curated_enabled()
    profile = await get_memory_dream_facade().get_dream_profile(_ctx(current_user))
    return _dream_profile_to_response(profile)


@router.patch(
    "/dream/profile",
    response_model=DreamProfileResponse,
    dependencies=[Depends(require_user_write_header)],
)
async def patch_dream_profile(
    body: DreamProfilePatchRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileResponse:
    require_curated_enabled()
    try:
        profile = await get_memory_dream_facade().patch_dream_profile(
            _ctx(current_user),
            title=body.title,
            base_revision_id=body.base_revision_id,
            patches=[patch.model_dump() for patch in body.patches],
        )
    except DreamProfileConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _dream_profile_to_response(profile)


@router.post(
    "/curated",
    response_model=CreateCuratedResponse,
    dependencies=[Depends(require_user_write_header)],
)
async def create_curated_memory(
    body: CreateCuratedRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> CreateCuratedResponse:
    require_curated_enabled()
    memory = await get_memory_dream_facade().create_curated(
        _ctx(current_user),
        memory_type=body.memory_type,
        title=body.title,
        body=body.body,
        source_session_id=body.source_session_id,
        confidence=body.confidence,
    )
    return CreateCuratedResponse(memory=curated_to_item(memory))


@router.patch(
    "/curated/{memory_id}",
    response_model=EditCuratedResponse,
    dependencies=[Depends(require_user_write_header)],
)
async def edit_curated_memory(
    memory_id: UUID,
    body: EditCuratedRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> EditCuratedResponse:
    require_curated_enabled()
    try:
        memory = await get_memory_dream_facade().edit_curated(
            _ctx(current_user),
            memory_id=memory_id,
            new_title=body.new_title,
            new_body=body.new_body,
            confidence=body.confidence or 0.8,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return EditCuratedResponse(old_id=memory_id, new=curated_to_item(memory))


@router.delete(
    "/curated/{memory_id}",
    dependencies=[Depends(require_user_write_header)],
)
async def delete_curated_memory(
    memory_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    force: bool = Query(default=False),
) -> dict[str, object]:
    require_curated_enabled()
    del force  # user-owned deletes currently have no protected-force path
    deleted = await get_memory_dream_facade().delete_curated(
        _ctx(current_user),
        memory_id=memory_id,
    )
    return {"deleted": deleted, "memory_id": str(memory_id)}


@router.get("/profile-signals", response_model=ProfileSignalsAuditResponse)
async def list_profile_signals(
    current_user: CurrentUser = Depends(get_current_user),
    limit: int = Query(default=200, ge=1, le=1000),
) -> ProfileSignalsAuditResponse:
    require_curated_enabled()
    signals, candidates = await get_memory_dream_facade().profile_signals(
        _ctx(current_user),
        limit=limit,
    )
    return ProfileSignalsAuditResponse(
        user_id=current_user.actor,
        signals=[profile_signal_to_item(signal) for signal in signals],
        candidates=[profile_candidate_to_item(candidate) for candidate in candidates],
    )


@router.get("/dream/status", response_model=DreamStatusResponse)
async def get_dream_status(
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamStatusResponse:
    """Return current-user Dream scheduler and gate state.

    This endpoint is intentionally read-only and does not require Dream to
    be enabled. The UI can render a disabled state without treating disabled
    Dream as an exceptional condition.
    """
    require_curated_enabled()
    status = await get_memory_dream_facade(require_dream=True).dream_status(
        _ctx(current_user),
    )
    mode = status["mode"]
    runner = status["runner"]
    gate = status["gate"]
    gate_status = gate.status if memory_settings.dream_enabled else "disabled"

    return DreamStatusResponse(
        user_id=current_user.actor,
        enabled=bool(memory_settings.dream_enabled),
        mode=mode.id,
        mode_options=dream_mode_options(),
        provider=mode.provider.value,
        provider_model=mode.provider_model,
        model=getattr(runner, "model", None),
        min_hours=int(memory_settings.dream_min_hours),
        min_sessions=int(memory_settings.dream_min_sessions),
        loop_interval_seconds=int(memory_settings.dream_loop_interval_seconds),
        last_consolidated_at=gate.last_consolidated_at,
        next_eligible_at=status["next_eligible_at"],
        gate_status=gate_status,
        gate_detail=gate.detail,
        sessions_since_last=gate.sessions_since_last,
        inventory_size=gate.inventory_size,
        profile_candidate_count=gate.profile_candidate_count,
        pending_signal_count=status["pending_signal_count"],
        pending_candidate_count=gate.profile_candidate_count,
    )


@router.patch(
    "/dream/status",
    response_model=DreamPreferencesUpdateResponse,
    dependencies=[Depends(require_user_write_header)],
)
async def update_dream_preferences(
    body: DreamPreferencesUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamPreferencesUpdateResponse:
    require_curated_enabled()
    raw_mode = body.mode or body.model
    mode_id = raw_mode.strip() if isinstance(raw_mode, str) else ""
    if mode_id not in dream_mode_options():
        raise HTTPException(status_code=422, detail="unsupported Dream mode")
    try:
        result = await get_memory_dream_facade().update_dream_preferences(
            _ctx(current_user),
            mode_id=coerce_dream_mode_id(mode_id),
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc
    mode = result["mode"]
    return DreamPreferencesUpdateResponse(
        user_id=current_user.actor,
        mode=mode.id,
        mode_options=dream_mode_options(),
        provider=mode.provider.value,
        provider_model=mode.provider_model,
        model=mode.provider_model,
    )


@router.post(
    "/dream/runs",
    response_model=DreamRunCreateResponse,
    dependencies=[Depends(require_user_write_header)],
)
async def create_dream_run(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    force: bool = Query(default=False),
    retry_of_run_id: UUID | None = Query(default=None),
) -> DreamRunCreateResponse:
    require_dream_enabled()
    facade = get_memory_dream_facade(require_dream=True)
    ctx = _ctx(current_user)
    run = await facade.create_dream_run(
        ctx,
        force=force,
        retry_of_run_id=retry_of_run_id,
    )
    task = asyncio.create_task(
        facade.execute_dream_run(
            ctx,
            force=force,
            retry_of_run_id=retry_of_run_id,
        )
    )
    track_background_task(request, task)
    return DreamRunCreateResponse(run=run)


@router.get("/dream/runs", response_model=DreamRunListResponse)
async def list_dream_runs(
    current_user: CurrentUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None),
) -> DreamRunListResponse:
    require_dream_enabled()
    runs = await get_memory_dream_facade(require_dream=True).list_dream_runs(
        _ctx(current_user),
        limit=limit,
        status=status,
        active_statuses=ACTIVE_DREAM_RUN_STATUSES,
    )
    return DreamRunListResponse(user_id=current_user.actor, count=len(runs), runs=runs)


@router.get("/dream/runs/{run_id}", response_model=DreamRunStatusResponse)
async def get_dream_run(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamRunStatusResponse:
    require_dream_enabled()
    run = await get_memory_dream_facade(require_dream=True).read_dream_run(
        _ctx(current_user),
        run_id,
    )
    if run is None:
        raise HTTPException(status_code=404, detail="dream run not found")
    return DreamRunStatusResponse(run=run)


@router.get("/dream/runs/{run_id}/evidence", response_model=DreamRunEvidenceResponse)
async def get_dream_run_evidence(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamRunEvidenceResponse:
    require_dream_enabled()
    evidence = await get_memory_dream_facade(require_dream=True).dream_run_evidence(
        _ctx(current_user),
        run_id=run_id,
    )
    if evidence is None:
        raise HTTPException(status_code=404, detail="dream run not found")

    return DreamRunEvidenceResponse(
        run=evidence["run"],
        events=evidence["events"],
        signals=[profile_signal_to_item(row) for row in evidence["signals"]],
        transactions=[
            DreamRunEvidenceTransactionItem.model_validate(row)
            for row in evidence["transactions"]
        ],
        sessions=[
            DreamRunEvidenceSessionItem.model_validate(row)
            for row in evidence["sessions"]
        ],
    )


@router.post(
    "/dream/runs/{run_id}/cancel",
    response_model=DreamRunCancelResponse,
    dependencies=[Depends(require_user_write_header)],
)
async def cancel_dream_run(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    reason: str | None = Query(default=None),
) -> DreamRunCancelResponse:
    require_dream_enabled()
    run = await get_memory_dream_facade(require_dream=True).cancel_dream_run(
        _ctx(current_user),
        run_id=run_id,
        reason=reason,
    )
    if run is None:
        raise HTTPException(status_code=404, detail="dream run not found")
    return DreamRunCancelResponse(run=run)


@router.get("/dream/runs/{run_id}/events", response_class=StreamingResponse)
async def stream_dream_run_events(
    run_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    after_seq: int = Query(default=0, ge=0),
) -> StreamingResponse:
    require_dream_enabled()
    stream = await get_memory_dream_facade(require_dream=True).stream_dream_run_events(
        _ctx(current_user),
        run_id=run_id,
        after_seq=after_seq,
    )
    if stream is None:
        raise HTTPException(status_code=404, detail="dream run not found")

    async def generate():
        async for event in stream:
            yield f"event: dream_run_event\ndata: {event.model_dump_json()}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
