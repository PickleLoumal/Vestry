"""
Beancount router.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from vestry.application.services.beancount import BeancountService
from vestry.infrastructure.repositories.beancount import BeancountRepository
from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.beancount import QueryRequest, QueryResponse

router = APIRouter()


def get_beancount_service() -> BeancountService:
    """Dependency injection for BeancountService."""
    return BeancountService(
        transaction_repo=FireflyTransactionRepository(),
        beancount_repo=BeancountRepository(),
    )


@router.get("/entries", dependencies=[Depends(verify_bearer_token)])
async def beancount_entries(
    limit: int = Query(500, ge=1, le=2000, description="Max records to fetch"),
    max_pages: int = Query(20, ge=1, le=200, description="Max pages to fetch"),
    use_cache: bool = Query(True, description="Use cached data if available"),
    service: BeancountService = Depends(get_beancount_service),
) -> dict[str, Any]:
    """
    Fetch transactions and convert to Beancount format.

    Args:
        limit: Maximum records per page.
        max_pages: Maximum pages to fetch.
        use_cache: Whether to use cached result.

    Returns:
        Beancount ledger text with metadata.
    """
    bc = await service.hydrate(limit=limit, max_pages=max_pages, use_cache=use_cache)
    return {
        "generated_at": bc["generated_at"],
        "transactions": bc["transactions"],
        "source": bc["source"],
        "beancount": bc["text"],
    }


@router.post(
    "/query", response_model=QueryResponse, dependencies=[Depends(verify_bearer_token)]
)
async def beancount_query(
    body: QueryRequest,
    service: BeancountService = Depends(get_beancount_service),
) -> QueryResponse:
    """
    Execute a BQL query against hydrated transactions.

    Args:
        body: Query request containing BQL and hydration parameters.

    Returns:
        Query results with headers and rows.
    """
    try:
        headers, rows = await service.query(
            bql=body.query,
            limit=body.limit,
            max_pages=body.max_pages,
            use_cache=body.use_cache,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return QueryResponse(
        headers=headers,
        rows=rows,
        generated_at=datetime.now(timezone.utc),
        source={"limit": body.limit, "max_pages": body.max_pages},
    )
