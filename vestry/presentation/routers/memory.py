"""Current-user curated memory and Dream profile routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from vestry.application.services.use_case_context import UseCaseContext
from vestry.infrastructure.rag.dream_profile import DreamProfileConflictError
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.auth import require_user_write_header
from vestry.presentation.dependencies.memory import (
    curated_to_item,
    get_memory_dream_facade,
    profile_candidate_to_item,
    profile_signal_to_item,
    require_curated_enabled,
)
from vestry.presentation.schemas.admin import (
    CreateCuratedRequest,
    CreateCuratedResponse,
    CuratedMemoryListResponse,
    DreamProfilePatchRequest,
    DreamProfileResponse,
    EditCuratedRequest,
    EditCuratedResponse,
    ProfileSignalsAuditResponse,
)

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
