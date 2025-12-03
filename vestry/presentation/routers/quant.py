"""
Quant router.

Handles direct Quant agent endpoints for financial analysis.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException

from vestry.agents.quant import QuantAgent
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.quant import QuantDeepScanRequest

router = APIRouter()


@router.post("/deepscan", dependencies=[Depends(verify_bearer_token)])
async def quant_deepscan(
    body: QuantDeepScanRequest = Body(default=QuantDeepScanRequest()),
) -> dict[str, Any]:
    """
    Run Quant deep scan analysis directly.

    This endpoint bypasses the full agent pipeline and returns
    raw Quant metrics for faster dashboard rendering.

    Args:
        body: Deep scan parameters (cash_flow_months, shock percentages, etc.).

    Returns:
        Quant analysis results with metrics and meta information.
    """
    try:
        agent = QuantAgent(
            limit=body.limit,
            max_pages=body.max_pages,
        )
        
        result = await agent.perform_deep_scan(
            cash_flow_months=body.cash_flow_months,
            shock_income_drop_pct=body.shock_income_drop_pct,
            shock_expense_increase_pct=body.shock_expense_increase_pct,
            fx_rates=body.fx_rates,
        )
        
        return result
        
    except Exception as exc:
        import sys
        import traceback

        print(f"Quant Deep Scan Error: {exc}", file=sys.stderr)
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc

