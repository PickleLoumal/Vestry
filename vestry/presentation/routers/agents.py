"""
Agents router.

Handles AI agent pipeline endpoints with Dependency Injection.

v4.0 Architecture:
- /analyze: Synchronous analysis with intent-driven routing
- /analyze/stream: Streaming analysis with progress events
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from vestry.application.services.analysis import AnalysisService
from vestry.presentation.dependencies import get_analysis_service, verify_bearer_token
from vestry.presentation.schemas.agents import ChatStreamRequest
from vestry.presentation.schemas.streaming import ResultChunk

router = APIRouter()


# =============================================================================
# v4.0 Endpoints - Intent-Driven Architecture
# =============================================================================


@router.post(
    "/analyze",
    dependencies=[Depends(verify_bearer_token)],
    response_model=ResultChunk,
    responses={
        200: {
            "description": "ResultChunk with SDUI or contract payload",
            "content": {
                "application/json": {
                    "examples": {
                        "expense_breakdown": {
                            "summary": "Example SDUI response for expense breakdown",
                            "value": {
                                "type": "result",
                                "response_type": "general_advice",
                                "data": {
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
                                "contract_response": None,
                            },
                        }
                    }
                }
            },
        }
    },
)
async def analyze(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    body: ChatStreamRequest,
) -> ResultChunk:
    """
    v6.0: Analyze query and return dual-path response payload.

    This endpoint implements the intent-driven architecture:
    1. Query -> Orchestrator (intent classification with taxonomy)
    2. Agents execute based on intent.required_agents
    3. Health-based routing (error/onboarding/normal)
    4. Output tool generates content based on output_schema
    5. Pipeline assembles SDUI or contract payload

    The response contains a recursive layout structure with typed widgets
    that the frontend renders directly without additional logic.

    Returns:
        ResultChunk with response_type and render payload.
    """
    try:
        result = await service.deep_scan(query=body.query, session_id=body.session_id)
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post(
    "/analyze/stream",
    dependencies=[Depends(verify_bearer_token)],
)
async def analyze_stream(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    body: ChatStreamRequest,
) -> StreamingResponse:
    """
    v4.0: Analyze query with streaming progress events.

    Returns NDJSON stream with:
    - type: "event" for progress updates (with event, agent, timestamp, duration_ms, progress, message)
    - type: "result" for final ResultChunk (SDUI or contract payload)

    Example event:
    {
        "type": "event",
        "event": "pipeline_quant_complete",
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
            async for chunk in service.deep_scan_stream(
                query=body.query,
                session_id=body.session_id,
            ):
                yield chunk
        except Exception as e:
            import json
            import traceback

            traceback.print_exc()
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(
        generate(),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",  # Disable nginx/proxy buffering
            "Connection": "keep-alive",
        },
    )


@router.get(
    "/sessions",
    dependencies=[Depends(verify_bearer_token)],
    response_model=list[str],
)
async def get_sessions(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    limit: int = 100,
) -> list[str]:
    """
    Get list of active session IDs.

    Returns:
        List of session IDs ordered by most recent activity.
    """
    return await service.get_sessions(limit=limit)


@router.get(
    "/sessions/{session_id}/history",
    dependencies=[Depends(verify_bearer_token)],
)
async def get_session_history(
    session_id: str,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    limit: int = 20,
) -> list[dict]:
    """
    Get conversation history for a specific session.

    Returns:
        List of interactions (query + response_summary) ordered by time.
    """
    return await service.get_session_history(session_id=session_id, limit=limit)
