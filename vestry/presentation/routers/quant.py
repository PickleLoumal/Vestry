"""
Quant router.

Handles direct Quant agent endpoints for financial analysis.

Architecture Note:
- Service Layer (QuantAgent): Returns Pydantic Model objects
- Router Layer (here): Declares response_model, lets FastAPI handle serialization
- Uses Dependency Injection for QuantAgent (singleton via FastAPI Depends)
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException

from vestry.agents.quant.models import QuantReport
from vestry.domain.interfaces import IQuantAgent
from vestry.logging import get_logger
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.presentation.dependencies import CurrentUser, get_quant_agent, get_current_user
from vestry.presentation.fx_errors import missing_fx_http_exception
from vestry.presentation.schemas.quant import QuantDeepScanRequest

logger = get_logger(__name__)

router = APIRouter()


@router.post(
    "/deepscan",
    response_model=QuantReport,
    response_model_exclude_none=True,
    dependencies=[Depends(get_current_user)],
)
async def quant_deepscan(
    agent: Annotated[IQuantAgent, Depends(get_quant_agent)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    body: QuantDeepScanRequest = Body(default_factory=QuantDeepScanRequest),
) -> QuantReport:
    """
    Run Quant deep scan analysis directly.

    This endpoint bypasses the full agent pipeline and returns
    raw Quant metrics for faster dashboard rendering.

    Args:
        agent: QuantAgent injected via DI (singleton).
        body: Deep scan parameters (cash_flow_months, shock percentages, etc.).

    Returns:
        QuantReport: Strongly-typed Quant analysis results.

    Note:
        limit/max_pages in request are preserved for backward compatibility
        but not used - SQL fast path doesn't require pagination.
    """
    try:
        if hasattr(agent, "sql_repo"):
            agent.sql_repo = LedgerAnalyticsRepository(owner_user_id=current_user.actor)
        # Service layer returns Pydantic model
        # FastAPI handles serialization via response_model
        return await agent.perform_deep_scan(
            cash_flow_months=body.cash_flow_months,
            shock_income_drop_pct=body.shock_income_drop_pct,
            shock_expense_increase_pct=body.shock_expense_increase_pct,
            fx_rates=body.fx_rates,
            account_id=body.account_id,
            account_activity_days=body.account_activity_days,
            tag=body.tag,
            overview_anchor_date=body.overview_anchor_date,
        )

    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except Exception as exc:
        logger.exception(
            "quant_deep_scan_error",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc
