"""Actor-scoped current-user curated memory and Dream profile use cases."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from vestry.application.services.dream_consolidation import DreamConsolidationService
from vestry.application.services.use_case_context import UseCaseContext
from vestry.infrastructure.rag.dream_profile import DreamProfileService
from vestry.market.tools import MarketDataProvider


class CuratedMemoryPolicyError(ValueError):
    """Raised when a current-user curated-memory write needs an override."""


class MemoryDreamFacade:
    """Application facade for user-owned memory and Dream profile data.

    Scheduled execution now belongs to the Automation runtime and is deliberately
    absent from this facade.
    """

    def __init__(
        self,
        *,
        market_data_provider: MarketDataProvider,
        curated: Any,
        memory: Any,
    ) -> None:
        self._market_data_provider = market_data_provider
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

    async def get_dream_profile_status(self, ctx: UseCaseContext) -> Any:
        return await DreamProfileService(memory_service=self._memory).get_status(
            user_id=ctx.subject_user_id,
        )

    async def mark_dream_profile_seen(
        self,
        ctx: UseCaseContext,
        *,
        revision_id: UUID,
    ) -> Any:
        return await DreamProfileService(memory_service=self._memory).mark_seen(
            user_id=ctx.subject_user_id,
            revision_id=revision_id,
        )

    async def compare_dream_profile(
        self,
        ctx: UseCaseContext,
        *,
        head_revision_id: UUID,
        base_revision_id: UUID | None,
    ) -> Any:
        return await DreamProfileService(memory_service=self._memory).compare(
            user_id=ctx.subject_user_id,
            head_revision_id=head_revision_id,
            base_revision_id=base_revision_id,
        )

    async def get_dream_profile_evaluation(
        self,
        ctx: UseCaseContext,
        *,
        evaluation_id: UUID,
    ) -> Any:
        profiles = DreamProfileService(memory_service=self._memory)
        return await DreamConsolidationService(
            market_data_provider=self._market_data_provider,
            memory_service=self._memory,
            profile_service=profiles,
        ).get_evaluation(
            user_id=ctx.subject_user_id,
            evaluation_id=evaluation_id,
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
            mark_seen=True,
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
        force: bool = False,
    ) -> Any:
        if memory_type == "financial_state" and not force:
            raise CuratedMemoryPolicyError(
                "refusing to create financial_state from UI without "
                "force=true (financial numbers should come from tools)"
            )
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


__all__ = ["CuratedMemoryPolicyError", "MemoryDreamFacade"]
