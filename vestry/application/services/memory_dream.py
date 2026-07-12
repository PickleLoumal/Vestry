"""Actor-scoped current-user curated memory and Dream profile use cases."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from vestry.application.services.use_case_context import UseCaseContext
from vestry.infrastructure.rag.dream_profile import DreamProfileService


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

    async def write_dream_profile(
        self,
        ctx: UseCaseContext,
        *,
        title: str,
        base_revision_id: UUID | None,
        content_markdown: str,
    ) -> Any:
        return await DreamProfileService(memory_service=self._memory).write_document(
            user_id=ctx.subject_user_id,
            title=title,
            base_revision_id=base_revision_id,
            content_markdown=content_markdown,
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

__all__ = ["MemoryDreamFacade"]
