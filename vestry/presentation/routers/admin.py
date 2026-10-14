"""
Admin router for destructive and maintenance operations.
"""

from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    Query,
)

from vestry.application.admin.diag import month_summary
from vestry.logging import get_logger
from vestry.presentation.dependencies.auth import (
    verify_admin_principal,
)
from vestry.presentation.dependencies.providers import get_market_data_engine
from vestry.presentation.schemas.admin import (
    AuthMeResponse,  # noqa: F401  re-exported by router consumers via OpenAPI
    DiagMonthResponse,
)

logger = get_logger(__name__)

router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(verify_admin_principal)],
)


@router.get(
    "/diag/month",
    response_model=DiagMonthResponse,
)
async def admin_diag_month(
    year: int = Query(2026, ge=1900, le=2200),
    month: int = Query(2, ge=1, le=12),
) -> DiagMonthResponse:
    payload = await month_summary(
        year=year,
        month=month,
        market_data_provider=get_market_data_engine(),
    )
    return DiagMonthResponse.model_validate(payload)
