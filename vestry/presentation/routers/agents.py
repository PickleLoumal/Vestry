"""
Agents router.

Handles AI agent pipeline endpoints.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import StreamingResponse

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
async def chat_analyze(body: ChatAnalysisRequest) -> StreamingResponse:
    """
    Analyze spending scenario with Scout + Quant + Strategist (Streaming).

    Returns NDJSON stream of logs followed by final result.
    """
    service = ChatAnalysisService()
    
    async def generate():
        try:
            async for chunk in service.stream_spending_scenario(
                scenario_query=body.query,
                proposed_expense=body.proposed_expense,
                expense_currency=body.expense_currency,
                portfolio_context=body.portfolio_context,
            ):
                yield chunk
        except Exception as e:
            # Last ditch error handling if generator fails
            import json
            import traceback
            traceback.print_exc()
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(
        generate(), 
        media_type="application/x-ndjson"
    )

