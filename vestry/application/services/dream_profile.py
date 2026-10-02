"""Actor-scoped Dream profile use cases."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from vestry.application.services.dream_consolidation import DreamConsolidationService
from vestry.application.services.use_case_context import UseCaseContext
from vestry.infrastructure.runtime_store.dream_profile import DreamProfileService
from vestry.market.tools import MarketDataProvider




class DreamProfileFacade:
    """Application facade for user-owned Dream profile data.

    Scheduled execution now belongs to the Automation runtime and is deliberately
    absent from this facade.
    """

    def __init__(
        self,
        *,
        market_data_provider: MarketDataProvider,
        memory: Any,
    ) -> None:
        self._market_data_provider = market_data_provider
        self._memory = memory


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





__all__ = ["DreamProfileFacade"]
