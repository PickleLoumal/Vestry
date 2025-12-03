"""
Health check router.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends

from vestry.presentation.dependencies import verify_bearer_token

router = APIRouter()


@router.get("/health", dependencies=[Depends(verify_bearer_token)])
async def health() -> dict[str, Any]:
    """
    Health check endpoint.

    Returns:
        Health status with timestamp and service checks.
    """
    from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository

    firefly_ok = False
    firefly_sample = None

    try:
        repo = FireflyTransactionRepository()
        result = await repo.get_raw_page(page=1, limit=1)
        firefly_ok = True
        firefly_sample = result
    except Exception:
        pass

    return {
        "status": "ok",
        "timestamp": datetime.now(timezone.utc),
        "firefly_ok": firefly_ok,
        "firefly_sample": firefly_sample,
    }

