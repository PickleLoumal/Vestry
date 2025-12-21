"""
Quant router.

Handles direct Quant agent endpoints for financial analysis.

Architecture Note:
- Service Layer (QuantAgent): Returns Pydantic Model objects
- Router Layer (here): Declares response_model, lets FastAPI handle serialization
- This maintains type safety and clean separation of concerns
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from vestry.agents.quant import QuantAgent
from vestry.agents.quant.models import QuantReport
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.quant import QuantDeepScanRequest

router = APIRouter()


@router.post(
    "/deepscan",
    response_model=QuantReport,
    response_model_exclude_none=True,
    dependencies=[Depends(verify_bearer_token)],
)
async def quant_deepscan(
    body: QuantDeepScanRequest = Body(default_factory=QuantDeepScanRequest),
) -> QuantReport:
    """
    Run Quant deep scan analysis directly.

    This endpoint bypasses the full agent pipeline and returns
    raw Quant metrics for faster dashboard rendering.

    Args:
        body: Deep scan parameters (cash_flow_months, shock percentages, etc.).

    Returns:
        QuantReport: Strongly-typed Quant analysis results.
    """
    try:
        agent = QuantAgent(
            limit=body.limit,
            max_pages=body.max_pages,
        )

        # Service layer returns Pydantic model
        # FastAPI handles serialization via response_model
        return await agent.perform_deep_scan(
            cash_flow_months=body.cash_flow_months,
            shock_income_drop_pct=body.shock_income_drop_pct,
            shock_expense_increase_pct=body.shock_expense_increase_pct,
            fx_rates=body.fx_rates,
        )

    except Exception as exc:
        from vestry.logging import get_logger

        logger = get_logger(__name__)
        logger.exception(
            "quant_deep_scan_error",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc
