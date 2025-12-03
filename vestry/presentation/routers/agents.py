"""
Agents router.

Handles AI agent pipeline endpoints.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException

from vestry.application.services.analysis import AnalysisService
from vestry.application.services.chat import ChatAnalysisService
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.agents import ChatAnalysisRequest, DeepScanRequest

router = APIRouter()


@router.post("/deepscan", dependencies=[Depends(verify_bearer_token)])
async def agents_deepscan(
    body: DeepScanRequest = Body(default=DeepScanRequest()),
) -> dict[str, Any]:
    """
    Run comprehensive deep scan analysis.

    Executes Scout -> Quant -> Guardian -> Strategist pipeline.

    Args:
        body: Deep scan parameters.

    Returns:
        Analysis results from agent pipeline.
    """
    try:
        service = AnalysisService()
        result = await service.deep_scan(
            portfolio=body.portfolio,
            query=body.query,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return result


@router.post("/chat/analyze", dependencies=[Depends(verify_bearer_token)])
async def chat_analyze(body: ChatAnalysisRequest) -> dict[str, Any]:
    """
    Analyze spending scenario with Scout + Quant + Strategist.

    Args:
        body: Chat analysis parameters.

    Returns:
        Comprehensive analysis including:
        - current_position: Current financial status
        - post_trip_projection: Projected impact
        - assessment: Strategist's recommendation
        - scout_intel: Market intelligence data
    """
    try:
        service = ChatAnalysisService()
        result = await service.analyze_spending_scenario(
            scenario_query=body.query,
            proposed_expense=body.proposed_expense,
            expense_currency=body.expense_currency,
            portfolio_context=body.portfolio_context,
        )
    except Exception as exc:
        import sys
        import traceback

        print(f"Chat Analysis Error: {exc}", file=sys.stderr)
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return result

