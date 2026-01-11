"""
Agents router.

Handles AI agent pipeline endpoints with Dependency Injection.

SDUI v3.0 Architecture:
- /sdui/analyze: Synchronous SDUI analysis
- /sdui/analyze/stream: Streaming SDUI analysis with progress events
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from vestry.application.services.analysis import AnalysisService
from vestry.presentation.dependencies import get_analysis_service, verify_bearer_token
from vestry.presentation.schemas.agents import ChatStreamRequest
from vestry.presentation.schemas.widgets import WidgetResponse

router = APIRouter()


# =============================================================================
# SDUI v3.0 Endpoints - Server-Driven UI
# =============================================================================


@router.post(
    "/sdui/analyze",
    dependencies=[Depends(verify_bearer_token)],
    response_model=WidgetResponse,
    responses={
        200: {
            "description": "SDUI Widget Response with layout and widgets",
            "content": {
                "application/json": {
                    "examples": {
                        "expense_breakdown": {
                            "summary": "Expense Analysis",
                            "value": {
                                "protocol_version": "1.0",
                                "layout": {
                                    "sections": [
                                        {
                                            "id": "summary",
                                            "layout": "row",
                                            "widgets": [
                                                {
                                                    "widget": "stat_card",
                                                    "title": "Total Expense",
                                                    "value": 45320,
                                                    "unit": "HKD",
                                                }
                                            ],
                                        }
                                    ]
                                },
                                "health_warning": None,
                            },
                        }
                    }
                }
            },
        }
    },
)
async def sdui_analyze(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    body: ChatStreamRequest,
) -> WidgetResponse:
    """
    SDUI v3.0: Analyze query and return Server-Driven UI response.

    This endpoint implements the SDUI architecture:
    1. Query → Orchestrator (intent classification)
    2. Quant executes with health reporting
    3. Health-based routing (error/onboarding/normal)
    4. Strategist generates semantic intent
    5. Presenter generates deterministic WidgetResponse

    The response contains a recursive layout structure with typed widgets
    that the frontend renders directly without additional logic.

    Returns:
        WidgetResponse with protocol_version, layout (sections + widgets),
        and optional health_warning.
    """
    try:
        result = await service.deep_scan_sdui(query=body.query)
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post(
    "/sdui/analyze/stream",
    dependencies=[Depends(verify_bearer_token)],
)
async def sdui_analyze_stream(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    body: ChatStreamRequest,
) -> StreamingResponse:
    """
    SDUI v3.0: Analyze query with streaming progress events.

    Returns NDJSON stream with:
    - type: "event" for progress updates (with event, agent, timestamp, duration_ms, progress, message)
    - type: "result" for final WidgetResponse

    Example event:
    {
        "type": "event",
        "event": "pipeline_sdui_quant_complete",
        "agent": "Quant",
        "timestamp": "2025-12-21T04:42:30.123456Z",
        "duration_ms": 1250,
        "elapsed_ms": 3500,
        "message": "Ledger analysis complete: HEALTHY",
        "progress": 0.5,
        "metadata": {"health_status": "HEALTHY", "has_data": true}
    }
    """
    async def generate():
        try:
            async for chunk in service.deep_scan_sdui_stream(query=body.query):
                yield chunk
        except Exception as e:
            import json
            import traceback

            traceback.print_exc()
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(generate(), media_type="application/x-ndjson")
