"""
Transactions router.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository
from vestry.presentation.dependencies import verify_bearer_token

router = APIRouter()


@router.get("/raw", dependencies=[Depends(verify_bearer_token)])
async def transactions_raw(
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(50, ge=1, le=500, description="Records per page"),
) -> dict[str, Any]:
    """
    Fetch raw transactions from Firefly III.

    Args:
        page: Page number (1-indexed).
        limit: Maximum records per page.

    Returns:
        Raw Firefly API response.
    """
    try:
        repo = FireflyTransactionRepository()
        return await repo.get_raw_page(page=page, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

