"""Authenticated global search across Vestry user data."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from vestry.application.services.global_search import GlobalSearchService
from vestry.infrastructure.runtime_store.global_search import (
    RuntimeGlobalSearchRepository,
)
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.ledger.repositories.global_search import LedgerGlobalSearchRepository
from vestry.logging import get_logger
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
    get_runtime_store,
)
from vestry.presentation.dependencies.providers import (
    get_market_data_engine,
    get_memories,
)
from vestry.presentation.schemas.search import GlobalSearchResponse

logger = get_logger(__name__)

router = APIRouter()


@router.get(
    "/global",
    response_model=GlobalSearchResponse,
    response_model_exclude_none=True,
)
async def global_search(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[RuntimeStore | None, Depends(get_runtime_store)],
    query: Annotated[
        str,
        Query(alias="q", max_length=120),
    ] = "",
    limit_per_entity: Annotated[int, Query(ge=1, le=12)] = 5,
) -> GlobalSearchResponse:
    """Search user-facing entities, or return recent items when no query is supplied."""

    normalized_query = query.strip()
    memory_repository = (
        RuntimeGlobalSearchRepository(
            memory_service,
            user_id=current_user.actor,
            knowledge_root=get_memories().files(current_user.actor).root,
        )
        if memory_service is not None
        else None
    )
    service = GlobalSearchService(
        ledger_repository=LedgerGlobalSearchRepository(
            market_data_provider=get_market_data_engine(),
            owner_user_id=current_user.actor,
        ),
        memory_repository=memory_repository,
    )
    try:
        result = await service.search(
            normalized_query,
            limit_per_entity=limit_per_entity,
        )
    except Exception as exc:
        logger.exception(
            "global_search_failed",
            actor=current_user.actor,
            error=str(exc),
        )
        raise HTTPException(
            status_code=503,
            detail="Search is temporarily unavailable",
        ) from exc
    return GlobalSearchResponse.model_validate(result)
