"""Shared memory and Dream presentation dependencies/adapters."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import HTTPException, Request

from vestry.application.services.memory_dream import MemoryDreamFacade
from vestry.config import settings
from vestry.presentation.schemas.admin import (
    CuratedMemoryItem,
    ProfileClaimCandidateItem,
    ProfileSignalAuditItem,
)


def require_curated_enabled() -> None:
    if not settings.use_curated_memory:
        raise HTTPException(
            status_code=409,
            detail="curated memory is disabled (use_curated_memory=False)",
        )


def require_dream_enabled() -> None:
    require_curated_enabled()
    if not settings.dream_enabled:
        raise HTTPException(
            status_code=409,
            detail="dream is disabled (dream_enabled=False)",
        )


def require_memory_services() -> tuple[Any, Any]:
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


def require_dream_job_service() -> Any:
    from vestry.presentation.dependencies.providers import get_dream_job_service

    service = get_dream_job_service()
    if service is None:
        raise HTTPException(
            status_code=503,
            detail="dream job service unavailable",
        )
    return service


def get_memory_dream_facade(*, require_dream: bool = False) -> MemoryDreamFacade:
    curated, memory = require_memory_services()
    dream_jobs = require_dream_job_service() if require_dream else None
    if dream_jobs is None and not require_dream:
        try:
            dream_jobs = require_dream_job_service()
        except HTTPException:
            dream_jobs = None
    return MemoryDreamFacade(
        curated=curated,
        memory=memory,
        dream_jobs=dream_jobs,
        settings=settings,
    )


def curated_to_item(memory) -> CuratedMemoryItem:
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


def profile_signal_to_item(signal) -> ProfileSignalAuditItem:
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


def profile_candidate_to_item(candidate) -> ProfileClaimCandidateItem:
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


def track_background_task(request: Request, task: asyncio.Task[Any]) -> None:
    tasks = getattr(request.app.state, "admin_background_tasks", None)
    if tasks is None:
        tasks = set()
        request.app.state.admin_background_tasks = tasks
    tasks.add(task)
    task.add_done_callback(tasks.discard)
