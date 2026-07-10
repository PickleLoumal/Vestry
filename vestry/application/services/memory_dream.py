"""Actor-scoped current-user curated memory and Dream profile use cases."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from vestry.application.services.use_case_context import UseCaseContext
from vestry.infrastructure.rag.dream_profile import DreamProfileService
from vestry.infrastructure.rag.profile_signals import ProfileSignalService


class MemoryDreamFacade:
    """Application facade for user-owned memory and Dream profile data.

    Scheduled execution now belongs to the Automation runtime and is deliberately
    absent from this facade.
    """

    def __init__(self, *, curated: Any, memory: Any) -> None:
        self._curated = curated
        self._memory = memory

    async def list_curated(
        self,
        ctx: UseCaseContext,
        *,
        memory_type: str | None,
        limit: int,
    ) -> list[Any]:
        return await self._curated.list_for_user(
            user_id=ctx.subject_user_id,
            memory_type=memory_type,
            limit=limit,
        )

    async def get_dream_profile(self, ctx: UseCaseContext) -> Any:
        return await DreamProfileService(memory_service=self._memory).get_current(
            user_id=ctx.subject_user_id,
        )

    async def patch_dream_profile(
        self,
        ctx: UseCaseContext,
        *,
        title: str,
        base_revision_id: UUID | None,
        patches: list[dict[str, Any]],
    ) -> Any:
        return await DreamProfileService(
            memory_service=self._memory
        ).apply_user_patches(
            user_id=ctx.subject_user_id,
            title=title,
            base_revision_id=base_revision_id,
            patches=patches,
        )

    async def create_curated(
        self,
        ctx: UseCaseContext,
        *,
        memory_type: str,
        title: str,
        body: str,
        source_session_id: str | None,
        confidence: float,
    ) -> Any:
        return await self._curated.write(
            user_id=ctx.subject_user_id,
            memory_type=memory_type,
            title=title,
            body=body,
            source="user_edit",
            source_session_id=source_session_id,
            confidence=confidence,
        )

    async def edit_curated(
        self,
        ctx: UseCaseContext,
        *,
        memory_id: UUID,
        new_title: str,
        new_body: str,
        confidence: float,
    ) -> Any:
        return await self._curated.supersede(
            user_id=ctx.subject_user_id,
            old_id=memory_id,
            new_title=new_title,
            new_body=new_body,
            source="user_edit",
            confidence=confidence,
        )

    async def delete_curated(self, ctx: UseCaseContext, *, memory_id: UUID) -> bool:
        return await self._curated.delete(
            user_id=ctx.subject_user_id,
            memory_id=memory_id,
        )

    async def profile_signals(
        self,
        ctx: UseCaseContext,
        *,
        limit: int,
    ) -> tuple[list[Any], list[Any]]:
        service = ProfileSignalService(memory_service=self._memory)
        signals = await service.list_unconsolidated_signals(
            user_id=ctx.subject_user_id,
            limit=limit,
        )
        candidates = await service.list_candidates_for_dream(
            user_id=ctx.subject_user_id,
        )
        return signals, candidates


__all__ = ["MemoryDreamFacade"]
