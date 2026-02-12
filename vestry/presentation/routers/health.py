"""
Health check router.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends

from vestry.ledger import health_check_ledger_db
from vestry.presentation.dependencies import verify_bearer_token

router = APIRouter()


@router.get("/health", dependencies=[Depends(verify_bearer_token)])
async def health() -> dict[str, Any]:
    """
    Health check endpoint.

    Returns:
        Health status with timestamp and service checks.
    """
    ledger_db_ok = await health_check_ledger_db()

    return {
        "status": "ok" if ledger_db_ok else "degraded",
        "timestamp": datetime.now(timezone.utc),
        "ledger_db_ok": ledger_db_ok,
    }
