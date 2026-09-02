"""Current-user curated memory and Dream profile routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from vestry.application.services.memory_dream import CuratedMemoryPolicyError
from vestry.application.services.use_case_context import UseCaseContext
from vestry.infrastructure.rag.dream_profile import DreamProfileConflictError
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.auth import require_user_write_header
from vestry.presentation.dependencies.memory import (
    curated_to_item,
    get_memory_dream_facade,
    require_curated_enabled,
)
from vestry.presentation.schemas.admin import (
    CreateCuratedRequest,
    CreateCuratedResponse,
    CuratedMemoryListResponse,
    DreamProfileComparisonResponse,
    DreamProfileEvaluationResponse,
    DreamProfileReadStateUpdate,
    DreamProfileResponse,
    DreamProfileSnapshotResponse,
    DreamProfileStatusResponse,
    DreamProfileWriteRequest,
    EditCuratedRequest,
    EditCuratedResponse,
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
        current_revision_no=getattr(profile, "current_revision_no", None),
        exists=profile.exists,
        content_markdown=profile.content_markdown,
        source=profile.source,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


def _dream_status_to_response(status) -> DreamProfileStatusResponse:
    return DreamProfileStatusResponse(
        exists=status.exists,
        current_revision_id=status.current_revision_id,
        current_revision_no=status.current_revision_no,
        last_seen_revision_id=status.last_seen_revision_id,
        last_seen_revision_no=status.last_seen_revision_no,
        has_unseen_changes=status.has_unseen_changes,
        updated_at=status.updated_at,
    )


def _dream_snapshot_to_response(snapshot) -> DreamProfileSnapshotResponse:
    return DreamProfileSnapshotResponse(
        revision_id=snapshot.revision_id,
        revision_no=snapshot.revision_no,
        title=snapshot.title,
        content_markdown=snapshot.content_markdown,
        source=snapshot.source,
        created_at=snapshot.created_at,
        evaluation_id=snapshot.evaluation_id,
        evaluation_decision=snapshot.evaluation_decision,
        automation_id=snapshot.automation_id,
        automation_run_id=snapshot.automation_run_id,
        automation_attempt_id=snapshot.automation_attempt_id,
    )


def _dream_evaluation_to_response(evaluation) -> DreamProfileEvaluationResponse:
    return DreamProfileEvaluationResponse(
        evaluation_id=evaluation.id,
        base_revision_id=evaluation.base_revision_id,
        base_revision_no=evaluation.base_revision_no,
        decision=evaluation.decision,
        status=evaluation.status,
        evaluated_claims=list(evaluation.evaluated_claims),
        conflicts=list(evaluation.conflicts),
        stale_claims=list(evaluation.stale_claims),
        evidence_refs=list(evaluation.evidence_refs),
        automation_id=evaluation.automation_id,
        automation_run_id=evaluation.automation_run_id,
        automation_attempt_id=evaluation.automation_attempt_id,
        committed_revision_id=evaluation.committed_revision_id,
        created_at=evaluation.created_at,
        committed_at=evaluation.committed_at,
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


@router.get("/dream/profile/status", response_model=DreamProfileStatusResponse)
async def get_dream_profile_status(
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileStatusResponse:
    require_curated_enabled()
    status = await get_memory_dream_facade().get_dream_profile_status(
        _ctx(current_user)
    )
    return _dream_status_to_response(status)


@router.put("/dream/profile/read-state", response_model=DreamProfileStatusResponse)
async def update_dream_profile_read_state(
    body: DreamProfileReadStateUpdate,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileStatusResponse:
    require_curated_enabled()
    status = await get_memory_dream_facade().mark_dream_profile_seen(
        _ctx(current_user),
        revision_id=body.through_revision_id,
    )
    if status is None:
        raise HTTPException(status_code=404, detail="Dream profile revision not found")
    return _dream_status_to_response(status)


@router.get("/dream/profile/compare", response_model=DreamProfileComparisonResponse)
async def compare_dream_profile(
    head_revision_id: UUID,
    base_revision_id: UUID | None = None,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileComparisonResponse:
    require_curated_enabled()
    comparison = await get_memory_dream_facade().compare_dream_profile(
        _ctx(current_user),
        head_revision_id=head_revision_id,
        base_revision_id=base_revision_id,
    )
    if comparison is None:
        raise HTTPException(
            status_code=404,
            detail="Dream profile comparison not found",
        )
    return DreamProfileComparisonResponse(
        base=_dream_snapshot_to_response(comparison.base),
        head=_dream_snapshot_to_response(comparison.head),
    )


@router.get(
    "/dream/profile/evaluations/{evaluation_id}",
    response_model=DreamProfileEvaluationResponse,
)
async def get_dream_profile_evaluation(
    evaluation_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileEvaluationResponse:
    require_curated_enabled()
    evaluation = await get_memory_dream_facade().get_dream_profile_evaluation(
        _ctx(current_user),
        evaluation_id=evaluation_id,
    )
    if evaluation is None:
        raise HTTPException(
            status_code=404,
            detail="Dream profile evaluation not found",
        )
    return _dream_evaluation_to_response(evaluation)


@router.patch(
    "/dream/profile",
    response_model=DreamProfileResponse,
    dependencies=[Depends(require_user_write_header)],
)
async def patch_dream_profile(
    body: DreamProfileWriteRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> DreamProfileResponse:
    require_curated_enabled()
    try:
        profile = await get_memory_dream_facade().write_dream_profile(
            _ctx(current_user),
            title=body.title,
            base_revision_id=body.base_revision_id,
            content_markdown=body.content_markdown,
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
    try:
        memory = await get_memory_dream_facade().create_curated(
            _ctx(current_user),
            memory_type=body.memory_type,
            title=body.title,
            body=body.body,
            source_session_id=body.source_session_id,
            confidence=body.confidence,
            force=body.force,
        )
    except CuratedMemoryPolicyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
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
            confidence=(
                body.confidence if body.confidence is not None else 0.8
            ),
        )
    except (LookupError, ValueError) as exc:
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
