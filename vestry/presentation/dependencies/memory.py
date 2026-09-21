"""Shared memory and Dream presentation dependencies/adapters."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from vestry.application.services.memory_dream import MemoryDreamFacade
from vestry.config import settings
from vestry.presentation.schemas.admin import (
    CuratedMemoryItem,
)


def require_curated_enabled() -> None:
    if not settings.use_curated_memory:
        raise HTTPException(
            status_code=409,
            detail="curated memory is disabled (use_curated_memory=False)",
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


def get_memory_dream_facade() -> MemoryDreamFacade:
    from vestry.presentation.dependencies.providers import get_market_data_engine

    curated, memory = require_memory_services()
    return MemoryDreamFacade(
        market_data_provider=get_market_data_engine(),
        curated=curated,
        memory=memory,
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
